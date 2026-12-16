from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from gestion_creditos.models import AsesorComercial, Empresa, PagoComisionEjecutivo
from gestion_creditos.views.indicadores_v1 import PERMISOS
from .test_pagos_breb import PagoBREBBaseMixin


@override_settings(ADMIN_CONSOLA_V2=True, ADMIN_CONSOLA_V2_OPERACIONES=True,
                   ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False,
                   PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class RevisionR13Tests(PagoBREBBaseMixin, TransactionTestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser('revision-local', password=None)
        self.client.force_login(self.user)
        self.asesor = AsesorComercial.objects.create(nombre='Ejecutivo prueba', cedula='23001')
        self.empresa = Empresa.objects.create(nombre='Ensayo', departamento='Meta', municipio='Villavicencio',
                                              asesor_comercial=self.asesor)
        self.url = reverse('gestion:v2-ejecutivos')
        self.data = dict(action='registrar_pago_comision', asesor=self.asesor.pk, monto='1.000,25',
                         fecha_pago=timezone.localdate().isoformat())

    def test_same_summary_and_filter_as_classic(self):
        self._crear_credito('R13-01')
        AsesorComercial.objects.create(nombre='Sin empresas', cedula='23002')
        for params in ({}, {'asesor': self.asesor.pk}):
            classic = self.client.get(reverse('gestion:ejecutivos'), params)
            current = self.client.get(self.url, params)
            self.assertContains(current, 'Rendimiento por ejecutivo')
            self.assertEqual(classic.context['resumen_general'], current.context['resumen_general'])
            self.assertEqual(current.context['resumen_general']['total_creditos_activos'], 1)
        self.assertContains(current, self.empresa.nombre)
        self.assertEqual(self.client.get(self.url, {'asesor': 'x'}).status_code, 404)

    def test_permission_and_direct_post(self):
        staff = get_user_model().objects.create_user('consulta', is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        names = [p.split('.')[1] for p in PERMISOS] + ['view_asesorcomercial', 'view_pagocomisionejecutivo']
        staff.user_permissions.add(*Permission.objects.filter(content_type__app_label='gestion_creditos',
                                                              codename__in=names))
        self.assertNotContains(self.client.get(self.url), 'data-pay-open')
        self.assertEqual(self.client.post(self.url, self.data).status_code, 403)
        self.assertFalse(PagoComisionEjecutivo.objects.exists())

    def test_flags_and_csrf(self):
        with self.settings(ADMIN_CONSOLA_V2=False):
            self.assertEqual(self.client.get(self.url).status_code, 404)
        with self.settings(ADMIN_CONSOLA_V2_OPERACIONES=False):
            self.assertNotContains(self.client.get(self.url), 'data-pay-open')
            self.assertEqual(self.client.post(self.url, self.data).status_code, 403)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(self.url, self.data).status_code, 403)
        self.assertFalse(PagoComisionEjecutivo.objects.exists())

    def test_synthetic_commission(self):
        self.assertContains(self.client.post(self.url, dict(self.data, monto='-1')), 'data-invalid')
        self.assertFalse(PagoComisionEjecutivo.objects.exists())
        self.assertRedirects(self.client.post(self.url, self.data), self.url + f'?asesor={self.asesor.pk}')
        record = PagoComisionEjecutivo.objects.get()
        self.assertEqual(record.creado_por, self.user)
        self.assertEqual(record.monto, Decimal('1000.25'))

    def test_active_and_delinquent_are_distinct(self):
        self._crear_credito('R13-02')
        late, _ = self._crear_credito('R13-03')
        late.estado = 'EN_MORA'
        late.save(update_fields=['estado'])
        self.assertContains(self.client.get('/gestion/v2/'), '1 crédito activo · 1 en mora')
        self.assertNotContains(self.client.get('/gestion/v2/', {'corte': '2024-05-01'}), '1 crédito activo')
        self.assertContains(self.client.get('/gestion/v2/', {'producto': 'PRESTADORES'}), '0 créditos activos')

    def test_map_names_and_unlocated_filtered(self):
        other = Empresa.objects.create(nombre='Sin coordenadas')
        path = '/gestion/v2/reportes/gerenciales/'
        result = self.client.get(path, {'informe': 'geografia'})
        self.assertContains(result, 'data-territory')
        places = result.context['table'].locations
        self.assertEqual(places[0]['nombres_empresas'], [self.empresa.nombre])
        self.assertEqual(places[-1]['nombres_empresas'], [other.nombre])
        selected = self.client.get(path, {'informe': 'geografia', 'empresa': self.empresa.pk})
        self.assertEqual(selected.context['table'].locations[-1]['nombres_empresas'], [])

from io import StringIO

from django.core.management import call_command, CommandError
from django.test import TestCase, override_settings
from django.urls import reverse

from gestion_creditos.models import Credito, DetalleContablePago, HistorialEstado, HistorialPago
from gestion_creditos.services.credit_lifecycle import (
    CierreAdministrativoNoPermitido, saldar_credito_formalmente,
)
from .test_pagos_breb import PagoBREBBaseMixin, User


@override_settings(MANUAL_PAYMENT_AUTH_KEY='solo-pruebas',
                   EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                   PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class SaldarLibranzaTests(PagoBREBBaseMixin, TestCase):
    def setUp(self):
        self.operador = User.objects.create_superuser('operador-qa')
        self._crear_escenario_base()
        self.url = reverse('gestion:credito_saldar', args=[self.credito.pk])

    def instantanea(self):
        return (
            Credito.objects.filter(pk=self.credito.pk).values().get(),
            list(self.credito.tabla_amortizacion.order_by('pk').values()),
            list(HistorialEstado.objects.order_by('pk').values()),
            list(HistorialPago.objects.order_by('pk').values()),
            list(DetalleContablePago.objects.order_by('pk').values()),
        )

    def comprobar_denegacion(self, actor, **extra):
        self.client.force_login(actor)
        antes = self.instantanea()
        respuesta = self.client.post(self.url, {'auth_key': 'solo-pruebas', **extra})
        self.assertEqual(respuesta.status_code, 403)
        self.assertEqual(self.instantanea(), antes)

    def test_staff_clave_correcta(self):
        self.revisor.is_staff = True
        self.revisor.save(update_fields=['is_staff'])
        self.comprobar_denegacion(self.revisor)

    def test_operador_universal_no_tiene_excepcion(self):
        with self.settings(BREB_OPERADOR_UNIVERSAL_ID=str(self.operador.pk)):
            self.comprobar_denegacion(self.operador, linea='EMPRENDIMIENTO', estado='PAGADO')

    def test_pagador_incluso_staff(self):
        self.pagador.is_staff = True
        self.pagador.save(update_fields=['is_staff'])
        self.comprobar_denegacion(self.pagador)

    def test_servicio_valida_la_linea_persistida(self):
        antes = self.instantanea()
        self.credito.linea = Credito.LineaCredito.EMPRENDIMIENTO
        self.credito.estado = Credito.EstadoCredito.PAGADO
        with self.assertRaises(CierreAdministrativoNoPermitido):
            saldar_credito_formalmente(self.credito, actor=self.operador)
        self.assertEqual(self.instantanea(), antes)

    def test_comando_solo_permite_consulta(self):
        antes = self.instantanea()
        salida = StringIO()
        call_command('saldar_credito_formalmente', credito=self.credito.numero_credito, stdout=salida)
        self.assertIn('no está permitido', salida.getvalue())
        with self.assertRaises(CommandError):
            call_command('saldar_credito_formalmente', credito=self.credito.numero_credito, apply=True, stdout=salida)
        self.assertEqual(self.instantanea(), antes)

    def test_detalle_sin_formulario_de_saldado(self):
        self.client.force_login(self.operador)
        respuesta = self.client.get(reverse('gestion:credito_detalle', args=[self.credito.pk]))
        self.assertNotContains(respuesta, self.url)

    def test_otras_lineas_rechazan_vista_y_comando_sin_modificar_asientos(self):
        for linea in (Credito.LineaCredito.EMPRENDIMIENTO, Credito.LineaCredito.ADELANTO_NOMINA):
            with self.subTest(linea=linea):
                Credito.objects.filter(pk=self.credito.pk).update(linea=linea)
                antes = self.instantanea()
                self.comprobar_denegacion(self.operador)
                with self.assertRaises(CommandError):
                    call_command('saldar_credito_formalmente', credito=self.credito.numero_credito, apply=True, stdout=StringIO())
                self.assertEqual(self.instantanea(), antes)

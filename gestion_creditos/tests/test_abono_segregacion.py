from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.test import RequestFactory, TestCase, override_settings

from gestion_creditos.models import (Credito, CreditoLibranza, CuotaAmortizacion,
    DetalleContablePago, Empresa, HistorialPago, ReestructuracionCredito, WompiIntent)
from gestion_creditos.views import solicitudes
from usuarios.models import PerfilPagador
from .test_pagos_breb import PagoBREBBaseMixin


@override_settings(ALLOWED_HOSTS=['localhost'], PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'],
                   WOMPI_PAYMENTS_ENABLED=True, WOMPI_PUBLIC_KEY='test', WOMPI_PRIVATE_KEY='test')
class SegregacionAbonoTests(PagoBREBBaseMixin, TestCase):
    tipo = 'CAPITAL_REDUCIR_PLAZO'

    def setUp(self):
        self.empresa = Empresa.objects.create(nombre='Prueba aislada')
        self.lib, _ = self._crear_credito('LIB-QA')
        self.titular = self.lib.usuario
        self.ps, _ = self._crear_credito('PRE-QA')
        CreditoLibranza.objects.filter(credito=self.ps).update(es_prestador_servicios=True)
        self.em, _ = self._crear_credito('EMP-QA')
        self.otro, _ = self._crear_credito('OTRO-EMP-QA')
        for c in (self.em, self.otro):
            CreditoLibranza.objects.filter(credito=c).delete()
            c.linea = Credito.LineaCredito.EMPRENDIMIENTO
            c.save(update_fields=['linea'])
        Credito.objects.filter(pk__in=[self.ps.pk, self.em.pk, self.otro.pk]).update(usuario=self.titular)
        self.client.force_login(self.titular)

    def post(self, accion, credito, **params):
        data = dict(tipo_abono=self.tipo, monto_capital='10000', confirmacion='true')
        data.update(params)
        return self.client.post(f'/emprendimiento/mi-credito/{credito.pk}/{accion}-abono/',
            data, content_type='application/json', HTTP_HOST='localhost', secure=True)

    def estado(self):
        return [list(m.objects.order_by('pk').values()) for m in (
            Credito, CuotaAmortizacion, HistorialPago, DetalleContablePago, ReestructuracionCredito, WompiIntent)]

    def test_alcance_del_selector_anterior_y_rechazo_ambos_productos(self):
        antes = self.estado()
        for credito in (self.lib, self.ps):
            with self.subTest(credito=credito.pk):
                self.assertTrue(Credito.objects.filter(pk=credito.pk, usuario=self.titular).exists())
                for accion in ('analizar', 'confirmar'):
                    self.assertEqual(self.post(accion, credito).status_code, 404)
        self.assertEqual(antes, self.estado())

    def test_confirmacion_directa_no_admite_revision_propia_ni_transferida(self):
        antes = self.estado()
        self.assertEqual(self.post('confirmar', self.em).status_code, 403)
        self.assertEqual(self.post('analizar', self.em).status_code, 200)
        self.assertEqual(self.post('confirmar', self.otro).status_code, 403)
        self.assertEqual(self.post('confirmar', self.lib).status_code, 404)
        self.assertEqual(self.post('confirmar', self.em, monto_capital='999').status_code, 403)
        self.assertEqual(self.post('confirmar', self.em, tipo_abono='CAPITAL').status_code, 403)
        self.assertEqual(antes, self.estado())

    def test_producto_o_titular_cambiado_tras_revision(self):
        self.assertEqual(self.post('analizar', self.em).status_code, 200)
        Credito.objects.filter(pk=self.em.pk).update(linea=Credito.LineaCredito.LIBRANZA)
        antes = self.estado()
        self.assertEqual(self.post('confirmar', self.em).status_code, 404)
        self.assertEqual(antes, self.estado())
        Credito.objects.filter(pk=self.em.pk).update(linea=Credito.LineaCredito.EMPRENDIMIENTO,
            usuario=get_user_model().objects.create_user('otro'))
        antes = self.estado()
        self.assertEqual(self.post('confirmar', self.em).status_code, 404)
        self.assertEqual(antes, self.estado())

    def test_pagador_y_anonimo(self):
        antes = self.estado()
        PerfilPagador.objects.create(usuario=self.titular, empresa=self.empresa)
        for accion in ('analizar', 'confirmar'):
            self.client.force_login(self.titular)
            respuesta = self.post(accion, self.em)
            self.assertEqual(respuesta.status_code, 302)
            self.assertTrue(respuesta.url.startswith('/emprendimiento/login/?next='))
        req = RequestFactory().post('/')
        req.user = self.titular
        with self.assertRaises(PermissionDenied):
            solicitudes._credito_abono_titular(req, self.em.pk)
        self.client.logout()
        for accion in ('analizar', 'confirmar'):
            self.assertEqual(self.post(accion, self.em).status_code, 302)
        self.assertEqual(antes, self.estado())

    def test_revision_valida_no_es_recaudo_ni_alcanza_el_escritor(self):
        antes = self.estado()
        with patch.object(solicitudes.credit_services, 'aplicar_abono_credito') as escritor:
            for tipo in ('CUOTAS', 'CAPITAL', self.tipo):
                with self.subTest(tipo=tipo):
                    simulacion = self.post('analizar', self.em, tipo_abono=tipo)
                    self.assertEqual(simulacion.status_code, 200)
                    self.assertTrue(simulacion.json()['success'])
                    self.assertEqual(self.post('confirmar', self.em, tipo_abono=tipo).status_code, 403)
            r = self.client.post(f'/emprendimiento/mi-credito/{self.em.pk}/confirmar-abono/',
                {'confirmacion':'true', 'referencia':'DECLARADA-QA'}, HTTP_HOST='localhost', secure=True)
            self.assertEqual(r.status_code, 403)
            escritor.assert_not_called()
        self.assertEqual(antes, self.estado())

    def test_preparacion_pasarela_no_acepta_revision_de_otro_credito(self):
        self.assertEqual(self.post('analizar', self.em, tipo_abono='CAPITAL').status_code, 200)
        path = '/emprendimiento/mi-credito/{}/pago/wompi/'
        with patch('gestion_creditos.services.wompi_client.WompiClient') as client:
            r = self.client.get(path.format(self.otro.pk), {'tipo':'CAPITAL','monto':'10000'},
                                HTTP_HOST='localhost', secure=True)
            self.assertEqual(r.status_code, 409)
            client.assert_not_called()
            client.return_value.get_acceptance_token.return_value = {'data':{'presigned_acceptance':{'acceptance_token':'fixture'}}}
            r = self.client.get(path.format(self.em.pk), {'tipo':'CAPITAL','monto':'10000'},
                                HTTP_HOST='localhost', secure=True)
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.context['referencia_pago'].startswith(f'ABONO-{self.em.pk}-'))

    def test_preparacion_post_no_transfiere_revision_ni_crea_intentos(self):
        self.assertEqual(self.post('analizar', self.em, tipo_abono='CAPITAL').status_code, 200)
        recibo = solicitudes.signing.loads(self.client.session[solicitudes._REVISION_ABONO],
                                           salt=solicitudes._REVISION_ABONO)[-1]
        antes = self.estado()
        with patch('gestion_creditos.services.wompi_client.WompiClient') as client:
            for credito, centavos in ((self.otro, 1000000), (self.em, 2000000)):
                r = self.client.post('/emprendimiento/mi-credito/pago/wompi/procesar/',
                    {'credito_id': credito.pk, 'reference': recibo, 'tipo_pago':'CAPITAL',
                     'amount_in_cents': centavos}, HTTP_HOST='localhost', secure=True)
                self.assertEqual(r.status_code, 409)
            client.assert_not_called()
        self.assertEqual(antes, self.estado())

    def test_confirmacion_pasarela_bajo_bloqueo_e_idempotencia(self):
        req = RequestFactory().get('/')
        req.user = self.titular
        ref = 'ABONO-SINTETICO'
        WompiIntent.objects.create(credito=self.em, usuario=self.titular, referencia=ref,
            wompi_transaction_id='QA', amount_in_cents=1000000)
        evento = dict(id='QA', status='APPROVED', reference=ref, amount_in_cents=1000000)
        antes = self.estado()
        with self.assertRaises(Http404):
            solicitudes._aplicar_capital_wompi(req, self.ps.pk, ref, evento)
        with self.assertRaises(ValidationError):
            solicitudes._aplicar_capital_wompi(req, self.otro.pk, ref, evento)
        with self.assertRaises(ValidationError):
            solicitudes._aplicar_capital_wompi(req, self.em.pk, ref, dict(evento, amount_in_cents=999))
        self.assertEqual(antes, self.estado())
        for _ in range(2):
            solicitudes._aplicar_capital_wompi(req, self.em.pk, ref, evento)
        self.assertEqual(HistorialPago.objects.get(credito=self.em).monto, Decimal('10000'))

    def test_retorno_capital_sin_contexto_no_se_reinterpreta_como_cuota(self):
        ref = f'ABONO-{self.em.pk}-CAP-prueba'
        WompiIntent.objects.create(credito=self.em, usuario=self.titular, referencia=ref,
            wompi_transaction_id='QA', amount_in_cents=1000000)
        antes = self.estado()
        with patch('gestion_creditos.services.wompi_client.WompiClient') as client:
            client.return_value.get_transaction.return_value = {'data': {
                'id':'QA', 'status':'APPROVED', 'reference':ref, 'amount_in_cents':1000000}}
            r = self.client.get('/emprendimiento/mi-credito/pago/wompi/callback/', {'id':'QA'},
                                HTTP_HOST='localhost', secure=True)
            self.assertEqual(r.status_code, 409)
        self.assertEqual(antes, self.estado())

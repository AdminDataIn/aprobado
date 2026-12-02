from decimal import Decimal as D
from tempfile import TemporaryDirectory

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone

from gestion_creditos.credit_services import registrar_pago_credito
from gestion_creditos.models import DetalleContablePago, Empresa, HistorialPago
from gestion_creditos.services.preconciliacion_libranza import preconciliar, preliquidar
from .test_pagos_breb import PagoBREBBaseMixin


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'],
                   EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class PreconciliacionTests(PagoBREBBaseMixin, TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        cfg = override_settings(MEDIA_ROOT=temp.name, PRIVATE_DOCUMENTS_ROOT=temp.name)
        cfg.enable()
        self.addCleanup(cfg.disable)
        self._crear_escenario_base()
        self.pago, _ = registrar_pago_credito(
            credito=self.credito, monto=D('45000'), referencia_pago='MANUAL-TEST',
            origen_registro=HistorialPago.OrigenRegistro.REGISTRO_MANUAL_ADMIN,
            metodo_pago=HistorialPago.MetodoPago.OFFLINE_MANUAL, usuario=self.revisor,
            empresa=self.empresa, comprobante=self._pdf())
        self.cuotas = [(self._crear_credito('TEST-%d' % i)[1], D('10000')) for i in range(4)]

    def previa(self, **kwargs):
        datos = dict(empresa_id=self.empresa.pk, pago=self.pago, comprobante=self._pdf(),
                     total=D('85000.35'), cuotas=self.cuotas)
        return preconciliar(**dict(datos, **kwargs))

    def test_cuatro_pendientes_uno_previo_sin_reaplicar(self):
        salida = self.previa()
        self.assertEqual(sum(salida['distribucion'].values()), 40000)
        self.assertEqual(salida['aplicado_previo'], 45000)
        self.assertEqual(salida['remanente_fuera_del_pago_previo'], D('.35'))
        self.assertEqual(salida,self.previa())
        self.assertEqual(HistorialPago.objects.count(), 1)
        self.assertEqual(DetalleContablePago.objects.count(), 1)

    def test_sobreasignacion_y_repeticion(self):
        for campos in (dict(total=D('84999.99')), dict(cuotas=self.cuotas+[self.cuotas[0]])):
            with self.assertRaises(ValidationError):
                self.previa(**campos)

    def test_empresa_distinta_o_soporte_distinto(self):
        otra = Empresa.objects.create(nombre='Otra empresa QA')
        ajena = self._crear_credito('TEST-AJENA', empresa=otra)[1]
        for campos in (dict(cuotas=[(ajena,D('1.00'))]),dict(comprobante=self._pdf(contenido=b'otro'))):
            with self.assertRaises(ValidationError):
                self.previa(**campos)

    def test_capital_parcial_se_descuenta_una_vez(self):
        r = preliquidar(self.credito, timezone.localdate())
        self.assertEqual(r['capital_amortizado'], D('35000'))
        self.assertEqual(r['capital_insoluto'], D('65000'))
        self.assertEqual(r['interes_vencido_pendiente'], 0)

    def test_diferencia_previa_no_se_carga_a_otro_credito(self):
        HistorialPago.objects.filter(pk=self.pago.pk).update(monto=D('45000.11'))
        self.pago.refresh_from_db()
        salida = self.previa()
        self.assertEqual(salida['sin_imputar_previo'], D('.11'))
        self.assertEqual(salida['remanente_fuera_del_pago_previo'], D('.24'))
        with self.assertRaises(ValidationError):
            preliquidar(self.credito, timezone.localdate())

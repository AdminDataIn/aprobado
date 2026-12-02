from datetime import timedelta
from decimal import Decimal as D
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from django.db import connections

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from gestion_creditos.models import Credito, CuotaAmortizacion, HistorialEstado, HistorialPago
from gestion_creditos.services import tesoreria_libranza as t
from .test_pagos_breb import PagoBREBBaseMixin, User


class TesoreriaFixture(PagoBREBBaseMixin):
    def setUp(self):
        super().setUp()
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        cfg = override_settings(MEDIA_ROOT=temp.name,PRIVATE_DOCUMENTS_ROOT=temp.name,
            PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'],
            EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
        cfg.enable()
        self.addCleanup(cfg.disable)
        self.actor = User.objects.create_superuser('operador',password='local')
        self.assertEqual(self.actor.pk,1)
        self._crear_escenario_base()
        self.fecha = timezone.localdate()
        self.cuota.fecha_vencimiento = self.fecha
        self.cuota.save(update_fields=['fecha_vencimiento'])
        self.futura = CuotaAmortizacion.objects.create(credito=self.credito,numero_cuota=2,
            fecha_vencimiento=self.fecha+timedelta(days=30),capital_a_pagar=100000,interes_a_pagar=10000,
            valor_cuota=110000,saldo_capital_pendiente=0)

    def preparar(self,recibido='210000.00'):
        return t.preparar(actor=self.actor,tipo='CANCELACION',empresa_id=self.empresa.pk,
            seleccion={'credito':self.credito.pk},referencia='TEST-BANCO',fecha_valor=self.fecha,
            recibido=D(recibido),comprobante=self._pdf())

    def aplicar(self,a):
        return t.aplicar(actor=self.actor,acta_id=a.pk,revision_confirmada=t.revision(a))

    def carrera(self,a):
        barrera = Barrier(2,timeout=8)
        def confirmar(_):
            try:
                barrera.wait()
                return self.aplicar(a).pagos_generados
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            resultados = list(pool.map(confirmar,range(2)))
        self.assertEqual(*resultados)


class CancelacionTest(TesoreriaFixture,TransactionTestCase):
    reset_sequences = True

    def test_exacta_excluye_futuro_y_preserva_plan(self):
        a = self.aplicar(self.preparar())
        self.credito.refresh_from_db()
        self.assertEqual(self.credito.estado,Credito.EstadoCredito.PAGADO)
        self.futura.refresh_from_db()
        self.assertEqual(self.futura.valor_cuota,110000)
        self.assertEqual(self.futura.monto_pagado,100000)
        self.assertEqual(self.futura.extincion_anticipada_id,a.pk)
        p = HistorialPago.objects.get(pk=a.pagos_generados[0])
        self.assertEqual((p.capital_abonado,p.intereses_pagados),(200000,10000))
        self.assertEqual(p.registrado_por_id,1)
        self.assertEqual(HistorialEstado.objects.filter(credito=self.credito,estado_nuevo='PAGADO').count(),1)

    def test_excedente_e_idempotencia(self):
        a = self.aplicar(self.preparar('220000.00'))
        self.aplicar(a)
        self.assertEqual(HistorialPago.objects.get().monto,210000)
        self.assertEqual(D(a.resumen['diferencia']),10000)

    def test_faltante_no_aplica(self):
        with self.assertRaises(ValidationError):
            self.aplicar(self.preparar('200000.00'))
        self.assertFalse(HistorialPago.objects.exists())

    def test_dos_confirmaciones_un_solo_recaudo(self):
        self.carrera(self.preparar())
        self.assertEqual(HistorialPago.objects.count(),1)

    def test_parcial_manual_actualiza_cabecera_y_cierre(self):
        from gestion_creditos.credit_services import registrar_pago_credito
        registrar_pago_credito(credito=self.credito,monto=D('15000'),referencia_pago='PARCIAL-OTRA',
            metodo_pago='OFFLINE_MANUAL',origen_registro='REGISTRO_MANUAL_ADMIN',usuario=self.actor,
            empresa=self.empresa)
        self.credito.refresh_from_db()
        self.assertEqual(self.credito.capital_pendiente,195000)
        a = self.aplicar(self.preparar('195000.00'))
        self.assertEqual(D(a.resumen['capital']),195000)
        self.assertEqual(D(a.resumen['interes']),0)

    def test_post_sin_confirmacion_correcta_y_segregacion(self):
        a = self.preparar()
        url = reverse('gestion:tesoreria_acta',args=[a.pk])
        self.client.force_login(self.actor)
        self.assertContains(self.client.get(url),'Confirmar')
        self.assertEqual(self.client.post(url,{'revision':'otra'}).status_code,409)
        self.client.force_login(self.revisor)
        self.assertEqual(self.client.get(url).status_code,403)
        self.assertFalse(HistorialPago.objects.exists())

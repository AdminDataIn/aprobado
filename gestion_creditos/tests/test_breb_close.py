from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth.models import Permission
from django.core import mail
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connection, connections, transaction
from django.test import TransactionTestCase, override_settings
from django.urls import reverse

from gestion_creditos.credit_services import registrar_pago_credito
from gestion_creditos.models import (
    Credito, CuotaAmortizacion, DetalleContablePago, HistorialEstado, HistorialPago,
    LotePagoEmpresa, PagoBREB, VinculoCierrePagoBREB,
)
from gestion_creditos.services.accounting import get_accounting_summary_for_creditos
from gestion_creditos.services.breb_close import cerrar_pago_breb
from gestion_creditos.services.breb_payments import aprobar_pago_breb, rechazar_pago_breb
from .test_pagos_breb import PagoBREBBaseMixin, User


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'],
)
class CierreBREBTest(PagoBREBBaseMixin, TransactionTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        config = override_settings(PRIVATE_DOCUMENTS_ROOT=temp.name, MEDIA_ROOT=temp.name)
        config.enable()
        self.addCleanup(config.disable)
        self._crear_escenario_base()
        self.permiso = Permission.objects.get(codename='close_pagobreb')
        self.revisor.user_permissions.add(self.permiso)

    def movimiento(self, *, credito=None, ref='TRANSFERENCIA-001', monto='110000', **kwargs):
        # These payments represent existing movements from before GUARD-01.
        with patch('gestion_creditos.services.breb_guard.validar_guarda', return_value=[]):
            movimiento, creado = registrar_pago_credito(
                credito=credito or self.credito, monto=monto, referencia_pago=ref,
                metodo_pago=HistorialPago.MetodoPago.TRANSFERENCIA_DIRECTA, usuario=self.revisor,
                empresa=self.empresa, origen_registro=kwargs.pop('origen', HistorialPago.OrigenRegistro.REGISTRO_MANUAL_ADMIN),
                **kwargs,
            )
        self.assertTrue(creado)
        return movimiento

    def cierre(self, pago, *, asiento=None, **datos):
        argumento = dict(pago_breb=pago, usuario=self.revisor, motivo='Coincide con extracto de prueba',
                         evidencia='ACTA-PRUEBA-001', referencia='TRANSFERENCIA-001',
                         importe=pago.valor_reportado, confirmado=True)
        if asiento is not None:
            argumento['vinculos'] = {pago.detalles.get().pk: asiento.pk}
        argumento.update(datos)
        return cerrar_pago_breb(**argumento)

    @staticmethod
    def financiero():
        modelos = (HistorialPago, DetalleContablePago, Credito, CuotaAmortizacion, HistorialEstado)
        return [list(m.objects.order_by('pk').values()) for m in modelos]

    def test_cierre_auditable_repetible_y_sin_recaudo_ni_correo(self):
        pago = self._reportar()
        movimiento = self.movimiento()
        asiento = movimiento.detalles_contables.get()
        finanzas = self.financiero()
        resumen = get_accounting_summary_for_creditos(Credito.objects.filter(pk=self.credito.pk))
        evidencia = (pago.comprobante.name, pago.hash_comprobante, pago.fingerprint_reporte, pago.clave_idempotencia)
        with pago.comprobante.open('rb') as archivo:
            original = archivo.read()
        mail.outbox.clear()

        cerrado, nuevo = self.cierre(pago, asiento=asiento)
        self.assertTrue(nuevo)
        self.assertFalse(self.cierre(pago, asiento=asiento)[1])
        with self.assertRaisesMessage(ValidationError, 'cierre diferente'):
            self.cierre(pago, asiento=asiento, evidencia='ACTA-OTRA')
        self.assertEqual(cerrado.estado, PagoBREB.Estado.CERRADO_SIN_APLICACION)
        self.assertEqual(cerrado.revisado_por_id, self.revisor.pk)
        self.assertIsNotNone(cerrado.revisado_en)
        self.assertEqual(cerrado.evidencia_cierre, 'ACTA-PRUEBA-001')
        self.assertEqual(cerrado.referencia_conciliada, 'TRANSFERENCIA-001')
        self.assertEqual(cerrado.importe_conciliado, pago.valor_reportado)
        self.assertIsNone(cerrado.valor_aprobado)
        self.assertIsNone(cerrado.historial_pago_id)
        detalle = cerrado.detalles.get()
        self.assertIsNone(detalle.historial_pago_id)
        self.assertIsNone(detalle.aplicado_en)
        self.assertEqual(detalle.vinculo_cierre.asiento_id, asiento.pk)
        self.assertEqual(VinculoCierrePagoBREB.objects.count(), 1)
        self.assertEqual(evidencia, (cerrado.comprobante.name, cerrado.hash_comprobante,
                                    cerrado.fingerprint_reporte, cerrado.clave_idempotencia))
        with cerrado.comprobante.open('rb') as archivo:
            self.assertEqual(archivo.read(), original)
        self.assertEqual(self.financiero(), finanzas)
        self.assertEqual(get_accounting_summary_for_creditos(Credito.objects.filter(pk=self.credito.pk)), resumen)
        self.assertEqual(mail.outbox, [])

    def test_agrupado_el_lote_completo_conserva_sus_asientos(self):
        otro, _ = self._crear_credito('CIERRE-002')
        pago = self._reportar([{'credito_id': c.pk, 'valor_reportado': '110000'} for c in [self.credito, otro]])
        lote = LotePagoEmpresa.objects.create(
            estado=LotePagoEmpresa.EstadoLote.PROCESADO, empresa=self.empresa, nombre_original='sintetico.csv',
            comprobante=self._pdf(), total_registros=2, pagos_aplicados=2,
        )
        mapa = {
            d.pk: self.movimiento(credito=d.credito, ref=f'INTERNA-{d.pk}', lote_pago=lote,
                                  origen=HistorialPago.OrigenRegistro.CARGA_MASIVA_EMPRESA).detalles_contables.get().pk
            for d in pago.detalles.all()
        }
        antes = self.financiero()
        with self.assertRaises(ValidationError):
            self.cierre(pago, vinculos={next(iter(mapa)): next(iter(mapa.values()))})
        with self.assertRaises(ValidationError):
            self.cierre(pago, vinculos=dict.fromkeys(mapa, next(iter(mapa.values()))))
        self.assertFalse(VinculoCierrePagoBREB.objects.exists())
        self.assertTrue(self.cierre(pago, vinculos=mapa)[1])
        self.assertEqual(VinculoCierrePagoBREB.objects.count(), 2)
        self.assertEqual(antes, self.financiero())

    def test_cuota_pagada_con_transferencia_diferente_se_mantiene_pendiente(self):
        p = self._reportar()
        a = self.movimiento(ref='OTRA-TRANSFERENCIA').detalles_contables.get()
        self.cuota.refresh_from_db()
        self.assertTrue(self.cuota.pagada)
        with self.assertRaisesMessage(ValidationError, 'No se acredita la misma transferencia'):
            self.cierre(p, asiento=a)
        with self.assertRaisesMessage(ValidationError, 'referencia reportada'):
            self.cierre(p, asiento=a, referencia='OTRA-TRANSFERENCIA')
        p.refresh_from_db()
        self.assertEqual(p.estado, 'PENDIENTE_VERIFICACION')
        self.assertFalse(VinculoCierrePagoBREB.objects.exists())

    def test_parciales_evidencia_vacia_importe_y_confirmacion_incompatibles(self):
        p = self._reportar()
        a = self.movimiento(monto='50000').detalles_contables.get()
        for cambios in ({}, {'importe': '50000'}, {'evidencia': ''}, {'evidencia': 'https://no.example'},
                        {'motivo': ''}, {'confirmado': False}):
            with self.subTest(cambios=cambios), self.assertRaises(ValidationError):
                self.cierre(p, asiento=a, **cambios)
        self.assertFalse(VinculoCierrePagoBREB.objects.exists())

    def test_no_concilia_solo_un_subconjunto_de_un_pago_multi_cuota(self):
        p = self._reportar()
        CuotaAmortizacion.objects.create(
            credito=self.credito, numero_cuota=2, fecha_vencimiento='2026-10-01',
            valor_cuota=110000, capital_a_pagar=100000, interes_a_pagar=10000, saldo_capital_pendiente=0,
        )
        m = self.movimiento(monto='220000')
        self.assertEqual(m.detalles_contables.count(), 2)
        with self.assertRaisesMessage(ValidationError, 'en su totalidad'):
            self.cierre(p, asiento=m.detalles_contables.get(cuota=self.cuota))

    def test_no_reutiliza_un_asiento_ni_la_transferencia_en_otro_reporte(self):
        p = self._reportar()
        duplicado = self._reportar(referencia_reportada='HISTORICO-DISTINTO')
        a = self.movimiento().detalles_contables.get()
        self.cierre(p, asiento=a)
        with self.assertRaises(ValidationError):
            self.cierre(duplicado, asiento=a, referencia=duplicado.referencia_reportada)
        tercero, _ = self._crear_credito('TERCERO')
        nueva = self._reportar([{'credito_id': tercero.pk, 'valor_reportado': '110000'}])
        with self.assertRaisesMessage(ValidationError, 'otro reporte resuelto'):
            self.aprobar(nueva)
        self.assertEqual(HistorialPago.objects.count(), 1)

    def test_estados_historicos_no_se_transforman_y_admin_no_edita(self):
        aprobado = self._reportar()
        self.aprobar(aprobado)
        otro, _ = self._crear_credito('RECHAZADO')
        rechazado = self._reportar([{'credito_id': otro.pk, 'valor_reportado': '110000'}], referencia_reportada='RECHAZAR')
        rechazar_pago_breb(pago_breb=rechazado, usuario=self.revisor, motivo='No acreditado')
        a = DetalleContablePago.objects.get()
        for p, estado in [(aprobado, 'APROBADO'), (rechazado, 'RECHAZADO')]:
            with self.assertRaisesMessage(ValidationError, 'Solo se pueden cerrar reportes pendientes'):
                self.cierre(p, asiento=a)
            p.refresh_from_db()
            self.assertEqual(p.estado, estado)
        self.assertIn('estado', admin.site.get_model_admin(PagoBREB).readonly_fields)
        pendiente = self._reportar([{'credito_id': otro.pk, 'valor_reportado': '110000'}], referencia_reportada='PEND')
        with self.assertRaises(IntegrityError), transaction.atomic():
            PagoBREB.objects.filter(pk=pendiente.pk).update(estado='CERRADO_SIN_APLICACION')

    def test_staff_sin_permiso_y_pagador_no_pueden_cerrar(self):
        p = self._reportar()
        a = self.movimiento().detalles_contables.get()
        solo_revisor = User.objects.create_user('solo-review', is_staff=True)
        solo_revisor.user_permissions.add(Permission.objects.get(codename='review_pagobreb'))
        self.pagador.is_staff = True
        self.pagador.save(update_fields=['is_staff'])
        self.pagador.user_permissions.set([self.permiso, Permission.objects.get(codename='review_pagobreb')])
        for actor in [solo_revisor, self.pagador, self.credito.usuario]:
            with self.subTest(rol=actor.pk), self.assertRaises(PermissionDenied):
                self.cierre(p, asiento=a, usuario=actor)
            self.client.force_login(actor)
            self.assertEqual(self.client.post(reverse('gestion:pago_breb_decidir', args=[p.pk]),
                                             {'accion': 'cerrar_sin_aplicacion'}).status_code, 403)
        self.assertFalse(VinculoCierrePagoBREB.objects.exists())

    def test_bandeja_post_privacidad_del_pagador_y_archivo(self):
        p = self._reportar()
        a = self.movimiento().detalles_contables.get()
        self.client.force_login(self.revisor)
        bandeja = reverse('gestion:pagos_breb')
        pendientes = self.client.get(bandeja)
        self.assertContains(pendientes, 'Confirmar cierre sin aplicación')
        self.assertContains(pendientes, f'Pago #{a.pago_id}')
        url = reverse('gestion:pago_breb_decidir', args=[p.pk])
        datos = {'accion': 'cerrar_sin_aplicacion', 'motivo': 'DETALLE-INTERNO', 'referencia': 'TRANSFERENCIA-001',
                 'importe': '110000.00', 'evidencia': 'FOLIO-INTERNO', f'asiento_{p.detalles.get().pk}': a.pk}
        self.client.post(url, datos)
        p.refresh_from_db()
        self.assertEqual(p.estado, 'PENDIENTE_VERIFICACION')
        respuesta = self.client.post(url, {**datos, 'confirmado': 'on'}, follow=True)
        self.assertContains(respuesta, 'No se registró un nuevo pago')
        filtro = self.client.get(bandeja, {'estado': 'CERRADO_SIN_APLICACION'})
        self.assertContains(filtro, 'FOLIO-INTERNO')
        self.assertContains(filtro, f'Asiento #{a.pk}')
        self.assertNotContains(filtro, 'Confirmar cierre sin aplicación')
        self.client.force_login(self.pagador)
        vista = self.client.get(reverse('pagador:dashboard'))
        mensaje = vista.context['reportes_breb_ui'][0]['mensaje']
        self.assertIn('No es necesario realizar un nuevo pago', mensaje)
        self.assertNotContains(vista, 'DETALLE-INTERNO')
        self.assertNotContains(vista, 'FOLIO-INTERNO')
        archivo = self.client.get(reverse('pagador:pago_breb_comprobante', args=[p.pk]))
        self.assertEqual(BytesIO(b''.join(archivo.streaming_content)).read(), self._pdf().read())
        self.client.force_login(self.credito.usuario)
        self.assertEqual(self.client.get(reverse('pagador:pago_breb_comprobante', args=[p.pk])).status_code, 403)

    def aprobar(self, p):
        return aprobar_pago_breb(pago_breb=p, usuario=self.revisor, importe_conciliado=p.valor_reportado,
                                 referencia_conciliada=p.referencia_reportada)[1]

    def carrera(self, *acciones):
        self.assertEqual(connection.vendor, 'postgresql')
        barrera = Barrier(len(acciones), timeout=12)

        def participar(accion):
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout TO '10s'")
                barrera.wait()
                return accion()
            except ValidationError:
                return False
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(acciones)) as pool:
            self.assertCountEqual(list(pool.map(participar, acciones)), [True, False])

    def test_dos_cierres_simultaneos_un_solo_vinculo(self):
        p = self._reportar()
        a = self.movimiento().detalles_contables.get()
        cerrar = lambda: self.cierre(p, asiento=a)[1]
        self.carrera(cerrar, cerrar)
        self.assertEqual(VinculoCierrePagoBREB.objects.count(), 1)
        self.assertEqual(HistorialPago.objects.count(), 1)

    def test_cierre_concurrente_con_rechazo_no_combina_estados(self):
        p = self._reportar()
        a = self.movimiento().detalles_contables.get()
        self.carrera(lambda: self.cierre(p, asiento=a)[1],
                     lambda: bool(rechazar_pago_breb(pago_breb=p, usuario=self.revisor, motivo='Rechazado')))
        p.refresh_from_db()
        self.assertIn(p.estado, ['RECHAZADO', 'CERRADO_SIN_APLICACION'])
        self.assertEqual(VinculoCierrePagoBREB.objects.count(), int(p.estado == 'CERRADO_SIN_APLICACION'))
        self.assertEqual(HistorialPago.objects.count(), 1)

    def test_cierre_concurrente_con_aprobacion_del_mismo_reporte(self):
        p = self._reportar([{'credito_id': self.credito.pk, 'valor_reportado': '50000'}])
        a = self.movimiento(monto='50000').detalles_contables.get()
        self.carrera(lambda: self.cierre(p, asiento=a)[1], lambda: self.aprobar(p))
        p.refresh_from_db()
        self.assertIn(p.estado, ['APROBADO', 'CERRADO_SIN_APLICACION'])
        self.assertEqual(VinculoCierrePagoBREB.objects.count(), int(p.estado == 'CERRADO_SIN_APLICACION'))
        self.assertEqual(HistorialPago.objects.count(), 1 + int(p.estado == 'APROBADO'))

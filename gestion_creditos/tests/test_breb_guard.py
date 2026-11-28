from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth.models import Permission
from django.core import mail
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, connections, transaction
from django.test import TransactionTestCase, override_settings
from django.urls import reverse

from gestion_creditos.credit_services import aplicar_abono_credito, registrar_pago_credito
from gestion_creditos.models import (
    Credito, CuotaAmortizacion, DetalleContablePago, HistorialPago,
    IdentidadAplicacionLibranza, PagoBREB, ResolucionConflictoBREB,
)
from gestion_creditos.services.breb_close import cerrar_pago_breb
from gestion_creditos.services.breb_guard import ADMIN, BREB, resolver_conflicto
from gestion_creditos.services.breb_payments import aprobar_pago_breb, rechazar_pago_breb
from gestion_creditos.services.payments import aplicar_pago_obligaciones_seleccionadas
from .test_pagos_breb import PagoBREBBaseMixin, User


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'],
)
class GuardaBREBTest(PagoBREBBaseMixin, TransactionTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        config = override_settings(PRIVATE_DOCUMENTS_ROOT=temp.name, MEDIA_ROOT=temp.name)
        config.enable()
        self.addCleanup(config.disable)
        self._crear_escenario_base()
        self.resolver_perm = Permission.objects.get(codename='resolve_pagobreb_conflict')
        self.revisor.user_permissions.add(self.resolver_perm, Permission.objects.get(codename='close_pagobreb'))
        self.aplicador = User.objects.create_user('aplicador-guard', is_staff=True)
        self.aplicador.user_permissions.add(Permission.objects.get(codename='review_pagobreb'))

    def manual(self, monto='50000', ref='BANCO-NUEVA', **kwargs):
        campos = dict(credito=self.credito, monto=monto, referencia_pago=ref,
                      metodo_pago=HistorialPago.MetodoPago.TRANSFERENCIA_DIRECTA,
                      origen_registro=ADMIN, usuario=self.aplicador, empresa=self.empresa)
        campos.update(kwargs)
        return registrar_pago_credito(**campos)

    def aprobar(self, reporte, **kwargs):
        return aprobar_pago_breb(
            pago_breb=reporte, usuario=self.aplicador, referencia_conciliada='TRANSFERENCIA-001',
            importe_conciliado=reporte.valor_reportado, **kwargs,
        )[1]

    def autorizar(self, reporte, **kwargs):
        campos = dict(reporte=reporte, credito=self.credito, revisor=self.revisor, ejecutor=self.aplicador,
                      monto='50000', referencia='BANCO-NUEVA', referencia_reporte='TRANSFERENCIA-001',
                      motivo='El extracto acredita dos abonos diferentes', evidencia='ACTA-UAT-DOS',
                      metodo=HistorialPago.MetodoPago.TRANSFERENCIA_DIRECTA)
        campos.update(kwargs)
        return resolver_conflicto(**campos)

    def cuota_dos(self):
        return CuotaAmortizacion.objects.create(
            credito=self.credito, numero_cuota=2, fecha_vencimiento='2026-10-01',
            valor_cuota=110000, capital_a_pagar=100000, interes_a_pagar=10000, saldo_capital_pendiente=0,
        )

    def carrera(self, *acciones):
        self.assertEqual(connection.vendor, 'postgresql')
        barrera = Barrier(len(acciones), timeout=10)

        def ejecutar(accion):
            try:
                with connection.cursor() as cur:
                    cur.execute("SET lock_timeout TO '7s'")
                barrera.wait()
                return accion()
            except ValidationError:
                return False
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(acciones)) as pool:
            return list(pool.map(ejecutar, acciones))

    def test_pago_ordinario_parcial_y_repeticion(self):
        pago, nuevo = self.manual()
        self.assertTrue(nuevo)
        self.assertFalse(self.manual()[1])
        self.assertEqual(pago.identidad_breb_guard.cuotas, [self.cuota.pk])
        self.cuota.refresh_from_db()
        self.assertEqual(self.cuota.monto_pagado, 50000)
        self.assertFalse(self.cuota.pagada)
        self.assertEqual(DetalleContablePago.objects.get().monto_total_aplicado, 50000)

    def test_bloquea_misma_cuota_importe_igual_o_distinto_sin_prueba(self):
        p = self._reportar()
        for monto in ('110000', '50000'):
            with self.assertRaisesMessage(ValidationError, f'pendiente #{p.pk}'):
                self.manual(monto)
        self.assertFalse(HistorialPago.objects.exists())
        self.assertFalse(DetalleContablePago.objects.exists())

    def test_sin_referencia_en_reporte_es_conflicto_no_autorizacion_implicita(self):
        p = self._reportar(referencia_reportada='')
        with self.assertRaises(ValidationError):
            self.manual()
        with self.assertRaises(ValidationError):
            self.autorizar(p, referencia_reporte='')
        self.autorizar(p, referencia_reporte='VERIFICADA-EN-EXTRACTO')
        self.assertTrue(self.manual()[1])
        p.refresh_from_db()
        self.assertEqual(p.referencia_reportada, '')
        self.assertIsNone(p.referencia_conciliada)

    def test_reporte_otra_cuota_no_bloquea_parcial_pero_si_multicuota(self):
        segunda = self.cuota_dos()
        self._reportar([{'credito_id': self.credito.pk, 'cuota_id': segunda.pk, 'valor_reportado': '110000'}])
        self.assertTrue(self.manual()[1])
        with self.assertRaisesMessage(ValidationError, 'Conflicto con reporte'):
            self.manual('100000', ref='PAGO-MULTICUOTA')
        self.assertEqual(HistorialPago.objects.count(), 1)

    def test_reestructurar_capital_afecta_plan_y_no_puede_esquivar_guarda(self):
        segunda = self.cuota_dos()
        self._reportar([{'credito_id': self.credito.pk, 'cuota_id': segunda.pk, 'valor_reportado': '110000'}])
        with self.assertRaisesMessage(ValidationError, 'Conflicto con reporte'):
            aplicar_abono_credito(self.credito, '50000', 'CAPITAL', self.aplicador, 'ABONO-PRUEBA')
        self.assertFalse(HistorialPago.objects.exists())
        self.assertEqual(self.credito.tabla_amortizacion.count(), 2)

    def test_abono_normal_sin_cuota_completa_no_registra_importe_en_conflicto(self):
        self._reportar()
        with self.assertRaisesMessage(ValidationError, 'Conflicto con reporte'):
            aplicar_abono_credito(self.credito, '50000', 'NORMAL', self.aplicador, 'ABONO-PARCIAL')
        self.assertFalse(HistorialPago.objects.exists())
        self.assertFalse(DetalleContablePago.objects.exists())

    def test_duplicado_confirmado_por_referencia_y_comprobante_en_credito_distinto(self):
        p = self._reportar()
        self.aprobar(p)
        otro, _ = self._crear_credito('GUARD-OTRO')
        casos = (
            {'ref': ' transferencia-001 '},
            {'ref': 'OTRA-REF', 'comprobante': self._pdf()},
        )
        for opciones in casos:
            with self.subTest(opciones=opciones.keys()), self.assertRaisesMessage(ValidationError, 'No se admite excepción'):
                self.manual(credito=otro, **opciones)
        self.assertEqual(HistorialPago.objects.count(), 1)

    def test_no_se_permite_resolver_si_la_misma_referencia_o_soporte_estan_pendientes(self):
        p = self._reportar()
        with self.assertRaisesMessage(ValidationError, 'misma referencia o soporte'):
            self.autorizar(p, referencia='TRANSFERENCIA-001')
        with self.assertRaisesMessage(ValidationError, 'misma referencia o soporte'):
            self.manual(comprobante=self._pdf())
        self.assertFalse(ResolucionConflictoBREB.objects.exists())

    def test_resuelve_dos_abonos_distintos_una_vez_y_audita(self):
        p = self._reportar()
        a, nuevo = self.autorizar(p)
        self.assertTrue(nuevo)
        self.assertEqual(self.autorizar(p), (a, False))
        self.assertFalse(HistorialPago.objects.exists())
        m, aplicado = self.manual()
        self.assertTrue(aplicado)
        a.refresh_from_db()
        self.assertEqual((a.revisor_id, a.pago_id, a.evidencia), (self.revisor.pk, m.pk, 'ACTA-UAT-DOS'))
        self.assertIsNotNone(a.aplicada_en)
        self.assertEqual(a.alcance['ejecutor'], self.aplicador.pk)
        self.assertEqual(a.alcance['cuotas'][0][0], self.cuota.pk)
        self.assertFalse(self.manual()[1])
        with self.assertRaises(ValidationError):
            self.manual('10000', ref='NUEVO-INTENTO')
        self.assertEqual(HistorialPago.objects.count(), 1)

    def test_revalida_actor_importe_y_cuota_al_consumir(self):
        p = self._reportar()
        a, _ = self.autorizar(p)
        for monto, actor in [('49999', self.aplicador), ('50000', self.revisor)]:
            with self.assertRaises(ValidationError):
                self.manual(monto, usuario=actor)
        CuotaAmortizacion.objects.filter(pk=self.cuota.pk).update(monto_pagado=3000)
        with self.assertRaises(ValidationError):
            self.manual()
        a.refresh_from_db()
        self.assertIsNone(a.aplicada_en)
        self.assertFalse(HistorialPago.objects.exists())
        with self.assertRaises(ValidationError):
            self.autorizar(p, monto='300000')

    def test_rollback_desde_la_transaccion_del_canal_libera_resolucion_y_sin_email(self):
        p = self._reportar()
        a, _ = self.autorizar(p)
        with transaction.atomic():
            self.assertTrue(self.manual()[1])
            self.assertEqual(mail.outbox, [])
            transaction.set_rollback(True)
        a.refresh_from_db()
        self.assertIsNone(a.pago_id)
        self.assertFalse(DetalleContablePago.objects.exists())
        self.assertFalse(IdentidadAplicacionLibranza.objects.exists())
        self.assertTrue(self.manual()[1])
        self.assertEqual(len(mail.outbox), 1)

    def test_agrupado_manual_revierte_todos_si_un_detalle_esta_en_conflicto(self):
        otro, _ = self._crear_credito('GUARD-AGRUPADO')
        self._reportar([{'credito_id': otro.pk, 'valor_reportado': '110000'}])
        with self.assertRaises(ValidationError):
            aplicar_pago_obligaciones_seleccionadas(
                empresa=self.empresa, actor=self.pagador, metodo_pago=HistorialPago.MetodoPago.OFFLINE_MANUAL,
                nota='Sintético', obligaciones=[{'credito': c, 'monto': 50000} for c in (self.credito, otro)],
                comprobante=self._pdf(),
            )
        self.assertFalse(HistorialPago.objects.exists())
        self.assertFalse(DetalleContablePago.objects.exists())

    def test_aprobacion_con_asiento_previo_exige_prueba_distinta_y_conserva_ambos(self):
        previo, _ = self.manual('25000')
        p = self._reportar([{'credito_id': self.credito.pk, 'valor_reportado': '50000'}])
        with self.assertRaisesMessage(ValidationError, 'Conflicto con reporte'):
            self.aprobar(p)
        for cambio in ('', 'TRANSFERENCIA-001'):
            with self.assertRaises(ValidationError):
                self.autorizar(p, origen=BREB, metodo=HistorialPago.MetodoPago.BREB, reporte_pago=p,
                               referencia='TRANSFERENCIA-001', referencia_previa=cambio)
        a, _ = self.autorizar(p, origen=BREB, metodo=HistorialPago.MetodoPago.BREB, reporte_pago=p,
                             referencia='TRANSFERENCIA-001', referencia_previa='BANCO-NUEVA')
        self.assertTrue(self.aprobar(p))
        a.refresh_from_db()
        self.assertNotEqual(a.pago_id, previo.pk)
        self.assertEqual(HistorialPago.objects.count(), 2)
        self.assertEqual(DetalleContablePago.objects.count(), 2)

    def test_seguridad_interfaz_permiso_y_segregacion(self):
        p = self._reportar()
        url = reverse('gestion:pago_breb_resolver_conflicto', args=[p.pk])
        bandeja = reverse('gestion:pagos_breb')
        datos = {'credito': p.detalles.get().pk, 'ejecutor': self.aplicador.pk, 'canal': 'ADMIN',
                 'metodo': 'TRANSFERENCIA_DIRECTA', 'monto': '50000', 'referencia': 'BANCO-NUEVA',
                 'referencia_reporte': 'TRANSFERENCIA-001', 'motivo': 'Conciliado', 'evidencia': 'ACTA-UI'}
        self.client.force_login(self.aplicador)
        self.assertNotContains(self.client.get(bandeja), 'Registrar resolución')
        self.assertEqual(self.client.post(url, datos).status_code, 403)
        self.pagador.is_staff = True
        self.pagador.save(update_fields=['is_staff'])
        self.pagador.user_permissions.set([self.resolver_perm, Permission.objects.get(codename='review_pagobreb')])
        with self.assertRaises(PermissionDenied):
            self.autorizar(p, revisor=self.pagador)
        with self.assertRaises(PermissionDenied):
            self.autorizar(p, ejecutor=self.revisor)
        self.client.force_login(self.revisor)
        self.assertContains(self.client.get(bandeja), 'Registrar resolución')
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertContains(self.client.post(url, datos, follow=True), 'No se aplicó dinero')
        self.assertEqual(ResolucionConflictoBREB.objects.count(), 1)
        self.assertFalse(HistorialPago.objects.exists())

    def test_manuales_concurrentes_mismo_soporte_solo_un_pago(self):
        otro, _ = self._crear_credito('GUARD-MANUAL-2')
        resultados = self.carrera(lambda: self.manual(comprobante=self._pdf())[1],
            lambda: self.manual(ref='DISTINTA', credito=otro, comprobante=self._pdf())[1])
        self.assertCountEqual(resultados, [False, True])
        self.assertEqual(DetalleContablePago.objects.count(), 1)

    def test_dos_manuales_simultaneos_sobre_la_misma_cuota(self):
        resultados = self.carrera(lambda: self.manual(comprobante=self._pdf())[1],
            lambda: self.manual(ref='SEGUNDO-REGISTRO', comprobante=self._pdf())[1])
        self.assertCountEqual(resultados, [True, False])
        self.cuota.refresh_from_db()
        self.assertEqual(self.cuota.monto_pagado, 50000)
        self.assertEqual(HistorialPago.objects.count(), 1)

    def test_manual_y_breb_concurrentes_no_aplican_misma_transferencia(self):
        p = self._reportar()
        resultados = self.carrera(lambda: self.manual(ref='TRANSFERENCIA-001')[1], lambda: self.aprobar(p))
        self.assertEqual(resultados, [False, True])
        self.assertEqual(HistorialPago.objects.count(), 1)
        self.assertEqual(HistorialPago.objects.get().origen_registro, BREB)

    def test_dos_reportes_distintos_requieren_resolucion_y_respeto_del_saldo(self):
        p = self._reportar()
        otro = self._reportar(referencia_reportada='BANCO-SEGUNDA',
                              comprobante=self._pdf('segundo.pdf', b'%PDF-1.4\notro abono'))
        with self.assertRaises(ValidationError):
            self.aprobar(p)
        r, _ = self.autorizar(otro, origen=BREB, reporte_pago=p, monto='110000',
                              metodo=HistorialPago.MetodoPago.BREB, referencia='TRANSFERENCIA-001',
                              referencia_reporte='BANCO-SEGUNDA')
        self.assertTrue(self.aprobar(p))
        with self.assertRaises(ValidationError):
            aprobar_pago_breb(pago_breb=otro, usuario=self.aplicador,
                              importe_conciliado=otro.valor_reportado, referencia_conciliada='BANCO-SEGUNDA')
        r.refresh_from_db()
        self.assertEqual(r.pago_id, HistorialPago.objects.get().pk)
        otro.refresh_from_db()
        self.assertEqual(otro.estado, 'PENDIENTE_VERIFICACION')

    def test_cierre_concurrente_no_crea_duplicado_y_no_consumo_resolucion_ajena(self):
        p = self._reportar()
        with patch('gestion_creditos.services.breb_guard.validar_guarda', return_value=[]):
            m, _ = self.manual('110000', ref=p.referencia_reportada)
        d = p.detalles.get()
        asiento = m.detalles_contables.get()
        cerrar = lambda: cerrar_pago_breb(
            pago_breb=p, usuario=self.revisor, motivo='Abono comprobado', evidencia='ACTA-CIERRE',
            referencia=p.referencia_reportada, importe=p.valor_reportado, vinculos={d.pk: asiento.pk}, confirmado=True,
        )[1]
        otro, _ = self._crear_credito('GUARD-CIERRE-OTRO')
        resultados = self.carrera(cerrar, lambda: self.manual(ref=p.referencia_reportada, credito=otro)[1])
        self.assertEqual(resultados, [True, False])
        p.refresh_from_db()
        self.assertEqual(p.estado, 'CERRADO_SIN_APLICACION')
        self.assertEqual(HistorialPago.objects.count(), 1)

    def test_resolver_simultaneo_es_unico_y_estado_cambiado_no_lo_reabre(self):
        p = self._reportar()
        self.assertCountEqual(self.carrera(lambda: self.autorizar(p)[1], lambda: self.autorizar(p)[1]), [True, False])
        resolucion = ResolucionConflictoBREB.objects.get()
        rechazar_pago_breb(pago_breb=p, usuario=self.revisor, motivo='No se pudo acreditar este reporte')
        with self.assertRaises(ValidationError):
            self.autorizar(p)
        self.assertTrue(self.manual()[1])
        resolucion.refresh_from_db()
        self.assertIsNone(resolucion.pago_id)

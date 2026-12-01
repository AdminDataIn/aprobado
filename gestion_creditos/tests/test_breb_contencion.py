import hashlib
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from unittest import skipUnless

from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, connection, connections, transaction
from django.test import Client, RequestFactory, TransactionTestCase, override_settings
from django.urls import reverse

from gestion_creditos import credit_services
from gestion_creditos.models import (
    Credito, DetalleContablePago, HistorialPago, PagoBREB, TransicionContencionBREB, WompiIntent,
)
from gestion_creditos.services import breb_contencion as gate
from gestion_creditos.services.breb_close import cerrar_pago_breb
from gestion_creditos.services.breb_payments import aprobar_pago_breb, rechazar_pago_breb
from gestion_creditos.services.payments import aplicar_pago_obligaciones_seleccionadas
from .test_pagos_breb import PagoBREBBaseMixin, User


@skipUnless(connection.vendor == 'postgresql', 'Exige bloqueos reales de PostgreSQL')
@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                   PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ContencionTests(PagoBREBBaseMixin, TransactionTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.enterContext(override_settings(PRIVATE_DOCUMENTS_ROOT=temp.name, MEDIA_ROOT=temp.name))
        self._crear_escenario_base()
        self.control = User.objects.create_user('operadora-uat', is_staff=True)
        self.reapertura = User.objects.create_user('reapertura-uat', is_staff=True)
        self.control.user_permissions.add(Permission.objects.get(codename='contain_libranza_writes'))
        self.reapertura.user_permissions.add(Permission.objects.get(codename='resume_libranza_writes'))

    def cambiar(self, cerrar=True, revision=0, actor=None):
        return gate.transicionar(actor=actor or (self.control if cerrar else self.reapertura),
                                 contener=cerrar, ticket='BREB-UAT', motivo='Verificacion de drenaje',
                                 revision=revision)

    def pago(self, ref='MANUAL-SINTETICO', credito=None):
        return credit_services.registrar_pago_credito(
            credito=credito or self.credito, monto='50000', referencia_pago=ref,
            metodo_pago=HistorialPago.MetodoPago.TRANSFERENCIA_DIRECTA,
            origen_registro=HistorialPago.OrigenRegistro.REGISTRO_MANUAL_ADMIN)

    def aprobar(self, reporte):
        return aprobar_pago_breb(pago_breb=reporte, usuario=self.revisor,
                                 referencia_conciliada='TRANSFERENCIA-001', importe_conciliado=reporte.valor_reportado)

    def test_permisos_independientes_sin_elevacion_implicita(self):
        with self.assertRaises(PermissionDenied):
            self.cambiar(actor=self.revisor)
        self.control.is_superuser = True
        with self.assertRaises(PermissionDenied):
            self.cambiar()
        self.control.is_superuser = False
        self.pagador.is_staff = True
        self.pagador.user_permissions.add(Permission.objects.get(codename='contain_libranza_writes'))
        with self.assertRaises(PermissionDenied):
            self.cambiar(actor=self.pagador)
        acta = self.cambiar()
        with self.assertRaises(PermissionDenied):
            self.cambiar(False, acta.pk, self.control)
        self.assertTrue(gate.estado())

    def test_acta_inmutable_estado_persistente_y_revision_optimista(self):
        acta = self.cambiar()
        with self.assertRaises(DatabaseError), transaction.atomic():
            TransicionContencionBREB.objects.create(contenida=False, actor=self.control, ticket='NO', motivo='No')
        with self.assertRaises(ValidationError):
            self.cambiar(False, 0)
        for operacion in [lambda: TransicionContencionBREB.objects.all().update(motivo='otro'), acta.delete]:
            with self.assertRaises(DatabaseError), transaction.atomic():
                operacion()
        connections.close_all()
        self.assertTrue(gate.estado())
        fin = self.cambiar(False, acta.pk)
        self.assertEqual((acta.actor_id, fin.actor_id), (self.control.pk, self.reapertura.pk))
        self.assertTrue(fin.fecha >= acta.fecha)
        self.assertFalse(gate.estado())

    def test_admin_csrf_y_sesion_nominal(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.control)
        url = reverse('admin:gestion_creditos_transicioncontencionbreb_changelist')
        self.assertContains(cliente.get(url), 'Registrar transición')
        data = dict(accion='contener', revision=0, ticket='LIB-TEST', motivo='Incidencia sintetica')
        self.assertEqual(cliente.post(url, data).status_code, 403)
        token = cliente.cookies['csrftoken'].value
        self.assertEqual(cliente.post(url, data, HTTP_X_CSRFTOKEN=token).status_code, 302)
        self.assertEqual(TransicionContencionBREB.objects.get().actor_id, self.control.pk)

    def test_bloqueo_canales_y_recepcion_permitida(self):
        self.cambiar()
        reporte = self._reportar()
        for operacion in [self.pago, lambda: self.aprobar(reporte),
                          lambda: credit_services.aplicar_abono_credito(self.credito, 10000, 'NORMAL', self.revisor, 'A'),
                          lambda: rechazar_pago_breb(pago_breb=reporte, usuario=self.revisor, motivo='ensayo'),
                          lambda: cerrar_pago_breb(pago_breb=reporte, usuario=self.revisor, motivo='', evidencia='',
                                                  referencia='', importe=0, vinculos=[], confirmado=True)]:
            with self.assertRaises(gate.EscrituraContenida):
                operacion()
        reporte.refresh_from_db()
        self.assertEqual(reporte.estado, PagoBREB.Estado.PENDIENTE_VERIFICACION)
        self.assertFalse(HistorialPago.objects.exists())
        self.assertFalse(DetalleContablePago.objects.exists())
        self.assertTrue(self.broker_breb.called)

    def test_lote_mixto_atomico_y_otro_producto_disponible(self):
        self.cambiar()
        otro, _ = self._crear_credito('CR-OTRO')
        Credito.objects.filter(pk=otro.pk).update(linea=Credito.LineaCredito.EMPRENDIMIENTO)
        otro.refresh_from_db()
        with self.assertRaises(gate.EscrituraContenida):
            aplicar_pago_obligaciones_seleccionadas(
                empresa=self.empresa, actor=self.revisor, obligaciones=[
                    {'credito': otro, 'monto': 10000}, {'credito': self.credito, 'monto': 10000}],
                metodo_pago=HistorialPago.MetodoPago.TRANSFERENCIA_DIRECTA, nota='ensayo')
        self.assertFalse(HistorialPago.objects.exists())
        self.assertTrue(self.pago(credito=otro)[1])

    def test_fence_db_rechaza_worker_anterior_incluso_tras_reabrir(self):
        reporte = self._reportar()
        acta = self.cambiar()
        self.cambiar(False, acta.pk)
        with connection.cursor() as cur:
            cur.execute("RESET aprobado.breb_writer")
        try:
            with self.assertRaises(DatabaseError), transaction.atomic():
                PagoBREB.objects.filter(pk=reporte.pk).update(estado=PagoBREB.Estado.RECHAZADO)
            with self.assertRaises(DatabaseError), transaction.atomic():
                type(self.cuota).objects.filter(pk=self.cuota.pk).update(pagada=True)
            with self.assertRaises(gate.EscrituraContenida):
                self.pago()
        finally:
            connection.close()
        self.cuota.refresh_from_db()
        self.assertFalse(self.cuota.pagada)
        self.assertEqual(PagoBREB.objects.get().estado, PagoBREB.Estado.PENDIENTE_VERIFICACION)

    def test_admin_directo_no_puede_eludir_contencion(self):
        pago, _ = self.pago()
        self.cambiar()
        with self.assertRaises(DatabaseError), transaction.atomic():
            HistorialPago.objects.filter(pk=pago.pk).update(monto=1)
        self.assertEqual(HistorialPago.objects.get().monto, 50000)

    @override_settings(WOMPI_EVENTS_SECRET='solo-test-local')
    def test_callback_durante_cierre_conserva_acuse_remoto_sin_aplicar_ni_recobrar(self):
        from gestion_creditos.views.integrations import wompi_webhook_view
        ref = f'CUOTA-{self.credito.pk}-sintetica'
        intento = WompiIntent.objects.create(credito=self.credito, referencia=ref, amount_in_cents=5000000,
                                             wompi_transaction_id='uat-recibida')
        acta = self.cambiar()
        data = {'id': 'uat-recibida', 'status': 'APPROVED', 'reference': ref, 'amount_in_cents': 5000000}
        checksum = hashlib.sha256(b'uat-recibidaAPPROVED50000001solo-test-local').hexdigest()
        payload = {'event': 'transaction.updated', 'data': {'transaction': data}, 'timestamp': 1,
                   'signature': {'properties': ['transaction.id', 'transaction.status', 'transaction.amount_in_cents'],
                                 'checksum': checksum}}
        def entrega():
            return wompi_webhook_view(RequestFactory().post('/', payload, content_type='application/json')).status_code
        self.assertEqual(entrega(), 503)
        intento.refresh_from_db()
        self.assertEqual(intento.status, 'APPROVED')
        self.assertFalse(HistorialPago.objects.exists())
        with self.assertRaises(DatabaseError), transaction.atomic():
            WompiIntent.objects.filter(pk=intento.pk).update(status='ERROR')
        with self.assertRaises(DatabaseError), transaction.atomic():
            WompiIntent.objects.create(credito=self.credito, referencia='no-cobrar', amount_in_cents=5000000)
        self.cambiar(False, acta.pk)
        self.assertEqual((entrega(), entrega()), (200, 200))
        self.assertEqual((HistorialPago.objects.count(), DetalleContablePago.objects.count()), (1, 1))

    def test_resolucion_bloqueada_y_borrador_de_lote_reintentable(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from gestion_creditos.services.breb_guard import resolver_conflicto
        reporte = self._reportar()
        self.revisor.user_permissions.add(Permission.objects.get(codename='resolve_pagobreb_conflict'))
        self.cambiar()
        with self.assertRaises(gate.EscrituraContenida):
            resolver_conflicto(reporte=reporte, credito=self.credito, revisor=self.revisor, ejecutor=self.control,
                               monto='10000', referencia='A', referencia_reporte='B', motivo='prueba',
                               evidencia='UAT', metodo=HistorialPago.MetodoPago.TRANSFERENCIA_DIRECTA)
        self.assertFalse(reporte.resoluciones_conflicto.exists())
        archivo = SimpleUploadedFile('prueba.csv', (
            'numero_credito,monto_a_pagar,referencia_pago,fecha_pago\n'
            f'{self.credito.numero_credito},50000,SINTETICA-LOTE,2026-03-31\n'
        ).encode())
        _, errores, lote = credit_services.crear_borrador_pagos_masivos_archivo(archivo, self.empresa, self.control)
        self.assertEqual(errores, [])
        cantidad, errores = credit_services.procesar_lote_pago_empresa(lote, usuario=self.control)
        self.assertEqual(cantidad, 0)
        self.assertIn('contenida', errores[0])
        lote.refresh_from_db()
        self.assertEqual(lote.estado, lote.EstadoLote.CARGADO)
        self.assertFalse(HistorialPago.objects.exists())

    def carrera_drenaje(self, operacion):
        admitido, terminar = Event(), Event()

        def escribir():
            try:
                with transaction.atomic():
                    operacion()
                    admitido.set()
                    self.assertTrue(terminar.wait(10))
            finally:
                connections.close_all()

        def cerrar():
            try:
                return self.cambiar().pk
            finally:
                connections.close_all()

        with ThreadPoolExecutor(2) as pool:
            escritor = pool.submit(escribir)
            try:
                self.assertTrue(admitido.wait(8))
                cierre = pool.submit(cerrar)
                limite = monotonic() + 5
                with connection.cursor() as cur:
                    while monotonic() < limite:
                        cur.execute("SELECT EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' "
                                    "AND classid=46117 AND objid=1 AND NOT granted)")
                        if cur.fetchone()[0]:
                            break
                        sleep(.015)
                    else:
                        self.fail('El cierre no espero al escritor admitido')
                with self.assertRaises(gate.EscrituraContenida), transaction.atomic():
                    gate.admitir()
            finally:
                terminar.set()
            escritor.result(timeout=8)
            revision = cierre.result(timeout=8)
        with self.assertRaises(gate.EscrituraContenida):
            self.pago('BLOQUEADO')
        self.assertEqual(HistorialPago.objects.count(), 1)
        self.assertEqual(DetalleContablePago.objects.count(), 1)
        self.cambiar(False, revision)

    def test_cierre_compite_con_pago_manual(self):
        self.carrera_drenaje(self.pago)
        self.assertFalse(self.pago()[1])

    def test_cierre_compite_con_aprobacion(self):
        reporte = self._reportar()
        self.carrera_drenaje(lambda: self.aprobar(reporte))
        self.assertEqual(PagoBREB.objects.get().estado, PagoBREB.Estado.APROBADO)

    def test_admisiones_compartidas_no_serializan_pagos(self):
        def segundo():
            try:
                with transaction.atomic():
                    gate.admitir()
            finally:
                connections.close_all()
        with transaction.atomic(), ThreadPoolExecutor(1) as pool:
            gate.admitir()
            pool.submit(segundo).result(timeout=3)

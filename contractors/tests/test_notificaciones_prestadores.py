from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import ValidationError
from django.db import close_old_connections, connections, transaction
from django.test import TransactionTestCase, override_settings

from contractors.models import NovedadOperativaPrestador as Novedad, TimelinePrestador
from contractors.services.novedad_operativa import (
    crear_o_reutilizar_novedad_operativa_prestador as preparar,
    enviar_novedad_operativa_prestador as enviar,
)
from contractors.tests import test_aprobacion_interna_prestador as gate
from contractors.models import ReciboAvisoEstadoPrestador as Recibo
from contractors.services.aviso_estado import programar_aviso_estado
from gestion_creditos.credit_services import gestionar_cambio_estado_credito
from gestion_creditos.models import Credito, Empresa, HistorialEstado
from gestion_creditos.tasks import enviar_notificacion_cambio_estado_async as tarea


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    DATACREDITO_AUTHORIZATION_TEXT_VERSION=gate.VERSION_CONSENTIMIENTO_CENTRALES,
    DATACREDITO_AUTHORIZATION_TEXT=gate.TEXTO_CONSENTIMIENTO_CENTRALES,
)
class NotificacionPrestadorTest(TransactionTestCase):
    def setUp(self):
        # Reusar el expediente sintetico firmado, sin ejecutar los casos del gate.
        self.expediente = gate.AprobacionInternaPrestadorTest()
        self.addCleanup(self.expediente.doCleanups)
        self.expediente.setUp()
        self.actor = self.expediente.analista
        self.novedad = preparar(self.expediente._formalizacion_firmada(), actor=self.actor).novedad

    def pagador(self, nombre, correo, empresa=None):
        return self.expediente._crear_pagador(nombre, empresa or self.expediente.empresa, email=correo)

    def transicion(self, estado):
        credito = self.novedad.credito
        if credito.estado == Credito.EstadoCredito.FIRMADO:
            # Preparar solo el estado de partida sintetico del aviso de cartera.
            Credito.objects.filter(pk=credito.pk).update(estado=Credito.EstadoCredito.ACTIVO)
            credito.refresh_from_db()
        credito.usuario.email = 'titular@example.test'
        credito.usuario.save(update_fields=['email'])
        return gestionar_cambio_estado_credito(credito, estado, 'sintetico')

    def test_rollback_financiero_no_encola_ni_deja_recibo(self):
        with patch.object(tarea, 'delay') as cola:
            with self.assertRaises(ValueError):
                with transaction.atomic():
                    self.transicion(Credito.EstadoCredito.EN_MORA)
                    raise ValueError('rollback')
            cola.assert_not_called()
        self.assertFalse(Recibo.objects.exists())
        self.novedad.credito.refresh_from_db()
        self.assertEqual(self.novedad.credito.estado, Credito.EstadoCredito.FIRMADO)

    def test_tarea_celery_solo_tras_commit_y_una_vez_por_evento(self):
        with patch.object(tarea, 'delay') as cola:
            with transaction.atomic():
                h = self.transicion(Credito.EstadoCredito.PAGADO)
                programar_aviso_estado(h)
                cola.assert_not_called()
            cola.assert_called_once_with(h.credito_id, h.estado_nuevo, historial_id=h.pk)
        self.assertEqual(Recibo.objects.get(historial=h).estado, 'ENCOLADO')
        for _ in range(2):
            self.assertEqual(tarea.run(h.credito_id, h.estado_nuevo, historial_id=h.pk)['status'], 'ACEPTADO')
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['titular@example.test'])
        self.assertIn('/mi-credito/', mail.outbox[0].body)
        self.assertNotIn('/libranza/', mail.outbox[0].alternatives[0].content)
        self.assertEqual(Recibo.objects.get(historial=h).intentos, 1)

    def test_tarea_fuera_de_orden_o_evento_ajeno_no_sale(self):
        with patch.object(tarea, 'delay'):
            anterior = self.transicion(Credito.EstadoCredito.EN_MORA)
            actual = self.transicion(Credito.EstadoCredito.PAGADO)
        self.assertEqual(tarea.run(actual.credito_id, anterior.estado_nuevo,
                                   historial_id=actual.pk)['status'], 'SIN_EVENTO')
        barrera = Barrier(2)

        def entregar(evento):
            close_old_connections()
            try:
                barrera.wait(10)
                return tarea.run(evento.credito_id, evento.estado_nuevo, historial_id=evento.pk)['status']
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(entregar, (anterior, actual))), ['BLOQUEADO', 'ACEPTADO'])
        self.assertEqual(len(mail.outbox), 1)

    def test_solo_confirmacion_con_soporte_comunica_desembolso(self):
        c = self.novedad.credito
        with patch.object(tarea, 'delay') as cola:
            h = HistorialEstado.objects.create(credito=c, estado_anterior='EN_MORA', estado_nuevo='ACTIVO')
            programar_aviso_estado(h)
            cola.assert_not_called()
            self.assertFalse(Recibo.objects.filter(historial=h).exists())
            h = HistorialEstado.objects.create(
                credito=c, estado_anterior='PENDIENTE_TRANSFERENCIA', estado_nuevo='ACTIVO',
                comprobante_pago='sintetico.pdf', clave_idempotencia=f'prestador:{c.pk}:desembolso-confirmado:v1')
            programar_aviso_estado(h)
            cola.assert_called_once()
        # El credito sigue FIRMADO: ni siquiera el historial aislado autoriza el envio.
        self.assertEqual(tarea.run(c.pk, 'ACTIVO', historial_id=h.pk)['status'], 'BLOQUEADO')
        self.assertFalse(mail.outbox)

    def test_broker_incierto_no_despacha_smtp_y_timeout_smtp_no_se_repite(self):
        with patch.object(tarea, 'delay', side_effect=TimeoutError()):
            h = self.transicion(Credito.EstadoCredito.EN_MORA)
        self.assertEqual(Recibo.objects.get(historial=h).estado, 'PENDIENTE')
        with patch('contractors.services.aviso_estado._enviar', side_effect=TimeoutError()) as smtp:
            for _ in range(2):
                self.assertEqual(tarea.run(h.credito_id, h.estado_nuevo, historial_id=h.pk)['status'], 'INCIERTO')
            smtp.assert_called_once()

    def test_desembolso_confirmado_del_titular(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from contractors.services.postfirma import (
            preparar_transferencia_credito_prestador, confirmar_desembolso_credito_prestador)
        self.expediente._otorgar(self.actor, 'can_prepare_contractor_transfer', 'can_confirm_contractor_disbursement')
        c = self.novedad.credito
        c.usuario.email = 'titular@example.test'
        c.usuario.save(update_fields=['email'])
        with patch.object(tarea, 'delay') as cola:
            preparar_transferencia_credito_prestador(c, actor=self.actor)
            cola.assert_not_called()
            h = confirmar_desembolso_credito_prestador(c, actor=self.actor,
                comprobante=SimpleUploadedFile('sintetico.txt', b'Prueba aislada')).historial
            cola.assert_called_once()
        with patch('gestion_creditos.email_service.generar_pdf_plan_pagos', return_value=b'plan sintetico'):
            self.assertEqual(tarea.run(c.pk, 'ACTIVO', historial_id=h.pk)['status'], 'ACEPTADO')
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [c.usuario.email])
        self.assertEqual(len(mail.outbox[0].attachments), 1)

    def test_titular_sustituido_por_pagador_no_recibe(self):
        with patch.object(tarea, 'delay'):
            h = self.transicion(Credito.EstadoCredito.PAGADO)
        pagador = self.pagador('invasor', 'pagador@example.test')
        Recibo.objects.filter(historial=h).update(titular=pagador)
        self.assertEqual(tarea.run(h.credito_id, h.estado_nuevo, historial_id=h.pk)['status'], 'BLOQUEADO')
        self.assertFalse(mail.outbox)

    def test_dos_workers_y_reejecucion_tras_aceptacion(self):
        self.pagador('primero', 'uno@example.test')
        dentro, liberar = Event(), Event()

        def transporte(**kwargs):
            self.assertTrue(transaction.get_autocommit())
            dentro.set()
            self.assertTrue(liberar.wait(15))
            return True

        def ejecutar():
            close_old_connections()
            try:
                actor = get_user_model().objects.get(pk=self.actor.pk)
                return enviar(self.novedad, actor=actor, cliente=transporte)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            primera = pool.submit(ejecutar)
            try:
                self.assertTrue(dentro.wait(15))
                with self.assertRaises(ValidationError):
                    enviar(self.novedad, actor=self.actor, cliente=self.fail)
            finally:
                liberar.set()
            self.assertFalse(primera.result().reutilizado)
        self.assertTrue(enviar(self.novedad, actor=self.actor, cliente=self.fail).reutilizado)
        self.novedad.refresh_from_db()
        self.assertEqual(self.novedad.intentos_envio, 1)
        self.assertEqual(TimelinePrestador.objects.filter(
            tipo_evento=TimelinePrestador.TipoEvento.NOVEDAD_OPERATIVA_ENVIADA).count(), 1)

    def test_rollback_no_despacha_y_commit_si(self):
        self.pagador('uno', 'uno@example.test')
        with self.assertRaisesMessage(ValueError, 'rollback sintetico'):
            with transaction.atomic():
                transaction.on_commit(lambda: enviar(self.novedad, actor=self.actor))
                with self.assertRaises(RuntimeError):
                    enviar(self.novedad, actor=self.actor)
                raise ValueError('rollback sintetico')
        self.novedad.refresh_from_db()
        self.assertEqual(self.novedad.intentos_envio, 0)
        self.assertEqual(len(mail.outbox), 0)
        with transaction.atomic():
            transaction.on_commit(lambda: enviar(self.novedad, actor=self.actor))
            self.assertEqual(len(mail.outbox), 0)
        self.assertEqual([m.to for m in mail.outbox], [['uno@example.test']])

    def test_rechazo_parcial_no_reenvia_aceptados(self):
        self.pagador('uno', 'uno@example.test')
        self.pagador('dos', 'dos@example.test')
        proveedor = Mock(side_effect=[True, ConnectionRefusedError(), True])
        with self.assertRaisesMessage(ValidationError, 'SMTP_NO_ACEPTADO'):
            enviar(self.novedad, actor=self.actor, cliente=proveedor)
        self.novedad.refresh_from_db()
        self.assertEqual(len(self.novedad.destinatarios_hash), 1)
        self.assertEqual(enviar(self.novedad, actor=self.actor, cliente=proveedor).destinatarios, 2)
        self.assertEqual([c.kwargs['destinatarios'] for c in proveedor.call_args_list],
                         [['uno@example.test'], ['dos@example.test'], ['dos@example.test']])

    def test_timeout_no_filtra_error_ni_admite_reenvio(self):
        self.pagador('uno', 'uno@example.test')
        canal = Mock(side_effect=TimeoutError('dato-privado-sintetico'))
        with self.assertRaisesMessage(ValidationError, 'ENTREGA_INCIERTA') as error:
            enviar(self.novedad, actor=self.actor, cliente=canal)
        self.assertNotIn('dato-privado', str(error.exception))
        with self.assertRaises(ValidationError):
            enviar(self.novedad, actor=self.actor, cliente=canal)
        self.assertEqual(canal.call_count, 1)
        self.assertFalse(TimelinePrestador.objects.filter(metadata__icontains='dato-privado').exists())
        self.assertTrue(TimelinePrestador.objects.filter(metadata__error_codigo='ENTREGA_INCIERTA').exists())

    def test_sin_acuse_explicito_no_es_aceptacion(self):
        self.pagador('uno', 'uno@example.test')
        with self.assertRaisesMessage(ValidationError, 'ENTREGA_INCIERTA'):
            enviar(self.novedad, actor=self.actor, cliente=Mock(return_value=None))
        self.novedad.refresh_from_db()
        self.assertFalse(self.novedad.destinatarios_hash)
        self.assertIsNone(self.novedad.enviada_en)

    def test_error_historico_ambiguo_no_reintenta(self):
        Novedad.objects.filter(pk=self.novedad.pk).update(
            estado=Novedad.Estado.ERROR_CONTROLADO, error_codigo='ERROR_ENVIO_EMAIL')
        with self.assertRaises(ValidationError):
            enviar(self.novedad, actor=self.actor, cliente=self.fail)
        self.assertFalse(mail.outbox)

    def test_empresa_inconsistente_no_envia(self):
        ajena = Empresa.objects.create(nombre='Otra empresa sintetica')
        self.pagador('otro', 'otro@example.test', ajena)
        Novedad.objects.filter(pk=self.novedad.pk).update(empresa=ajena)
        with self.assertRaises(ValidationError):
            enviar(self.novedad, actor=self.actor)
        self.assertFalse(mail.outbox)

    def test_titular_con_rol_pagador_no_recibe_su_propia_novedad(self):
        from usuarios.models import PerfilPagador
        titular = self.expediente.solicitante
        titular.email = 'doble-rol@example.test'
        titular.save(update_fields=['email'])
        PerfilPagador.objects.create(usuario=titular, empresa=self.expediente.empresa, es_pagador=True)
        with self.assertRaises(ValidationError):
            enviar(self.novedad, actor=self.actor)
        self.assertFalse(mail.outbox)

    def test_entrega_titular_recuperable_y_reiteracion_segura(self):
        with patch.object(tarea, 'delay'):
            h = self.transicion(Credito.EstadoCredito.PAGADO)
        with patch('contractors.services.aviso_estado._enviar', side_effect=[ConnectionRefusedError(), True]) as canal:
            for esperado in ('NO_ACEPTADO', 'ACEPTADO', 'ACEPTADO'):
                self.assertEqual(tarea.run(h.credito_id, h.estado_nuevo, historial_id=h.pk)['status'], esperado)
            self.assertEqual(canal.call_count, 2)
        self.assertEqual(Recibo.objects.get(historial=h).intentos, 2)

    def test_direccion_compartida_con_otro_titular_no_sale(self):
        self.pagador('pago', 'compartido@example.test')
        get_user_model().objects.create_user('otro-titular', email='COMPARTIDO@example.test')
        with self.assertRaises(ValidationError):
            enviar(self.novedad, actor=self.actor)
        self.assertFalse(mail.outbox)

    def test_sin_correo_valido_y_correccion_autorizada(self):
        self.pagador('invalido', 'sin-arroba')
        with self.assertRaises(ValidationError):
            enviar(self.novedad, actor=self.actor)
        self.assertFalse(mail.outbox)
        self.pagador('uno', 'uno@example.test')
        self.pagador('dos', 'dos@example.test')
        enviar(self.novedad, actor=self.actor)
        self.assertEqual([m.to for m in mail.outbox], [['uno@example.test'], ['dos@example.test']])
        self.assertTrue(all(not m.cc and not m.bcc for m in mail.outbox))
        self.assertTrue(all('portal del pagador' in m.body for m in mail.outbox))

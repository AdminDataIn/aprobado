import base64
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta
import hashlib
import json
import os
from pathlib import Path
import subprocess
from threading import Barrier
from unittest import skipUnless
from unittest.mock import Mock, patch

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import close_old_connections, connection
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from contractors.consentimiento_centrales import TEXTO_CONSENTIMIENTO_CENTRALES, VERSION_CONSENTIMIENTO_CENTRALES
from contractors.models import TimelinePrestador
from contractors.services import firma_facial as facial
from contractors.services.formalizacion import enviar_formalizacion_prestador_a_firma
from contractors.services.postfirma import preparar_transferencia_credito_prestador
from contractors.tests import test_aprobacion_interna_prestador as gates
from gestion_creditos.models import CapturaDocumentoIdentidad, HistorialEstado, Pagare, SesionCapturaDocumental, ZapSignWebhookLog
from gestion_creditos.services.zapsign_client import ZapSignAPIError, ZapSignClient
from gestion_creditos.tests.test_zapsign_webhook_seguro import CONFIG


CONFIG_FACIAL = {**CONFIG, 'CONTRACTORS_PORTAL_HOSTS': ['contratistas.localhost'],
    'DATACREDITO_AUTHORIZATION_TEXT_VERSION': VERSION_CONSENTIMIENTO_CENTRALES,
    'DATACREDITO_AUTHORIZATION_TEXT': TEXTO_CONSENTIMIENTO_CENTRALES,
    'ZAPSIGN_PRESTADORES_FACIAL_SANDBOX': True, 'ZAPSIGN_PRESTADORES_FACIAL_PERFIL': facial.PERFIL_HISTORIAL}
RECEPTOR = '/api/webhooks/zapsign/prestadores/'
DOC = 'documento-sintetico-facial'


class FixtureFacial:
    base = gates.AprobacionInternaPrestadorTest
    host = base.host
    _crear_configuracion = base._crear_configuracion
    _crear_solicitud = base._crear_solicitud
    _crear_snapshot = base._crear_snapshot
    _crear_auditoria = base._crear_auditoria
    _crear_gate = base._crear_gate
    _crear_pagador = base._crear_pagador
    _aprobar_pagador = base._aprobar_pagador
    _otorgar = base._otorgar
    _originar_aprobado = base._originar_aprobado
    _preparar_formalizacion = base._preparar_formalizacion

    def setUp(self):
        self.base.setUp(self)
        red = patch('requests.sessions.Session.request', side_effect=AssertionError('Red externa bloqueada'))
        red.start()
        self.addCleanup(red.stop)
        scope = patch.object(facial, 'entorno', return_value=True)
        scope.start()
        self.addCleanup(scope.stop)
        sesion = SesionCapturaDocumental.objects.create(solicitud=self.solicitud, usuario=self.solicitante,
            producto='PRESTADORES', estado='UTILIZADA', token_hash='1' * 64,
            expira_en=timezone.now() + timedelta(minutes=30))
        for lado in ('FRONTAL', 'TRASERA'):
            data = lado.encode()
            CapturaDocumentoIdentidad.objects.create(sesion=sesion, actor=self.solicitante, lado=lado,
                archivo=ContentFile(data, name=lado + '.png'), hash_archivo=hashlib.sha256(data).hexdigest())
        self.pdf = b'%PDF-1.4 ENSAYO SIN OBLIGACION (fixture)'
        ruta = Path(self.directorio_media.name) / 'instrumento.pdf'
        ruta.write_bytes(self.pdf)
        opts = override_settings(ZAPSIGN_PRESTADORES_FACIAL_SOLICITUD=str(self.solicitud.pk),
            ZAPSIGN_PRESTADORES_FACIAL_PDF=str(ruta),
            ZAPSIGN_PRESTADORES_FACIAL_PDF_SHA256=hashlib.sha256(self.pdf).hexdigest())
        opts.enable()
        self.addCleanup(opts.disable)
        self.formal = self._preparar_formalizacion()
        self.assertEqual(self.formal.pagare.version_plantilla, facial.PLANTILLA)

    def autorizar(self):
        facial.autorizar(self.formal, titular=self.solicitante, solicitud_id=self.solicitud.pk)

    def creacion(self, url, **kwargs):
        self.assertEqual(url, 'https://sandbox.api.zapsign.com.br/api/v1/docs/')
        self.assertFalse(kwargs['allow_redirects'])
        payload = kwargs['json']
        self.assertNotIn('url_pdf', payload)
        self.assertEqual(base64.b64decode(payload['base64_pdf']), self.pdf)
        self.assertTrue(payload['disable_signer_emails'])
        s, = payload['signers']
        self.assertTrue(s['lock_email'] and s['lock_name'])
        self.assertFalse(s['send_automatic_email'] or s['send_automatic_whatsapp'])
        self.assertEqual(s['selfie_validation_type'], facial.METODO)
        self.assertFalse({'document_photo_url', 'document_verse_photo_url'} & s.keys())
        self.remoto = dict(token=DOC, sandbox=True, status='pending', external_id=payload['external_id'],
                          signers=[{**s, 'token': 'firmante-sintetico', 'status': 'new'}])
        return Mock(status_code=200, **{'json.return_value': deepcopy(self.remoto)})

    def enviar(self):
        with patch('gestion_creditos.services.zapsign_client.requests.post', side_effect=self.creacion) as post:
            enviar_formalizacion_prestador_a_firma(self.formal, actor=self.analista)
            self.assertTrue(enviar_formalizacion_prestador_a_firma(self.formal, actor=self.analista).reutilizada)
            post.assert_called_once()
        self.formal.refresh_from_db()
        self.assertEqual(self.formal.estado_identidad, 'IDENTIDAD_PENDIENTE')

    def firmar_remoto(self):
        self.remoto['status'] = 'signed'
        self.remoto['signers'][0].update(status='signed', signed_at=timezone.now().isoformat())
        self.historial = [dict(event='Valida\u00e7\u00e3o reconhecimento facial',
            time=self.remoto['signers'][0]['signed_at'], user=self.solicitud.correo,
            description='Nota privada de ejemplo que no debe persistir')]

    def post(self, evento='doc_signed', client=None, secret='secreto-sintetico-prestadores', **extra):
        return (client or self.client).post(RECEPTOR, json.dumps(dict(token=DOC, event_type=evento, **extra)),
            content_type='application/json', HTTP_X_ZAPSIGN_SECRET=secret, HTTP_HOST=self.host)

    def consulta(self):
        return patch.object(ZapSignClient, 'consultar_documento', return_value=self.remoto)

    def pendiente(self):
        self.formal.refresh_from_db()
        self.assertEqual(self.formal.estado, 'PENDIENTE_FIRMA')
        self.assertEqual(self.formal.pagare.estado, Pagare.EstadoPagare.SENT)
        self.assertIsNone(self.formal.credito.fecha_desembolso)


@override_settings(**CONFIG_FACIAL)
class FirmaFacialTest(FixtureFacial, TestCase):
    def test_default_persistente_no_acredita_identidad_ni_desembolso(self):
        from django.db import connection
        from contractors.services.postfirma import _validar_cierre_formalizacion
        if connection.vendor != 'postgresql':
            self.skipTest('Requiere el esquema PostgreSQL del release.')
        f = self.formal
        with connection.cursor() as cur:
            cur.execute("SELECT column_default,is_nullable FROM information_schema.columns "
                        "WHERE table_schema=current_schema() AND table_name=%s AND column_name='firma_facial'",
                        [f._meta.db_table])
            self.assertEqual(cur.fetchone(), ("'{}'::jsonb", 'NO'))
        self.assertEqual(f.firma_facial,{})
        type(f).objects.filter(pk=f.pk).update(estado=f.Estado.FIRMADO)
        Pagare.objects.filter(pk=f.pagare_id).update(estado=Pagare.EstadoPagare.SIGNED)
        with self.assertRaisesMessage(ValidationError,'identidad valida y completa'):
            _validar_cierre_formalizacion(f.credito)
        self.assertIsNone(f.credito.fecha_desembolso)

    def test_consentimiento_propio_csrf_y_no_envio_automatico(self):
        url = reverse('contractors:autorizar_firma_facial', args=[self.solicitud.pk, self.formal.pk],
                      urlconf='aprobado_web.urls_contractors')
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.lector)
        self.assertEqual(client.get(url, HTTP_HOST=self.host).status_code, 405)
        self.assertEqual(client.post(url, {'aceptar':'1'}, HTTP_HOST=self.host).status_code, 403)
        client.force_login(self.solicitante)
        self.assertContains(client.get('/mi-credito/', HTTP_HOST=self.host), 'Autorizar firma de ensayo')
        csrf = client.cookies['csrftoken'].value
        self.assertEqual(client.post(url, {'aceptar':'1'}, HTTP_X_CSRFTOKEN=csrf, HTTP_HOST=self.host).status_code, 302)
        self.formal.refresh_from_db()
        self.assertEqual(self.formal.firma_facial['estado'], 'AUTORIZADA')
        self.assertEqual(self.formal.intentos_firma, 0)

    def test_firma_mas_perfil_acreditado_y_replay_sin_efectos(self):
        self.autorizar()
        self.enviar()
        self.firmar_remoto()
        api_resp = Mock(status_code=200)
        api_resp.__enter__ = Mock(return_value=api_resp)
        api_resp.__exit__ = Mock(return_value=False)
        api_resp.iter_content.return_value = [json.dumps(self.historial).encode()]
        with self.consulta(), patch('gestion_creditos.services.zapsign_client.requests.get', return_value=api_resp) as get, \
                patch('celery.app.base.Celery.send_task') as dispatch:
            self.assertEqual(self.post(secret='invalido').status_code, 403)
            self.assertEqual(self.post().json()['status'], 'ok')
            self.assertEqual(self.post().json()['status'], 'already_processed')
            get.assert_called_once()
            self.assertEqual(get.call_args.args, ('https://sandbox.api.zapsign.com.br/api/v1/docs/signer-log/' + DOC,))
            self.assertFalse(get.call_args.kwargs['allow_redirects'])
            dispatch.assert_not_called()
        self.formal.refresh_from_db()
        self.assertEqual(self.formal.estado, 'FIRMADO')
        self.assertEqual(self.formal.estado_identidad, 'IDENTIDAD_VALIDADA')
        self.assertFalse(self.formal.identidad_documento_validada)
        self.assertTrue(self.formal.identidad_evidencia_hash)
        self.assertNotIn('Nota privada', str(self.formal.firma_facial))
        acuses = list(ZapSignWebhookLog.objects.order_by('pk').values_list('payload__huella_hmac_v1', flat=True))
        self.assertEqual(len(acuses), 2)
        self.assertRegex(acuses[0], r'^[a-f0-9]{64}$')
        self.assertEqual(acuses[0], acuses[1])
        self.assertIsNone(self.formal.credito.fecha_desembolso)
        self._otorgar(self.analista, 'can_prepare_contractor_transfer')
        with self.assertRaisesMessage(ValidationError, 'no admite transferencia'):
            preparar_transferencia_credito_prestador(self.formal.credito, actor=self.analista)

    def test_firma_y_evento_neutro_sin_perfil_no_acreditan_identidad(self):
        with override_settings(ZAPSIGN_PRESTADORES_FACIAL_PERFIL=''):
            self.autorizar()
            self.enviar()
            self.firmar_remoto()
            with self.consulta(), patch.object(ZapSignClient, 'consultar_historial_facial', return_value=self.historial):
                self.assertEqual(self.post().status_code, 503)
        self.pendiente()
        self.assertEqual(self.formal.firma_facial['estado'], 'EVIDENCIA_PENDIENTE')
        self.assertFalse(self.formal.identidad_evidencia_hash)

    def test_evidencia_ausente_vencida_o_de_otro_firmante_no_cierra(self):
        self.autorizar()
        self.enviar()
        self.firmar_remoto()
        evento = self.historial[0]
        for historial in ([], [{**evento, 'user':'otro@example.invalid'}],
                          [{**evento, 'time': (self.formal.enviada_firma_en - timedelta(seconds=2)).isoformat()}]):
            with self.consulta(), patch.object(ZapSignClient, 'consultar_historial_facial', return_value=historial):
                self.assertEqual(self.post().status_code, 503)
            self.pendiente()
        self.remoto['signers'][0]['token'] = 'otro-firmante'
        with self.consulta(), patch.object(ZapSignClient, 'consultar_historial_facial') as history:
            self.assertEqual(self.post().status_code, 503)
            history.assert_not_called()
        self.pendiente()

    def test_fallo_correlacionado_se_conserva_y_rechazo_tiene_precedencia(self):
        self.autorizar()
        self.enviar()
        self.remoto['signers'][0]['status'] = 'link-opened'
        with self.consulta():
            self.assertEqual(self.post('doc_viewed').json()['status'], 'facial_progress')
            fallo = dict(token='otro-firmante', selfie_validation_type=facial.METODO, attempts_used=3,
                         max_attempts=3, authentication_failure_reason='Dato privado')
            self.assertEqual(self.post('signer_authentication_failed', unauthenticated_signer=fallo).status_code, 503)
            fallo['token'] = 'firmante-sintetico'
            self.assertEqual(self.post('signer_authentication_failed', unauthenticated_signer=fallo).json()['status'],
                             'facial_failed')
        self.firmar_remoto()
        with self.consulta(), patch.object(ZapSignClient, 'consultar_historial_facial', return_value=self.historial):
            self.assertEqual(self.post().json()['status'], 'facial_failure_preserved')
        self.pendiente()
        self.assertEqual(self.formal.estado_identidad, 'IDENTIDAD_FALLIDA')
        self.remoto['status'] = 'recusado'
        with self.consulta():
            self.assertEqual(self.post('doc_refused').json()['status'], 'refused_recorded')
            self.assertEqual(self.post().json()['status'], 'terminal_state_ignored')
        self.formal.refresh_from_db()
        self.assertEqual(self.formal.pagare.estado, Pagare.EstadoPagare.REFUSED)
        self.assertNotIn('Dato privado', str(list(ZapSignWebhookLog.objects.values_list('payload', flat=True))))
        with patch.object(ZapSignClient, 'crear_documento') as create:
            with self.assertRaisesMessage(ValidationError, 'no se puede reabrir'):
                enviar_formalizacion_prestador_a_firma(self.formal, actor=self.analista)
            create.assert_not_called()

    def test_sin_autorizacion_y_respuesta_incierta_no_reenvia(self):
        with patch.object(ZapSignClient, 'crear_documento', side_effect=ZapSignAPIError('incierto')) as post:
            with self.assertRaises(ValidationError):
                enviar_formalizacion_prestador_a_firma(self.formal, actor=self.analista)
            post.assert_not_called()
            self.autorizar()
            with self.assertRaises(ZapSignAPIError):
                enviar_formalizacion_prestador_a_firma(self.formal, actor=self.analista)
            with self.assertRaisesMessage(ValidationError, 'pendiente de conciliacion'):
                enviar_formalizacion_prestador_a_firma(self.formal, actor=self.analista)
            post.assert_called_once()

    def test_zapsign_productivo_no_admite_el_instrumento_facial(self):
        with override_settings(ZAPSIGN_ENVIRONMENT='production'), patch(
                'gestion_creditos.services.zapsign_client.requests.post'
        ) as post:
            with self.assertRaisesMessage(ZapSignAPIError, 'Parametros de firma facial Sandbox no admitidos'):
                ZapSignClient().crear_documento(
                    nombre='ensayo', url_pdf='', email_firmante='prueba@example.invalid', nombre_firmante='Ensayo',
                    external_id='referencia-ensayo', require_identity_validation=True, require_document_validation=True,
                    prestadores_facial_ref='a' * 64, pdf_ensayo_sandbox=self.pdf,
                )
            post.assert_not_called()

    @skipUnless(os.getenv('FIRMA_FACIAL_BROWSER') == '1', 'Solo runner con Chromium local')
    def test_mi_credito_renderiza_fases_faciales(self):
        self.client.force_login(self.solicitante)
        self._navegador('Documento de ensayo preparado.', control=True)
        self.autorizar()
        self.enviar()
        self._navegador('Firma de ensayo pendiente.')
        self.firmar_remoto()
        with self.consulta(), patch.object(ZapSignClient, 'consultar_historial_facial', return_value=[]):
            self.post()
        self._navegador('Estamos verificando tu identidad.')
        with self.consulta(), patch.object(ZapSignClient, 'consultar_historial_facial', return_value=self.historial):
            self.post()
        self._navegador('Identidad validada y documento firmado.')

    @skipUnless(os.getenv('FIRMA_FACIAL_BROWSER') == '1', 'Solo runner con Chromium local')
    def test_mi_credito_muestra_fallo_y_rechazo_sin_promesa_financiera(self):
        self.client.force_login(self.solicitante)
        self.autorizar()
        self.enviar()
        self.remoto['signers'][0]['status'] = 'link-opened'
        with self.consulta():
            self.assertEqual(self.post('signer_authentication_failed', unauthenticated_signer=dict(
                token='firmante-sintetico', selfie_validation_type=facial.METODO, attempts_used=3, max_attempts=3,
            )).json()['status'], 'facial_failed')
            self._navegador('No pudimos validar tu identidad.')
            self.remoto['status'] = 'recusado'
            self.assertEqual(self.post('doc_refused').json()['status'], 'refused_recorded')
            self._navegador('El firmante rechazó el documento.')

    def _navegador(self, texto, *, control=False):
        html = self.client.get('/mi-credito/', HTTP_HOST=self.host)
        self.assertContains(html, texto)
        path = Path(self.directorio_media.name) / 'vista-sintetica.html'
        path.write_bytes(html.content)
        runner = Path(__file__).with_name('browser_firma_facial.cjs')
        subprocess.run(['node', str(runner), str(path), texto, str(int(control))], check=True, timeout=40)


@override_settings(**CONFIG_FACIAL)
@skipUnless(connection.vendor == 'postgresql', 'Requiere PostgreSQL aislado')
class FirmaFacialConcurrenciaTest(FixtureFacial, TransactionTestCase):
    def test_dos_callbacks_acreditan_una_transicion(self):
        self.autorizar()
        self.enviar()
        self.firmar_remoto()
        antes = HistorialEstado.objects.filter(credito_id=self.formal.credito_id).count()
        barrera = Barrier(2)

        def detalle(_):
            self.assertFalse(connection.in_atomic_block)
            barrera.wait(timeout=12)
            return self.remoto

        def procesar(_):
            close_old_connections()
            try:
                return self.post(client=Client()).json()['status']
            finally:
                close_old_connections()

        with patch.object(ZapSignClient, 'consultar_documento', side_effect=detalle), patch.object(
            ZapSignClient, 'consultar_historial_facial', return_value=self.historial
        ), ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(procesar, range(2))), ['ok', 'already_processed'])
        self.assertEqual(HistorialEstado.objects.filter(credito_id=self.formal.credito_id).count(), antes + 1)
        self.assertEqual(TimelinePrestador.objects.filter(solicitud=self.solicitud, tipo_evento='FIRMA_CONFIRMADA').count(), 1)

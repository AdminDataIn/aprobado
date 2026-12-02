from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from datetime import timedelta
import hashlib
import tempfile
from decimal import Decimal
from unittest.mock import patch

from django.test import override_settings

from contractors.models import (
    AutorizacionConsultaDatacreditoPrestador,
    ConfiguracionSimuladorPrestador,
    ContractorApplication,
    ContractorApplicationDocument,
    RequerimientoSubsanacionPrestador,
    RevisionManualPrestador,
    TimelinePrestador,
)
from contractors.forms import SolicitudPrestadorForm
from contractors.consentimiento_centrales import TEXTO_CONSENTIMIENTO_CENTRALES, VERSION_CONSENTIMIENTO_CENTRALES
from contractors.services.autorizacion_datacredito import crear_confirmacion_consentimiento
from contractors.services.analisis_contrato import ResultadoAnalisisContrato
from contractors.services.analisis_contrato_ia import analizar_contrato_con_openai
from contractors.services.analisis_contractual_seguro import MENSAJE_DOCUMENTO_DIFERENTE
from contractors.services.capacidad_contractual import (
    ConfiguracionSimuladorNoDisponible,
    simular_credito_prestador_informativo,
)
from contractors.services.predecision import (
    RESULTADO_NO_EVALUABLE,
    RESULTADO_PREAPROBABLE,
    RESULTADO_REQUIERE_REVISION,
    evaluar_predecision_prestador,
)
from gestion_creditos.models import Credito, CreditoLibranza, Empresa
from gestion_creditos.tests.captura_fixtures import sesion_finalizada
from contractors.tests.pdf_bancario_fixture import pdf_sintetico


@override_settings(
    CONTRACTORS_CONTRACT_AI_ENABLED=False,
    OPENAI_API_KEY='',
    ALLOWED_HOSTS=['testserver', 'localhost', 'contratistas.localhost'],
    DATACREDITO_AUTHORIZATION_TEXT=TEXTO_CONSENTIMIENTO_CENTRALES,
    DATACREDITO_AUTHORIZATION_TEXT_VERSION=VERSION_CONSENTIMIENTO_CENTRALES,
)
class PortalMinimoPrestadoresTest(TestCase):
    host = 'contratistas.localhost'

    def setUp(self):
        temporal = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporal.cleanup)
        storage = override_settings(MEDIA_ROOT=temporal.name + '/media',
                                    PRIVATE_DOCUMENTS_ROOT=temporal.name + '/privado')
        storage.enable()
        self.addCleanup(storage.disable)
        self.usuario = get_user_model().objects.create_user(
            username='prestador',
            email='prestador@example.com',
            password='123456',
        )
        self.otro_usuario = get_user_model().objects.create_user(
            username='otro-prestador',
            email='otro@example.com',
            password='123456',
        )
        self.staff = get_user_model().objects.create_user(
            username='staff-prestadores',
            email='staff@example.com',
            password='123456',
            is_staff=True,
        )
        self.staff.user_permissions.add(*Permission.objects.filter(
            codename__in=[
                'can_view_contractor_review_queue',
                'can_assign_contractor_review',
                'can_resolve_contractor_review',
                'can_request_contractor_correction',
                'can_view_contractor_score_details',
            ]
        ))
        self.empresa = Empresa.objects.create(
            nombre='Empresa Convenio',
            convenio_activo=True,
        )
        self.otra_empresa = Empresa.objects.create(
            nombre='Otra Empresa Convenio',
            convenio_activo=True,
        )
        self.configuracion_simulador = ConfiguracionSimuladorPrestador.objects.create(
            nombre='Configuracion financiera de pruebas del portal',
            version='portal-tests-v1',
            activo=True,
            monto_minimo=Decimal('1000000'),
            monto_maximo=Decimal('10000000'),
            plazo_minimo_meses=3,
            plazo_maximo_meses=24,
            tasa_mensual=Decimal('2.2000'),
        )

    def test_raiz_subdominio_redirige_a_solicitar(self):
        response = self.client.get('/', HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/solicitar/')

    def test_solicitar_exige_login(self):
        response = self.client.get('/solicitar/', HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 302)
        self.assertIn('/auth/login/', response['Location'])
        self.assertIn('next=/solicitar/', response['Location'])

    def test_login_accounts_carga_en_subdominio_prestadores(self):
        response = self.client.get('/accounts/login/?next=/solicitar/', HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'ACCESO PRESTADORES')
        self.assertContains(response, 'Inicia sesión en Prestadores de Servicios')
        self.assertContains(response, 'Volver al portal de Prestadores')
        self.assertNotContains(response, 'Inicia sesión en Libranza')

    def test_usuario_autenticado_crea_solicitud_basica_con_empresa_existente(self):
        self.client.force_login(self.usuario)
        creditos_antes = Credito.objects.count()
        creditos_libranza_antes = CreditoLibranza.objects.count()
        response = self.client.post(
            '/solicitar/',
            self._payload_solicitud_con_documentos(),
            HTTP_HOST=self.host,
        )

        solicitud = ContractorApplication.objects.get()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(solicitud.usuario, self.usuario)
        self.assertEqual(solicitud.empresa, self.empresa)
        self.assertIsNone(solicitud.monto_solicitado)
        self.assertIsNone(solicitud.plazo_meses)
        self.assertEqual(solicitud.tipo_contrato, ContractorApplication.TipoContrato.PRESTACION_SERVICIOS)
        self.assertEqual(solicitud.valor_pagado_contrato, 4000000)
        self.assertEqual(solicitud.valor_pendiente_cobrar, 8000000)
        self.assertEqual(solicitud.observaciones_contrato, 'Contrato confirmado por el prestador.')
        self.assertTrue(solicitud.acepta_terminos)
        self.assertTrue(solicitud.acepta_politica_privacidad)
        self.assertTrue(solicitud.autoriza_analisis_contractual_asistido)
        self.assertTrue(solicitud.autoriza_consulta_centrales)
        self.assertIn(
            solicitud.estado_analisis_contractual,
            {
                ContractorApplication.EstadoAnalisisContractual.COMPLETADO,
                ContractorApplication.EstadoAnalisisContractual.CON_ADVERTENCIAS,
                ContractorApplication.EstadoAnalisisContractual.NO_DISPONIBLE,
            },
        )
        self.assertEqual(solicitud.estado, ContractorApplication.Estado.DOCUMENTOS_CARGADOS)
        self.assertEqual(solicitud.documentos.count(), 4)
        self.assertTrue(
            TimelinePrestador.objects.filter(
                solicitud=solicitud,
                tipo_evento=TimelinePrestador.TipoEvento.SOLICITUD_REGISTRADA,
            ).exists()
        )
        cedula_frontal = solicitud.documentos.get(
            tipo_documento=ContractorApplicationDocument.TipoDocumento.CEDULA_FRONTAL,
        )
        self.assertEqual(cedula_frontal.metadata_captura['source'], 'sesion_documental')
        self.assertIn('captured_at', cedula_frontal.metadata_captura)
        self.assertNotIn('base64', cedula_frontal.metadata_captura)
        self.assertEqual(response['Location'], f'/simular/?solicitud_id={solicitud.id}')
        self.assertEqual(Credito.objects.count(), creditos_antes)
        self.assertEqual(CreditoLibranza.objects.count(), creditos_libranza_antes)

    def test_formulario_registra_evidencia_versionada_de_autorizacion(self):
        self.client.force_login(self.usuario)

        response = self.client.post(
            '/solicitar/',
            self._payload_solicitud_con_documentos(),
            HTTP_HOST=self.host,
            HTTP_USER_AGENT='Navegador de prueba',
            REMOTE_ADDR='192.0.2.10',
        )

        self.assertEqual(response.status_code, 302)
        evidencia = AutorizacionConsultaDatacreditoPrestador.objects.get()
        self.assertTrue(evidencia.autorizada)
        self.assertEqual(evidencia.version_texto, VERSION_CONSENTIMIENTO_CENTRALES)
        self.assertEqual(len(evidencia.texto_hash), 64)
        self.assertEqual(len(evidencia.ip_hash), 64)
        self.assertNotEqual(evidencia.ip_hash, '192.0.2.10')

    def test_archivada_no_impide_post_nuevo_del_mismo_documento(self):
        from contractors.services.archivo_solicitud import archivar_solicitud_prestador

        archivista = get_user_model().objects.create_superuser('archivo-portal-sintetico')
        self.client.force_login(self.usuario)
        payload = self._payload_solicitud_con_documentos()
        anterior = self._crear_solicitud(self.usuario)
        anterior.numero_documento = payload['numero_documento']
        anterior.estado = 'EVALUACION_PENDIENTE'
        anterior.save()
        archivar_solicitud_prestador(solicitud_id=anterior.pk, actor=archivista, motivo='Cierre sintetico')

        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 302)
        nueva = ContractorApplication.objects.activas().get(usuario=self.usuario)
        self.assertEqual(nueva.numero_documento, anterior.numero_documento)
        self.assertRedirects(response, f'/simular/?solicitud_id={nueva.pk}', fetch_redirect_response=False)
        self.assertEqual(nueva.autorizaciones_datacredito.count(), 1)
        self.assertFalse(nueva.auditorias_predecision.exists())

    def test_formulario_inicial_no_solicita_monto_plazo_y_continua_a_simulacion(self):
        self.client.force_login(self.usuario)

        response = self.client.get('/solicitar/', HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Monto solicitado')
        self.assertNotContains(response, 'Plazo solicitado')
        self.assertNotContains(response, 'id="id_monto_solicitado"')
        self.assertNotContains(response, 'id="id_plazo_meses"')
        self.assertContains(response, 'Continuar a simulación')
        self.assertNotContains(response, 'Registrar solicitud')

    def test_campos_contractuales_normalizan_separadores_colombianos(self):
        formulario = SolicitudPrestadorForm()

        self.assertEqual(
            formulario.fields['valor_total_contrato'].clean('80.000.000'),
            Decimal('80000000'),
        )
        self.assertEqual(
            formulario.fields['valor_pagado_contrato'].clean('$ 5.000.000'),
            Decimal('5000000'),
        )
        self.assertEqual(
            formulario.fields['valor_pendiente_cobrar'].clean('75,000,000'),
            Decimal('75000000'),
        )

    def test_campos_contractuales_rechazan_valor_invalido(self):
        formulario = SolicitudPrestadorForm()

        with self.assertRaises(ValidationError):
            formulario.fields['valor_total_contrato'].clean('ochenta millones')

    def test_montos_equivalentes_persisten_y_redirigen_al_simulador(self):
        self.client.force_login(self.usuario)
        campos = ('valor_total_contrato', 'valor_pagado_contrato',
                  'valor_pendiente_cobrar', 'valor_mensual_contractual')
        for campo in campos:
            for entrada in ('120000000', '120.000.000', '$ 120.000.000'):
                with self.subTest(campo=campo, entrada=entrada):
                    payload = self._payload_solicitud_con_documentos()
                    payload.update(valor_total_contrato='240000000',
                                   valor_pagado_contrato='0', valor_pendiente_cobrar='120000000')
                    payload[campo] = entrada
                    response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
                    self.assertEqual(response.status_code, 302,
                                     response.context['form'].errors if response.context else '')
                    solicitud = ContractorApplication.objects.latest('pk')
                    self.assertEqual(getattr(solicitud, campo), Decimal('120000000'))
                    self.assertEqual(response['Location'], f'/simular/?solicitud_id={solicitud.pk}')
                    destino = self.client.get(response['Location'], HTTP_HOST=self.host)
                    self.assertEqual(destino.status_code, 200)
        self.assertEqual(ContractorApplication.objects.count(), 12)
        self.assertFalse(Credito.objects.exists())
        self.assertFalse(CreditoLibranza.objects.exists())

    def test_monto_invalido_conserva_captura_y_paso_contractual(self):
        from gestion_creditos.models import SesionCapturaDocumental

        self.client.force_login(self.usuario)
        payload = self._payload_solicitud_con_documentos()
        payload['valor_total_contrato'] = '1.20000000'
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['paso_activo'], 4)
        self.assertIn('valor_total_contrato', response.context['form'].errors)
        self.assertContains(response, 'value="1.20000000"')
        self.assertContains(response, 'resumen-errores-solicitud')
        self.assertContains(response, 'Debe seleccionarse nuevamente.')
        self.assertEqual(response.context['form'].data['sesion_documental_id'],
                         payload['sesion_documental_id'])
        sesion = SesionCapturaDocumental.objects.get(pk=payload['sesion_documental_id'])
        self.assertEqual(sesion.estado, 'FINALIZADA')
        self.assertFalse(ContractorApplication.objects.exists())
        self.assertFalse(ContractorApplicationDocument.objects.exists())

    def test_formatos_monetarios_no_omiten_relaciones_financieras(self):
        self.client.force_login(self.usuario)
        for cambios, campo_error in (
            ({'valor_pendiente_cobrar': '$ 120.000.000'}, 'valor_pendiente_cobrar'),
            ({'valor_pagado_contrato': '$ 5.000.000'}, 'valor_pendiente_cobrar'),
            ({'valor_mensual_contractual': '$ 0'}, 'valor_mensual_contractual'),
        ):
            with self.subTest(cambios=cambios):
                payload = self._payload_solicitud_con_documentos()
                payload.update(cambios)
                response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
                self.assertEqual(response.status_code, 200)
                self.assertIn(campo_error, response.context['form'].errors)
                self.assertEqual(response.context['paso_activo'], 4)
        self.assertFalse(ContractorApplication.objects.exists())

    def test_formulario_muestra_montos_existentes_con_formato_colombiano(self):
        solicitud = self._crear_solicitud(
            self.usuario,
            valor_total='80000000',
            valor_pendiente='75000000',
        )
        solicitud.valor_pagado_contrato = Decimal('5000000')
        solicitud.save(update_fields=['valor_pagado_contrato'])
        self.client.force_login(self.usuario)

        response = self.client.get(
            f'/solicitar/?solicitud_id={solicitud.id}',
            HTTP_HOST=self.host,
        )

        self.assertContains(response, 'value="80.000.000"')
        self.assertContains(response, 'value="5.000.000"')
        self.assertContains(response, 'value="75.000.000"')
        self.assertContains(response, 'data-money-contract="true"', count=4)
        self.assertContains(response, '/static/js/contract_money.js')

    def test_formulario_expone_enlaces_legales_de_prestadores(self):
        self.client.force_login(self.usuario)

        response = self.client.get('/solicitar/', HTTP_HOST=self.host)

        self.assertContains(
            response,
            'href="/terminos-y-condiciones/" target="_blank" rel="noopener"',
        )
        self.assertContains(
            response,
            'href="/politica-de-privacidad/" target="_blank" rel="noopener"',
        )
        self.assertContains(
            response,
            'href="/centrales-de-informacion/" target="_blank" rel="noopener"',
        )

    def test_vistas_legales_prestadores_son_publicas(self):
        for ruta, titulo in (
            ('/terminos-y-condiciones/', 'Términos y condiciones para Prestadores de Servicios'),
            ('/politica-de-privacidad/', 'Política de privacidad para Prestadores de Servicios'),
            ('/centrales-de-informacion/', 'Autorización para consulta ante centrales de información'),
        ):
            with self.subTest(ruta=ruta):
                response = self.client.get(ruta, HTTP_HOST=self.host)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, titulo)

    def test_vistas_legales_tienen_contenido_especifico_y_profesional(self):
        response = self.client.get('/terminos-y-condiciones/', HTTP_HOST=self.host)
        self.assertContains(response, 'class="legal-container"')
        self.assertContains(response, 'class="legal-intro"')
        self.assertContains(response, 'class="legal-card"')
        self.assertContains(response, 'class="legal-section"')
        self.assertContains(response, 'Documentos y análisis contractual')
        self.assertContains(response, 'Simulación informativa')

        response = self.client.get('/politica-de-privacidad/', HTTP_HOST=self.host)
        self.assertContains(response, 'Responsable del tratamiento')
        self.assertContains(response, 'Derechos del titular')
        self.assertContains(response, 'Análisis asistido')

        response = self.client.get('/centrales-de-informacion/', HTTP_HOST=self.host)
        self.assertContains(response, 'Momento de la consulta')
        self.assertContains(response, 'no ejecuta una consulta externa')

    def test_envio_sin_analisis_contractual_es_rechazado(self):
        self.client.force_login(self.usuario)
        payload = self._payload_solicitud()
        payload.update({
            'sesion_documental_id': str(sesion_finalizada(self.usuario, 'PRESTADORES').pk),
            'certificado_bancario': SimpleUploadedFile('certificado.pdf', pdf_sintetico(), content_type='application/pdf'),
            'contrato_actual': SimpleUploadedFile('contrato.pdf', b'%PDF-1.4 sin analizar', content_type='application/pdf'),
        })

        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Debes analizar el contrato antes de registrar la solicitud.')
        self.assertEqual(ContractorApplication.objects.count(), 0)

    def test_cedula_en_pdf_no_es_valida(self):
        self.client.force_login(self.usuario)
        payload = self._payload_solicitud_con_documentos()
        payload['documento_identidad_frontal'] = SimpleUploadedFile(
            'cedula.pdf', b'%PDF-1.4', content_type='application/pdf',
        )

        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Captura una imagen válida de la cédula.')
        self.assertEqual(ContractorApplication.objects.count(), 0)

    def test_fallback_manual_cedula_esta_bloqueado_por_defecto(self):
        self.client.force_login(self.usuario)
        payload = self._payload_solicitud_con_documentos()
        payload['origen_documento_identidad_frontal'] = 'upload_fallback'
        payload.pop('sesion_documental_id')

        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Completa la sesion documental de tu cuenta antes de continuar.')
        self.assertEqual(ContractorApplication.objects.count(), 0)

    def test_usuario_actualiza_solicitud_y_reemplaza_documento_sin_duplicar(self):
        self.client.force_login(self.usuario)
        primera_respuesta = self.client.post(
            '/solicitar/',
            self._payload_solicitud_con_documentos(),
            HTTP_HOST=self.host,
        )
        solicitud = ContractorApplication.objects.get()
        contrato = solicitud.documentos.get(
            tipo_documento=ContractorApplicationDocument.TipoDocumento.CONTRATO,
        )
        contrato_id = contrato.id

        payload = self._payload_solicitud_con_documentos(solicitud)
        payload['solicitud_id'] = str(solicitud.id)
        payload['cargo'] = 'Consultora senior'
        payload['contrato_actual'] = SimpleUploadedFile(
            'contrato-reemplazo.pdf',
            b'%PDF-1.4 contrato reemplazado',
            content_type='application/pdf',
        )
        self._analizar_contrato_transitorio(b'%PDF-1.4 contrato reemplazado')
        segunda_respuesta = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)

        solicitud.refresh_from_db()
        contrato.refresh_from_db()
        self.assertEqual(primera_respuesta.status_code, 302)
        self.assertEqual(segunda_respuesta.status_code, 302)
        self.assertEqual(ContractorApplication.objects.count(), 1)
        self.assertEqual(solicitud.cargo, 'Consultora senior')
        self.assertEqual(solicitud.documentos.count(), 4)
        self.assertEqual(contrato.id, contrato_id)
        with contrato.archivo.open('rb') as archivo:
            self.assertIn(b'contrato reemplazado', archivo.read())

    def test_contrato_cambiado_despues_del_analisis_exige_reanalizar(self):
        self.client.force_login(self.usuario)
        payload = self._payload_solicitud_con_documentos()
        payload['contrato_actual'] = SimpleUploadedFile(
            'contrato-cambiado.pdf',
            b'%PDF-1.4 contrato diferente',
            content_type='application/pdf',
        )

        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'El contrato cambió después del análisis')
        self.assertEqual(ContractorApplication.objects.count(), 0)

    def test_usuario_no_puede_actualizar_solicitud_ajena(self):
        solicitud = self._crear_solicitud(self.usuario)
        self.client.force_login(self.otro_usuario)
        payload = self._payload_solicitud_con_documentos()
        payload['solicitud_id'] = str(solicitud.id)

        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 404)

    def test_empresa_debe_ser_empresa_existente_activa(self):
        empresa_inactiva = Empresa.objects.create(
            nombre='Empresa sin convenio',
            convenio_activo=False,
        )
        self.client.force_login(self.usuario)
        payload = self._payload_solicitud()
        payload['empresa'] = empresa_inactiva.id

        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Selecciona una empresa de la lista')
        self.assertEqual(ContractorApplication.objects.count(), 0)

    def test_continuidad_abre_primer_paso_con_error_y_preserva_valores(self):
        self.client.force_login(self.usuario)
        casos = (
            ('correo', 'invalido', 1),
            ('certificado_bancario', None, 2),
            ('empresa', '', 3),
            ('fecha_fin_contrato', '2025-01-01', 4),
        )
        for campo, valor, paso in casos:
            with self.subTest(campo=campo):
                payload = self._payload_solicitud_con_documentos()
                if valor is None:
                    payload.pop(campo)
                else:
                    payload[campo] = valor
                response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context['paso_activo'], paso)
                self.assertContains(response, f'class="form-step active" id="step-{paso}"')
                self.assertContains(response, 'id="resumen-errores-solicitud"')
                self.assertContains(response, f'data-error-step="{paso}"')
                for mensaje in response.context['form'].errors[campo]:
                    self.assertContains(response, mensaje)
                for nombre in ('nombres', 'direccion', 'cargo'):
                    self.assertEqual(response.context['form'][nombre].value(), payload[nombre])
                formulario = response.context['form']
                self.assertEqual(formulario.data['valor_total_contrato'], payload['valor_total_contrato'])
                self.assertEqual(formulario.fields['valor_total_contrato'].clean(
                    formulario['valor_total_contrato'].value()), Decimal(payload['valor_total_contrato']))
                self.assertContains(response, 'Debe seleccionarse nuevamente.')
                self.assertFalse(response.context['analisis_contractual_vigente'])
                self.assertEqual(ContractorApplication.objects.count(), 0)

    def test_resumen_cuenta_campos_y_estado_individual_de_reemplazo(self):
        solicitud = self._crear_solicitud_completa_continuidad()
        for cantidad, campos in enumerate((('empresa',), ('empresa', 'autoriza_consulta_centrales'),
                                            ('empresa', 'autoriza_consulta_centrales', 'correo')), start=1):
            with self.subTest(cantidad=cantidad):
                payload = self._payload_solicitud()
                payload.update(solicitud_id=str(solicitud.pk))
                for campo in campos:
                    payload[campo] = ''
                response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
                self.assertEqual(len(response.context['errores_solicitud']), cantidad)
                self.assertContains(response, f'Hay {cantidad} dato' + ('s' if cantidad > 1 else '') + ' por revisar.')
                if cantidad > 1:
                    self.assertContains(response, 'Debes aceptar la autorización para continuar')
                self.assertTrue(response.context['identidad_guardada'])
        payload['certificado_bancario'] = SimpleUploadedFile('nuevo.pdf', b'%PDF-1.4', 'application/pdf')
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.context['estados_pdf']['contrato_actual'], 'Guardado')
        self.assertIn('anterior sigue guardada', response.context['estados_pdf']['certificado_bancario'])

    def test_resumen_navegador_opcional(self):
        import os
        import subprocess
        from pathlib import Path

        if os.environ.get('PRUEBA_NAVEGADOR_FORMULARIO') != '1':
            self.skipTest('Requiere Node y Playwright')
        solicitud = self._crear_solicitud_completa_continuidad()
        payload = self._payload_solicitud()
        payload.update(solicitud_id=str(solicitud.pk), empresa='', autoriza_consulta_centrales='')
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 200)
        script = Path(__file__).parent / 'browser/test_resumen_validacion.cjs'
        subprocess.run(['node', str(script), str(self.empresa.pk)], input=response.content,
                       check=True, timeout=85)

    def test_continuidad_errores_multiples_orden_cronologico(self):
        self.client.force_login(self.usuario)
        payload = self._payload_solicitud_con_documentos()
        payload.update(correo='invalido', empresa='', fecha_fin_contrato='2025-01-01')
        payload.pop('certificado_bancario')
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.context['paso_activo'], 1)
        pasos = [error['paso'] for error in response.context['errores_solicitud']]
        self.assertEqual(pasos, sorted(pasos))
        self.assertEqual(set(pasos), {1, 2, 3, 4})

    def test_continuidad_captura_invalida_visible_fuera_del_bloque_hidden(self):
        self.client.force_login(self.usuario)
        payload = self._payload_solicitud_con_documentos()
        payload.pop('sesion_documental_id')
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.context['paso_activo'], 2)
        html = response.content.decode()
        visible, oculto = html.split('<div hidden>', 1)
        self.assertIn('id="errores-captura-solicitud"', visible)
        for campo in ('documento_identidad_frontal', 'documento_identidad_reverso'):
            for error in response.context['form'].errors[campo]:
                self.assertIn(error, visible)
                self.assertNotIn(error, oculto.split('</section>', 1)[0])
        self.assertContains(response, 'Completa la sesion documental de tu cuenta antes de continuar.')

    def test_continuidad_contrato_sin_analisis_abre_documentos(self):
        self.client.force_login(self.usuario)
        payload = self._payload_solicitud_con_documentos()
        session = self.client.session
        session.pop('contractors_analisis_contrato_v1')
        session.save()
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.context['paso_activo'], 2)
        self.assertTrue(response.context['form'].non_field_errors())
        self.assertFalse(response.context['analisis_contractual_vigente'])

    def _crear_solicitud_completa_continuidad(self):
        self.client.force_login(self.usuario)
        response = self.client.post('/solicitar/', self._payload_solicitud_con_documentos(),
                                    HTTP_HOST=self.host)
        solicitud = ContractorApplication.objects.get()
        self.assertEqual(response['Location'], f'/simular/?solicitud_id={solicitud.pk}')
        return solicitud

    def test_continuidad_evidencia_guardada_get_y_post_invalido_sin_reseleccionar(self):
        solicitud = self._crear_solicitud_completa_continuidad()
        url = f'/solicitar/?solicitud_id={solicitud.pk}'
        response = self.client.get(url, HTTP_HOST=self.host)
        self.assertTrue(response.context['analisis_contractual_vigente'])
        payload = self._payload_solicitud()
        payload.update(solicitud_id=str(solicitud.pk), empresa='')
        response = self.client.post(url, payload, HTTP_HOST=self.host)
        self.assertEqual(response.context['paso_activo'], 3)
        self.assertTrue(response.context['analisis_contractual_vigente'])
        self.assertContains(response, 'data-analysis-valid="true"')
        self.assertContains(response, 'El análisis del contrato guardado sigue vigente.')
        self.assertEqual(len(response.context['documentos_guardados']), 4)
        self.assertEqual(response.context['estados_pdf'], {
            'contrato_actual': 'Guardado', 'certificado_bancario': 'Guardado'})
        self.assertFalse(response.context['archivos_sin_guardar'])
        self.assertContains(response, f'name="solicitud_id" value="{solicitud.pk}"')
        for campo in SolicitudPrestadorForm.MAPA_DOCUMENTOS:
            self.assertEqual(response.context['form'].fields[campo].widget.attrs['data-existing'], 'true')
        payload['empresa'] = self.empresa.pk
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response['Location'], f'/simular/?solicitud_id={solicitud.pk}')
        self.assertEqual(ContractorApplication.objects.count(), 1)
        self.assertEqual(solicitud.documentos.count(), 4)

    def test_continuidad_reintento_nuevo_conserva_captura_sin_crear_dos_solicitudes(self):
        self.client.force_login(self.usuario)
        payload = self._payload_solicitud_con_documentos()
        sesion_id = payload['sesion_documental_id']
        payload['empresa'] = ''
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertTrue(response.context['captura_recuperada'])
        self.assertContains(response, f'name="sesion_documental_id" value="{sesion_id}"')
        self.assertEqual(ContractorApplication.objects.count(), 0)
        payload = self._payload_solicitud_con_documentos()
        payload['sesion_documental_id'] = sesion_id
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        solicitud = ContractorApplication.objects.get()
        self.assertEqual(response['Location'], f'/simular/?solicitud_id={solicitud.pk}')

    def test_continuidad_hidratacion_rechaza_evidencia_vencida_bloqueada_o_documento_distinto(self):
        solicitud = self._crear_solicitud_completa_continuidad()
        for cambio in ('vencida', 'bloqueada', 'documento'):
            with self.subTest(cambio=cambio):
                solicitud.fecha_analisis_contractual = timezone.now()
                solicitud.estado_analisis_contractual = 'CON_ADVERTENCIAS'
                solicitud.numero_documento = '123456789'
                if cambio == 'vencida':
                    solicitud.fecha_analisis_contractual -= timedelta(hours=2)
                elif cambio == 'bloqueada':
                    solicitud.estado_analisis_contractual = 'BLOQUEADO'
                else:
                    solicitud.numero_documento = '999999999'
                solicitud.save()
                response = self.client.get(f'/solicitar/?solicitud_id={solicitud.pk}', HTTP_HOST=self.host)
                self.assertFalse(response.context['analisis_contractual_vigente'])

    def test_continuidad_reemplazo_y_analisis_mismo_post_conserva_hash_y_simulador(self):
        solicitud = self._crear_solicitud_completa_continuidad()
        contenido = b'%PDF-1.4 version nueva analizada'
        self._analizar_contrato_transitorio(contenido)
        payload = self._payload_solicitud()
        payload.update(solicitud_id=str(solicitud.pk), contrato_actual=SimpleUploadedFile('nuevo.pdf', contenido))
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response['Location'], f'/simular/?solicitud_id={solicitud.pk}')
        solicitud.refresh_from_db()
        self.assertIn(solicitud.estado_analisis_contractual, {'COMPLETADO', 'CON_ADVERTENCIAS', 'NO_DISPONIBLE'})
        self.assertEqual(solicitud.metadata_analisis_contractual['archivo_hash_sha256'], hashlib.sha256(contenido).hexdigest())
        contrato = solicitud.documentos.get(tipo_documento='CONTRATO')
        with contrato.archivo.open('rb') as archivo:
            self.assertEqual(archivo.read(), contenido)
        response = self.client.get(response['Location'], HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['solicitud'].pk, solicitud.pk)
        self.assertTrue(response.context['analisis_habilita_simulacion'])
        self.assertTrue(response.context['puede_registrar'])
        self.assertEqual(ContractorApplication.objects.count(), 1)
        self.client.force_login(self.otro_usuario)
        response = self.client.get(f'/simular/?solicitud_id={solicitud.pk}', HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 404)

    def test_reemplazo_analizado_en_edicion_conserva_a_hasta_confirmar_b(self):
        from contractors.tests.contrato_uat_fixture import pdf_uat_calendario

        solicitud = self._crear_solicitud_completa_continuidad()
        meta_a = solicitud.metadata_analisis_contractual
        fecha_a = solicitud.fecha_analisis_contractual
        archivos_a = dict(solicitud.documentos.values_list('tipo_documento', 'archivo'))
        contenido = pdf_uat_calendario().read()
        def nuevo():
            return SimpleUploadedFile('reemplazo.pdf', contenido, content_type='application/pdf')
        analisis = self.client.post(f'/solicitud/{solicitud.pk}/contrato/analizar/',
                                    {'contrato_actual': nuevo()}, HTTP_HOST=self.host)
        self.assertEqual(analisis.status_code, 200)
        payload = self._payload_solicitud()
        payload.update(solicitud_id=solicitud.pk, contrato_actual=nuevo(), empresa='')
        invalido = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertIn('empresa', invalido.context['form'].errors)
        solicitud.refresh_from_db()
        self.assertEqual(solicitud.metadata_analisis_contractual, meta_a)
        self.assertEqual(solicitud.fecha_analisis_contractual, fecha_a)
        self.assertEqual(dict(solicitud.documentos.values_list('tipo_documento', 'archivo')), archivos_a)
        payload.update(empresa=self.empresa.pk)
        del payload['contrato_actual']
        omitido = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertContains(omitido, 'El reemplazo analizado no se ha guardado.')
        payload['contrato_actual'] = nuevo()
        revision = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertContains(revision, 'Revisa las diferencias y confirma')
        payload.update(confirma_discrepancias='on',
                       reconciliacion_token=revision.context['form']['reconciliacion_token'].value(),
                       contrato_actual=SimpleUploadedFile('reemplazo.pdf', contenido + b'\n%otra-version'))
        cambiado = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertContains(cambiado, 'El contrato cambió después del análisis.')
        solicitud.refresh_from_db()
        self.assertEqual(solicitud.metadata_analisis_contractual, meta_a)
        payload['contrato_actual'] = nuevo()
        confirmado = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(confirmado.status_code, 302)
        solicitud.refresh_from_db()
        self.assertTrue(solicitud.metadata_analisis_contractual['reconciliacion']['confirmada'])
        self.assertEqual(solicitud.metadata_analisis_contractual['archivo_hash_sha256'],
                         hashlib.sha256(contenido).hexdigest())
        with solicitud.documentos.get(tipo_documento='CONTRATO').archivo.open('rb') as guardado:
            self.assertEqual(guardado.read(), contenido)
        self.assertEqual(dict(solicitud.documentos.exclude(tipo_documento='CONTRATO')
                              .values_list('tipo_documento', 'archivo')),
                         {k: v for k, v in archivos_a.items() if k != 'CONTRATO'})

    def test_continuidad_reemplazo_posterior_invalida_analisis_anterior(self):
        solicitud = self._crear_solicitud_completa_continuidad()
        response = self._cargar_documento(solicitud, 'CONTRATO', 'posterior.pdf', b'%PDF-1.4 otra version')
        self.assertEqual(response.status_code, 302)
        solicitud.refresh_from_db()
        self.assertEqual(solicitud.estado_analisis_contractual, 'NO_SOLICITADO')
        self.assertEqual(solicitud.metadata_analisis_contractual, {})
        self.assertEqual(solicitud.estado, 'EVALUACION_PENDIENTE')

    def test_continuidad_reemplazo_fallido_no_simula_persistencia_ni_analisis_vigente(self):
        solicitud = self._crear_solicitud_completa_continuidad()
        contrato = solicitud.documentos.get(tipo_documento='CONTRATO')
        archivo_anterior = contrato.archivo.name
        payload = self._payload_solicitud()
        payload.update(solicitud_id=str(solicitud.pk), empresa='',
                       contrato_actual=SimpleUploadedFile('nuevo.pdf', b'%PDF-1.4 pendiente'))
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertFalse(response.context['analisis_contractual_vigente'])
        self.assertTrue(response.context['archivos_sin_guardar'])
        contrato.refresh_from_db()
        self.assertEqual(contrato.archivo.name, archivo_anterior)

    def test_continuidad_rollback_si_falla_vinculacion_analisis_tras_documentos(self):
        solicitud = self._crear_solicitud_completa_continuidad()
        metadata_anterior = solicitud.metadata_analisis_contractual
        archivo_anterior = solicitud.documentos.get(tipo_documento='CONTRATO').archivo.name
        contenido = b'%PDF-1.4 rollback'
        self._analizar_contrato_transitorio(contenido)
        payload = self._payload_solicitud()
        payload.update(solicitud_id=str(solicitud.pk), contrato_actual=SimpleUploadedFile('nuevo.pdf', contenido))
        with patch('contractors.views._aplicar_evidencia_analisis', side_effect=RuntimeError('fallo controlado')):
            with self.assertRaises(RuntimeError):
                self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        solicitud.refresh_from_db()
        self.assertEqual(solicitud.metadata_analisis_contractual, metadata_anterior)
        self.assertEqual(solicitud.documentos.get(tipo_documento='CONTRATO').archivo.name, archivo_anterior)
        self.assertEqual(ContractorApplication.objects.count(), 1)

    def test_confirmacion_compacta_empresa_conserva_select_real(self):
        self.client.force_login(self.usuario)

        response = self.client.get('/solicitar/', HTTP_HOST=self.host)

        self.assertContains(response, 'id="id_empresa"')
        self.assertContains(response, 'id="empresa_selected_card"')
        self.assertContains(response, "selectEmpresa.value = id")
        self.assertContains(response, "check.className = 'company-selected-check'")
        self.assertContains(response, "validacion.textContent = 'Empresa validada correctamente'")

    def test_reingreso_conserva_solicitud_y_retorna_a_su_edicion(self):
        from urllib.parse import parse_qs, urlsplit

        propia = self._crear_solicitud(self.usuario)
        destino = f'/solicitar/?solicitud_id={propia.pk}'
        r = self.client.get(destino, follow=True, HTTP_HOST=self.host)
        self.assertEqual(parse_qs(urlsplit(r.redirect_chain[-1][0]).query)['next'], [destino])
        r = self.client.post('/accounts/login/', {'login': self.usuario.email,
                             'password': '123456', 'next': destino}, HTTP_HOST=self.host)
        self.assertEqual(r.url, destino)
        self.assertEqual(self.client.get(destino, HTTP_HOST=self.host).context['form'].instance.pk, propia.pk)
        self.assertEqual(ContractorApplication.objects.filter(usuario=self.usuario).count(), 1)

    def test_usuario_ve_solo_sus_solicitudes_en_mi_credito(self):
        propia = self._crear_solicitud(self.usuario)
        self._crear_solicitud(self.otro_usuario, empresa=self.otra_empresa, documento='987654321')
        self.client.force_login(self.usuario)

        response = self.client.get('/mi-credito/', HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="cp-page-header"')
        self.assertContains(response, 'class="cp-dashboard-hero"')
        self.assertContains(response, f'<strong>#{propia.id}</strong>')
        self.assertContains(response, 'Consulta el avance, tus condiciones guardadas y las acciones disponibles.')
        self.assertNotContains(response, '<table')
        self.assertContains(response, propia.empresa.nombre)
        self.assertNotContains(response, self.otra_empresa.nombre)

    def test_mi_credito_destaca_ultima_solicitud_y_muestra_historial_en_tarjetas(self):
        anterior = self._crear_solicitud(self.usuario, documento='111111111')
        principal = self._crear_solicitud(self.usuario, documento='222222222')
        self.client.force_login(self.usuario)

        response = self.client.get('/mi-credito/', HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['solicitud_principal'][0], principal)
        self.assertContains(response, f'<strong>#{principal.id}</strong>')
        self.assertContains(response, 'Solicitudes anteriores')
        self.assertContains(response, f'<strong>#{anterior.id}</strong>')
        self.assertContains(response, 'class="cp-history-list"')
        self.assertContains(response, 'class="cp-history-row"')
        self.assertNotContains(response, 'class="info-card-item"')

    def test_mi_credito_no_ofrece_alta_bloqueada_por_otra_solicitud(self):
        activa = self._crear_solicitud(self.usuario)
        activa.estado = ContractorApplication.Estado.EN_EVALUACION
        activa.save(update_fields=['estado'])
        self._crear_solicitud(self.usuario, documento='222222222')
        self.client.force_login(self.usuario)
        self.assertEqual(self.client.get('/solicitar/', HTTP_HOST=self.host).url, '/mi-credito/')
        response = self.client.get('/mi-credito/', HTTP_HOST=self.host)
        self.assertNotContains(response, '>Nueva solicitud</a>')
        self.assertNotContains(response, 'Aprobado Libranza')
        self.assertContains(response, 'crédito digital para prestadores de servicios')

    def test_mi_credito_no_confunde_importes_propuestos_con_simulacion_guardada(self):
        solicitud = self._crear_solicitud(self.usuario)
        self.client.force_login(self.usuario)
        self._cargar_documentos_obligatorios(solicitud)

        def timeline():
            return self.client.get('/mi-credito/', HTTP_HOST=self.host).context['timeline_publico_principal']

        sin_confirmar = timeline()
        self.assertEqual(sin_confirmar['etapa_actual'], 3)
        self.assertEqual(sin_confirmar['eventos'][-1]['estado'], 'PENDIENTE')
        ContractorApplication.objects.filter(pk=solicitud.pk).update(
            monto_simulado=solicitud.monto_solicitado, plazo_simulado_meses=solicitud.plazo_meses,
            tasa_mensual_simulacion=Decimal('1.5'), version_configuracion_financiera_simulacion='qa',
            simulada_en=timezone.now())
        confirmado = timeline()
        self.assertEqual(confirmado['etapa_actual'], 4)
        self.assertEqual(confirmado['eventos'][-1]['estado'], 'ACTUAL')
        solicitud.documentos.filter(tipo_documento='CONTRATO').delete()
        incompleto = timeline()
        self.assertEqual(incompleto['etapa_actual'], 2)
        self.assertEqual(incompleto['eventos'][-1]['estado'], 'PENDIENTE')

    def test_nueva_solicitud_esta_en_encabezado_y_acciones_tienen_jerarquia(self):
        solicitud = self._crear_solicitud(self.usuario, monto='3000000', plazo=12)
        self.client.force_login(self.usuario)
        self._cargar_documentos_obligatorios(solicitud)

        response = self.client.get('/mi-credito/', HTTP_HOST=self.host)
        contenido = response.content.decode('utf-8')

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            'class="cp-button cp-button--secondary cp-new-request"',
            count=1,
        )
        self.assertNotContains(response, 'Ver estado')
        self.assertContains(response, 'Continuar simulación')
        self.assertContains(response, 'class="cp-quick-actions"')
        self.assertNotContains(response, 'href="#estado-solicitud-title"')
        self.assertLess(
            contenido.index('class="cp-page-header"'),
            contenido.index('class="cp-dashboard-hero"'),
        )

    def test_usuario_no_puede_ver_documentos_de_solicitud_ajena(self):
        solicitud = self._crear_solicitud(self.usuario)
        self.client.force_login(self.otro_usuario)

        response = self.client.get(
            f'/solicitud/{solicitud.id}/documentos/',
            HTTP_HOST=self.host,
        )

        self.assertEqual(response.status_code, 404)

    def test_carga_documento_queda_asociada_a_solicitud(self):
        solicitud = self._crear_solicitud(self.usuario)
        self.client.force_login(self.usuario)

        archivo = SimpleUploadedFile(
            'contrato.pdf',
            b'%PDF-1.4 contrato',
            content_type='application/pdf',
        )
        response = self.client.post(
            f'/solicitud/{solicitud.id}/documentos/',
            {
                'tipo_documento': ContractorApplicationDocument.TipoDocumento.CONTRATO,
                'archivo': archivo,
            },
            HTTP_HOST=self.host,
        )

        documento = ContractorApplicationDocument.objects.get()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(documento.solicitud, solicitud)
        self.assertEqual(documento.uploaded_by, self.usuario)

    def test_reemplazo_de_documento_funciona(self):
        solicitud = self._crear_solicitud(self.usuario)
        self.client.force_login(self.usuario)

        self._cargar_documento(solicitud, ContractorApplicationDocument.TipoDocumento.CONTRATO, 'contrato.pdf')
        solicitud.estado_analisis_contractual = ContractorApplication.EstadoAnalisisContractual.COMPLETADO
        solicitud.metadata_analisis_contractual = {'estado': 'COMPLETADO'}
        solicitud.estado = ContractorApplication.Estado.EVALUACION_COMPLETADA
        solicitud.save()
        self._cargar_documento(solicitud, ContractorApplicationDocument.TipoDocumento.CONTRATO, 'contrato-reemplazo.pdf')

        solicitud.refresh_from_db()
        self.assertEqual(ContractorApplicationDocument.objects.count(), 1)
        documento = ContractorApplicationDocument.objects.get()
        self.assertIn('CONTRATO', documento.archivo.name)
        self.assertEqual(documento.uploaded_by, self.usuario)
        self.assertEqual(
            solicitud.estado_analisis_contractual,
            ContractorApplication.EstadoAnalisisContractual.NO_SOLICITADO,
        )
        self.assertEqual(solicitud.metadata_analisis_contractual, {})
        self.assertEqual(solicitud.estado, ContractorApplication.Estado.EVALUACION_PENDIENTE)

    def test_estado_cambia_a_documentos_cargados_con_todos_los_obligatorios(self):
        solicitud = self._crear_solicitud(self.usuario)
        self.client.force_login(self.usuario)

        # Documentos historicos; la ruta publica ya no admite carga libre de cedula.
        for tipo in ('CEDULA_FRONTAL', 'CEDULA_TRASERA'):
            ContractorApplicationDocument.objects.create(
                solicitud=solicitud, tipo_documento=tipo, archivo='historico.jpg', uploaded_by=self.usuario)
        self._cargar_documento(solicitud, ContractorApplicationDocument.TipoDocumento.CONTRATO, 'contrato.pdf')
        self._cargar_documento(solicitud, ContractorApplicationDocument.TipoDocumento.CERTIFICADO_BANCARIO, 'certificado.pdf')

        solicitud.refresh_from_db()
        self.assertEqual(solicitud.estado, ContractorApplication.Estado.DOCUMENTOS_CARGADOS)

    def test_link_seguro_descarga_documento_solo_para_dueno(self):
        solicitud = self._crear_solicitud(self.usuario)
        documento = ContractorApplicationDocument.objects.create(
            solicitud=solicitud,
            tipo_documento=ContractorApplicationDocument.TipoDocumento.CONTRATO,
            archivo=SimpleUploadedFile('contrato.pdf', b'%PDF-1.4 contrato', content_type='application/pdf'),
            uploaded_by=self.usuario,
        )
        url = f'/solicitud/{solicitud.id}/documentos/{documento.id}/descargar/'

        self.client.force_login(self.usuario)
        response = self.client.get(url, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 200)
        self.assertIn('contrato-vigente.pdf', response['Content-Disposition'])
        self.assertNotIn('contrato.pdf', response['Content-Disposition'])

        self.client.force_login(self.otro_usuario)
        response = self.client.get(url, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 404)

    def test_simulador_redirige_si_no_hay_solicitud(self):
        self.client.force_login(self.usuario)

        response = self.client.get('/simular/', HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/solicitar/')

    def test_simulador_sin_solicitud_muestra_toast_temporal_una_sola_vez(self):
        self.client.force_login(self.usuario)

        response = self.client.get('/simular/', HTTP_HOST=self.host, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Primero registra tu solicitud para habilitar la simulación.')
        self.assertContains(response, 'data-contractor-toast')
        self.assertContains(response, 'data-close-toast')
        self.assertContains(response, 'window.setTimeout(cerrar, 5000)')

        response_recargada = self.client.get('/solicitar/', HTTP_HOST=self.host)
        self.assertNotContains(
            response_recargada,
            'Primero registra tu solicitud para habilitar la simulación.',
        )

    def test_simulador_muestra_advertencia_si_faltan_documentos(self):
        solicitud = self._crear_solicitud(self.usuario)
        self.client.force_login(self.usuario)

        response = self.client.get(f'/simular/?solicitud_id={solicitud.id}', HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Debes completar la carga documental antes de simular.')
        self.assertNotContains(response, 'Información pendiente')

    def test_simulador_solo_permite_ver_solicitud_propia(self):
        solicitud = self._crear_solicitud(self.usuario)
        self.client.force_login(self.otro_usuario)

        response = self.client.get(f'/simular/?solicitud_id={solicitud.id}', HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 404)

    def test_propietario_ve_documentos_con_navegacion_y_pendientes_diferenciados(self):
        solicitud = self._crear_solicitud(self.usuario)
        self.client.force_login(self.usuario)

        response = self.client.get(
            f'/solicitud/{solicitud.id}/documentos/',
            HTTP_HOST=self.host,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Ruta de navegación')
        self.assertContains(response, 'Completa tus documentos')
        self.assertContains(response, 'data-state="PENDIENTE"', count=4)
        self.assertContains(response, 'Pendiente')
        self.assertContains(response, 'Continuar solicitud')
        self.assertContains(response, 'Volver a Mi crédito')
        self.assertContains(response, 'data-target="document-file-', count=4)

    def test_documento_cargado_muestra_estado_fecha_y_no_nombre_interno(self):
        solicitud = self._crear_solicitud(self.usuario)
        self.client.force_login(self.usuario)
        self._cargar_documento(
            solicitud,
            ContractorApplicationDocument.TipoDocumento.CONTRATO,
            'nombre-interno-no-mostrar.pdf',
        )

        response = self.client.get(
            f'/solicitud/{solicitud.id}/documentos/',
            HTTP_HOST=self.host,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-state="CARGADO"')
        self.assertContains(response, 'Cargado')
        self.assertContains(response, 'Cargado el')
        self.assertContains(response, 'Consultar')
        self.assertContains(response, 'Reemplazar')
        self.assertNotContains(response, 'nombre-interno-no-mostrar.pdf')

    def test_documento_reemplazado_muestra_estado_publico(self):
        solicitud = self._crear_solicitud(self.usuario)
        self.client.force_login(self.usuario)
        self._cargar_documento(
            solicitud,
            ContractorApplicationDocument.TipoDocumento.CONTRATO,
            'contrato-inicial.pdf',
        )
        documento = solicitud.documentos.get(
            tipo_documento=ContractorApplicationDocument.TipoDocumento.CONTRATO,
        )
        ContractorApplicationDocument.objects.filter(pk=documento.pk).update(
            created_at=timezone.now() - timedelta(minutes=2),
        )

        self._cargar_documento(
            solicitud,
            ContractorApplicationDocument.TipoDocumento.CONTRATO,
            'contrato-reemplazo.pdf',
        )
        response = self.client.get(
            f'/solicitud/{solicitud.id}/documentos/',
            HTTP_HOST=self.host,
        )

        self.assertContains(response, 'data-state="REEMPLAZADO"')
        self.assertContains(response, 'Reemplazado')
        self.assertNotContains(response, 'contrato-reemplazo.pdf')

    def test_vista_documento_es_contextual_privada_y_no_expone_nombre_fisico(self):
        solicitud = self._crear_solicitud(self.usuario)
        documento = ContractorApplicationDocument.objects.create(
            solicitud=solicitud,
            tipo_documento=ContractorApplicationDocument.TipoDocumento.CONTRATO,
            archivo=SimpleUploadedFile(
                'nombre-fisico-privado.pdf',
                b'%PDF-1.4 contrato',
                content_type='application/pdf',
            ),
            uploaded_by=self.usuario,
        )
        url = f'/solicitud/{solicitud.id}/documentos/{documento.id}/'

        self.client.force_login(self.usuario)
        response = self.client.get(url, HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Documento protegido')
        self.assertContains(response, 'Contrato vigente')
        self.assertContains(response, 'Abrir documento')
        self.assertNotContains(response, 'nombre-fisico-privado.pdf')
        self.assertNotContains(response, documento.archivo.name)

        self.client.force_login(self.otro_usuario)
        response_ajena = self.client.get(url, HTTP_HOST=self.host)
        self.assertEqual(response_ajena.status_code, 404)

    def test_documento_con_subsanacion_muestra_correccion_sin_detalle_interno(self):
        solicitud = self._crear_solicitud(self.usuario)
        revision = RevisionManualPrestador.objects.create(
            solicitud=solicitud,
            motivo=RevisionManualPrestador.Motivo.OTRA_REVISION_CONTROLADA,
        )
        RequerimientoSubsanacionPrestador.objects.create(
            solicitud=solicitud,
            revision=revision,
            tipo=RequerimientoSubsanacionPrestador.Tipo.DOCUMENTO_CONTRACTUAL,
            mensaje_publico='Carga una versión legible del contrato.',
            detalle_interno='Regla interna que no debe mostrarse.',
        )
        self.client.force_login(self.usuario)

        response = self.client.get(
            f'/solicitud/{solicitud.id}/documentos/',
            HTTP_HOST=self.host,
        )

        self.assertContains(response, 'Requiere corrección')
        self.assertContains(response, 'Carga una versión legible del contrato.')
        self.assertNotContains(response, 'Regla interna que no debe mostrarse.')

    def test_cta_y_estado_publico_no_exponen_enum_tecnico(self):
        solicitud = self._crear_solicitud(self.usuario)
        solicitud.estado = ContractorApplication.Estado.EN_EVALUACION
        solicitud.save(update_fields=['estado', 'updated_at'])
        self.client.force_login(self.usuario)

        response = self.client.get('/mi-credito/', HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'En evaluación')
        self.assertContains(response, 'Ver detalle de la solicitud')
        self.assertContains(response, 'Actualizado el')
        self.assertContains(response, 'Resumen de los pasos de tu solicitud.')
        self.assertNotContains(response, 'EN_EVALUACION')
        self.assertNotContains(response, 'PREAPROBADO_READ_ONLY')
        self.assertNotContains(response, 'href="#estado-solicitud-title"')

    def test_condiciones_guardadas_se_consultan_sin_abrir_simulador_vacio(self):
        solicitud = self._crear_solicitud(self.usuario)
        solicitud.monto_solicitado = Decimal('3500000')
        solicitud.plazo_meses = 6
        solicitud.monto_simulado = Decimal('3500000')
        solicitud.plazo_simulado_meses = 6
        solicitud.tasa_mensual_simulacion = Decimal('2.2000')
        solicitud.version_configuracion_financiera_simulacion = 'portal-tests-v1'
        solicitud.version_politica_simulacion = 'score-tests-v1'
        solicitud.monto_maximo_configuracion_simulacion = Decimal('10000000')
        solicitud.plazo_maximo_configuracion_simulacion = 24
        solicitud.simulada_en = timezone.now()
        solicitud.save()
        self.client.force_login(self.usuario)

        dashboard = self.client.get('/mi-credito/', HTTP_HOST=self.host)
        with patch('contractors.services.capacidad_contractual.simular_credito_prestador_informativo') as calcular:
            condiciones = self.client.get(
                f'/mi-credito/solicitud/{solicitud.id}/condiciones/',
                HTTP_HOST=self.host,
            )
        calcular.assert_not_called()

        self.assertContains(dashboard, 'Ver condiciones solicitadas')
        self.assertContains(
            dashboard,
            f'/mi-credito/solicitud/{solicitud.id}/condiciones/',
        )
        self.assertEqual(condiciones.status_code, 200)
        self.assertContains(condiciones, 'Condiciones solicitadas')
        self.assertContains(condiciones, '$3.500.000')
        self.assertContains(condiciones, '6 meses')
        self.assertContains(condiciones, '2,20%')
        self.assertNotContains(condiciones, 'portal-tests-v1')
        self.assertContains(condiciones, 'Desglose no disponible para esta solicitud anterior')
        self.assertNotContains(condiciones, 'simulador-range-1')

    def test_condiciones_sin_snapshot_muestran_estado_controlado_y_respetan_owner(self):
        solicitud = self._crear_solicitud(self.usuario)
        url = f'/mi-credito/solicitud/{solicitud.id}/condiciones/'

        self.client.force_login(self.usuario)
        response = self.client.get(url, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Aún no hay condiciones guardadas')
        self.assertContains(response, f'/simular/?solicitud_id={solicitud.id}')

        self.client.force_login(self.otro_usuario)
        response_ajena = self.client.get(url, HTTP_HOST=self.host)
        self.assertEqual(response_ajena.status_code, 404)

    def test_navbar_no_expone_simulador_sin_solicitud(self):
        self.client.force_login(self.usuario)
        response = self.client.get('/solicitar/', HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, '<a href="/simular/" class="nav-link"')
        self.assertContains(response, 'aria-current="page"')

    def test_simulador_exige_login(self):
        solicitud = self._crear_solicitud(self.usuario)

        response = self.client.get(f'/simular/?solicitud_id={solicitud.id}', HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 302)
        self.assertIn('/auth/login/', response['Location'])

    def test_simulador_rechaza_solicitud_id_invalido(self):
        self.client.force_login(self.usuario)

        response = self.client.get('/simular/?solicitud_id=no-valido', HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 404)

    def test_usuario_autenticado_puede_analizar_su_contrato_con_fallback(self):
        solicitud = self._preparar_solicitud_analisis(self.usuario)
        self.client.force_login(self.usuario)
        creditos_antes = Credito.objects.count()
        libranzas_antes = CreditoLibranza.objects.count()

        response = self.client.post(
            f'/solicitud/{solicitud.id}/contrato/analizar/',
            HTTP_HOST=self.host,
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertFalse(data['success'])
        self.assertTrue(data['manual_allowed'])
        self.assertIn(data['estado'], {'NO_DISPONIBLE', 'CON_ADVERTENCIAS'})
        solicitud.refresh_from_db()
        self.assertIsNotNone(solicitud.fecha_analisis_contractual)
        self.assertNotIn('texto_completo', solicitud.metadata_analisis_contractual)
        self.assertEqual(Credito.objects.count(), creditos_antes)
        self.assertEqual(CreditoLibranza.objects.count(), libranzas_antes)

    def test_usuario_puede_analizar_pdf_transitorio_sin_crear_solicitud(self):
        self.client.force_login(self.usuario)
        solicitudes_antes = ContractorApplication.objects.count()
        creditos_antes = Credito.objects.count()
        libranzas_antes = CreditoLibranza.objects.count()

        response = self.client.post(
            '/contrato/analizar/',
            {
                'numero_documento': '123456789',
                'autoriza_analisis_contractual_asistido': '1',
                'contrato_actual': SimpleUploadedFile(
                    'contrato.pdf',
                    b'%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF',
                    content_type='application/pdf',
                ),
            },
            HTTP_HOST=self.host,
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('estado', response.json())
        self.assertIn('manual_allowed', response.json())
        self.assertEqual(ContractorApplication.objects.count(), solicitudes_antes)
        self.assertEqual(Credito.objects.count(), creditos_antes)
        self.assertEqual(CreditoLibranza.objects.count(), libranzas_antes)

    def test_analisis_transitorio_rechaza_sin_autorizacion(self):
        self.client.force_login(self.usuario)

        response = self.client.post(
            '/contrato/analizar/',
            {
                'numero_documento': '123456789',
                'contrato_actual': SimpleUploadedFile(
                    'contrato.pdf',
                    b'%PDF-1.4 contenido',
                    content_type='application/pdf',
                ),
            },
            HTTP_HOST=self.host,
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn('Debes autorizar', response.json()['error'])

    def test_analisis_transitorio_rechaza_sin_pdf(self):
        self.client.force_login(self.usuario)

        response = self.client.post(
            '/contrato/analizar/',
            {
                'numero_documento': '123456789',
                'autoriza_analisis_contractual_asistido': '1',
            },
            HTTP_HOST=self.host,
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], 'Carga el contrato vigente en PDF.')

    def test_wizard_expone_camara_autorizacion_y_endpoint_transitorio(self):
        self.client.force_login(self.usuario)

        response = self.client.get('/solicitar/', HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-analysis-url="/contrato/analizar/"')
        self.assertContains(response, 'id="analizar_contrato_button"')
        self.assertContains(response, 'Analizar contrato')
        self.assertContains(response, 'id="id_autoriza_analisis_contractual_asistido"')
        self.assertContains(
            response,
            'Autorizo a Aprobado a analizar el contrato cargado para extraer información necesaria de mi solicitud.',
        )
        self.assertContains(response, 'capture="environment"', count=2)
        self.assertContains(response, 'navigator.mediaDevices.getUserMedia')
        self.assertContains(response, 'id="camera_modal"')
        self.assertContains(response, '>Tomar foto</button>', count=2)
        self.assertContains(response, 'id="camera_preview"', count=1)
        self.assertContains(response, 'id="camera_canvas" hidden', count=1)
        self.assertContains(response, 'id="camera_photo_preview"', count=1)
        self.assertContains(response, 'id="capture_photo_button"')
        self.assertContains(response, '>Repetir foto</button>')
        self.assertContains(response, '>Usar esta foto</button>')
        self.assertContains(response, 'class="identity-document-rows"')
        self.assertNotContains(response, 'class="document-grid"')
        self.assertContains(response, '>Seleccionar archivo</button>', count=2)
        self.assertContains(response, 'Sin cargar', count=3)
        self.assertContains(response, 'Ningún archivo cargado todavía')
        self.assertContains(response, 'document-compact-status')
        self.assertContains(response, 'contract-upload-status')
        self.assertContains(response, 'id="contract_analysis_spinner"')
        self.assertContains(response, 'Analizando...')
        self.assertContains(response, 'Estamos revisando el contrato. Esto puede tardar unos segundos.')
        self.assertContains(response, 'PDF seleccionado, todavía sin guardar')
        self.assertContains(response, 'contract-analysis-summary')
        self.assertContains(response, 'contract-analysis-warnings')
        self.assertContains(response, 'contract-analysis-blocks')
        self.assertContains(response, 'contract-analysis-data-list')
        self.assertContains(response, 'Datos detectados desde el contrato. Revísalos antes de continuar.')
        self.assertNotContains(response, 'No determinada')
        self.assertNotContains(response, 'document-file-status contract-analysis-result')
        self.assertNotContains(response, 'Archivo seleccionado:')
        self.assertNotContains(response, 'Copiar datos sugeridos')
        self.assertNotContains(response, 'Tomar foto o cargar')
        self.assertNotContains(response, 'analizar temporalmente')
        self.assertNotContains(response, 'Carga manual')

    def test_usuario_no_autenticado_no_puede_analizar_contrato(self):
        solicitud = self._preparar_solicitud_analisis(self.usuario)

        response = self.client.post(
            f'/solicitud/{solicitud.id}/contrato/analizar/',
            HTTP_HOST=self.host,
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn('/auth/login/', response['Location'])

    def test_usuario_no_puede_analizar_contrato_de_otro_usuario(self):
        solicitud = self._preparar_solicitud_analisis(self.usuario)
        self.client.force_login(self.otro_usuario)

        response = self.client.post(
            f'/solicitud/{solicitud.id}/contrato/analizar/',
            HTTP_HOST=self.host,
        )

        self.assertEqual(response.status_code, 404)

    def test_analisis_sin_contrato_devuelve_error_controlado(self):
        solicitud = self._crear_solicitud(self.usuario)
        solicitud.autoriza_analisis_contractual_asistido = True
        solicitud.save(update_fields=['autoriza_analisis_contractual_asistido'])
        self.client.force_login(self.usuario)

        response = self.client.post(
            f'/solicitud/{solicitud.id}/contrato/analizar/',
            HTTP_HOST=self.host,
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], 'Carga el contrato vigente en PDF.')

    def test_analisis_sin_autorizacion_devuelve_error_controlado(self):
        solicitud = self._preparar_solicitud_analisis(self.usuario, autorizado=False)
        self.client.force_login(self.usuario)

        response = self.client.post(
            f'/solicitud/{solicitud.id}/contrato/analizar/',
            HTTP_HOST=self.host,
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn('Debes autorizar', response.json()['error'])

    @override_settings(CONTRACTORS_CONTRACT_AI_ENABLED=False, OPENAI_API_KEY='clave-no-utilizada')
    @patch('openai.OpenAI')
    def test_ia_deshabilitada_no_crea_cliente_openai(self, cliente_openai):
        solicitud = self._preparar_solicitud_analisis(self.usuario)
        self.client.force_login(self.usuario)

        self.client.post(
            f'/solicitud/{solicitud.id}/contrato/analizar/',
            HTTP_HOST=self.host,
        )

        cliente_openai.assert_not_called()

    @override_settings(CONTRACTORS_CONTRACT_AI_ENABLED=True, OPENAI_API_KEY='')
    @patch('openai.OpenAI')
    def test_sin_api_key_no_crea_cliente_openai(self, cliente_openai):
        solicitud = self._preparar_solicitud_analisis(self.usuario)
        self.client.force_login(self.usuario)

        self.client.post(
            f'/solicitud/{solicitud.id}/contrato/analizar/',
            HTTP_HOST=self.host,
        )

        cliente_openai.assert_not_called()

    @override_settings(
        CONTRACTORS_CONTRACT_AI_ENABLED=True,
        CONTRACTORS_CONTRACT_AI_MODEL='gpt-4.1-mini',
        OPENAI_API_KEY='clave-de-prueba',
        DEBUG=True,
    )
    @patch('openai.OpenAI')
    def test_ia_habilitada_usa_openai_y_expone_diagnostico_seguro(self, cliente_openai):
        cliente_openai.return_value.responses.create.return_value.output_text = (
            '{"documento_contratista":"123456789","confianza_general":"0.91",'
            '"tipo_contrato":"Contrato de prestación de servicios","advertencias":[]}'
        )
        self.client.force_login(self.usuario)

        response = self.client.post(
            '/contrato/analizar/',
            {
                'numero_documento': '123456789',
                'autoriza_analisis_contractual_asistido': '1',
                'contrato_actual': SimpleUploadedFile(
                    'contrato.pdf',
                    b'%PDF-1.4 contenido de prueba',
                    content_type='application/pdf',
                ),
            },
            HTTP_HOST=self.host,
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        cliente_openai.assert_called_once_with(api_key='clave-de-prueba')
        self.assertEqual(data['fuente'], 'openai')
        self.assertEqual(data['diagnostico']['engine'], 'openai')
        self.assertTrue(data['diagnostico']['ai_enabled'])
        self.assertTrue(data['diagnostico']['has_openai_key'])
        self.assertNotIn('clave-de-prueba', str(data))
        self.assertNotIn('contenido de prueba', str(data))
        self.assertEqual(data['datos']['tipo_contrato'], 'PRESTACION_SERVICIOS')

    @override_settings(CONTRACTORS_CONTRACT_AI_ENABLED=True, OPENAI_API_KEY='clave-de-prueba')
    @patch('openai.OpenAI')
    def test_fallo_openai_no_cierra_ni_consume_archivo(self, cliente_openai):
        cliente_openai.return_value.responses.create.side_effect = RuntimeError('detalle sensible')
        archivo = SimpleUploadedFile(
            'contrato.pdf',
            b'%PDF-1.4 contenido reutilizable',
            content_type='application/pdf',
        )

        resultado = analizar_contrato_con_openai(archivo)

        self.assertFalse(resultado.disponible)
        self.assertEqual(resultado.diagnostico['openai_error_type'], 'RuntimeError')
        self.assertFalse(archivo.closed)
        archivo.seek(0)
        self.assertEqual(archivo.read(), b'%PDF-1.4 contenido reutilizable')
        self.assertNotIn('detalle sensible', str(resultado.diagnostico))

    @patch('contractors.services.analisis_contractual_seguro.analizar_contrato_con_openai')
    def test_documento_detectado_diferente_bloquea_sin_sobrescribir(self, analizar_mock):
        analizar_mock.return_value = ResultadoAnalisisContrato(
            documento_contratista='987654321',
            cargo_o_servicio='Actividad sugerida',
            confianza_general=Decimal('0.91'),
            fuente='openai',
        )
        solicitud = self._preparar_solicitud_analisis(self.usuario)
        cargo_original = solicitud.cargo
        self.client.force_login(self.usuario)

        response = self.client.post(
            f'/solicitud/{solicitud.id}/contrato/analizar/',
            HTTP_HOST=self.host,
        )

        data = response.json()
        solicitud.refresh_from_db()
        self.assertEqual(response.status_code, 200)
        self.assertFalse(data['success'])
        self.assertIn(MENSAJE_DOCUMENTO_DIFERENTE, data['bloqueos'])
        self.assertEqual(solicitud.cargo, cargo_original)
        self.assertNotIn('987654321', str(solicitud.metadata_analisis_contractual))

    @patch('contractors.services.analisis_contractual_seguro.analizar_contrato_con_openai')
    def test_empresa_detectada_por_nit_devuelve_sugerencia_exacta(self, analizar_mock):
        self.empresa.nit = '900123456-8'
        self.empresa.save(update_fields=['nit'])
        Empresa.objects.create(
            nombre='Empresa detectada por nombre',
            nit='800000000-1',
            convenio_activo=True,
        )
        analizar_mock.return_value = ResultadoAnalisisContrato(
            documento_contratista='123456789',
            empresa_contratante='Empresa detectada por nombre',
            nit_empresa='900123456-8',
            confianza_general=Decimal('0.90'),
            fuente='openai',
        )
        solicitud = self._preparar_solicitud_analisis(self.usuario)
        self.client.force_login(self.usuario)

        response = self.client.post(
            f'/solicitud/{solicitud.id}/contrato/analizar/',
            HTTP_HOST=self.host,
        )

        sugerencia = response.json()['empresa_sugerida']
        self.assertEqual(sugerencia['empresa_sugerida_id'], self.empresa.id)
        self.assertEqual(sugerencia['tipo_coincidencia'], 'NIT_EXACTO')
        self.assertEqual(sugerencia['match_tipo'], 'nit_exacto')
        self.assertEqual(ContractorApplication.objects.get(pk=solicitud.pk).empresa, self.empresa)

    @patch('contractors.services.analisis_contractual_seguro.analizar_contrato_con_openai')
    def test_empresa_detectada_admite_match_aproximado_unico(self, analizar_mock):
        empresa_aproximada = Empresa.objects.create(
            nombre='TECNOLOGIA VANGUARDIA SAS',
            nit='901111111-1',
            convenio_activo=True,
        )
        empresas_antes = Empresa.objects.count()
        analizar_mock.return_value = ResultadoAnalisisContrato(
            documento_contratista='123456789',
            empresa_contratante='TECNOLOGÍAS VANGUARDISTAS S.A.S.',
            confianza_general=Decimal('0.83'),
            fuente='openai',
        )
        solicitud = self._preparar_solicitud_analisis(self.usuario)
        self.client.force_login(self.usuario)

        response = self.client.post(
            f'/solicitud/{solicitud.id}/contrato/analizar/',
            HTTP_HOST=self.host,
        )

        sugerencia = response.json()['empresa_sugerida']
        self.assertEqual(sugerencia['empresa_sugerida_id'], empresa_aproximada.id)
        self.assertEqual(sugerencia['match_tipo'], 'aproximado')
        self.assertGreaterEqual(sugerencia['match_score'], 0.82)
        self.assertIn('Revisa y confirma', ' '.join(response.json()['advertencias']))
        self.assertNotIn('no coincide con una empresa activa', ' '.join(response.json()['advertencias']))
        self.assertEqual(Empresa.objects.count(), empresas_antes)

    @patch('contractors.services.analisis_contractual_seguro.analizar_contrato_con_openai')
    def test_match_aproximado_ambiguo_no_selecciona_empresa(self, analizar_mock):
        Empresa.objects.create(nombre='Tecnologia Vanguardia Norte SAS', convenio_activo=True)
        Empresa.objects.create(nombre='Tecnologia Vanguardia Sur SAS', convenio_activo=True)
        analizar_mock.return_value = ResultadoAnalisisContrato(
            documento_contratista='123456789',
            empresa_contratante='Tecnologías Vanguardistas SAS',
            fuente='openai',
        )
        solicitud = self._preparar_solicitud_analisis(self.usuario)
        self.client.force_login(self.usuario)

        response = self.client.post(
            f'/solicitud/{solicitud.id}/contrato/analizar/',
            HTTP_HOST=self.host,
        )

        sugerencia = response.json()['empresa_sugerida']
        self.assertIsNone(sugerencia['empresa_sugerida_id'])
        self.assertEqual(sugerencia['match_tipo'], 'ambiguo')
        self.assertIn('varias empresas similares', ' '.join(response.json()['advertencias']))

    @patch('contractors.services.analisis_contractual_seguro.analizar_contrato_con_openai')
    def test_empresa_sin_match_mantiene_advertencia(self, analizar_mock):
        analizar_mock.return_value = ResultadoAnalisisContrato(
            documento_contratista='123456789',
            empresa_contratante='Organizacion completamente distinta',
            fuente='openai',
        )
        solicitud = self._preparar_solicitud_analisis(self.usuario)
        self.client.force_login(self.usuario)

        response = self.client.post(
            f'/solicitud/{solicitud.id}/contrato/analizar/',
            HTTP_HOST=self.host,
        )

        sugerencia = response.json()['empresa_sugerida']
        self.assertIsNone(sugerencia['empresa_sugerida_id'])
        self.assertEqual(sugerencia['match_tipo'], 'sin_match')
        self.assertIn('no coincide con una empresa activa', ' '.join(response.json()['advertencias']))

    def test_staff_ve_resumen_seguro_del_analisis_contractual(self):
        solicitud = self._crear_solicitud(self.usuario)
        solicitud.estado_analisis_contractual = 'CON_ADVERTENCIAS'
        solicitud.fecha_analisis_contractual = timezone.now()
        solicitud.metadata_analisis_contractual = {
            'confianza_general': '0.82',
            'empresa_sugerida': {
                'nombre': 'Empresa Convenio SAS',
                'tipo_coincidencia': 'NOMBRE_EXACTO',
            },
            'datos_sugeridos': {
                'cargo_o_servicio': 'Consultoría técnica',
                'fecha_fin_contrato': '2027-01-31',
                'valor_total_contrato': '12000000.00',
            },
            'advertencias': ['Confirma la fecha de finalización.'],
            'bloqueos': [],
        }
        solicitud.save(update_fields=[
            'estado_analisis_contractual',
            'fecha_analisis_contractual',
            'metadata_analisis_contractual',
        ])
        self.client.force_login(self.staff)

        response = self.client.get(
            f'/gestion/prestadores/{solicitud.id}/',
            HTTP_HOST=self.host,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Análisis contractual asistido')
        self.assertContains(response, 'Con advertencias')
        self.assertContains(response, 'Empresa Convenio SAS')
        self.assertContains(response, 'Confirma la fecha de finalización.')
        self.assertNotContains(response, 'texto_completo')

    def test_simulador_calcula_cuota_preliminar_con_datos_validos(self):
        solicitud = self._crear_solicitud(
            self.usuario,
            valor_total='12000000',
            valor_pendiente='8000000',
            monto='3000000',
            plazo=12,
        )
        self.client.force_login(self.usuario)
        self._cargar_documentos_obligatorios(solicitud)

        creditos_antes = Credito.objects.count()
        creditos_libranza_antes = CreditoLibranza.objects.count()
        response = self.client.get(f'/simular/?solicitud_id={solicitud.id}', HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'SIMULA TU CRÉDITO')
        self.assertContains(response, '¿Cuánto necesitas?')
        self.assertContains(response, '¿En cuánto tiempo?')
        self.assertContains(response, 'Costo de originación')
        self.assertContains(response, 'IVA sobre costo de originación')
        self.assertContains(response, 'Intereses estimados')
        self.assertContains(response, 'Total a pagar')
        self.assertContains(response, 'Cuota mensual')
        self.assertContains(response, 'class="simulador-hero-section"')
        self.assertContains(response, 'class="simulador-card"')
        self.assertNotContains(response, 'Revisa tu capacidad contractual')
        self.assertNotContains(response, 'Información pendiente')
        self.assertEqual(Credito.objects.count(), creditos_antes)
        self.assertEqual(CreditoLibranza.objects.count(), creditos_libranza_antes)

    def _solicitud_prod_con_calendario(self):
        from datetime import date
        from contractors.services.politica_financiera_prestador import VERSION, PARAMETROS
        for campo, valor in PARAMETROS.items():
            setattr(self.configuracion_simulador, campo, valor)
        self.configuracion_simulador.version = VERSION
        self.configuracion_simulador.save()
        solicitud = self._crear_solicitud(self.usuario, monto=None, plazo=None)
        self.client.force_login(self.usuario)
        self._cargar_documentos_obligatorios(solicitud)
        solicitud.refresh_from_db()
        solicitud.fecha_inicio_contrato = date(2026,8,1)
        solicitud.fecha_fin_contrato = date(2026,11,30)
        solicitud.duracion_contrato_meses = 4
        solicitud.evidencia_forma_pago = 'pagos mensuales; primeros cinco dias habiles del mes siguiente'
        solicitud.estado_analisis_contractual = ContractorApplication.EstadoAnalisisContractual.COMPLETADO
        solicitud.save()
        return solicitud

    @patch('django.utils.timezone.localdate')
    def test_prod_get_y_endpoint_limite_contractual_sin_score(self, fecha):
        from datetime import date
        fecha.return_value = date(2026,8,1)
        solicitud = self._solicitud_prod_con_calendario()
        response = self.client.get(f'/simular/?solicitud_id={solicitud.pk}', HTTP_HOST=self.host)
        self.assertEqual(response.context['form'].plazo_maximo, 4)
        self.assertContains(response, 'Figarantías')
        self.assertTrue(response.context['puede_registrar'])
        for plazo, estado in ((4,200), (5,400), (18,400)):
            with self.subTest(plazo=plazo):
                response = self.client.post('/simular/calcular/',
                    data={'solicitud_id': solicitud.pk, 'monto': '1000000', 'plazo_meses': plazo},
                    content_type='application/json', HTTP_HOST=self.host)
                self.assertEqual(response.status_code, estado, response.content)
        self.assertFalse(solicitud.auditorias_predecision.exists())
        self.assertFalse(Credito.objects.exists())

    @patch('django.utils.timezone.localdate')
    def test_prod_post_no_permite_bypass_plazo_y_conserva_snapshot(self, fecha):
        from datetime import date
        fecha.return_value = date(2026,8,1)
        solicitud = self._solicitud_prod_con_calendario()
        url = f'/simular/?solicitud_id={solicitud.pk}'
        response = self.client.post(url, {'solicitud_id':solicitud.pk, 'monto':'1000000', 'plazo_meses':5}, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 200)
        self.assertIn('plazo_meses', response.context['form'].errors)
        solicitud.refresh_from_db()
        self.assertIsNone(solicitud.simulada_en)
        response = self.client.post(url, {'solicitud_id':solicitud.pk, 'monto':'1000000', 'plazo_meses':4}, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 302)
        solicitud.refresh_from_db()
        self.assertEqual(solicitud.plazo_simulado_meses, 4)
        self.assertEqual(solicitud.version_configuracion_financiera_simulacion, 'prestadores-prod-v1')
        desglose = solicitud.metadata_analisis_contractual['simulacion_guardada']
        esperado = simular_credito_prestador_informativo(
            monto=Decimal('1000000'), plazo_meses=4, configuracion=self.configuracion_simulador,
            solicitud=solicitud)
        for campo, valor in esperado.como_dict().items():
            self.assertEqual(str(desglose[campo]), str(valor))
        condiciones = self.client.get(f'/mi-credito/solicitud/{solicitud.pk}/condiciones/', HTTP_HOST=self.host)
        self.assertContains(condiciones, 'Cuota mensual')
        self.assertNotContains(condiciones, 'prestadores-prod-v1')
        self.assertNotContains(condiciones, 'snapshot')
        self.assertNotContains(condiciones, 'Desglose no disponible')
        self.assertFalse(solicitud.auditorias_predecision.exists())

    @patch('django.utils.timezone.localdate')
    def test_prod_sin_calendario_o_sin_flujos_no_simula(self, fecha):
        from datetime import date
        fecha.return_value = date(2026,8,1)
        solicitud = self._solicitud_prod_con_calendario()
        solicitud.evidencia_forma_pago = 'pagos mensuales'
        solicitud.save(update_fields=['evidencia_forma_pago'])
        response = self.client.get(f'/simular/?solicitud_id={solicitud.pk}', HTTP_HOST=self.host)
        self.assertContains(response, 'Revisa el calendario contractual')
        self.assertNotContains(response, 'id="simulator-form"')
        response = self.client.post('/simular/calcular/', data={'solicitud_id':solicitud.pk, 'monto':'1000000', 'plazo_meses':1}, content_type='application/json', HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 400)
        fecha.return_value = date(2027,1,1)
        solicitud.evidencia_forma_pago = 'primeros cinco dias habiles del mes siguiente'
        solicitud.save(update_fields=['evidencia_forma_pago'])
        response = self.client.get(f'/simular/?solicitud_id={solicitud.pk}', HTTP_HOST=self.host)
        self.assertFalse(response.context['horizonte_disponible'])

    def test_simulador_muestra_copy_cta_y_actualizacion_interactiva(self):
        solicitud = self._crear_solicitud(self.usuario, monto=None, plazo=None)
        solicitud.estado_analisis_contractual = ContractorApplication.EstadoAnalisisContractual.COMPLETADO
        solicitud.save(update_fields=['estado_analisis_contractual'])
        self.client.force_login(self.usuario)
        self._cargar_documentos_obligatorios(solicitud)

        response = self.client.get(f'/simular/?solicitud_id={solicitud.id}', HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'SIMULA TU CRÉDITO')
        self.assertContains(
            response,
            'La simulación es informativa. La aprobación estará sujeta al análisis documental, '
            'validación de identidad, evaluación de riesgo y consulta ante centrales de información.',
        )
        self.assertContains(response, 'form="simulator-form" data-register-application')
        self.assertContains(response, '>Confirmar condiciones y enviar solicitud</button>', count=1)
        self.assertNotContains(response, '>Continuar con esta simulación</button>')
        self.assertContains(response, '<form method="post"', count=1)
        contenido = response.content.decode('utf-8')
        self.assertEqual(contenido.count('data-register-application '), 1)
        self.assertContains(response, 'setTimeout(calculate, 150)')
        self.assertContains(response, 'new AbortController()')
        self.assertContains(response, "amount.addEventListener('input', schedule)")
        self.assertContains(response, "term.addEventListener('input', schedule)")
        self.assertContains(response, 'id="simulator-public-config"')
        self.assertNotContains(response, 'previewCalculation')
        self.assertNotContains(response, 'Math.pow')
        self.assertContains(response, 'Monto que recibes:')
        self.assertContains(response, 'Número de cuotas:')
        self.assertContains(response, 'data-result="desembolso_neto"')
        self.assertContains(response, 'paint(data.resultado)')
        self.assertNotContains(response, 'SECRET_KEY')
        self.assertNotContains(response, 'OPENAI_API_KEY')
        self.assertNotContains(response, 'access_token')
        self.assertContains(response, "registerButton.textContent = 'Registrando...'")

    def test_simulador_usa_configuracion_persistida_para_diez_millones(self):
        resultado = simular_credito_prestador_informativo(
            monto=Decimal('10000000'),
            plazo_meses=12,
            configuracion=self.configuracion_simulador,
        )

        self.assertEqual(resultado.costo_originacion, Decimal('1000000.00'))
        self.assertEqual(resultado.iva_costo_originacion, Decimal('190000.00'))
        self.assertEqual(resultado.fondo_garantia, Decimal('200000.00'))
        self.assertEqual(resultado.seguro_vida, Decimal('37110.00'))
        self.assertEqual(resultado.capital_total_financiado, Decimal('11427110.00'))

    def test_simulador_usa_configuracion_activa(self):
        configuracion = self.configuracion_simulador
        configuracion.porcentaje_originacion = Decimal('8')
        configuracion.porcentaje_iva_originacion = Decimal('19')
        configuracion.porcentaje_fondo_garantia = Decimal('1.5')
        configuracion.porcentaje_seguro_vida_primera_cuota = Decimal('0.25')
        configuracion.tasa_mensual = Decimal('2.1')
        configuracion.save()

        resultado = simular_credito_prestador_informativo(
            monto=Decimal('10000000'),
            plazo_meses=12,
            configuracion=configuracion,
        )

        self.assertEqual(resultado.costo_originacion, Decimal('800000.00'))
        self.assertEqual(resultado.iva_costo_originacion, Decimal('152000.00'))
        self.assertEqual(resultado.fondo_garantia, Decimal('150000.00'))
        self.assertEqual(resultado.seguro_vida, Decimal('25000.00'))
        self.assertEqual(resultado.tasa_mensual, Decimal('0.021'))

    def test_endpoint_simulador_usa_configuracion_activa(self):
        solicitud = self._crear_solicitud(self.usuario, monto=None, plazo=None)
        solicitud.estado_analisis_contractual = ContractorApplication.EstadoAnalisisContractual.COMPLETADO
        solicitud.save(update_fields=['estado_analisis_contractual'])
        self.client.force_login(self.usuario)
        self._cargar_documentos_obligatorios(solicitud)
        self.configuracion_simulador.porcentaje_originacion = Decimal('8')
        self.configuracion_simulador.porcentaje_iva_originacion = Decimal('19')
        self.configuracion_simulador.porcentaje_fondo_garantia = Decimal('1.5')
        self.configuracion_simulador.porcentaje_seguro_vida_primera_cuota = Decimal('0.25')
        self.configuracion_simulador.save()
        response = self.client.post(
            '/simular/calcular/',
            data='{"solicitud_id": %s, "monto": "10000000", "plazo_meses": 12}' % solicitud.id,
            content_type='application/json',
            HTTP_HOST=self.host,
        )

        self.assertEqual(response.status_code, 200, response.content)
        resultado = response.json()['resultado']
        self.assertEqual(resultado['desembolso_neto'], '10000000.00')
        self.assertEqual(resultado['costo_originacion'], '800000.00')
        self.assertEqual(resultado['fondo_garantia'], '150000.00')
        self.assertEqual(resultado['seguro_vida'], '25000.00')

    def test_simulador_sin_configuracion_no_usa_fallback_ni_permite_calculo(self):
        ConfiguracionSimuladorPrestador.objects.all().delete()
        solicitud = self._crear_solicitud(self.usuario, monto=None, plazo=None)
        solicitud.estado_analisis_contractual = (
            ContractorApplication.EstadoAnalisisContractual.COMPLETADO
        )
        solicitud.save(update_fields=['estado_analisis_contractual'])
        self.client.force_login(self.usuario)
        self._cargar_documentos_obligatorios(solicitud)
        solicitud.estado_analisis_contractual = (
            ContractorApplication.EstadoAnalisisContractual.COMPLETADO
        )
        solicitud.save(update_fields=['estado_analisis_contractual'])
        with self.assertRaises(ConfiguracionSimuladorNoDisponible):
            simular_credito_prestador_informativo(
                monto=Decimal('3000000'),
                plazo_meses=8,
            )

        pagina = self.client.get(
            f'/simular/?solicitud_id={solicitud.id}',
            HTTP_HOST=self.host,
        )
        self.assertContains(pagina, 'temporalmente no disponible')
        self.assertEqual(pagina['Content-Type'], 'text/html; charset=utf-8')
        self.assertContains(pagina, '<meta charset="utf-8">')
        self.assertContains(pagina, 'Simulación temporalmente no disponible')
        self.assertContains(pagina, 'Aún no hay una configuración financiera disponible')
        self.assertContains(pagina, 'No se calcularán ni registrarán valores')
        self.assertContains(pagina, 'Volver a Mi crédito')
        self.assertNotContains(pagina, 'Ã')
        self.assertNotContains(pagina, '\ufffd')
        self.assertNotContains(pagina, 'max="24"')

        calculo = self.client.post(
            '/simular/calcular/',
            data='{"solicitud_id": %s, "monto": "3000000", "plazo_meses": 8}' % solicitud.id,
            content_type='application/json',
            HTTP_HOST=self.host,
        )
        self.assertEqual(calculo.status_code, 503, calculo.content)

    def test_post_simulador_guarda_monto_plazo_sin_crear_credito(self):
        solicitud = self._crear_solicitud(
            self.usuario,
            valor_total='12000000',
            valor_pendiente='8000000',
            monto=None,
            plazo=None,
        )
        solicitud.estado_analisis_contractual = ContractorApplication.EstadoAnalisisContractual.COMPLETADO
        solicitud.save(update_fields=['estado_analisis_contractual'])
        self.client.force_login(self.usuario)
        self._cargar_documentos_obligatorios(solicitud)
        creditos_antes = Credito.objects.count()
        creditos_libranza_antes = CreditoLibranza.objects.count()

        response = self.client.post(
            f'/simular/?solicitud_id={solicitud.id}',
            {
                'solicitud_id': solicitud.id,
                'monto': '3500000',
                'plazo_meses': '12',
                'cuota_mensual': '1',
                'total_a_pagar': '1',
                'capital_total_financiado': '1',
            },
            HTTP_HOST=self.host,
        )

        self.assertRedirects(response, '/mi-credito/', fetch_redirect_response=False)
        solicitud.refresh_from_db()
        self.assertEqual(solicitud.monto_solicitado, Decimal('3500000.00'))
        self.assertEqual(solicitud.plazo_meses, 12)
        self.assertEqual(
            solicitud.estado,
            ContractorApplication.Estado.EVALUACION_PENDIENTE,
        )
        self.assertEqual(Credito.objects.count(), creditos_antes)
        self.assertEqual(CreditoLibranza.objects.count(), creditos_libranza_antes)

    def test_documentos_a_simulacion_real_sin_crear_credito(self):
        self.client.force_login(self.usuario)
        creada = self.client.post('/solicitar/', self._payload_solicitud_con_documentos(),
                                  HTTP_HOST=self.host)
        self.assertEqual(creada.status_code, 302)
        solicitud = ContractorApplication.objects.get()
        pagina = self.client.get(creada['Location'], HTTP_HOST=self.host)
        self.assertEqual(pagina['Content-Type'], 'text/html; charset=utf-8')
        self.assertContains(pagina, 'SIMULA TU CRÉDITO')
        self.assertNotContains(pagina, 'Ã')
        self.assertTrue(pagina.context['puede_registrar'])
        respuesta = self.client.post('/simular/calcular/',
            data={'solicitud_id': solicitud.pk, 'monto': '3000000', 'plazo_meses': 8},
            content_type='application/json', HTTP_HOST=self.host)
        self.assertEqual(respuesta.status_code, 200)
        esperado = simular_credito_prestador_informativo(
            monto=Decimal('3000000'), plazo_meses=8, configuracion=self.configuracion_simulador)
        self.assertIn(str(esperado.cuota_mensual), respuesta.content.decode())
        guardada = self.client.post(creada['Location'],
            {'solicitud_id': solicitud.pk, 'monto': '3000000', 'plazo_meses': 8}, HTTP_HOST=self.host)
        self.assertEqual(guardada.status_code, 302)
        solicitud.refresh_from_db()
        self.assertEqual(solicitud.monto_simulado, Decimal('3000000'))
        self.assertEqual(solicitud.version_configuracion_financiera_simulacion, self.configuracion_simulador.version)
        self.assertFalse(Credito.objects.exists())
        self.assertFalse(CreditoLibranza.objects.exists())

    def test_post_simulador_muestra_modal_institucional_una_sola_vez(self):
        solicitud = self._crear_solicitud(self.usuario, monto=None, plazo=None)
        solicitud.estado_analisis_contractual = ContractorApplication.EstadoAnalisisContractual.COMPLETADO
        solicitud.save(update_fields=['estado_analisis_contractual'])
        self.client.force_login(self.usuario)
        self._cargar_documentos_obligatorios(solicitud)

        response = self.client.post(
            f'/simular/?solicitud_id={solicitud.id}',
            {'solicitud_id': solicitud.id, 'monto': '3500000', 'plazo_meses': '12'},
            HTTP_HOST=self.host,
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="modalSolicitudRegistrada"')
        self.assertContains(response, 'data-auto-open="true"')
        self.assertContains(response, 'Solicitud registrada correctamente')
        self.assertContains(response, 'La simulación no representa una aprobación definitiva.')
        self.assertContains(response, 'static/images/logo.png')

        response_recargada = self.client.get('/mi-credito/', HTTP_HOST=self.host)
        self.assertEqual(response_recargada.status_code, 200)
        self.assertNotContains(response_recargada, 'id="modalSolicitudRegistrada"')

    def test_post_simulador_rechaza_rangos_invalidos(self):
        solicitud = self._crear_solicitud(self.usuario, monto=None, plazo=None)
        solicitud.estado_analisis_contractual = ContractorApplication.EstadoAnalisisContractual.COMPLETADO
        solicitud.save(update_fields=['estado_analisis_contractual'])
        self.client.force_login(self.usuario)
        self._cargar_documentos_obligatorios(solicitud)

        response = self.client.post(
            f'/simular/?solicitud_id={solicitud.id}',
            {'solicitud_id': solicitud.id, 'monto': '999999999', 'plazo_meses': '99'},
            HTTP_HOST=self.host,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'El monto debe estar entre')
        self.assertContains(response, 'El plazo debe estar entre')
        solicitud.refresh_from_db()
        self.assertIsNone(solicitud.monto_solicitado)
        self.assertIsNone(solicitud.plazo_meses)

    def test_calculo_interactivo_exige_ownership_y_devuelve_costos(self):
        solicitud = self._crear_solicitud(self.usuario, monto=None, plazo=None)
        solicitud.estado_analisis_contractual = ContractorApplication.EstadoAnalisisContractual.COMPLETADO
        solicitud.save(update_fields=['estado_analisis_contractual'])
        self.client.force_login(self.usuario)
        self._cargar_documentos_obligatorios(solicitud)

        response = self.client.post(
            '/simular/calcular/',
            data='{"solicitud_id": %s, "monto": "3000000", "plazo_meses": 12}' % solicitud.id,
            content_type='application/json',
            HTTP_HOST=self.host,
        )

        self.assertEqual(response.status_code, 200)
        resultado = response.json()['resultado']
        self.assertIn('costo_originacion', resultado)
        self.assertIn('iva_costo_originacion', resultado)
        self.assertIn('intereses_estimados', resultado)
        self.assertIn('total_a_pagar', resultado)
        self.assertIn('cuota_mensual', resultado)

        self.client.force_login(self.otro_usuario)
        response = self.client.post(
            '/simular/calcular/',
            data='{"solicitud_id": %s, "monto": "3000000", "plazo_meses": 12}' % solicitud.id,
            content_type='application/json',
            HTTP_HOST=self.host,
        )
        self.assertEqual(response.status_code, 404)

    def test_resultado_ia_publico_no_muestra_diagnostico_tecnico(self):
        self.client.force_login(self.usuario)

        response = self.client.get('/solicitar/', HTTP_HOST=self.host)

        self.assertNotContains(response, 'Motor:')
        self.assertNotContains(response, 'Confianza:')
        self.assertNotContains(response, 'Estado:</strong>')
        self.assertContains(response, 'Datos detectados desde el contrato. Revísalos antes de continuar.')

    def test_simulador_no_muestra_panel_tecnico_por_monto_mayor_al_pendiente(self):
        solicitud = self._crear_solicitud(
            self.usuario,
            valor_total='5000000',
            valor_pendiente='2000000',
            monto='3000000',
            plazo=12,
        )
        self.client.force_login(self.usuario)
        self._cargar_documentos_obligatorios(solicitud)

        response = self.client.get(f'/simular/?solicitud_id={solicitud.id}', HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Información pendiente')
        self.assertNotContains(response, 'Revisa tu capacidad contractual')

    def test_simulador_no_muestra_panel_tecnico_por_contrato_vencido(self):
        solicitud = self._crear_solicitud(
            self.usuario,
            valor_total='5000000',
            valor_pendiente='3000000',
            monto='2000000',
            plazo=10,
            fecha_fin=timezone.localdate() - timedelta(days=1),
        )
        self.client.force_login(self.usuario)
        self._cargar_documentos_obligatorios(solicitud)

        response = self.client.get(f'/simular/?solicitud_id={solicitud.id}', HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Información pendiente')
        self.assertNotContains(response, 'Revisa tu capacidad contractual')

    def test_usuario_no_autenticado_no_accede_a_bandeja_staff(self):
        response = self.client.get('/gestion/prestadores/', HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 302)
        self.assertIn('/auth/login/', response['Location'])

    def test_usuario_autenticado_no_staff_no_accede_a_bandeja(self):
        self.client.force_login(self.usuario)

        response = self.client.get('/gestion/prestadores/', HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 403)

    def test_staff_accede_a_bandeja_y_ve_solicitud(self):
        solicitud = self._crear_solicitud(self.usuario)
        RevisionManualPrestador.objects.create(
            solicitud=solicitud,
            motivo=RevisionManualPrestador.Motivo.OTRA_REVISION_CONTROLADA,
        )
        self.client.force_login(self.staff)

        response = self.client.get('/gestion/prestadores/', HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'#{solicitud.id}')
        self.assertContains(response, 'P.')
        self.assertContains(response, solicitud.empresa.nombre)
        self.assertContains(response, 'Ver evaluacion')

    def test_staff_accede_al_detalle(self):
        solicitud = self._crear_solicitud(self.usuario)
        self.client.force_login(self.staff)

        response = self.client.get(f'/gestion/prestadores/{solicitud.id}/', HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Datos basicos sanitizados')
        self.assertContains(response, 'Capacidad contractual y financiera')
        self.assertContains(response, 'Ultima predecision auditada')
        self.assertContains(response, 'Revisiones manuales')
        self.assertNotContains(response, solicitud.numero_documento)

    def test_staff_puede_ver_documentos_cargados(self):
        solicitud = self._crear_solicitud(self.usuario)
        documento = ContractorApplicationDocument.objects.create(
            solicitud=solicitud,
            tipo_documento=ContractorApplicationDocument.TipoDocumento.CONTRATO,
            archivo=SimpleUploadedFile('contrato.pdf', b'%PDF-1.4 contrato', content_type='application/pdf'),
            uploaded_by=self.usuario,
        )
        self.client.force_login(self.staff)

        detalle = self.client.get(f'/gestion/prestadores/{solicitud.id}/', HTTP_HOST=self.host)
        descarga = self.client.get(
            f'/gestion/prestadores/documentos/{documento.id}/descargar/',
            HTTP_HOST=self.host,
        )

        self.assertEqual(detalle.status_code, 200)
        self.assertContains(detalle, 'Abrir documento')
        self.assertEqual(descarga.status_code, 200)

    def test_staff_puede_iniciar_revision_sin_crear_credito(self):
        solicitud = self._crear_solicitud(self.usuario)
        revision = RevisionManualPrestador.objects.create(
            solicitud=solicitud,
            motivo=RevisionManualPrestador.Motivo.OTRA_REVISION_CONTROLADA,
        )
        self.client.force_login(self.staff)
        creditos_antes = Credito.objects.count()
        creditos_libranza_antes = CreditoLibranza.objects.count()

        response = self.client.post(
            f'/gestion/prestadores/revisiones/{revision.id}/accion/',
            {'accion': 'INICIAR'},
            HTTP_HOST=self.host,
        )

        revision.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(revision.estado, RevisionManualPrestador.Estado.EN_ANALISIS)
        self.assertEqual(Credito.objects.count(), creditos_antes)
        self.assertEqual(CreditoLibranza.objects.count(), creditos_libranza_antes)

    def test_usuario_normal_no_puede_operar_revision(self):
        solicitud = self._crear_solicitud(self.usuario)
        revision = RevisionManualPrestador.objects.create(
            solicitud=solicitud,
            motivo=RevisionManualPrestador.Motivo.OTRA_REVISION_CONTROLADA,
        )
        self.client.force_login(self.usuario)

        response = self.client.post(
            f'/gestion/prestadores/revisiones/{revision.id}/accion/',
            {'accion': 'INICIAR'},
            HTTP_HOST=self.host,
        )

        revision.refresh_from_db()
        self.assertEqual(response.status_code, 403)
        self.assertEqual(revision.estado, RevisionManualPrestador.Estado.ABIERTA)

    def test_predecision_no_evaluable_si_faltan_datos_criticos(self):
        solicitud = self._crear_solicitud(
            self.usuario,
            valor_total='12000000',
            valor_pendiente=None,
            monto=None,
            plazo=None,
        )

        resultado = evaluar_predecision_prestador(solicitud, documentos_completos=True)

        self.assertEqual(resultado.resultado, RESULTADO_NO_EVALUABLE)
        self.assertIsNone(resultado.puntaje_informativo)
        self.assertTrue(resultado.datos_faltantes)

    def test_predecision_requiere_revision_si_documentos_incompletos(self):
        solicitud = self._crear_solicitud(
            self.usuario,
            valor_total='12000000',
            valor_pendiente='8000000',
            monto='3000000',
            plazo=12,
        )

        resultado = evaluar_predecision_prestador(solicitud, documentos_completos=False)

        self.assertEqual(resultado.resultado, RESULTADO_REQUIERE_REVISION)
        self.assertIn('Faltan documentos obligatorios para completar la evaluacion.', resultado.alertas)

    def test_predecision_requiere_revision_si_contrato_vencido(self):
        solicitud = self._crear_solicitud(
            self.usuario,
            valor_total='12000000',
            valor_pendiente='8000000',
            monto='3000000',
            plazo=12,
            fecha_fin=timezone.localdate() - timedelta(days=1),
        )

        resultado = evaluar_predecision_prestador(solicitud, documentos_completos=True)

        self.assertEqual(resultado.resultado, RESULTADO_REQUIERE_REVISION)
        self.assertIn('El contrato registrado se encuentra vencido.', resultado.alertas)

    def test_predecision_requiere_revision_si_monto_supera_valor_pendiente(self):
        solicitud = self._crear_solicitud(
            self.usuario,
            valor_total='12000000',
            valor_pendiente='2000000',
            monto='3000000',
            plazo=12,
        )

        resultado = evaluar_predecision_prestador(solicitud, documentos_completos=True)

        self.assertEqual(resultado.resultado, RESULTADO_REQUIERE_REVISION)
        self.assertIn('El monto solicitado supera el valor pendiente por cobrar del contrato.', resultado.alertas)

    def test_predecision_preaprobable_si_datos_y_documentos_completos(self):
        solicitud = self._crear_solicitud(
            self.usuario,
            valor_total='12000000',
            valor_pendiente='8000000',
            monto='3000000',
            plazo=12,
        )

        resultado = evaluar_predecision_prestador(solicitud, documentos_completos=True)

        self.assertEqual(resultado.resultado, RESULTADO_PREAPROBABLE)
        self.assertEqual(resultado.alertas, [])
        self.assertEqual(resultado.datos_faltantes, [])
        self.assertIsNotNone(resultado.puntaje_informativo)

    def test_detalle_staff_muestra_espacio_de_predecision_formal(self):
        solicitud = self._crear_solicitud(
            self.usuario,
            valor_total='12000000',
            valor_pendiente='8000000',
            monto='3000000',
            plazo=12,
        )
        self.client.force_login(self.usuario)
        self._cargar_documentos_obligatorios(solicitud)
        self.client.force_login(self.staff)

        response = self.client.get(f'/gestion/prestadores/{solicitud.id}/', HTTP_HOST=self.host)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Ultima predecision auditada')
        self.assertContains(response, 'No constituye aprobacion, originacion ni desembolso.')
        self.assertNotContains(response, 'Puntaje informativo')

    def test_predecision_no_crea_creditos_ni_cambia_estado(self):
        solicitud = self._crear_solicitud(
            self.usuario,
            valor_total='12000000',
            valor_pendiente='8000000',
            monto='3000000',
            plazo=12,
        )
        estado_inicial = solicitud.estado
        creditos_antes = Credito.objects.count()
        creditos_libranza_antes = CreditoLibranza.objects.count()

        evaluar_predecision_prestador(solicitud, documentos_completos=True)

        solicitud.refresh_from_db()
        self.assertEqual(solicitud.estado, estado_inicial)
        self.assertEqual(Credito.objects.count(), creditos_antes)
        self.assertEqual(CreditoLibranza.objects.count(), creditos_libranza_antes)

    def _payload_calendario_uat(self, *, adenda='', solicitud=None, archivo=None):
        from contractors.tests.contrato_uat_fixture import pdf_uat_calendario
        from contractors.services.politica_financiera_prestador import VERSION, PARAMETROS
        self.client.force_login(self.usuario)
        for campo, valor in PARAMETROS.items():
            setattr(self.configuracion_simulador, campo, valor)
        self.configuracion_simulador.version = VERSION
        self.configuracion_simulador.save()
        archivo = archivo or pdf_uat_calendario(adenda=adenda)
        contenido = archivo.read()
        analisis = self._analizar_contrato_transitorio(contenido)
        self.assertEqual(analisis.status_code, 200)
        self.assertTrue(analisis.json()['success'])
        payload = self._payload_solicitud()
        payload.update({campo: evidencia['valor'] for campo, evidencia in
                        analisis.json()['campos_extraidos'].items()
                        if evidencia['editable'] and evidencia['encontrado']})
        # A synthetic participant explicitly declares these; they are not inferred from dates.
        payload.update(valor_pagado_contrato='0', valor_pendiente_cobrar='84000000',
                       contrato_actual=SimpleUploadedFile('contrato.pdf', contenido,
                                                         content_type='application/pdf'))
        if solicitud:
            payload['solicitud_id'] = solicitud.pk
        else:
            payload.update(
                sesion_documental_id=str(sesion_finalizada(self.usuario, 'PRESTADORES').pk),
                certificado_bancario=SimpleUploadedFile('banco.pdf', pdf_sintetico(),
                                                        content_type='application/pdf'))
        return payload

    @patch('django.utils.timezone.localdate')
    def test_calendario_uat_sin_adenda_bloquea_y_reabre_documentos(self, fecha):
        from datetime import date
        fecha.return_value = date(2026, 10, 11)
        response = self.client.post('/solicitar/', self._payload_calendario_uat(), HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 302)
        solicitud = ContractorApplication.objects.get()
        response = self.client.get(response['Location'], HTTP_HOST=self.host)
        self.assertContains(response, 'Falta una regla precisa de fecha de pago contractual.')
        self.assertContains(response, 'adenda')
        self.assertNotContains(response, 'id="simulator-form"')
        response = self.client.get(f'/solicitar/?solicitud_id={solicitud.pk}&revisar_contrato=1', HTTP_HOST=self.host)
        self.assertEqual(response.context['paso_activo'], 2)
        self.assertContains(response, 'value="2026-07-01"')
        self.assertContains(response, 'value="2027-06-30"')
        response = self.client.post('/simular/calcular/', {'solicitud_id': solicitud.pk,
            'monto': '1000000', 'plazo_meses': 8}, content_type='application/json', HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Credito.objects.exists())
        self.assertFalse(solicitud.auditorias_predecision.exists())

    @patch('django.utils.timezone.localdate')
    def test_calendario_uat_adenda_reanalizada_y_persistida_habilita_simulacion(self, fecha):
        from datetime import date
        fecha.return_value = date(2026, 10, 11)
        self.client.post('/solicitar/', self._payload_calendario_uat(), HTTP_HOST=self.host)
        solicitud = ContractorApplication.objects.get()
        hash_anterior = solicitud.metadata_analisis_contractual['archivo_hash_sha256']
        payload = self._payload_calendario_uat(solicitud=solicitud, adenda=(
            '\nADENDA SINTETICA: Cada pago se realiza dentro de los primeros cinco (5) '
            'dias habiles del mes siguiente al periodo causado.'))
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 302, response.context and response.context['form'].errors)
        solicitud.refresh_from_db()
        self.assertEqual(ContractorApplication.objects.count(), 1)
        self.assertNotEqual(solicitud.metadata_analisis_contractual['archivo_hash_sha256'], hash_anterior)
        self.assertIn('primeros cinco', solicitud.evidencia_forma_pago)
        response = self.client.get(response['Location'], HTTP_HOST=self.host)
        self.assertTrue(response.context['puede_registrar'])
        self.assertContains(response, 'id="simulator-form"')
        for plazo, estado in ((8, 200), (9, 400)):
            response = self.client.post('/simular/calcular/', {'solicitud_id': solicitud.pk,
                'monto': '1000000', 'plazo_meses': plazo}, content_type='application/json', HTTP_HOST=self.host)
            self.assertEqual(response.status_code, estado, response.content)
        fecha.return_value = date(2027, 5, 1)
        response = self.client.post('/simular/calcular/', {'solicitud_id': solicitud.pk,
            'monto': '1000000', 'plazo_meses': 8}, content_type='application/json', HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Credito.objects.exists())
        self.assertFalse(solicitud.auditorias_predecision.exists())

    def test_calendario_uat_fecha_invertida_conserva_error_y_correccion_manual(self):
        payload = self._payload_calendario_uat()
        payload['fecha_fin_contrato'] = '2026-06-30'
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 200)
        self.assertIn('fecha_fin_contrato', response.context['form'].errors)
        self.assertFalse(ContractorApplication.objects.exists())
        payload['fecha_fin_contrato'] = '2027-06-30'
        payload['contrato_actual'].seek(0)
        payload['certificado_bancario'].seek(0)
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 302, response.context and response.context['form'].errors)
        self.assertEqual(ContractorApplication.objects.get().fecha_fin_contrato.isoformat(), '2027-06-30')

    def test_calendario_uat_correccion_manual_exige_confirmacion_y_no_se_sobrescribe(self):
        payload = self._payload_calendario_uat()
        payload['valor_mensual_contractual'] = '6500000'
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Revisa las diferencias')
        token = response.context['form']['reconciliacion_token'].value()
        payload.update(confirma_discrepancias='on', reconciliacion_token=token)
        payload['contrato_actual'].seek(0)
        payload['certificado_bancario'].seek(0)
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 302, response.context and response.context['form'].errors)
        solicitud = ContractorApplication.objects.get()
        self.assertEqual(solicitud.valor_mensual_contractual, Decimal('6500000'))
        self.assertTrue(solicitud.metadata_analisis_contractual['reconciliacion']['confirmada'])

    @patch('django.utils.timezone.localdate')
    def test_calendario_v2_reanalizado_persiste_dia_fijo_hasta_simulacion(self, fecha):
        from datetime import date
        from contractors.tests.contrato_uat_fixture import pdf_uat_calendario_v2
        from contractors.services.horizonte_simulacion import horizonte_para_solicitud
        from gestion_creditos.services.horizonte_contractual import extraer_regla_pago
        fecha.return_value = date(2026, 10, 12)
        self.client.post('/solicitar/', self._payload_calendario_uat(), HTTP_HOST=self.host)
        solicitud = ContractorApplication.objects.get()
        hash_previo = solicitud.metadata_analisis_contractual['archivo_hash_sha256']
        payload = self._payload_calendario_uat(solicitud=solicitud, archivo=pdf_uat_calendario_v2())
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 302, response.context and response.context['form'].errors)
        solicitud.refresh_from_db()
        self.assertEqual(ContractorApplication.objects.count(), 1)
        self.assertEqual(solicitud.documentos.count(), 4)
        self.assertNotEqual(solicitud.metadata_analisis_contractual['archivo_hash_sha256'], hash_previo)
        self.assertEqual(solicitud.valor_mensual_contractual, Decimal('7000000'))
        self.assertEqual(extraer_regla_pago(solicitud.evidencia_forma_pago), ('DIA_MES_SIGUIENTE', 5))
        self.assertEqual(solicitud.evidencia_forma_pago,
                         solicitud.metadata_analisis_contractual['forma_pago_contractual']['evidencia'])
        h = horizonte_para_solicitud(solicitud, self.configuracion_simulador)
        self.assertTrue(h.disponible, h.motivo)
        self.assertEqual(h.flujos[0].fecha_pago, date(2026, 8, 5))
        self.assertEqual(h.fecha_ultimo_flujo_contractual, date(2027, 7, 5))
        self.assertContains(self.client.get(response['Location'], HTTP_HOST=self.host), 'id="simulator-form"')
        for plazo, estado in ((8, 200), (9, 400)):
            response = self.client.post('/simular/calcular/', {'solicitud_id': solicitud.pk,
                'monto': '1000000', 'plazo_meses': plazo}, content_type='application/json', HTTP_HOST=self.host)
            self.assertEqual(response.status_code, estado)
        self.assertFalse(Credito.objects.exists())
        self.assertFalse(solicitud.auditorias_predecision.exists())

    def test_calendario_v2_conserva_honorarios_manuales_confirmados_y_evidencia(self):
        from contractors.tests.contrato_uat_fixture import pdf_uat_calendario_v2
        from gestion_creditos.services.horizonte_contractual import extraer_regla_pago
        payload = self._payload_calendario_uat(archivo=pdf_uat_calendario_v2())
        payload['valor_mensual_contractual'] = '6500000'
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(ContractorApplication.objects.exists())
        payload.update(confirma_discrepancias='on',
                       reconciliacion_token=response.context['form']['reconciliacion_token'].value())
        payload['contrato_actual'].seek(0)
        payload['certificado_bancario'].seek(0)
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 302)
        solicitud = ContractorApplication.objects.get()
        self.assertEqual(solicitud.valor_mensual_contractual, Decimal('6500000'))
        self.assertTrue(solicitud.metadata_analisis_contractual['reconciliacion']['confirmada'])
        self.assertEqual(extraer_regla_pago(solicitud.evidencia_forma_pago), ('DIA_MES_SIGUIENTE', 5))

    def _payload_solicitud(self):
        return {
            'consentimiento_centrales': crear_confirmacion_consentimiento(self.usuario),
            'escenario_credito': ContractorApplication.EscenarioCredito.NUEVO_CREDITO,
            'tipo_documento': ContractorApplication.TipoDocumento.CEDULA_CIUDADANIA,
            'numero_documento': '123456789',
            'nombres': 'Ana Maria',
            'apellidos': 'Perez Gomez',
            'celular': '3001234567',
            'correo': 'ana@example.com',
            'direccion': 'Calle 1 # 2-3',
            'cargo': 'Consultora',
            'tipo_contrato': ContractorApplication.TipoContrato.PRESTACION_SERVICIOS,
            'empresa': self.empresa.id,
            'fecha_inicio_contrato': '2026-01-01',
            'fecha_fin_contrato': '2026-12-31',
            'valor_total_contrato': '12000000',
            'valor_pagado_contrato': '4000000',
            'valor_pendiente_cobrar': '8000000',
            'forma_pago': ContractorApplication.FormaPago.MENSUAL,
            'valor_mensual_contractual': '1000000',
            'observaciones_contrato': 'Contrato confirmado por el prestador.',
            'acepta_terminos': 'on',
            'acepta_politica_privacidad': 'on',
            'autoriza_analisis_contractual_asistido': 'on',
            'autoriza_consulta_centrales': 'on',
        }

    def _payload_contrato_uat(self):
        from contractors.tests.contrato_uat_fixture import pdf_uat
        self.empresa.nombre = 'PRUEBAS DATAIN'
        self.empresa.nit = '999888777'
        self.empresa.save(update_fields=['nombre', 'nit'])
        self.client.force_login(self.usuario)
        archivo = pdf_uat()
        contenido = archivo.read()
        archivo.seek(0)
        respuesta = self.client.post('/contrato/analizar/', {
            'numero_documento':'1006442329', 'autoriza_analisis_contractual_asistido':'1',
            'contrato_actual':archivo,
        }, HTTP_HOST=self.host)
        self.assertEqual(respuesta.status_code, 200)
        resultado = respuesta.json()
        payload = self._payload_solicitud()
        payload.update(numero_documento='1006442329', nombres='CARLOS DANIEL', apellidos='ORTIZ ANGEL')
        payload.update({campo:e['valor'] for campo,e in resultado['campos_extraidos'].items() if e['editable'] and e['encontrado']})
        payload.update({
            'sesion_documental_id': str(sesion_finalizada(self.usuario, 'PRESTADORES').pk),
            'certificado_bancario': SimpleUploadedFile('banco.pdf', pdf_sintetico(), content_type='application/pdf'),
            'contrato_actual': SimpleUploadedFile('contrato.pdf', contenido, content_type='application/pdf'),
        })
        return payload

    def test_reintento_pago_cero_no_confirma_saldo_anterior(self):
        payload = self._payload_calendario_uat(adenda='\nValor pagado: $0.')
        payload.update(valor_pagado_contrato='41600000', valor_pendiente_cobrar='42400000')

        def enviar():
            for campo in ('contrato_actual', 'certificado_bancario'):
                payload[campo].seek(0)
            return self.client.post('/solicitar/', payload, HTTP_HOST=self.host)

        def estados(form):
            return {fila['campo']: fila['estado'] for fila in form.reconciliacion}

        uno = enviar()
        self.assertEqual(uno.status_code, 200)
        form = uno.context['form']
        self.assertEqual(estados(form)['valor_pagado_contrato'], 'DIFERENCIA_TEMPORAL')
        payload.update(valor_pagado_contrato='0', confirma_discrepancias='on',
                       reconciliacion_token=form['reconciliacion_token'].value())
        dos = enviar()
        self.assertEqual(dos.status_code, 200)
        form = dos.context['form']
        self.assertEqual(estados(form)['valor_pagado_contrato'], 'COINCIDE')
        self.assertEqual(estados(form)['valor_pendiente_cobrar'], 'DIFIERE')
        self.assertFalse(ContractorApplication.objects.exists())
        payload.update(valor_pendiente_cobrar='84000000', confirma_discrepancias='', reconciliacion_token='')
        tres = enviar()
        self.assertEqual(tres.status_code, 302, tres.context and tres.context['form'].errors)
        solicitud = ContractorApplication.objects.get()
        self.assertEqual(solicitud.valor_pagado_contrato, 0)
        self.assertEqual(solicitud.valor_pendiente_cobrar, solicitud.valor_total_contrato)
        self.assertFalse(solicitud.metadata_analisis_contractual['reconciliacion']['confirmada'])

    def test_uat_datos_extraidos_y_derivados_continuan_a_simulador(self):
        payload = self._payload_contrato_uat()
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 302)
        self.assertIn('/simular/', response['Location'])
        solicitud = ContractorApplication.objects.get()
        self.assertEqual(solicitud.valor_total_contrato, Decimal('124800000'))
        self.assertEqual(solicitud.valor_pagado_contrato, Decimal('0'))
        self.assertEqual(solicitud.valor_pendiente_cobrar, Decimal('124800000'))
        self.assertEqual(solicitud.valor_mensual_contractual, Decimal('10400000'))
        self.assertEqual(solicitud.duracion_contrato_meses, 12)
        self.assertEqual(solicitud.forma_pago, 'MENSUAL')
        self.assertFalse(Credito.objects.exists())

    def test_uat_periodicidad_desconocida_y_pago_actual_conservan_evidencia_historica(self):
        payload = self._payload_contrato_uat()
        payload.update(forma_pago='NO_IDENTIFICADA', valor_pagado_contrato='20800000')
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 200)
        form = response.context['form']
        self.assertEqual(form.cleaned_data['valor_pendiente_cobrar'], Decimal('104000000'))
        self.assertEqual(form.cleaned_data['forma_pago'], 'MENSUAL')
        self.assertContains(response, 'Pagado al corte del documento')
        payload.update(reconciliacion_token=form['reconciliacion_token'].value(), confirma_discrepancias='on')
        for nombre in ('contrato_actual', 'certificado_bancario'):
            payload[nombre].seek(0)
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 302)
        solicitud = ContractorApplication.objects.get()
        self.assertEqual(solicitud.valor_pagado_contrato, Decimal('20800000'))
        self.assertEqual(solicitud.valor_pendiente_cobrar, Decimal('104000000'))
        self.assertEqual(solicitud.metadata_analisis_contractual['datos_sugeridos']['valor_pagado_estimado'], '0')
        self.assertEqual(solicitud.forma_pago, 'MENSUAL')

    def test_otra_solicitud_en_evaluacion_bloquea_nuevo_avance_y_conserva_historia(self):
        solicitud = self._crear_solicitud(self.usuario)
        anterior = self._crear_solicitud(self.usuario)
        anterior.estado_analisis_contractual = 'COMPLETADO'
        anterior.save()
        self.client.force_login(self.usuario)
        self._cargar_documentos_obligatorios(anterior)
        solicitud.estado = 'EVALUACION_PENDIENTE'
        solicitud.save()
        documento = anterior.documentos.get(tipo_documento='CONTRATO')
        archivo_anterior = documento.archivo.name
        self.assertRedirects(self.client.get('/solicitar/', HTTP_HOST=self.host), '/mi-credito/', fetch_redirect_response=False)
        self.assertEqual(self.client.get(f'/solicitud/{anterior.pk}/documentos/', HTTP_HOST=self.host).status_code, 200)
        response = self.client.post('/solicitar/', {'solicitud_id': anterior.pk}, HTTP_HOST=self.host)
        self.assertRedirects(response, '/mi-credito/', fetch_redirect_response=False)
        response = self._cargar_documento(anterior, 'CONTRATO', 'reemplazo.pdf')
        self.assertRedirects(response, '/mi-credito/', fetch_redirect_response=False)
        documento.refresh_from_db()
        self.assertEqual(documento.archivo.name, archivo_anterior)
        response = self.client.post('/simular/', {'solicitud_id':anterior.pk, 'monto':'1000000', 'plazo_meses':3}, HTTP_HOST=self.host)
        self.assertRedirects(response, '/mi-credito/', fetch_redirect_response=False)
        anterior.refresh_from_db()
        self.assertIsNone(anterior.simulada_en)
        self.assertEqual(ContractorApplication.objects.count(), 2)
        self.assertFalse(Credito.objects.exists())

    def test_cedula_guardada_y_solicitudes_anteriores_colapsadas(self):
        solicitud = self._crear_solicitud(self.usuario)
        self._cargar_documentos_obligatorios(solicitud)
        self.client.force_login(self.usuario)
        response = self.client.get(f'/solicitar/?solicitud_id={solicitud.pk}', HTTP_HOST=self.host)
        self.assertContains(response, 'Cédula guardada')
        self.assertContains(response, '<summary>Volver a capturar</summary>')
        self._crear_solicitud(self.usuario)
        response = self.client.get('/mi-credito/', HTTP_HOST=self.host)
        self.assertContains(response, '<details class="cp-surface cp-history"')
        self.assertContains(response, 'Validación con contratante')
        self.assertNotContains(response, 'Contrato pendiente de confirmación')

    def test_solicitud_no_aprobada_no_bloquea_otro_proceso(self):
        solicitud = self._crear_solicitud(self.usuario)
        solicitud.estado = 'NO_APROBADO'
        solicitud.save()
        self.client.force_login(self.usuario)
        response = self.client.get('/solicitar/', HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ContractorApplication.objects.count(), 1)

    def test_uat_error_relacion_conserva_manual_reconciliacion_y_captura(self):
        payload = self._payload_contrato_uat()
        payload['valor_pagado_contrato'] = '1'
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(ContractorApplication.objects.exists())
        self.assertTrue(response.context['form'].errors)
        self.assertEqual(response.context['form'].data['valor_pagado_contrato'], '1')
        diferencias = response.context['form'].reconciliacion
        self.assertTrue(any(f['campo'] == 'valor_pagado_contrato' and f['estado'] == 'DIFERENCIA_TEMPORAL' for f in diferencias))
        from gestion_creditos.models import SesionCapturaDocumental
        self.assertEqual(SesionCapturaDocumental.objects.get(pk=payload['sesion_documental_id']).estado, 'FINALIZADA')
        self.assertTrue(any(isinstance(v, dict) and 'archivo_hash_sha256' in v for v in self.client.session.values()))

    @patch('contractors.services.analisis_contractual_seguro.analizar_contrato_con_openai')
    def test_discrepancia_exige_confirmacion_y_reanalisis_no_sobrescribe(self, analizar):
        analizar.return_value = ResultadoAnalisisContrato(
            fuente='openai', nombres='Maria', documento_contratista='123456789',
            valor_total_contrato=Decimal('11000000'))
        self.client.force_login(self.usuario)
        payload = self._payload_solicitud_con_documentos()
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(ContractorApplication.objects.exists())
        self.assertContains(response, 'Revisa las diferencias')
        self.assertContains(response, 'Tu formulario: Ana Maria')
        self.assertContains(response, 'Documento: Maria')
        self.assertEqual(response.context['paso_activo'], 4)
        token = response.context['form']['reconciliacion_token'].value()
        sesion_id = payload['sesion_documental_id']
        payload = self._payload_solicitud_con_documentos()
        payload.update(sesion_documental_id=sesion_id, reconciliacion_token=token, confirma_discrepancias='on')
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 302)
        solicitud = ContractorApplication.objects.get()
        self.assertEqual(solicitud.nombres, 'Ana Maria')
        self.assertEqual(solicitud.valor_total_contrato, Decimal('12000000'))
        self.assertTrue(solicitud.metadata_analisis_contractual['reconciliacion']['confirmada'])
        self.assertFalse(Credito.objects.exists())

    def test_validacion_personal_backend_preserva_captura_y_analisis(self):
        self.client.force_login(self.usuario)
        payload = self._payload_solicitud_con_documentos()
        payload['nombres'] = 'Ana123'
        response = self.client.post('/solicitar/', payload, HTTP_HOST=self.host)
        self.assertEqual(response.status_code, 200)
        self.assertIn('nombres', response.context['form'].errors)
        self.assertFalse(ContractorApplication.objects.exists())
        from gestion_creditos.models import SesionCapturaDocumental
        self.assertEqual(SesionCapturaDocumental.objects.get(pk=payload['sesion_documental_id']).estado, 'FINALIZADA')
        self.assertTrue(any(isinstance(v, dict) and 'archivo_hash_sha256' in v for v in self.client.session.values()))

    def _payload_solicitud_con_documentos(self, solicitud=None):
        contenido_contrato = b'%PDF-1.4 contrato'
        self._analizar_contrato_transitorio(contenido_contrato)
        payload = self._payload_solicitud()
        payload.update({
            'sesion_documental_id': str(sesion_finalizada(self.usuario, 'PRESTADORES', solicitud).pk),
            'certificado_bancario': SimpleUploadedFile('certificado.pdf', pdf_sintetico(), content_type='application/pdf'),
            'contrato_actual': SimpleUploadedFile('contrato.pdf', contenido_contrato, content_type='application/pdf'),
        })
        return payload

    def _analizar_contrato_transitorio(self, contenido, numero_documento='123456789'):
        return self.client.post(
            '/contrato/analizar/',
            {
                'numero_documento': numero_documento,
                'autoriza_analisis_contractual_asistido': '1',
                'contrato_actual': SimpleUploadedFile(
                    'contrato.pdf',
                    contenido,
                    content_type='application/pdf',
                ),
            },
            HTTP_HOST=self.host,
        )

    def _crear_solicitud(
        self,
        usuario,
        empresa=None,
        documento='123456789',
        valor_total=None,
        valor_pendiente=None,
        monto='3000000',
        plazo=12,
        fecha_fin=None,
    ):
        return ContractorApplication.objects.create(
            usuario=usuario,
            empresa=empresa or self.empresa,
            escenario_credito=ContractorApplication.EscenarioCredito.NUEVO_CREDITO,
            tipo_documento=ContractorApplication.TipoDocumento.CEDULA_CIUDADANIA,
            numero_documento=documento,
            nombres='Ana Maria',
            apellidos='Perez Gomez',
            celular='3001234567',
            correo='ana@example.com',
            direccion='Calle 1 # 2-3',
            cargo='Consultora',
            fecha_inicio_contrato=timezone.localdate(),
            fecha_fin_contrato=fecha_fin or (timezone.localdate() + timedelta(days=180)),
            valor_total_contrato=valor_total,
            valor_pendiente_cobrar=valor_pendiente,
            forma_pago=ContractorApplication.FormaPago.MENSUAL,
            frecuencia_pago='Mensual',
            valor_mensual_contractual=Decimal('1000000'),
            monto_solicitado=monto,
            plazo_meses=plazo,
        )

    def _cargar_documento(self, solicitud, tipo_documento, nombre, contenido=b'%PDF-1.4 documento'):
        if tipo_documento == 'CERTIFICADO_BANCARIO' and contenido == b'%PDF-1.4 documento':
            contenido = pdf_sintetico()
        return self.client.post(
            f'/solicitud/{solicitud.id}/documentos/',
            {
                'tipo_documento': tipo_documento,
                'archivo': SimpleUploadedFile(nombre, contenido),
            },
            HTTP_HOST=self.host,
        )

    def _cargar_documentos_obligatorios(self, solicitud):
        from django.db import transaction
        from gestion_creditos.services import captura_documental as captura
        from contractors.services.solicitud import guardar_documento_prestador
        sesion = sesion_finalizada(solicitud.usuario, 'PRESTADORES', solicitud)
        with transaction.atomic():
            _, lados = captura.obtener_documentos_finalizados(
                sesion_id=sesion.pk, actor=solicitud.usuario, producto='PRESTADORES', solicitud_id=solicitud.pk)
            archivos = captura.archivos_para_formulario(lados, {'FRONTAL': 'CEDULA_FRONTAL', 'TRASERA': 'CEDULA_TRASERA'})
            for tipo, archivo in archivos.items():
                guardar_documento_prestador(solicitud=solicitud, tipo_documento=tipo,
                    archivo=archivo, usuario=solicitud.usuario, invalidar_evaluacion=False)
            captura.consumir_documentos(sesion=sesion, actor=solicitud.usuario, solicitud=solicitud)
        self._cargar_documento(solicitud, ContractorApplicationDocument.TipoDocumento.CONTRATO, 'contrato.pdf')
        self._cargar_documento(solicitud, ContractorApplicationDocument.TipoDocumento.CERTIFICADO_BANCARIO, 'certificado.pdf')

    def _preparar_solicitud_analisis(self, usuario, *, autorizado=True):
        solicitud = self._crear_solicitud(self.usuario if usuario is None else usuario)
        solicitud.autoriza_analisis_contractual_asistido = autorizado
        solicitud.save(update_fields=['autoriza_analisis_contractual_asistido'])
        ContractorApplicationDocument.objects.create(
            solicitud=solicitud,
            tipo_documento=ContractorApplicationDocument.TipoDocumento.CONTRATO,
            archivo=SimpleUploadedFile(
                'contrato.pdf',
                b'%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF',
                content_type='application/pdf',
            ),
            uploaded_by=usuario,
        )
        return solicitud

import os
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from unittest import skipUnless
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.conf import settings
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from contractors.models import AprobacionPagadorPrestador, EnsayoFirmaMutuoV2, EvidenciaDesembolsoMutuoV2, ExpedienteMutuoV2
from contractors.services.aprobacion_interna import aprobar_para_originar, crear_o_reutilizar_aprobacion_interna
from contractors.services.aprobacion_pagador import CONFIRMACIONES_REQUERIDAS, decidir_aprobacion_pagador_prestador
from contractors.services.custodia_mutuo_v2 import (
    ArchivosComposicionMutuo, DatosCotejadosMutuo, comparar_calendario_mutuo,
    conciliar_desembolso_mutuo, contrato_firma_mutuo, preparar_expediente_mutuo_v2,
)
from contractors.services.formalizacion import (
    enviar_formalizacion_prestador_a_firma, preparar_formalizacion_credito_prestador,
    registrar_resultado_validacion_identidad_prestador,
)
from contractors.services.formalizacion_mutuo_local import (
    CallbackFirmaSimulado, ReferenciaFirmaSimulada, confirmar_abono_mutuo_simulado,
    preparar_transferencia_mutuo_simulada, recibir_callback_mutuo_simulado, registrar_envio_mutuo_simulado,
    registrar_nueva_aceptacion_mutuo_simulada,
)
from contractors.services.mutuo_pdf_directo import MARCA, _lector
from contractors.services.mutuo_revision_texto import VERSION_REVISION
from contractors.services.originacion import originar_credito_prestador_desde_gate
from contractors.services.postfirma import confirmar_desembolso_credito_prestador
from contractors.tests.test_pipeline_financiero_e2e import FixturePipelineFinanciero
from gestion_creditos.models import Credito, HistorialEstado, Pagare
from gestion_creditos.services.zapsign_client import ZapSignClient
from integrations.tests.test_datacredito_snapshot_v2 import CONFIGURACION_DATACREDITO_PRUEBA
from usuarios.models import PerfilPagador


class FixtureCustodiaMutuo(FixturePipelineFinanciero):
    ingreso_automatico = False

    def setUp(self):
        cola = patch('gestion_creditos.tasks.procesar_ocr_documental_task.apply_async')
        cola.start()
        self.addCleanup(cola.stop)
        super().setUp()
        gate = self.aprobacion_para_mutuo()
        pagador = get_user_model().objects.create_user('pagador-mutuo-sintetico')
        PerfilPagador.objects.create(usuario=pagador, empresa=self.empresa)
        pagador.user_permissions.add(Permission.objects.get(content_type__app_label='contractors',
            codename='can_decide_contractor_payer_approval'))
        decidir_aprobacion_pagador_prestador(AprobacionPagadorPrestador.objects.get(aprobacion_interna=gate),
            actor=pagador, decision='APROBADO', confirmaciones={k: True for k in CONFIRMACIONES_REQUERIDAS})
        self.origen = originar_credito_prestador_desde_gate(gate, actor=self.staff).origen
        self.empresa.ciudad = 'Municipio pagador de ensayo'
        self.empresa.representante_legal = 'Representante de ensayo'
        self.empresa.save(update_fields=['ciudad', 'representante_legal'])
        ajuste = override_settings(PRESTADORES_MUTUO_V2_HOMOLOGACION=True,
                                   PRESTADORES_MUTUO_V2_CREDITOS_SINTETICOS=(self.origen.credito_id,),
                                   PRESTADORES_MUTUO_V2_BASE_SINTETICA=os.getenv('MUTUO_TEST_BASE', 'test_mutuo_firma02'))
        ajuste.enable()
        self.addCleanup(ajuste.disable)
        self.formal = preparar_formalizacion_credito_prestador(self.origen, actor=self.staff).formalizacion
        self.datos = DatosCotejadosMutuo(self.usuario.pk, 'Municipio de ensayo', 'CONT-ENSAYO-001',
                                        'Banco de ensayo', '0000007722')
        directorio = Path(os.environ['MUTUO_TEST_DIR_FUENTES'])
        self.activos = ArchivosComposicionMutuo(
            Path(os.environ['MUTUO_TEST_PDF_REFERENCIA']).read_bytes(),
            tuple((directorio / f).read_bytes() for f in ('Aptos.ttf', 'Aptos-Bold.ttf', 'Aptos-Display-Bold.ttf')),
        )

    def aprobacion_para_mutuo(self):
        gate, _ = crear_o_reutilizar_aprobacion_interna(self.evaluar(), actor=self.staff)
        return aprobar_para_originar(gate, actor=self.staff)

    def preparar(self, *, datos=None, actor=None, fecha=date(2027, 1, 14)):
        return preparar_expediente_mutuo_v2(self.formal, actor=actor or self.staff, datos=datos or self.datos,
                                          fecha_activacion_prevista=fecha, activos=self.activos)

    def _referencia(self, exp):
        return ReferenciaFirmaSimulada(str(exp.pk), 'sintetico-doc-mutuo', 'sintetico-firmante-mutuo',
                                       exp.sha256_pdf, 'liveness-document-match')

    def _firmado(self, exp, ref):
        from pypdf import PdfWriter

        with exp.pdf.open('rb') as original:
            writer = PdfWriter(clone_from=_lector(original.read()))
        writer.add_metadata({'/FirmaDeEnsayo': 'Transporte simulado, sin validez legal'})
        salida = BytesIO()
        writer.write(salida)
        return CallbackFirmaSimulado(ref, 'doc_signed', 'signed', 'signed', timezone.now(),
                                     'verificado', True, salida.getvalue())


@skipUnless(os.getenv('MUTUO_TEST_PDF_REFERENCIA') and os.getenv('MUTUO_TEST_DIR_FUENTES'),
            'Requiere maestro y fuentes de homologacion custodiados fuera de Git')
@override_settings(**CONFIGURACION_DATACREDITO_PRUEBA)
class CustodiaMutuoV2Test(FixtureCustodiaMutuo, TestCase):
    def test_pdf_integral_privado_idempotente_no_reemplaza_pagare(self):
        legado = Pagare.objects.filter(pk=self.formal.pagare_id)
        antes = list(legado.values())
        exp = self.preparar()
        self.assertEqual(self.preparar().pk, exp.pk)
        self.assertEqual(ExpedienteMutuoV2.objects.count(), 1)
        self.assertEqual(list(legado.values()), antes)
        with exp.pdf.open('rb') as f:
            pdf = _lector(f.read())
        self.assertTrue(all(MARCA in pagina.extract_text() for pagina in pdf.pages))
        texto = ' '.join(p.extract_text() for p in pdf.pages)
        self.assertIn('Davivienda ahorros ****9317', texto)
        self.assertIn('****7722', texto)
        self.assertNotIn('0000007722', texto)
        self.assertTrue(exp.manifest['recaudo_designado'])
        self.assertEqual(Decimal(exp.manifest['neto_previsto']), self.formal.credito.monto_aprobado)
        self.assertFalse(exp.manifest['aprobacion_contractual'])
        with self.assertRaises(ValueError):
            _ = exp.pdf.url
        with self.assertRaisesMessage(ValidationError, 'MUTUO_V2_REVISION_NO_SE_SOBRESCRIBE'):
            self.preparar(fecha=date(2027, 1, 15))

    def test_rechaza_entorno_titular_datos_faltantes_y_pagador_no_vigente(self):
        with override_settings(PRESTADORES_MUTUO_V2_HOMOLOGACION=False), self.assertRaises(PermissionDenied):
            self.preparar()
        with self.assertRaises(PermissionDenied):
            self.preparar(actor=self.usuario)
        for datos in (replace(self.datos, titular_id=self.staff.pk), replace(self.datos, numero_contrato=''),
                      replace(self.datos, municipio=''), replace(self.datos, cuenta_desembolso='')):
            with self.subTest(datos=datos), self.assertRaises(ValidationError):
                self.preparar(datos=datos)
        with patch('contractors.services.formalizacion.validar_aprobacion_pagador_vigente',
                   side_effect=ValidationError('APROBACION_PAGADOR_NO_VIGENTE')), self.assertRaisesMessage(
                       ValidationError, 'APROBACION_PAGADOR_NO_VIGENTE'):
            self.preparar()
        self.assertFalse(ExpedienteMutuoV2.objects.exists())

    def test_calendario_inmutable_compara_core_y_exige_nueva_aceptacion(self):
        exp = self.preparar()
        antes = exp.huella_manifest
        sin_cambio = comparar_calendario_mutuo(exp, date(2027, 1, 13), actor=self.staff)
        self.assertEqual(sin_cambio.activacion_prevista, date(2027, 1, 14))
        self.assertFalse(sin_cambio.requiere_nueva_aceptacion)
        cambia = comparar_calendario_mutuo(exp, date(2027, 1, 15), actor=self.staff)
        self.assertTrue(cambia.cambia_plan and cambia.requiere_nueva_aceptacion)
        exp.refresh_from_db()
        self.assertEqual(exp.huella_manifest, antes)
        self.assertFalse(exp.manifest['aprobacion_contractual'])
        self.assertFalse(self.formal.credito.tabla_amortizacion.exists())

    def test_modificar_manifest_o_bytes_bloquea_lectura(self):
        exp = self.preparar()
        distinto = ExpedienteMutuoV2.objects.get(pk=exp.pk)
        distinto.manifest['cuotas'] = []
        with self.assertRaisesMessage(ValidationError, 'MANIFEST_NO_COINCIDE'):
            contrato_firma_mutuo(distinto, actor=self.staff)
        Path(exp.pdf.path).write_bytes(b'alterado-sintetico')
        with self.assertRaisesMessage(ValidationError, 'PDF_NO_COINCIDE'):
            self.preparar()

    def test_conciliacion_enlaza_evento_existente_y_destino_sin_escribir_finanzas(self):
        exp = self.preparar()
        evento = HistorialEstado.objects.create(
            credito_id=self.formal.credito_id, estado_anterior=Credito.EstadoCredito.PENDIENTE_TRANSFERENCIA,
            estado_nuevo=Credito.EstadoCredito.ACTIVO,
            clave_idempotencia=f'prestador:{self.formal.credito_id}:desembolso-confirmado:v1',
            comprobante_pago=SimpleUploadedFile('comprobante-sintetico.pdf', b'%PDF simulacion'),
        )
        antes = list(HistorialEstado.objects.filter(credito_id=self.formal.credito_id).values())
        argumentos = dict(actor=self.staff, referencia_bancaria='ABONO-ENSAYO-01',
                          fecha_valor=timezone.localdate(evento.fecha), importe_abonado=Decimal('975000.00'),
                          banco=self.datos.banco, cuenta_destino=self.datos.cuenta_desembolso)
        with self.assertRaisesMessage(ValidationError, 'ABONO_A_CUENTA_DISTINTA'):
            conciliar_desembolso_mutuo(exp, evento, **{**argumentos, 'cuenta_destino': '0000001111'})
        with self.assertRaisesMessage(ValidationError, 'EVENTO_DESEMBOLSO_NO_COINCIDE'):
            conciliar_desembolso_mutuo(exp, HistorialEstado.objects.filter(credito=evento.credito)
                                       .exclude(pk=evento.pk).first(), **argumentos)
        with self.assertRaisesMessage(ValidationError, 'EVENTO_NO_ACREDITA_ABONO'):
            conciliar_desembolso_mutuo(exp, evento, **argumentos)
        self.assertFalse(EvidenciaDesembolsoMutuoV2.objects.exists())
        self.assertEqual(list(HistorialEstado.objects.filter(credito_id=evento.credito_id).values()), antes)
        self.formal.credito.refresh_from_db()
        self.assertEqual(self.formal.credito.estado, Credito.EstadoCredito.EN_REVISION)

    def test_firma_rechaza_borrador_y_adaptador_existente_solo_con_mock(self):
        exped = self.preparar()
        contrato = contrato_firma_mutuo(exped, actor=self.staff)
        self.assertEqual(contrato.titular_id, self.usuario.pk)
        self.assertEqual(contrato.sha256_pdf, exped.sha256_pdf)
        self.assertFalse(exped.manifest['autenticacion_facial_acreditada'])
        identidad = registrar_resultado_validacion_identidad_prestador(
            self.formal, usuario=self.usuario, referencia_proveedor='solo-identidad-fixture',
            expira_en=timezone.now() + timedelta(minutes=15),
        )
        Pagare.objects.filter(pk=identidad.pagare_id).update(
            evidencias={**(identidad.pagare.evidencias or {}), 'documento_version': VERSION_REVISION},
        )
        cliente = Mock()
        with self.assertRaisesMessage(ValidationError, 'BORRADOR_NO_AUTORIZADO_PARA_FIRMA'):
            enviar_formalizacion_prestador_a_firma(identidad, actor=self.staff, cliente=cliente)
        cliente.crear_documento.assert_not_called()
        identidad.refresh_from_db()
        self.assertEqual(identidad.intentos_firma, 0)
        with override_settings(ZAPSIGN_ENVIRONMENT='sandbox', ZAPSIGN_API_TOKEN='token-ficticio-no-operativo',
                               ZAPSIGN_SELFIE_VALIDATION_TYPE=contrato.metodo, ZAPSIGN_SEND_AUTOMATIC_EMAIL=False):
            with patch('gestion_creditos.services.zapsign_client.requests.post') as post:
                post.return_value.json.return_value = {'token': 'respuesta-simulada'}
                ZapSignClient().crear_documento(
                    'Ensayo de protocolo', f'https://example.invalid/doc/{contrato.sha256_pdf}',
                    'firmante@example.invalid', 'Firmante de ensayo', external_id=contrato.expediente_id,
                    require_identity_validation=True, require_document_validation=True,
                )
                post.assert_called_once()
                payload = post.call_args.kwargs['json']
                self.assertEqual(payload['external_id'], str(exped.pk))
                self.assertTrue(payload['url_pdf'].endswith(contrato.sha256_pdf))
                firmante, = payload['signers']
                self.assertEqual(firmante['selfie_validation_type'], 'liveness-document-match')
                self.assertTrue(firmante['require_selfie_photo'] and firmante['require_document_photo'])
                self.assertFalse(firmante['send_automatic_email'])

    def test_flujo_integrado_abono_requiere_pdf_firma_evidencia_y_calendario_aceptado(self):
        fecha_core = timezone.localdate()
        exp = self.preparar(fecha=fecha_core - timedelta(days=95))
        self.assertEqual(self.preparar(fecha=fecha_core - timedelta(days=95)).pk, exp.pk)
        ref = self._referencia(exp)
        with override_settings(PRESTADORES_MUTUO_V2_BASE_SINTETICA=None), self.assertRaises(PermissionDenied):
            registrar_envio_mutuo_simulado(exp, ref, titular=self.usuario, actor=self.staff)
        with self.assertRaises(PermissionDenied):
            registrar_envio_mutuo_simulado(exp, ref, titular=self.staff, actor=self.staff)
        ensayo = registrar_envio_mutuo_simulado(exp, ref, titular=self.usuario, actor=self.staff)
        self.assertEqual(registrar_envio_mutuo_simulado(exp, ref, titular=self.usuario, actor=self.staff).pk, ensayo.pk)
        with self.assertRaisesMessage(ValidationError, 'ENVIO_NO_SE_REPITE'):
            registrar_envio_mutuo_simulado(exp, replace(ref, documento='sintetico-otro'),
                                           titular=self.usuario, actor=self.staff)
        firmado = self._firmado(exp, ref)
        for callback, motivo in (
            (replace(firmado, veredicto_facial=''), 'AUTENTICACION_FACIAL_NO_ACREDITADA'),
            (replace(firmado, veredicto_facial='indeterminado'), 'AUTENTICACION_FACIAL_NO_ACREDITADA'),
            (replace(firmado, documento_coincide=False), 'AUTENTICACION_FACIAL_NO_ACREDITADA'),
            (replace(firmado, estado_firmante='pending'), 'EVENTO_CONTRADICTORIO'),
            (replace(firmado, referencia=replace(ref, metodo='none')), 'REFERENCIA_DE_FIRMA_NO_COINCIDE'),
            (replace(firmado, referencia=replace(ref, documento='sintetico-ajeno')), 'FIRMANTE_O_DOCUMENTO_NO_COINCIDE'),
            (replace(firmado, referencia=replace(ref, firmante='sintetico-ajeno')), 'FIRMANTE_O_DOCUMENTO_NO_COINCIDE'),
            (replace(firmado, pdf_firmado=b'no PDF'), 'PDF_FIRMADO_INVALIDO'),
        ):
            with self.subTest(control=motivo), self.assertRaisesMessage(ValidationError, motivo):
                recibir_callback_mutuo_simulado(exp, callback, actor=self.staff)
        credito = self.formal.credito
        credito.refresh_from_db()
        self.assertEqual(credito.estado, Credito.EstadoCredito.PENDIENTE_FIRMA)
        self.assertEqual(recibir_callback_mutuo_simulado(exp, firmado, actor=self.staff), 'ok')
        conteo = HistorialEstado.objects.filter(credito=credito).count()
        self.assertEqual(recibir_callback_mutuo_simulado(exp, firmado, actor=self.staff), 'already_processed')
        self.assertEqual(HistorialEstado.objects.filter(credito=credito).count(), conteo)
        ensayo.refresh_from_db()
        self.assertEqual(ensayo.evidencia['fuente'], 'transporte_sintetico_local')
        with self.assertRaises(ValueError):
            _ = ensayo.pdf_firmado.url
        credito.refresh_from_db()
        self.assertEqual(credito.estado, Credito.EstadoCredito.FIRMADO)
        self.assertIsNone(credito.fecha_desembolso)
        self.assertFalse(credito.tabla_amortizacion.exists())
        self.assertFalse(EvidenciaDesembolsoMutuoV2.objects.exists())

        def estado_publico():
            return self.client.get('/mi-credito/', HTTP_HOST=self.host).context['estado_publico_principal']['codigo']

        self.assertEqual(estado_publico(), 'FIRMA_CONFIRMADA')
        from contractors.services.postfirma import preparar_transferencia_credito_prestador
        with self.assertRaisesMessage(ValidationError, 'REQUIERE_CUSTODIA_FIRMADA'):
            preparar_transferencia_credito_prestador(credito, actor=self.staff)
        preparador = get_user_model().objects.create_user('operador-transferencia', is_staff=True)
        preparador.user_permissions.add(*Permission.objects.filter(content_type__app_label='contractors',
            codename__in=('can_prepare_contractor_transfer', 'can_confirm_contractor_disbursement')))
        transferencia = preparar_transferencia_mutuo_simulada(exp, actor=preparador)
        self.assertEqual(estado_publico(), 'DESEMBOLSO_PENDIENTE')
        self.assertEqual(preparar_transferencia_mutuo_simulada(exp, actor=preparador).historial.pk,
                         transferencia.historial.pk)
        abono = dict(referencia_bancaria='ABONO-SINTETICO-01', fecha_valor=timezone.localdate(),
                     importe_abonado=Decimal(exp.manifest['neto_previsto']), banco=self.datos.banco,
                     cuenta_destino=self.datos.cuenta_desembolso)

        def soporte():
            return SimpleUploadedFile('abono-sintetico.pdf', b'%PDF abono simulado sin valor legal')

        with self.assertRaisesMessage(PermissionDenied, 'SEGUNDO_OPERADOR'):
            confirmar_abono_mutuo_simulado(exp, actor=preparador, comprobante=soporte(), **abono)
        pagador = self.solicitud.aprobaciones_pagador.get().decidida_por
        for no_autorizado in (self.usuario, pagador):
            with self.assertRaises(PermissionDenied):
                confirmar_abono_mutuo_simulado(exp, actor=no_autorizado, comprobante=soporte(), **abono)
        with self.assertRaisesMessage(ValidationError, 'ABONO_A_CUENTA_DISTINTA'):
            confirmar_abono_mutuo_simulado(exp, actor=self.staff, comprobante=soporte(),
                                           **{**abono, 'cuenta_destino': '0000001111'})
        with self.assertRaisesMessage(ValidationError, 'COMPROBANTE_REQUERIDO'):
            confirmar_abono_mutuo_simulado(exp, actor=self.staff, comprobante=None, **abono)
        with self.assertRaisesMessage(ValidationError, 'REQUIERE_CONCILIACION_DE_ABONO'):
            confirmar_desembolso_credito_prestador(credito, actor=self.staff, comprobante=soporte())
        with self.assertRaisesMessage(ValidationError, 'REQUIERE_NUEVA_ACEPTACION'):
            confirmar_abono_mutuo_simulado(exp, actor=self.staff, comprobante=soporte(), **abono)
        propuesta = comparar_calendario_mutuo(exp, fecha_core, actor=self.staff)
        self.assertTrue(propuesta.requiere_nueva_aceptacion)
        with self.assertRaisesMessage(ValidationError, 'ACEPTACION_NO_COINCIDE'):
            registrar_nueva_aceptacion_mutuo_simulada(exp, titular=self.usuario, huella_confirmada='incorrecta',
                                                     fecha_activacion=fecha_core)
        for _ in range(2):
            registrar_nueva_aceptacion_mutuo_simulada(exp, titular=self.usuario,
                huella_confirmada=propuesta.huella_propuesta, fecha_activacion=fecha_core)
        with self.assertRaisesMessage(ValidationError, 'ABONO_DIFIERE_DE_LIQUIDACION'):
            confirmar_abono_mutuo_simulado(exp, actor=self.staff, comprobante=soporte(),
                                           **{**abono, 'importe_abonado': Decimal('1.00')})
        # Even an accepted calendar cannot extend the documented income horizon.
        with patch('contractors.services.formalizacion_mutuo_local.horizonte_para_solicitud',
                   return_value=Mock(disponible=True, fecha_ultimo_flujo_contractual=fecha_core)), self.assertRaisesMessage(
                       ValidationError, 'HORIZONTE_CONTRACTUAL_INSUFICIENTE'):
            confirmar_abono_mutuo_simulado(exp, actor=self.staff, comprobante=soporte(), **abono)
        credito.refresh_from_db()
        self.assertIsNone(credito.fecha_desembolso)
        self.assertFalse(credito.tabla_amortizacion.exists())
        conciliado = confirmar_abono_mutuo_simulado(exp, actor=self.staff, comprobante=soporte(), **abono)
        self.assertEqual(confirmar_abono_mutuo_simulado(exp, actor=self.staff, comprobante=soporte(), **abono).pk,
                         conciliado.pk)
        credito.refresh_from_db()
        ensayo.refresh_from_db()
        self.assertEqual(len(ensayo.aceptaciones_calendario), 1)
        self.assertEqual(credito.estado, Credito.EstadoCredito.ACTIVO)
        self.assertEqual(estado_publico(), 'CREDITO_ACTIVO')
        self.assertEqual(credito.saldo_pendiente, self.origen.capital_total_financiado)
        self.assertEqual(credito.historial_pagos.count(), 0)
        from contractors.services.formalizacion_mutuo_local import _reservar_datos_abono
        for referencia, soporte_hash in ((abono['referencia_bancaria'].lower(), '0' * 64),
                                        ('OTRA-REFERENCIA', conciliado.soporte_sha256)):
            with self.assertRaisesMessage(ValidationError, 'REFERENCIA_O_SOPORTE_YA_CONCILIADO'):
                _reservar_datos_abono(referencia, soporte_hash)
        self.assertEqual(conciliado.importe_abonado, credito.monto_aprobado)
        self.assertGreater(credito.saldo_pendiente, conciliado.importe_abonado)
        with self.assertRaises(ValueError):
            _ = conciliado.historial.comprobante_pago.url
        self.assertTrue(Path(conciliado.historial.comprobante_pago.path).is_relative_to(settings.PRIVATE_DOCUMENTS_ROOT))
        self.assertFalse(Path(settings.MEDIA_ROOT, conciliado.historial.comprobante_pago.name).exists())
        from gestion_creditos.views.pagador import _build_pagador_creditos_queryset
        from gestion_creditos.models import Empresa
        self.assertTrue(_build_pagador_creditos_queryset(self.empresa).filter(pk=credito.pk).exists())
        otra = Empresa.objects.create(nombre='Otra empresa sintetica')
        self.assertFalse(_build_pagador_creditos_queryset(otra).filter(pk=credito.pk).exists())
        from gestion_creditos.services import reporte_sme as sme
        corte = timezone.localdate()
        obligacion = sme._obligaciones(corte, 'PRESTADORES').get(pk=credito.pk)
        acreditado = sme._desembolso_acreditado(obligacion, obligacion.sme_estados)
        self.assertTrue(acreditado)
        fila = sme._conciliar(obligacion, corte, obligacion.sme_estados, acreditado)
        self.assertEqual(fila['capital_financiado'], credito.saldo_pendiente)
        self.assertEqual(fila['capital_pendiente'], fila['capital_financiado'])
        self.assertEqual(fila['cuotas_pagadas'], 0)
        self.assertEqual(fila['diferencia_plan_vs_total_aprobado'], Decimal('0.00'))
        self.client.force_login(self.staff)
        admin = self.client.get(f'/gestion/prestadores/{self.solicitud.pk}/', HTTP_HOST=self.host)
        self.assertContains(admin, 'Antecedente de conciliación')
        self.assertEqual(credito.tabla_amortizacion.count(), credito.plazo)
        self.assertEqual(EvidenciaDesembolsoMutuoV2.objects.count(), 1)
        self.assertEqual(HistorialEstado.objects.filter(credito=credito, estado_nuevo=Credito.EstadoCredito.ACTIVO).count(), 1)
        self.assertEqual(EnsayoFirmaMutuoV2.objects.count(), 1)

    def test_rechazo_terminal_y_repeticion_no_reviven_documento(self):
        exp = self.preparar()
        ref = self._referencia(exp)
        registrar_envio_mutuo_simulado(exp, ref, titular=self.usuario, actor=self.staff)
        rechazo = CallbackFirmaSimulado(ref, 'doc_refused', 'refused', 'refused', timezone.now())
        self.assertEqual(recibir_callback_mutuo_simulado(exp, rechazo, actor=self.staff), 'refused_recorded')
        self.assertEqual(recibir_callback_mutuo_simulado(exp, rechazo, actor=self.staff), 'already_processed')
        with self.assertRaisesMessage(ValidationError, 'EVENTO_TERMINAL_NO_SE_SOBRESCRIBE'):
            recibir_callback_mutuo_simulado(exp, self._firmado(exp, ref), actor=self.staff)
        with self.assertRaisesMessage(ValidationError, 'CUSTODIA_INCOMPLETA'):
            preparar_transferencia_mutuo_simulada(exp, actor=self.staff)
        self.formal.refresh_from_db()
        self.assertEqual(self.formal.error_codigo, 'FIRMA_RECHAZADA')
        self.assertEqual(self.formal.pagare.estado, Pagare.EstadoPagare.REFUSED)
        self.assertFalse(self.formal.credito.tabla_amortizacion.exists())


@skipUnless(os.getenv('MUTUO_TEST_PDF_REFERENCIA') and os.getenv('MUTUO_TEST_DIR_FUENTES'),
            'Requiere activos de homologacion')
@override_settings(**CONFIGURACION_DATACREDITO_PRUEBA)
class CarreraAbonoMutuoTest(FixtureCustodiaMutuo, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.exp = self.preparar(fecha=timezone.localdate())
        ref = self._referencia(self.exp)
        registrar_envio_mutuo_simulado(self.exp, ref, titular=self.usuario, actor=self.staff)
        recibir_callback_mutuo_simulado(self.exp, self._firmado(self.exp, ref), actor=self.staff)
        preparador = get_user_model().objects.create_user('preparador-carrera', is_staff=True)
        preparador.user_permissions.add(Permission.objects.get(codename='can_prepare_contractor_transfer'))
        preparar_transferencia_mutuo_simulada(self.exp, actor=preparador)

    def abonar(self):
        evidencia = confirmar_abono_mutuo_simulado(self.exp, actor=self.staff,
            comprobante=SimpleUploadedFile('soporte.pdf', b'%PDF soporte carrera'),
            referencia_bancaria='REF-ENSAYO', fecha_valor=timezone.localdate(),
            importe_abonado=Decimal(self.exp.manifest['neto_previsto']),
            banco=self.datos.banco, cuenta_destino=self.datos.cuenta_desembolso)
        return evidencia.pk

    def carrera(self, *operaciones):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import connection

        inicio = Barrier(len(operaciones))
        def ejecutar(op):
            try:
                with connection.cursor() as cur:
                    cur.execute("SET lock_timeout TO '8s'")
                inicio.wait(timeout=10)
                return op()
            except ValidationError:
                return 'DENEGADA'
            finally:
                connection.close()
        with ThreadPoolExecutor(max_workers=len(operaciones)) as pool:
            futuros = [pool.submit(ejecutar, op) for op in operaciones]
            return [f.result(timeout=30) for f in futuros]

    def test_doble_abono_concurrente_y_cierre_sme(self):
        from datetime import datetime
        from gestion_creditos.services import reporte_sme as sme

        resultados = self.carrera(self.abonar, self.abonar)
        self.assertEqual(resultados, [EvidenciaDesembolsoMutuoV2.objects.get().pk] * 2)
        class DiaSiguiente(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.now(tz) + timedelta(days=1)
        # Reportar al dia siguiente permite consultar el corte de hoy ya cerrado.
        with patch.object(sme, 'datetime', DiaSiguiente):
            fila, = sme.construir_cierre(timezone.localdate(), 'PRESTADORES',
                ids_revision=[self.origen.credito_id])['filas']
        self.assertEqual(fila['categoria'], 'AL_DIA')
        self.assertTrue(fila['desembolso_acreditado'])
        self.assertEqual(fila['numero_obligacion_interno'], self.formal.credito.numero_credito)
        self.assertEqual(fila['capital_pendiente'], self.origen.capital_total_financiado)
        self.assertEqual(fila['cuotas_pagadas'], 0)
        self.assertEqual(fila['fecha_desembolso_registrada'], timezone.localdate())

    def test_anulacion_concurrente_no_deja_credito_y_abono_incompatibles(self):
        from gestion_creditos.services.anulacion_credito import anular_credito_por_error_datos

        def anular():
            anular_credito_por_error_datos(credito=self.formal.credito, actor=self.staff, motivo='Ensayo aislado')
            return 'ANULADO'
        resultados = self.carrera(self.abonar, anular)
        self.assertEqual(resultados.count('DENEGADA'), 1)
        credito = Credito.objects.get(pk=self.origen.credito_id)
        activo = credito.estado == Credito.EstadoCredito.ACTIVO
        self.assertIn(credito.estado, (Credito.EstadoCredito.ACTIVO, Credito.EstadoCredito.ANULADO))
        self.assertEqual(credito.tabla_amortizacion.count(), credito.plazo if activo else 0)
        self.assertEqual(EvidenciaDesembolsoMutuoV2.objects.count(), int(activo))
        self.assertEqual(credito.fecha_desembolso is not None, activo)

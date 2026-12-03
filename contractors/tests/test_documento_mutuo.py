"""All contacts, contract references and amounts in this module are synthetic."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from django.core.exceptions import ValidationError
from django.test import Client, SimpleTestCase, TestCase, TransactionTestCase, override_settings

from contractors.services import documento_mutuo as documento
from contractors.tests.test_decision_definitiva import FixtureDecisionV3
from contractors.models import AprobacionInternaPrestador, AprobacionPagadorPrestador
from contractors.services.aprobacion_pagador import CONFIRMACIONES_REQUERIDAS, decidir_aprobacion_pagador_prestador
from contractors.services.originacion import originar_credito_prestador_desde_gate
from contractors.services.formalizacion import preparar_formalizacion_credito_prestador
from gestion_creditos.models import Pagare
from integrations.tests.test_datacredito_snapshot_v2 import CONFIGURACION_DATACREDITO_PRUEBA


def campos_sinteticos():
    return dict(mutuario_nombre='PARTICIPANTE SINTETICO', mutuario_documento='0000000000',
        mutuante_nombre='ACREEDOR SINTETICO SIN OPERACION', mutuante_nit='000000000-0',
        mutuante_ciudad='Ciudad sintetica', mutuante_representante='REPRESENTANTE SINTETICO',
        tipo_vinculo='PRESTACION DE SERVICIOS', empresa_contratante='EMPRESA SINTETICA',
        numero_contrato='CONTRATO-SINTETICO-01', cargo='ACTIVIDAD SINTETICA', ingreso_neto='9.000.000,00',
        direccion='DIRECCION SINTETICA', ciudad='Ciudad sintetica', telefono='0000000000',
        correo='participante@example.invalid', monto_desembolsado='1.000.000,00',
        monto_letras='UN MILLON DE PESOS', tasa_interes='2.2000',
        tasa_mora='MAXIMA LEGAL VIGENTE - DATO SINTETICO NO OPERATIVO', numero_cuotas='8',
        valor_cuota='150.000,00', dia_pago='5', fecha_primer_descuento='05/12/2026',
        fecha_ultimo_pago='05/07/2027', forma_pago='DESCUENTO DE HONORARIOS - SINTETICO',
        cuenta_abono='CUENTA SINTETICA NO OPERATIVA', empresa_ciudad='Ciudad sintetica',
        fecha_firma='07/11/2026', empresa_nombre='EMPRESA SINTETICA', empresa_nit='000000001-0',
        empresa_representante='REPRESENTANTE SINTETICO', runeol_registro='REGISTRO SINTETICO NO VALIDO',
        firma_mutuario='')


class RenderizadoMutuoTest(SimpleTestCase):
    def test_inventario_fuentes_19_y_pendientes_14(self):
        self.assertEqual(len(documento.CAMPOS_CON_FUENTE_CORE), 19)
        self.assertTrue(documento.CAMPOS_CON_FUENTE_CORE <= documento.CAMPOS)
        self.assertEqual(len(documento.CAMPOS - documento.CAMPOS_CON_FUENTE_CORE), 14)

    def test_identidad_institucional_conserva_valores_del_servicio_existente(self):
        from gestion_creditos.services.pagare_service import identidad_acreedor_documental
        self.assertEqual(identidad_acreedor_documental(),
            {'nombre': 'APROBADO SOLUCIONES DIGITALES SAS', 'nit': '901949137-2'})

    def test_contexto_general_conserva_identidad_sin_cambiar_libranza(self):
        from datetime import date
        from decimal import Decimal
        from gestion_creditos.models import Credito
        from gestion_creditos.services.pagare_service import _preparar_contexto_pagare, identidad_acreedor_documental
        credito = SimpleNamespace(linea=Credito.LineaCredito.LIBRANZA, tasa_interes=Decimal('2.2'),
            usuario=SimpleNamespace(first_name='SINTETICO', last_name='PRUEBA', username='synthetic', email='s@example.invalid'),
            monto_aprobado=Decimal('1000000'), monto_solicitado=Decimal('1000000'),
            comision=Decimal('100000'), iva_comision=Decimal('19000'), valor_cuota=Decimal('150000'),
            plazo=8, fecha_proximo_pago=date(2026, 12, 1))
        detalle = SimpleNamespace(nombre_completo='SINTETICO PRUEBA', cedula='0000000000', telefono='0000000000',
            direccion='DIRECCION SINTETICA', correo_electronico='s@example.invalid', tipo_documento='CC',
            empresa=SimpleNamespace(ciudad='CIUDAD SINTETICA'))
        contexto = _preparar_contexto_pagare(credito, detalle, 'SINTETICO-01')
        self.assertEqual(contexto['acreedor_nombre'], identidad_acreedor_documental()['nombre'])
        self.assertEqual(contexto['beneficiario_nit'], identidad_acreedor_documental()['nit'])
    def test_original_y_33_campos(self):
        self.assertEqual(sha256(documento.original_verificado()).hexdigest(), documento.ORIGINAL_SHA256)
        self.assertEqual(len(documento.CAMPOS), 33)
        self.assertEqual(set(campos_sinteticos()), documento.CAMPOS)

    def test_literal_juridico_se_conserva_solo_se_reemplazan_campos(self):
        campos = campos_sinteticos()
        original = documento.texto_documento(documento.original_verificado())
        rendered = documento.renderizar_docx(campos)
        self.assertEqual(documento.texto_documento(rendered), documento.PATRON.sub(lambda m: campos[m[1]], original))
        self.assertNotIn('{{', documento.texto_documento(rendered))

    def test_membrete_estilos_imagenes_secciones_y_relaciones_intactos(self):
        with ZipFile(BytesIO(documento.original_verificado())) as antes, ZipFile(BytesIO(documento.renderizar_docx(campos_sinteticos()))) as despues:
            self.assertEqual(antes.namelist(), despues.namelist())
            for nombre in antes.namelist():
                if nombre != 'word/document.xml':
                    self.assertEqual(antes.read(nombre), despues.read(nombre), nombre)

    def test_campos_ausentes_nulos_y_vacios_rechazados(self):
        for key in documento.CAMPOS - {'firma_mutuario'}:
            for bad in (None, '', 0):
                with self.subTest(key=key, bad=bad):
                    campos = campos_sinteticos()
                    campos[key] = bad
                    with self.assertRaises(ValidationError):
                        documento.renderizar_docx(campos)

    def test_placeholder_inyectado_y_campo_extra_rechazados(self):
        for bad in ('{{no_resuelto}}', 'a\nb', 'N/D', 'NO REGISTRADA'):
            campos = campos_sinteticos()
            campos['cargo'] = bad
            with self.assertRaises(ValidationError):
                documento.renderizar_docx(campos)
        with self.assertRaises(ValidationError):
            documento.renderizar_docx({**campos_sinteticos(), 'extra': 'no permitido'})

    def test_solo_firma_real_no_imagen_ni_aceptacion_simulada(self):
        campos = campos_sinteticos()
        campos['firma_mutuario'] = 'FIRMADO'
        with self.assertRaisesMessage(ValidationError, 'MUTUO_FIRMA_SOLO_PROVEEDOR'):
            documento.renderizar_docx(campos)

    def test_original_modificado_bloquea_render(self):
        with patch.object(Path, 'read_bytes', return_value=b'not approved'):
            with self.assertRaises(ValidationError):
                documento.original_verificado()

    def test_sin_conversor_no_se_fabrica_pdf(self):
        with override_settings(PRESTADORES_DOCX_PDF_EXECUTABLE=''):
            with self.assertRaisesMessage(ValidationError, 'MUTUO_CONVERSOR_LOCAL_NO_CONFIGURADO'):
                documento.convertir_pdf(documento.renderizar_docx(campos_sinteticos()))

    def test_configurar_binario_no_homologa_su_salida(self):
        with override_settings(PRESTADORES_DOCX_PDF_EXECUTABLE=sys.executable), patch.object(
                documento.subprocess, 'run') as ejecutar:
            with self.assertRaisesMessage(ValidationError, 'MUTUO_CONVERSOR_VISUAL_NO_HOMOLOGADO'):
                documento.convertir_pdf(documento.renderizar_docx(campos_sinteticos()))
        ejecutar.assert_not_called()

    def test_importes_cero_nan_y_enteros_invalidos_no_generan(self):
        for campo, valores in {'monto_desembolsado': ['0,00', 'NaN', '-1,00'],
                              'dia_pago': ['0', '32', '5.5'], 'numero_cuotas': ['0', '-1', '8.5']}.items():
            for valor in valores:
                with self.subTest(campo=campo, valor=valor):
                    campos = campos_sinteticos()
                    campos[campo] = valor
                    with self.assertRaises(ValidationError):
                        documento.renderizar_docx(campos)

    def test_referencias_pendientes_bloquean_envio_nueva_version(self):
        formal = SimpleNamespace(pagare=SimpleNamespace(version_plantilla=documento.VERSION))
        with self.assertRaisesMessage(ValidationError, 'MUTUO_PAQUETE_Y_SECUENCIA_DESEMBOLSO_PENDIENTES'):
            documento.validar_envio(formal)

    def test_fechas_imposibles_e_invertidas_no_generan(self):
        for extras in (dict(fecha_firma='31/11/2026'), dict(fecha_firma='2026-11-07'),
                       dict(fecha_primer_descuento='05/08/2027')):
            with self.subTest(extras=extras), self.assertRaises(ValidationError):
                documento.renderizar_docx({**campos_sinteticos(), **extras})


class FixtureMutuo(FixtureDecisionV3):
    def setUp(self):
        super().setUp()
        from django.contrib.auth import get_user_model
        from django.contrib.auth.models import Permission
        from usuarios.models import PerfilPagador
        audit = self.evaluar()
        gate = AprobacionInternaPrestador.objects.get(pk=self.decision(audit).gate_id)
        actor = get_user_model().objects.create_user('pagador-mutuo-sintetico')
        PerfilPagador.objects.create(usuario=actor, empresa=self.empresa)
        actor.user_permissions.add(Permission.objects.get(content_type__app_label='contractors',
            codename='can_decide_contractor_payer_approval'))
        decidir_aprobacion_pagador_prestador(AprobacionPagadorPrestador.objects.get(aprobacion_interna=gate),
            actor=actor, decision='APROBADO', confirmaciones={k: True for k in CONFIRMACIONES_REQUERIDAS})
        self.origen = originar_credito_prestador_desde_gate(gate, actor=self.staff).origen


@override_settings(**CONFIGURACION_DATACREDITO_PRUEBA)
class PersistenciaMutuoTest(FixtureMutuo, TestCase):
    def test_monto_base_no_acredita_entrega_y_cuota_proviene_del_snapshot(self):
        from gestion_creditos.services.pagare_utils import formatear_cop
        formal = preparar_formalizacion_credito_prestador(self.origen, actor=self.staff).formalizacion
        valores = documento._proyectar_campos(formal)
        componentes = documento.conciliar_finanzas(formal)
        self.assertNotEqual(componentes.monto_base, componentes.capital_total_financiado)
        self.assertIsNone(valores['monto_desembolsado'])
        self.assertIsNone(valores['monto_letras'])
        self.assertEqual(valores['valor_cuota'], formatear_cop(componentes.cuota_aprobada))
        self.assertIsNone(valores['fecha_firma'])
        self.assertIsNone(valores['fecha_primer_descuento'])

    def test_plan_reutiliza_core_y_concilia_ultima_cuota_sin_inferir_fechas(self):
        from gestion_creditos.services.condiciones_financieras import generar_plan_financiero
        formal = preparar_formalizacion_credito_prestador(self.origen, actor=self.staff).formalizacion
        componentes, plan = documento.conciliar_plan(formal)
        self.assertEqual(plan, tuple(generar_plan_financiero(componentes)))
        self.assertEqual(len(plan), componentes.plazo)
        self.assertEqual(plan[-1].saldo, 0)
        self.assertEqual(sum(c.capital for c in plan), componentes.capital_total_financiado)
        self.assertEqual(sum(c.interes for c in plan), componentes.total_intereses)
        self.assertEqual(sum(c.valor for c in plan), componentes.total_a_pagar)
        self.assertEqual(plan[-1].capital + plan[-1].interes, plan[-1].valor)
        self.assertFalse(hasattr(plan[-1], 'fecha_vencimiento'))

    def test_proyeccion_rechaza_oferta_que_ya_no_coincide_con_snapshot(self):
        formal = preparar_formalizacion_credito_prestador(self.origen, actor=self.staff).formalizacion
        AprobacionInternaPrestador.objects.filter(pk=self.origen.gate_id).update(
            monto_autorizado=self.origen.monto_base + 1)
        with self.assertRaisesMessage(ValidationError, 'MUTUO_EXPEDIENTE_FINANCIERO_NO_COINCIDE'):
            documento.construir_campos(formal)

    def test_costos_iva_y_total_del_credito_no_se_rellenan_ni_se_ignoran(self):
        formal = preparar_formalizacion_credito_prestador(self.origen, actor=self.staff).formalizacion
        for campo in ('comision', 'iva_comision', 'total_a_pagar'):
            anterior = getattr(formal.credito, campo)
            for malo in (None, anterior + 1):
                with self.subTest(campo=campo, valor=malo):
                    setattr(formal.credito, campo, malo)
                    with self.assertRaisesMessage(ValidationError, 'MUTUO_EXPEDIENTE_FINANCIERO_NO_COINCIDE'):
                        documento.conciliar_finanzas(formal)
            setattr(formal.credito, campo, anterior)

    def test_cuentas_deudor_y_acreedor_no_se_intercambian(self):
        formal = preparar_formalizacion_credito_prestador(self.origen, actor=self.staff).formalizacion
        formal.credito_libranza.certificado_bancario_metadata = {'numero_cuenta': 'CUENTA-DEUDOR-SINTETICA'}
        with override_settings(PRESTADORES_MUTUO_ACREEDOR={'cuenta_abono': 'CUENTA-ACREEDOR-SINTETICA'}):
            cuentas = documento.fuentes_cuentas(formal)
            self.assertEqual(cuentas['desembolso_deudor']['valor_extraido'], 'CUENTA-DEUDOR-SINTETICA')
            self.assertFalse(cuentas['desembolso_deudor']['verificado'])
            self.assertEqual(cuentas['recaudo_acreedor']['valor_configurado'], 'CUENTA-ACREEDOR-SINTETICA')
            self.assertIsNone(documento._proyectar_campos(formal)['cuenta_abono'])

    def test_configuracion_institucional_existente_sin_placeholder(self):
        formal = preparar_formalizacion_credito_prestador(self.origen, actor=self.staff).formalizacion
        with override_settings(APROBADO_DOMICILIO='DOMICILIO SINTETICO', APROBADO_REPRESENTANTE_LEGAL='REPRESENTANTE SINTETICO'):
            campos = documento._proyectar_campos(formal)
        self.assertEqual(campos['mutuante_ciudad'], 'DOMICILIO SINTETICO')
        self.assertEqual(campos['mutuante_representante'], 'REPRESENTANTE SINTETICO')
        self.assertIsNone(campos['ciudad'])
        from gestion_creditos.services.pagare_service import identidad_acreedor_documental
        self.assertEqual(campos['mutuante_nombre'], identidad_acreedor_documental()['nombre'])
        self.assertEqual(campos['mutuante_nit'], identidad_acreedor_documental()['nit'])


    def test_nueva_version_sin_fuentes_no_crea_documento(self):
        with override_settings(PRESTADORES_DOCUMENT_VERSION=documento.VERSION):
            with self.assertRaisesMessage(ValidationError, 'MUTUO_FUENTES_NO_ACREDITADAS'):
                preparar_formalizacion_credito_prestador(self.origen, actor=self.staff)
        self.assertFalse(Pagare.objects.filter(credito=self.origen.credito).exists())

    def test_null_monetario_no_se_promueve_a_cero(self):
        formal = preparar_formalizacion_credito_prestador(self.origen, actor=self.staff).formalizacion
        original = self.origen.credito.valor_cuota
        self.origen.credito.valor_cuota = None
        formal.credito = self.origen.credito
        with self.assertRaisesMessage(ValidationError, 'MUTUO_EXPEDIENTE_FINANCIERO_NO_COINCIDE'):
            documento.construir_campos(formal)
        self.origen.credito.valor_cuota = original

    def test_snapshot_cargos_y_cuota_no_admiten_manipulacion(self):
        formal = preparar_formalizacion_credito_prestador(self.origen, actor=self.staff).formalizacion
        self.origen.__class__.objects.filter(pk=self.origen.pk).update(comision='0.01')
        formal.origen_credito_prestador.refresh_from_db()
        with self.assertRaises(ValidationError):
            documento.construir_campos(formal)

    def test_envio_real_bloqueado_antes_de_cliente_y_sin_nuevo_intento(self):
        from datetime import timedelta
        from django.utils import timezone
        from unittest.mock import Mock
        from contractors.services.formalizacion import (
            registrar_resultado_validacion_identidad_prestador, enviar_formalizacion_prestador_a_firma)
        formal = preparar_formalizacion_credito_prestador(self.origen, actor=self.staff).formalizacion
        formal = registrar_resultado_validacion_identidad_prestador(formal, usuario=self.usuario,
            referencia_proveedor='identidad-mutuo-sintetica', expira_en=timezone.now()+timedelta(minutes=15))
        Pagare.objects.filter(pk=formal.pagare_id).update(version_plantilla=documento.VERSION)
        cliente = Mock()
        with self.assertRaisesMessage(ValidationError, 'MUTUO_PAQUETE_Y_SECUENCIA_DESEMBOLSO_PENDIENTES'):
            enviar_formalizacion_prestador_a_firma(formal, actor=self.staff, cliente=cliente)
        cliente.crear_documento.assert_not_called()
        formal.refresh_from_db()
        self.assertEqual(formal.intentos_firma, 0)
        self.assertEqual(formal.estado, 'IDENTIDAD_VALIDADA')

    def test_historico_no_se_sobrescribe_ni_duplica(self):
        formal = preparar_formalizacion_credito_prestador(self.origen, actor=self.staff).formalizacion
        anterior = list(Pagare.objects.filter(pk=formal.pagare_id).values())
        with patch.object(documento, 'construir_campos', return_value=campos_sinteticos()):
            with self.assertRaisesMessage(ValidationError, 'MUTUO_DOCUMENTO_HISTORICO_NO_SE_SOBRESCRIBE'):
                documento.generar_mutuo(formal, self.staff)
        self.assertEqual(anterior, list(Pagare.objects.filter(pk=formal.pagare_id).values()))
        self.assertEqual(Pagare.objects.filter(credito=self.origen.credito).count(), 1)

    def test_historico_sin_vinculo_formalizacion_tampoco_se_reemplaza(self):
        formal = preparar_formalizacion_credito_prestador(self.origen, actor=self.staff).formalizacion
        anterior = formal.pagare
        type(formal).objects.filter(pk=formal.pk).update(pagare=None)
        with patch.object(documento, 'construir_campos', return_value=campos_sinteticos()), patch.object(
                documento, 'convertir_pdf') as conversion:
            with self.assertRaisesMessage(ValidationError, 'MUTUO_DOCUMENTO_HISTORICO_NO_SE_SOBRESCRIBE'):
                documento.generar_mutuo(formal, self.staff)
        conversion.assert_not_called()
        self.assertEqual(Pagare.objects.get(credito=self.origen.credito).pk, anterior.pk)

    def test_persistencia_version_hashes_referencia_e_idempotencia(self):
        from django.contrib.auth import get_user_model
        from contractors.models import FormalizacionCreditoPrestador
        formal = FormalizacionCreditoPrestador.objects.create(origen_credito_prestador=self.origen,
            credito=self.origen.credito, credito_libranza=self.origen.credito_libranza,
            clave_idempotencia='mutuo-sintetico', version_origen=self.origen.gate_version)
        with TemporaryDirectory() as temporal, override_settings(MEDIA_ROOT=temporal,
                PROTECTED_LEGACY_X_ACCEL=False, ALLOWED_HOSTS=['testserver']):
            with patch.object(documento, 'construir_campos', return_value=campos_sinteticos()), patch.object(
                    documento, 'convertir_pdf', return_value=b'%PDF-1.4\nSYNTHETIC STORAGE TEST ONLY') as conversion:
                primero = documento.generar_mutuo(formal, self.staff)
                segundo = documento.generar_mutuo(formal, self.staff)
            conversion.assert_called_once()
            self.assertEqual(primero.pk, segundo.pk)
            self.assertEqual(primero.version_plantilla, documento.VERSION)
            self.assertEqual(primero.evidencias['original_sha256'], documento.ORIGINAL_SHA256)
            self.assertEqual(primero.evidencias['formalizacion_id'], formal.pk)
            self.assertEqual(primero.evidencias['snapshot_financiero_hash'], self.origen.snapshot_hash)
            self.assertEqual(primero.evidencias['docx_sha256'],
                             sha256(documento.renderizar_docx(campos_sinteticos())).hexdigest())
            self.assertFalse(primero.evidencias['envio_real_habilitado'])
            self.assertEqual(primero.hash_pdf, sha256(b'%PDF-1.4\nSYNTHETIC STORAGE TEST ONLY').hexdigest())
            url = f'/documentos/pagare/{primero.pk}/archivo_pdf/'
            other = get_user_model().objects.create_user('mutuo-otro-titular-sintetico')
            for actor, codigo in ((None, 404), (other, 404), (self.usuario, 200)):
                client = Client()
                if actor:
                    client.force_login(actor)
                response = client.get(url, secure=True)
                body = b''.join(response.streaming_content) if response.streaming else response.content
                self.assertEqual(response.status_code, codigo)
                self.assertEqual(response['Cache-Control'], 'private, no-store')
                if codigo == 200:
                    self.assertEqual(sha256(body).hexdigest(), primero.hash_pdf)

            Path(primero.archivo_pdf.path).write_bytes(b'TAMPERED FIXTURE')
            with patch.object(documento, 'construir_campos', return_value=campos_sinteticos()), patch.object(
                    documento, 'convertir_pdf') as conversion:
                with self.assertRaisesMessage(ValidationError, 'MUTUO_PDF_CUSTODIA_NO_COINCIDE'):
                    documento.generar_mutuo(formal, self.staff)
            conversion.assert_not_called()


@override_settings(**CONFIGURACION_DATACREDITO_PRUEBA)
class ConcurrenciaMutuoTest(FixtureMutuo, TransactionTestCase):
    def test_dos_generaciones_un_solo_documento(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import close_old_connections, connection
        from contractors.models import FormalizacionCreditoPrestador
        if connection.vendor != 'postgresql':
            self.skipTest('PostgreSQL row locks required')
        formal = FormalizacionCreditoPrestador.objects.create(origen_credito_prestador=self.origen,
            credito=self.origen.credito, credito_libranza=self.origen.credito_libranza,
            clave_idempotencia='mutuo-concurrente-sintetico', version_origen=self.origen.gate_version)
        barrera = Barrier(2)

        def generar():
            close_old_connections()
            try:
                local = FormalizacionCreditoPrestador.objects.get(pk=formal.pk)
                barrera.wait(timeout=20)
                return documento.generar_mutuo(local).pk
            finally:
                close_old_connections()

        with TemporaryDirectory() as temporal, override_settings(MEDIA_ROOT=temporal):
            with patch.object(documento, 'construir_campos', return_value=campos_sinteticos()), patch.object(
                    documento, 'convertir_pdf', return_value=b'%PDF-1.4\nSYNTHETIC LOCK TEST ONLY') as conversion:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    futures = [pool.submit(generar), pool.submit(generar)]
                    ids = [f.result(timeout=60) for f in futures]
            self.assertEqual(ids[0], ids[1])
            self.assertEqual(Pagare.objects.filter(credito=self.origen.credito).count(), 1)
            conversion.assert_called_once()

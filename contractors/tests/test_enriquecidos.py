"""Desde JSON HTTP sintético hasta la auditoría y el estado de la solicitud."""

from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.template.defaultfilters import floatformat
from django.test import TestCase, override_settings

from contractors.datacredito.adapter import consultar_proveedor_datacredito_prestador
from contractors.datacredito.enriquecidos import VERSION_INDICATIVA, aplica_perfil, puntaje_pn
from integrations.datacredito.dto import ResultadoMiDecisorRawSeguro
from integrations.datacredito.normalizadores import normalizar_midecisor_pn
from integrations.datacredito.settings import obtener_configuracion_datacredito
from contractors.services.evaluacion_formal import _contexto_consulta, evaluar_solicitud_prestador
from contractors.tests.test_pipeline_financiero_e2e import (
    CONFIGURACION_DATACREDITO_PRUEBA, FixturePipelineFinanciero, hdc_fixtures,
)
from integrations.tests.test_midecisor_shadow import fixture_hc14_tx05_sintetico


@override_settings(
    **CONFIGURACION_DATACREDITO_PRUEBA, DATACREDITO_HDC_CHANNEL_NAME='CONEXRED-01',
    DATACREDITO_HDC_PRODUCT_ID_EXPLICIT=True, DATACREDITO_HDC_INFO_ACCOUNT_TYPE_EXPLICIT=True,
    DATACREDITO_HDC_CHANNEL_TYPE='42', ALLOWED_HOSTS=['testserver', 'localhost', 'contratistas.localhost'],
    SECURE_SSL_REDIRECT=False, CONTRACTORS_CONTRACT_AI_ENABLED=False, OPENAI_API_KEY='',
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
)
class ModulosPrestadoresTest(FixturePipelineFinanciero, TestCase):
    def setUp(self):
        super().setUp()
        alcance = override_settings(PRESTADORES_CENTRALES_ENRIQUECIDAS_UAT_ID=str(self.solicitud.pk))
        alcance.enable()
        self.addCleanup(alcance.disable)
        self.pn = fixture_hc14_tx05_sintetico()
        self.info = self.pn['content']['infoTransaccion']
        self.info.update(tipoIdDigitado='CC', numeroIdDigitado=self.solicitud.numero_documento)
        self.datos = self.pn['content']['respuesta']
        self.hdc = hdc_fixtures.HDCPlusNormalizacionDualTest._payload_hdc(mora=0, dias=0)
        self.informe = self.hdc['ReportHDCplus']
        self.informe['identifyingAttributes'] = {
            'personIdNumber': self.solicitud.numero_documento, 'personIdType': 1,
        }
        for i, item in enumerate(self.informe['liabilities']):
            item['values'][0]['valueMonthlyPayment'] = '500000' if i == 0 else '0'
        self.http = {}
        for cliente, respuesta in [('decisor', self.pn), ('historial', self.hdc)]:
            ruta = f'integrations.datacredito.{cliente}_client.'
            sesion = MagicMock()
            sesion.post.return_value.status_code = 200
            sesion.post.return_value.json.return_value = respuesta
            self.http[cliente] = sesion.post
            for funcion, valor in [('crear_session_datacredito', sesion), ('obtener_token_cacheado', MagicMock())]:
                mock = patch(ruta + funcion, return_value=valor)
                mock.start()
                self.addCleanup(mock.stop)

    def evaluar_modulos(self, *, carga=True, puntaje=True):
        def evaluar():
            return evaluar_solicitud_prestador(self.solicitud, solicitado_por=self.staff)

        auditoria = evaluar().auditoria
        self.solicitud.refresh_from_db()
        self.assertEqual(auditoria.resultado, 'REQUIERE_REVISION_MANUAL')
        self.assertEqual(self.solicitud.estado, self.solicitud.Estado.EN_REVISION_MANUAL)
        self.assertTrue(self.solicitud.revisiones_manuales.exists())
        self.assertFalse(auditoria.evaluacion_centrales_completa)
        componentes = auditoria.snapshot_salida['score_resultado']['componentes']
        disponibles = {c['nombre']: c['disponible'] for c in componentes}
        self.assertEqual(disponibles['hdcplus'], carga)
        self.assertEqual(disponibles['datacredito_score'], puntaje)
        self.assertEqual(auditoria.capacidad_disponible, Decimal('2500000') if carga else None)
        self.assertEqual(auditoria.score, Decimal('710.76') if carga and puntaje else None)
        for snapshot, usable, servicio in (
            (auditoria.snapshot_midecisor, puntaje, 'decisor'),
            (auditoria.snapshot_hdcplus, carga, 'historial'),
        ):
            self.assertEqual(snapshot.estado, 'EXITOSO' if usable else 'SIN_INFORMACION')
            datos = snapshot.resultado_normalizado
            self.assertEqual(datos['version_normalizador'], VERSION_INDICATIVA)
            self.assertEqual(datos['servicio_fuente'], servicio)
            self.assertNotIn(self.solicitud.numero_documento, str(datos))
            self.assertEqual(datos['score_externo'], 667 if servicio == 'decisor' and puntaje else None)
            self.assertEqual(datos['cuota_mensual_total'], '500000' if servicio == 'historial' and carga else None)
        self.assertEqual(evaluar().auditoria.pk, auditoria.pk)
        for post in self.http.values():
            post.assert_called_once()
        self.assert_no_aprueba(auditoria)
        return auditoria

    @staticmethod
    def cuenta(estado, cuota):
        return {
            'status': {'account': {'businessAccountStatus': estado}},
            'values': [] if cuota is None else [{'valueMonthlyPayment': cuota}],
        }

    def detalle(self):
        return self.client.get(f'/gestion/prestadores/{self.solicitud.pk}/', HTTP_HOST=self.host)

    def revisar_00(self, cuentas, esperado):
        self.informe['liabilities'] = [self.cuenta(*fila) for fila in cuentas]
        auditoria = self.evaluar_modulos(carga=False)
        auditoria.refresh_from_db()
        self.assertEqual(self.solicitud.revisiones_manuales.get().auditoria_predecision_id, auditoria.pk)
        self.assertEqual(self.solicitud.auditorias_predecision.count(), 1)
        self.assertIsNone(auditoria.cuota_mensual_hdc)
        self.assertIsNone(auditoria.capacidad_disponible)
        self.assertIsNone(auditoria.score)
        self.assertTrue(any(a.startswith('hdc:estado_00:') for a in
                            auditoria.snapshot_hdcplus.resultado_normalizado['alertas']))
        salida = auditoria.snapshot_salida
        self.assertEqual(salida['capacidad_provisional_00'], esperado)
        self.assertNotIn('capacidad_provisional_00', salida['score_resultado'])
        self.assertIsNone(salida.get('oferta'))
        self.client.force_login(self.staff)
        respuesta = self.detalle()
        self.assertContains(respuesta, 'Capacidad provisional mensual')
        self.assertContains(respuesta, 'Estado 00: sin reporte')
        self.assertContains(respuesta, 'Capacidad confirmada')
        self.assertEqual(respuesta.context['auditoria_detalle']['proyeccion_00']['mensual'], esperado)
        texto = 'Indeterminada' if esperado is None else 'COP ' + floatformat(esperado, '2g')
        self.assertContains(respuesta, f'<strong>{texto}</strong>', html=True)
        for post in self.http.values():
            post.assert_called_once()

    def test_proyeccion_00_cerrada_sin_cuota_y_permisos(self):
        self.revisar_00([('00', 500000), ('03', None)], '2500000.00')
        for ambiente, perfil in [('uat', ''), ('uat', 'otra'), ('prod', str(self.solicitud.pk))]:
            with self.settings(DATACREDITO_ENVIRONMENT=ambiente, PRESTADORES_CENTRALES_ENRIQUECIDAS_UAT_ID=perfil):
                self.assertNotContains(self.detalle(), 'Capacidad provisional mensual')
        lector = get_user_model().objects.create_user('lector-uat', is_staff=True)
        lector.user_permissions.add(Permission.objects.get(codename='can_view_contractor_review_queue'))
        self.client.force_login(lector)
        respuesta = self.detalle()
        self.assertNotContains(respuesta, 'Capacidad provisional mensual')
        self.assertNotIn('proyeccion_00', respuesta.context['auditoria_detalle'])
        self.client.force_login(self.usuario)
        portal = self.client.get('/mi-credito/', HTTP_HOST=self.host)
        self.assertNotContains(portal, 'Capacidad provisional mensual')
        self.assertNotContains(portal, 'capacidad_provisional_00')
        self.assertNotContains(portal, 'cuotas_proyeccion_00')

    def test_proyeccion_00_con_vigente(self):
        self.revisar_00([('01', 700000), ('00', 500000), ('03', None)], '1800000.00')

    def test_proyeccion_00_dos_potenciales_hdc14(self):
        self.informe['productResult']['responseCode'] = '14'
        self.revisar_00([('00', 500000), ('00', 250000)], '2250000.00')

    def test_proyeccion_00_cero_calculado(self):
        self.revisar_00([('00', 3100000)], '0.00')

    def test_proyeccion_00_sin_cuota(self):
        self.revisar_00([('00', None)], None)

    def test_proyeccion_00_vigente_incompleta(self):
        self.revisar_00([('00', 500000), ('01', None)], None)

    def test_proyeccion_00_estado_adicional_desconocido(self):
        self.revisar_00([('00', 500000), ('04', 300000)], None)

    def test_proyeccion_00_cuota_ambigua(self):
        self.revisar_00([('00', '50,50')], None)

    def test_proyeccion_00_descripcion_contradictoria_y_origen_invalido(self):
        cuenta = self.cuenta('00', 500000)
        self.informe['liabilities'] = [cuenta]
        cuenta['status']['account']['businessAccountStatusDesc'] = 'PAGO TOTAL'
        self.assertEqual(self.consultar('historial').resultado_normalizado.cuotas_proyeccion_00, {})
        cuenta['status']['account'].pop('businessAccountStatusDesc')
        self.informe.pop('identifyingAttributes')
        resultado = self.consultar('historial')
        self.assertEqual(resultado.estado_snapshot, 'ERROR_PERMANENTE')
        self.assertIsNone(resultado.resultado_normalizado.cuotas_proyeccion_00)

    def test_proyeccion_00_sin_ingreso_evaluable(self):
        with patch('contractors.services.ingreso_evaluable.resolver_ingreso_evaluable', return_value=None):
            self.revisar_00([('00', 500000)], None)

    def test_proyeccion_00_perfil_apagado(self):
        self.informe['liabilities'] = [self.cuenta('00', 500000)]
        with self.settings(PRESTADORES_CENTRALES_ENRIQUECIDAS_UAT_ID=''):
            auditoria = evaluar_solicitud_prestador(self.solicitud, solicitado_por=self.staff).auditoria
            self.assertNotIn('cuotas_proyeccion_00', auditoria.snapshot_hdcplus.resultado_normalizado)
            self.assertNotIn('capacidad_provisional_00', auditoria.snapshot_salida)
            self.assertEqual(auditoria.resultado, 'NO_EVALUABLE')
            self.assert_no_aprueba(auditoria)
            self.client.force_login(self.staff)
            self.assertNotContains(self.detalle(), 'Capacidad provisional mensual')

    def test_referencia_hc14_tx05_con_hdc13(self):
        auditoria = self.evaluar_modulos()
        self.assertEqual(auditoria.snapshot_midecisor.codigo_funcional, 'HC14_TX05')
        self.assertEqual(auditoria.snapshot_hdcplus.codigo_funcional, '13')
        self.assertNotIn('ProductId', self.http['decisor'].call_args.kwargs['headers'])

    def test_hdc14_con_obligaciones(self):
        self.informe['productResult']['responseCode'] = '14'
        self.assertEqual(self.evaluar_modulos().snapshot_hdcplus.codigo_funcional, '14')

    def test_hdc13_estado_indeterminado_y_cuota_ausente_misma_cuenta(self):
        item = self.informe['liabilities'][0]
        item['status']['account'] = {'businessAccountStatus': '04'}
        item['values'][0].pop('valueMonthlyPayment')
        datos = self.evaluar_modulos(carga=False).snapshot_hdcplus.resultado_normalizado
        self.assertEqual(datos['alertas'], ['hdc:estado_04:cuota_ausente'])

    def test_hdc13_mismos_contadores_pero_cuota_ausente_en_cuenta_cerrada(self):
        primera, segunda = self.informe['liabilities']
        primera['status']['account'] = {'businessAccountStatus': '04'}
        segunda['status']['account'] = {'businessAccountStatus': '03'}
        segunda['values'] = []
        datos = self.evaluar_modulos(carga=False).snapshot_hdcplus.resultado_normalizado
        self.assertCountEqual(datos['alertas'], [
            'hdc:estado_04:cuota_presente', 'hdc:cerrada:cuota_ausente',
        ])

    def test_tabla_41_no_infiere_cierre_ni_expone_texto_libre(self):
        item = self.informe['liabilities'][0]
        for codigo, motivo in [(0, '00'), ('04', '04'), ('07', '07'), ('10', '10'),
                               ('privado', 'otro'), (None, 'ausente')]:
            with self.subTest(codigo=codigo):
                item['status']['account'] = {
                    'businessAccountStatus': codigo, 'businessAccountStatusDesc': 'dato privado',
                }
                dato = self.consultar('historial').resultado_normalizado
                self.assertEqual(dato.alertas, (f'hdc:estado_{motivo}:cuota_presente',))
                self.assertIsNone(dato.cuota_mensual_total)

    def test_hdc14_cuota_vigente_invalida_y_cero_explicito(self):
        self.informe['productResult']['responseCode'] = '14'
        valor = self.informe['liabilities'][0]['values'][0]
        for cuota, motivo in [(None, 'ausente'), ('NaN', 'invalida'), ('1,50', 'invalida')]:
            with self.subTest(cuota=cuota):
                valor['valueMonthlyPayment'] = cuota
                dato = self.consultar('historial').resultado_normalizado
                self.assertEqual(dato.alertas, (f'hdc:vigente:cuota_{motivo}',))
                self.assertIsNone(dato.cuota_mensual_total)
        valor['valueMonthlyPayment'] = '0'
        self.assertEqual(self.consultar('historial').resultado_normalizado.cuota_mensual_total, '0')

    def test_diagnostico_solo_para_perfil_y_origen_validos(self):
        self.informe['liabilities'][0]['values'] = []
        with override_settings(PRESTADORES_CENTRALES_ENRIQUECIDAS_UAT_ID=''):
            self.assertNotIn('hdc:vigente:cuota_ausente',
                             self.consultar('historial').resultado_normalizado.alertas)
        self.informe.pop('identifyingAttributes')
        resultado = self.consultar('historial')
        self.assertEqual(resultado.estado_snapshot, 'ERROR_PERMANENTE')
        self.assertFalse(resultado.resultado_normalizado.alertas)

    def test_solo_score_sin_obligaciones_no_infiere_cuota_de_midecisor(self):
        self.informe['productResult']['responseCode'] = '14'
        self.informe.pop('liabilities')
        auditoria = self.evaluar_modulos(carga=False)
        self.assertIn('midecisor:puntaje_indicativo_parcial',
                      auditoria.snapshot_midecisor.resultado_normalizado['alertas'])

    def test_hdc09_y_hc14_tx05_conservan_puntaje_sin_capacidad(self):
        self.informe['productResult']['responseCode'] = '09'
        self.informe.pop('liabilities')
        auditoria = self.evaluar_modulos(carga=False)
        self.assertEqual(auditoria.snapshot_hdcplus.codigo_funcional, '09')
        self.assertEqual(auditoria.snapshot_midecisor.codigo_funcional, 'HC14_TX05')

    def sobre_pn(self):
        return ResultadoMiDecisorRawSeguro(
            status_code=200, raw_sanitizado=self.pn, response_code='14', codigo_funcional='HC14_TX05',
            metadata_segura={'endpoint': 'midecisor', 'tipo_persona': 'persona_natural',
                             'status_code': 200, 'titular_coincide': True},
        )

    def test_parcial_es_indicativo_no_informe_ni_oferta(self):
        sobre = self.sobre_pn()
        with self.assertRaisesRegex(ValueError, 'sobre_pn_requerido'):
            normalizar_midecisor_pn(self.pn, admitir_puntaje=puntaje_pn)
        self.assertEqual(normalizar_midecisor_pn(sobre).estado, 'ERROR_TECNICO')
        r = normalizar_midecisor_pn(sobre, admitir_puntaje=puntaje_pn)
        self.assertEqual(r.estado, 'PARCIAL_INDICATIVO')
        self.assertEqual(r.metadata_segura['estado'], r.estado)
        self.assertEqual(r.score_midecisor, 667)
        self.assertTrue(r.requiere_revision_manual)
        self.assertFalse(r.disponible)
        for valor in (r.error_tipo, r.viable, r.monto_sugerido, r.ingreso_estimado, r.valor_cuota_total):
            self.assertIsNone(valor)

    def test_hc14_sin_puntaje_no_es_error_tecnico(self):
        for datos in ({}, {'validacion': {'conInformacion': False}},
                      {'validacion': {'conInformacion': True}, 'informacionRiesgo': {
                          'score': '667', 'conInformacion': True, 'descripcionScore': 'Sin información'}}):
            with self.subTest(modulos=list(datos)):
                self.pn['content']['respuesta'] = datos
                r = normalizar_midecisor_pn(self.sobre_pn(), admitir_puntaje=puntaje_pn)
                self.assertEqual(r.estado, 'EXITOSA_SIN_INFORMACION')
                self.assertIsNone(r.error_tipo)
                self.assertIsNone(r.score_midecisor)
                self.assertTrue(r.requiere_revision_manual)
                self.assertEqual(self.consultar().estado_snapshot, 'SIN_INFORMACION')

    def test_hc09_tx07_con_error_global_no_recupera_puntaje(self):
        self.info['codigosRespuesta'] = [{'clave': 'HC', 'valor': '09'}, {'clave': 'TX', 'valor': '07'}]
        self.info['msjExcepcion'] = 'error de ensayo'
        self.datos.clear()
        r = self.consultar()
        self.assertEqual(r.estado_snapshot, 'ERROR_PERMANENTE')
        self.assertEqual(r.error_tipo, 'RESPUESTA_INVALIDA')
        self.assertIsNone(r.resultado_normalizado.score_externo)

    def test_hc14_sin_validacion_con_puntaje_es_inconsistente(self):
        self.datos.pop('validacion')
        r = self.consultar()
        self.assertEqual(r.estado_snapshot, 'ERROR_PERMANENTE')
        self.assertIsNone(r.resultado_normalizado.score_externo)

    def test_puntaje_con_error_en_riesgo_no_se_conserva(self):
        self.datos['informacionRiesgo']['errorCode'] = 'ERROR_LOCAL'
        r = self.consultar()
        self.assertEqual(r.estado_snapshot, 'SIN_INFORMACION')
        self.assertIsNone(r.resultado_normalizado.score_externo)

    def test_apagado_y_prod_no_adoptan_parcial(self):
        for ambiente, referencia in [('uat', ''), ('prod', str(self.solicitud.pk))]:
            with self.subTest(ambiente=ambiente), self.settings(
                DATACREDITO_ENVIRONMENT=ambiente, PRESTADORES_CENTRALES_ENRIQUECIDAS_UAT_ID=referencia,
            ):
                r = self.consultar()
                self.assertEqual(r.estado_snapshot, 'ERROR_PERMANENTE')
                self.assertEqual(r.error_codigo, 'respuesta_funcional_indeterminada')
                self.assertIsNone(r.resultado_normalizado.score_externo)

    def test_parcial_aisla_reserva_del_perfil_anterior(self):
        def claves():
            return _contexto_consulta(self.solicitud, servicios=tuple(self.http))['fingerprints']

        actuales = claves()
        for version in ('pn-uat-indicativa-v1', 'pn-uat-indicativa-v2'):
            with patch('contractors.services.datacredito_evaluacion.VERSION_INDICATIVA', version):
                anteriores = claves()
            for servicio in self.http:
                self.assertNotEqual(actuales[servicio], anteriores[servicio])
                self.http[servicio].assert_not_called()

    def test_cuota_parcial(self):
        self.informe['liabilities'][1]['values'][0].pop('valueMonthlyPayment')
        self.evaluar_modulos(carga=False)

    def test_solo_obligaciones(self):
        self.datos.pop('informacionRiesgo')
        self.evaluar_modulos(puntaje=False)

    def test_hdc14_y_hc14_sin_modulos(self):
        self.datos.clear()
        self.informe['productResult']['responseCode'] = '14'
        self.informe['liabilities'] = []
        self.evaluar_modulos(carga=False, puntaje=False)

    def test_score_con_descripcion_sin_informacion(self):
        self.datos['informacionRiesgo'].update(
            score='7', descripcionScore='No se encuentra información para calcular un puntaje',
        )
        self.evaluar_modulos(puntaje=False)

    def test_contradiccion_local_no_anula_hdc(self):
        self.datos['informacionRiesgo']['conInformacion'] = False
        self.evaluar_modulos(puntaje=False)

    def test_global_contradictoria(self):
        self.info['codigosRespuesta'].append({'clave': 'TX', 'valor': '14'})
        auditoria = evaluar_solicitud_prestador(self.solicitud, solicitado_por=self.staff).auditoria
        self.assertEqual(auditoria.snapshot_midecisor.estado, 'ERROR_PERMANENTE')
        self.assertIsNone(auditoria.score)
        self.assert_no_aprueba(auditoria)

    def consultar(self, servicio='decisor'):
        return consultar_proveedor_datacredito_prestador(self.solicitud, servicio=servicio)

    def test_titular_ajeno_o_ausente(self):
        self.info['numeroIdDigitado'] = '000001'
        self.informe.pop('identifyingAttributes')
        for servicio in self.http:
            self.assertEqual(self.consultar(servicio).estado_snapshot, 'ERROR_PERMANENTE')

    def test_error_tx14_y_temporal(self):
        self.info['codigosRespuesta'][1]['valor'] = '14'
        self.assertEqual(self.consultar().estado_snapshot, 'ERROR_PERMANENTE')
        self.info['codigosRespuesta'][1]['valor'] = '23'
        self.assertEqual(self.consultar().estado_snapshot, 'ERROR_TRANSITORIO')

    def test_cache_indicativa_separada_de_la_ordinaria(self):
        def claves():
            return _contexto_consulta(self.solicitud, servicios=tuple(self.http))['fingerprints']

        indicativas = claves()
        with self.settings(PRESTADORES_CENTRALES_ENRIQUECIDAS_UAT_ID=''):
            ordinarias = claves()
        for servicio in self.http:
            self.assertNotEqual(ordinarias[servicio], indicativas[servicio])
            self.http[servicio].assert_not_called()

    def test_fuera_de_alcance(self):
        with self.settings(PRESTADORES_CENTRALES_ENRIQUECIDAS_UAT_ID='otro'):
            self.assertEqual(self.consultar().estado_snapshot, 'ERROR_PERMANENTE')

    @override_settings(DATACREDITO_ENVIRONMENT='prod')
    def test_no_amplia_alcance_a_produccion(self):
        self.assertFalse(aplica_perfil(self.solicitud, obtener_configuracion_datacredito()))

    def test_mora_y_cuota_en_modulo_sin_validez_no_sustituyen_hdc(self):
        self.datos['comportamientoCrediticio']['indicadoresValores']['msjExcepcion'] = 'error'
        resultado = self.consultar().resultado_normalizado
        self.assertEqual(resultado.score_externo, 667)
        self.assertIsNone(resultado.cuota_mensual_total)
        self.assertIsNone(resultado.ingreso_estimado_midecisor)
        self.assertFalse(resultado.ingreso_estimado_modulo_valido)

    def test_producto_y_canal_devueltos_contradictorios(self):
        for clave in ('originatorChannelType', 'productId', 'infoAccountType'):
            self.informe[clave] = 'otro'
            self.assertEqual(self.consultar('historial').estado_snapshot, 'ERROR_PERMANENTE')
            self.informe.pop(clave)

    def test_importe_ambiguo_no_se_convierte_a_entero(self):
        self.informe['liabilities'][0]['values'][0]['valueMonthlyPayment'] = '500000,00'
        self.evaluar_modulos(carga=False)

    def test_estado_cerrado_con_descripcion_vigente_no_reduce_carga(self):
        self.informe['liabilities'][0]['status']['account']['businessAccountStatus'] = '03'
        self.evaluar_modulos(carga=False)

    def test_tx_acreditada_no_corrige_error_global(self):
        self.info['msjExcepcion'] = 'error'
        self.assertEqual(self.consultar().estado_snapshot, 'ERROR_PERMANENTE')
        self.info.pop('msjExcepcion')
        self.pn['status'] = 'REJECTED'
        self.assertEqual(self.consultar().estado_snapshot, 'ERROR_PERMANENTE')

    def test_hc13_descripcion_y_score_invalidos(self):
        self.info['codigosRespuesta'][0]['valor'] = '13'
        riesgo = self.datos['informacionRiesgo']
        riesgo['descripcionScore'] = 'Sin información'
        self.assertEqual(self.consultar().estado_snapshot, 'SIN_INFORMACION')
        riesgo.pop('descripcionScore')
        for valor in ('-1', '1001', '667.8', True, 'NaN'):
            riesgo['score'] = valor
            self.assertIsNone(self.consultar().resultado_normalizado.score_externo)

    def test_no_adopta_defaults_ni_credenciales_heredadas(self):
        for cambios in ({'DATACREDITO_HDC_PRODUCT_ID_EXPLICIT': False},
                        {'DATACREDITO_HDC_INFO_ACCOUNT_TYPE_EXPLICIT': False},
                        {'DATACREDITO_DECISOR_TOKEN_USERNAME': ''}):
            with self.settings(**cambios), self.assertRaises(ValueError):
                self.consultar()
        self.http['decisor'].assert_not_called()

    def test_perfil_invalido_no_envia(self):
        for clave in ('HDC_PRODUCT_ID', 'HDC_INFO_ACCOUNT_TYPE', 'HDC_CHANNEL_TYPE',
                      'HDC_CHANNEL_NAME', 'MIDECISOR_URL', 'HISTORIAL_URL'):
            with self.settings(**{'DATACREDITO_' + clave: 'otro'}):
                with self.assertRaises(ValueError):
                    self.consultar()
        for post in self.http.values():
            post.assert_not_called()

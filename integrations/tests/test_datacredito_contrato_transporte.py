from dataclasses import replace
from unittest.mock import Mock, patch

from django.test import SimpleTestCase, override_settings

from integrations.datacredito import auth
from integrations.datacredito.decisor_client import consultar_midecisor_persona_natural as decisor
from integrations.datacredito.dto import EntradaHistorialCredito, EntradaMiDecisor, TokenDatacredito
from integrations.datacredito.exceptions import DatacreditoAuthError, DatacreditoConfigError, DatacreditoProviderError
from integrations.datacredito.historial_client import consultar_historial_credito as historial
from integrations.tests.test_datacredito_proxy import CONFIGURACION_HTTP_PRUEBA


@override_settings(**CONFIGURACION_HTTP_PRUEBA)
class ContratoTransporteTest(SimpleTestCase):
    def setUp(self):
        self.http = Mock()
        self.respuesta = self.http.post.return_value
        self.respuesta.status_code = 200
        self.token = TokenDatacredito('token-simulado', expires_in=300)
        for modulo in ('historial_client', 'decisor_client'):
            p = patch(f'integrations.datacredito.{modulo}.obtener_token_cacheado', return_value=self.token)
            p.start()
            self.addCleanup(p.stop)
        self.hdc = EntradaHistorialCredito('CC', '00000001', 'PRUEBA')
        self.mid = EntradaMiDecisor('CC', '00000001', 'PRUEBA')

    def test_los_cuatro_post_no_siguen_redireccion_ni_reenvian(self):
        self.respuesta.status_code = 307
        self.respuesta.json.return_value = {'access_token': 'simulado'}
        for error, llamada in (
            (DatacreditoAuthError, lambda: auth.generar_token(session=self.http)),
            (DatacreditoAuthError, lambda: auth.revocar_token(self.token, session=self.http)),
            (DatacreditoProviderError, lambda: historial(self.hdc, session=self.http)),
            (DatacreditoProviderError, lambda: decisor(self.mid, session=self.http)),
        ):
            self.http.reset_mock()
            with self.subTest(llamada=llamada), self.assertRaises(error):
                llamada()
            self.http.post.assert_called_once()
            self.assertIs(self.http.post.call_args.kwargs['allow_redirects'], False)

    def test_destinos_y_ambiente_se_validan_antes_de_usar_credenciales(self):
        for ajustes in ({'DATACREDITO_ENVIRONMENT': 'sin-definir'},
                        {'DATACREDITO_TOKEN_URL': 'https://example.invalid/token'},
                        {'DATACREDITO_REVOKE_TOKEN_URL': 'https://example.invalid/revoke'},
                        {'DATACREDITO_MIDECISOR_URL': 'https://prod-api.datacredito.com.co/co/cs/midecisor/v1/client'},
                        {'DATACREDITO_HISTORIAL_URL': 'https://api.datacredito.com.co/cs/credit-history/v1/hdcplus'}):
            with self.subTest(ajustes=ajustes), override_settings(**ajustes), self.assertRaises(DatacreditoConfigError):
                auth.generar_token(session=self.http)
            self.http.post.assert_not_called()

    def test_oauth_rechaza_tipo_o_vigencia_invalidos(self):
        for cambio in ({'access_token': ['valor']}, {'access_token': '  '}, {'access_token': 'a\nb'},
                       {'token_type': 'Otro'}, {'expires_in': 0}, {'expires_in': -4}, {'expires_in': True}):
            self.respuesta.json.return_value = {'access_token': 'token-ensayo', 'expires_in': '1800', **cambio}
            with self.subTest(cambio=cambio), self.assertRaises(DatacreditoAuthError):
                auth.generar_token(session=self.http)

    def test_hdc_malformado_o_codigo_no_controlado_conserva_http_no_payload(self):
        for datos in (None, [], {'ReportHDCplus': ['dato-privado']},
                      {'responseCode': 'dato-privado'}, {'ReportHDCplus': {'productResult': {'responseCode': '13'}},
                                                          'responseCode': '14'}):
            self.respuesta.json.side_effect = ValueError('dato-privado') if datos is None else None
            self.respuesta.json.return_value = datos
            with self.subTest(datos=datos), self.assertRaises(DatacreditoProviderError) as error:
                historial(self.hdc, session=self.http)
            self.assertEqual(error.exception.http_status, 200)
            self.assertNotIn('dato-privado', str(error.exception))

    def test_dto_y_eco_del_proveedor_no_exponen_titular_o_credencial(self):
        from integrations.datacredito.decisor_client import _sanitizar_raw

        for dto in (self.mid, self.hdc):
            self.assertNotIn('00000001', repr(dto))
            self.assertNotIn('PRUEBA', repr(dto))
        self.assertEqual(_sanitizar_raw({'contenido': [{'APELLIDORAZONSOCIAL': 'persona',
            'REFRESH_TOKEN': 'secreto', 'NumeroIdentificacion': 'persona', 'score': 701}]}),
            {'contenido': [{'score': 701}]})

    def test_no_consulta_con_identificacion_o_apellido_ausentes(self):
        for cliente, dto, campo in ((historial, self.hdc, 'apellido'), (decisor, self.mid, 'apellido_razon_social')):
            for nombre in (campo, 'numero_identificacion'):
                with self.subTest(campo=nombre), self.assertRaises(DatacreditoConfigError):
                    cliente(replace(dto, **{nombre: ' '}), session=self.http)
            self.http.post.assert_not_called()

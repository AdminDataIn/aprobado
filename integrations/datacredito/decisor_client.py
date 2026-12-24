import requests

from integrations.datacredito.auth import SERVICIO_DECISOR, invalidar_token, obtener_token_cacheado, validar_consumo_real_habilitado
from integrations.datacredito.dto import EntradaMiDecisor, ResultadoMiDecisorRawSeguro
from integrations.datacredito.exceptions import DatacreditoProviderError, DatacreditoTimeoutError
from integrations.datacredito.http import crear_session_datacredito
from integrations.datacredito.identificacion import coincide_titular
from integrations.datacredito.normalizadores import _codigos_midecisor, _normalizar_codigo_midecisor
from integrations.datacredito.settings import obtener_configuracion_datacredito


def consultar_midecisor_persona_natural(entrada: EntradaMiDecisor, session=None, *, cotejar=False):
    return _consultar_midecisor(entrada, tipo_persona='persona_natural', session=session, cotejar=cotejar)


def consultar_midecisor_persona_juridica(entrada: EntradaMiDecisor, session=None):
    return _consultar_midecisor(entrada, tipo_persona='persona_juridica', session=session)


def _consultar_midecisor(entrada, tipo_persona, session=None, *, cotejar=False):
    configuracion = validar_consumo_real_habilitado(obtener_configuracion_datacredito())
    payload = entrada.como_payload()
    cliente_http = session if session is not None else crear_session_datacredito(configuracion)
    token = obtener_token_cacheado(servicio=SERVICIO_DECISOR, session=cliente_http)
    headers = {
        'Authorization': token.authorization_header,
        'Content-Type': 'application/json',
    }

    try:
        respuesta = cliente_http.post(
            configuracion.midecisor_url,
            json=payload,
            headers=headers,
            timeout=configuracion.timeout_seconds,
            allow_redirects=False,
        )
    except requests.exceptions.Timeout as exc:
        raise DatacreditoTimeoutError(
            'Timeout consultando MiDecisor DataCredito.',
            servicio='decisor',
            etapa='HTTP',
            error_tipo='TIMEOUT',
            causa_clase=exc.__class__.__name__,
        ) from exc
    except requests.exceptions.RequestException as exc:
        raise DatacreditoProviderError(
            'Error de red consultando MiDecisor DataCredito.',
            servicio='decisor',
            etapa='HTTP',
            error_tipo='ERROR_HTTP',
            causa_clase=exc.__class__.__name__,
        ) from exc

    if not 200 <= respuesta.status_code < 300:
        try:
            codigo_funcional = _codigo_funcional_midecisor(respuesta.json())
        except ValueError:
            codigo_funcional = None
        if respuesta.status_code == 401:
            invalidar_token(token, SERVICIO_DECISOR)
        # No automatic replay of a potentially billable consultation.
        raise DatacreditoProviderError(
            f'Error MiDecisor DataCredito status={respuesta.status_code}.',
            servicio='decisor',
            etapa='HTTP',
            http_status=respuesta.status_code,
            codigo_funcional=codigo_funcional,
            error_tipo='HTTP_ERROR',
        )

    try:
        cuerpo = respuesta.json()
        if not isinstance(cuerpo, dict):
            raise ValueError
    except ValueError as exc:
        raise DatacreditoProviderError(
            'Respuesta MiDecisor DataCredito no es JSON valido.',
            servicio='decisor',
            etapa='PARSEO_JSON',
            http_status=respuesta.status_code,
            error_tipo='ERROR_PARSEO_JSON',
            causa_clase=exc.__class__.__name__,
        ) from None
    response_code = _buscar_response_code(cuerpo)
    evidencia = {}
    if cotejar:
        contenido = cuerpo.get('content')
        info = contenido.get('infoTransaccion') if isinstance(contenido, dict) else None
        evidencia['titular_coincide'] = isinstance(info, dict) and coincide_titular(
            entrada, info.get('numeroIdDigitado'), info.get('tipoIdDigitado')
        )
    return ResultadoMiDecisorRawSeguro(
        status_code=respuesta.status_code,
        response_code=response_code,
        codigo_funcional=_codigo_funcional_midecisor(cuerpo),
        raw_sanitizado=_sanitizar_raw(cuerpo),
        metadata_segura={
            **evidencia,
            'tipo_persona': tipo_persona,
            'endpoint': 'midecisor',
            'status_code': respuesta.status_code,
            'codigo_funcional': _codigo_funcional_midecisor(cuerpo),
            'documento_enmascarado': _enmascarar_documento(entrada.numero_identificacion),
        },
    )


def _sanitizar_raw(cuerpo):
    if not isinstance(cuerpo, dict):
        return {}
    prohibidas = {
        'numeroIdentificacion',
        'identificacion',
        'documento',
        'numeroIdDigitado',
        'apellidoDigitado',
        'apellidoRazonSocial',
        'refresh_token',
        'access_token',
        'client_secret',
        'password',
    }
    return _sanitizar_valor(cuerpo, {clave.casefold() for clave in prohibidas})


def _sanitizar_valor(valor, prohibidas):
    if isinstance(valor, dict):
        return {
            clave: _sanitizar_valor(subvalor, prohibidas)
            for clave, subvalor in valor.items()
            if str(clave).casefold() not in prohibidas
        }
    if isinstance(valor, list):
        return [_sanitizar_valor(item, prohibidas) for item in valor]
    return valor


def _buscar_response_code(cuerpo):
    if not isinstance(cuerpo, dict):
        return None
    codigo_hc = _codigo_midecisor(cuerpo, 'HC')
    if codigo_hc is not None:
        return str(codigo_hc)
    for clave in ('responseCode', 'response_code', 'codigoRespuesta'):
        if clave in cuerpo:
            return _normalizar_codigo_midecisor(cuerpo[clave])
    for valor in cuerpo.values():
        if isinstance(valor, dict):
            encontrado = _buscar_response_code(valor)
            if encontrado is not None:
                return encontrado
    return None


def _codigo_funcional_midecisor(cuerpo):
    codigo_hc = _codigo_midecisor(cuerpo, 'HC')
    codigo_tx = _codigo_midecisor(cuerpo, 'TX')
    if codigo_hc and codigo_tx:
        return f'HC{codigo_hc}_TX{codigo_tx}'
    if codigo_hc:
        return f'HC{codigo_hc}'
    if codigo_tx:
        return f'TX{codigo_tx}'
    return None


def _codigo_midecisor(cuerpo, clave_buscada):
    if not isinstance(cuerpo, dict):
        return None
    content = cuerpo.get('content')
    info = content.get('infoTransaccion') if isinstance(content, dict) else None
    return _codigos_midecisor(info).get(clave_buscada)


def _enmascarar_documento(documento):
    texto = str(documento or '')
    if len(texto) <= 4:
        return '*' * len(texto)
    return f"{'*' * (len(texto) - 4)}{texto[-4:]}"

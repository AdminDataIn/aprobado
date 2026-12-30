from collections.abc import Mapping
from dataclasses import replace

from django.utils import timezone

from contractors.datacredito.dto import (
    ResultadoNormalizadoDatacreditoPrestador,
    ResultadoProveedorDatacreditoPrestador,
)
from contractors.datacredito.enriquecidos import (
    VERSION_INDICATIVA, aplica_perfil, diagnosticar_carga_incompleta, obligaciones_hdc,
    perfil_valido, puntaje_pn,
)
from integrations.datacredito.decisor_client import consultar_midecisor_persona_natural
from integrations.datacredito.dto import (
    ESTADO_ERROR_TEMPORAL,
    ESTADO_EXITOSA_CON_INFORMACION,
    ESTADO_EXITOSA_SIN_INFORMACION,
    ESTADO_IDENTIFICACION_NO_ENCONTRADA,
    ESTADO_PARCIAL_INDICATIVO,
    EntradaHistorialCredito,
    EntradaMiDecisor,
)
from integrations.datacredito.historial_client import consultar_historial_credito
from integrations.datacredito.normalizadores import (
    normalizar_historial_credito,
    normalizar_midecisor_pn,
    VERSION_NORMALIZADOR,
)
from integrations.datacredito.settings import obtener_configuracion_datacredito
from integrations.models import ConsultaDatacreditoSnapshot


def consultar_proveedor_datacredito_prestador(solicitud, *, servicio):
    config = obtener_configuracion_datacredito()
    indicativo = aplica_perfil(solicitud, config)
    if indicativo and not perfil_valido(config):
        raise ValueError('perfil_uat_no_verificado')
    opciones = {'cotejar': True} if indicativo else {}
    apellidos = (solicitud.apellidos or '').split()
    apellido = apellidos[0].upper() if apellidos else ''
    if servicio == ConsultaDatacreditoSnapshot.Servicio.DECISOR:
        respuesta = consultar_midecisor_persona_natural(
            EntradaMiDecisor(
                tipo_identificacion=solicitud.tipo_documento,
                numero_identificacion=solicitud.numero_documento,
                apellido_razon_social=apellido,
            ), **opciones,
        )
        codigo_funcional = respuesta.codigo_funcional or respuesta.response_code or ''
    elif servicio == ConsultaDatacreditoSnapshot.Servicio.HISTORIAL:
        respuesta = consultar_historial_credito(
            EntradaHistorialCredito(
                tipo_identificacion=solicitud.tipo_documento,
                numero_identificacion=solicitud.numero_documento,
                apellido=apellido,
            ), **opciones,
        )
        codigo_funcional = respuesta.response_code or ''
    else:
        raise ValueError('servicio_datacredito_no_soportado')

    alertas = ()
    cuotas = None
    try:
        if servicio == ConsultaDatacreditoSnapshot.Servicio.DECISOR:
            normalizado = normalizar_midecisor_pn(
                respuesta, admitir_puntaje=puntaje_pn if indicativo else None,
            )
        else:
            normalizado = normalizar_historial_credito(respuesta.raw_sanitizado)
            if indicativo:
                normalizado = obligaciones_hdc(respuesta, normalizado)
                if normalizado is None and codigo_funcional in ('13', '14'):
                    alertas, cuotas = diagnosticar_carga_incompleta(respuesta)
    except (TypeError, ValueError, ArithmeticError):
        if not indicativo and servicio == 'historial':
            raise
        return ResultadoProveedorDatacreditoPrestador(
            estado_snapshot=ConsultaDatacreditoSnapshot.Estado.ERROR_PERMANENTE,
            resultado_normalizado=ResultadoNormalizadoDatacreditoPrestador(),
            codigo_http=respuesta.status_code,
            codigo_funcional=str(codigo_funcional)[:60],
            error_codigo='respuesta_funcional_indeterminada',
            error_tipo='RESPUESTA_INVALIDA',
        )
    if normalizado is None or (indicativo and normalizado.estado == ESTADO_EXITOSA_SIN_INFORMACION):
        return ResultadoProveedorDatacreditoPrestador(
            estado_snapshot=ConsultaDatacreditoSnapshot.Estado.SIN_INFORMACION,
            resultado_normalizado=ResultadoNormalizadoDatacreditoPrestador(
                servicio_fuente=servicio, version_normalizador=VERSION_INDICATIVA,
                fecha_consulta=timezone.now().isoformat(), alertas=alertas,
                cuotas_proyeccion_00=cuotas,
            ),
            codigo_http=respuesta.status_code,
            codigo_funcional=str(codigo_funcional)[:60],
        )

    if indicativo and normalizado.estado == ESTADO_PARCIAL_INDICATIVO:
        # Éxito de la captura del módulo, no de la evaluación. El perfil fuerza revisión.
        estado = ConsultaDatacreditoSnapshot.Estado.EXITOSO
    elif normalizado.estado == ESTADO_EXITOSA_CON_INFORMACION and normalizado.disponible:
        estado = ConsultaDatacreditoSnapshot.Estado.EXITOSO
    elif normalizado.estado in {
        ESTADO_EXITOSA_SIN_INFORMACION,
        ESTADO_IDENTIFICACION_NO_ENCONTRADA,
    }:
        estado = ConsultaDatacreditoSnapshot.Estado.SIN_INFORMACION
    elif normalizado.estado == ESTADO_ERROR_TEMPORAL:
        estado = ConsultaDatacreditoSnapshot.Estado.ERROR_TRANSITORIO
    else:
        estado = ConsultaDatacreditoSnapshot.Estado.ERROR_PERMANENTE
    resultado = _proyectar_resultado_allowlist(normalizado, servicio=servicio)
    if indicativo:
        resultado = replace(
            resultado, version_normalizador=VERSION_INDICATIVA,
            score_externo=resultado.score_externo if servicio == 'decisor' else None,
            cuota_mensual_total=resultado.cuota_mensual_total if servicio == 'historial' else None,
        )
    if servicio == 'decisor' and estado == ConsultaDatacreditoSnapshot.Estado.EXITOSO:
        # Persist only module integrity, not raw or free provider messages.
        modulo = respuesta.raw_sanitizado
        for clave in ('content', 'respuesta', 'endeudamiento'):
            modulo = modulo.get(clave) if isinstance(modulo, Mapping) else None
        resultado = replace(resultado, ingreso_estimado_modulo_valido=bool(
            isinstance(modulo, Mapping) and modulo.get('conInformacion') is True
            and modulo.get('msjExcepcion') in (None, '') and not indicativo
        ))
    return ResultadoProveedorDatacreditoPrestador(
        estado_snapshot=estado,
        resultado_normalizado=resultado,
        codigo_http=respuesta.status_code,
        codigo_funcional=str(codigo_funcional)[:60],
        error_codigo=(normalizado.metadata_segura.get('error_codigo') or '') if servicio == 'decisor' else '',
        error_tipo=(normalizado.error_tipo or '') if servicio == 'decisor' else '',
    )


def _proyectar_resultado_allowlist(normalizado, *, servicio):
    resumen_hdc = (
        (normalizado.metadata_segura or {}).get('hdc_resumen') or {}
        if servicio == ConsultaDatacreditoSnapshot.Servicio.HISTORIAL
        else {}
    )
    vigentes = _entero_o_none(normalizado.creditos_vigentes)
    cerradas = _entero_o_none(normalizado.creditos_cerrados)
    if resumen_hdc:
        vigentes = _entero_o_none(resumen_hdc.get('liabilities_vigentes'))
        cerradas = _entero_o_none(resumen_hdc.get('liabilities_cerradas'))
    total = None if vigentes is None and cerradas is None else (vigentes or 0) + (cerradas or 0)
    if resumen_hdc:
        total = _entero_o_none(resumen_hdc.get('total_liabilities'))
    score = normalizado.score_midecisor
    if score is None:
        score = normalizado.score
    return ResultadoNormalizadoDatacreditoPrestador(
        score_externo=_entero_o_none(score),
        rango_score=str(normalizado.nivel_riesgo or '') or None,
        total_obligaciones=total,
        saldo_total=_texto_decimal(normalizado.saldo_actual),
        cuota_mensual_total=_texto_decimal(normalizado.valor_cuota_total),
        obligaciones_vigentes=vigentes,
        obligaciones_cerradas=cerradas,
        obligaciones_en_mora=_entero_o_none(
            resumen_hdc.get('liabilities_en_mora')
        ),
        mora_maxima_dias=_entero_o_none(resumen_hdc.get('max_mora_dias')),
        consultas_recientes=_entero_o_none(
            resumen_hdc.get('huellas_ultimos_6_meses')
        ),
        saldo_mora=_texto_decimal(normalizado.saldo_mora),
        mora_actual=normalizado.mora_actual,
        mora_severa=normalizado.mora_severa,
        productos_activos=vigentes,
        creditos_activos=vigentes,
        comportamiento_pago=(
            'MORA_SEVERA' if normalizado.mora_severa
            else 'MORA_ACTUAL' if normalizado.mora_actual
            else 'SIN_MORA_REPORTADA' if normalizado.mora_actual is False
            else 'NO_DETERMINABLE'
        ),
        alertas=tuple(str(alerta)[:120] for alerta in normalizado.alertas_resumen),
        servicio_fuente=servicio,
        fecha_consulta=timezone.now().isoformat(),
        carga_mensual_completa=resumen_hdc.get('carga_mensual_completa'),
        obligaciones_incompletas=resumen_hdc.get('obligaciones_incompletas'),
        version_normalizador=VERSION_NORMALIZADOR,
        ingreso_estimado_midecisor=(
            _texto_decimal(normalizado.ingreso_estimado) if servicio == 'decisor' else None
        ),
    )


def _entero_o_none(valor):
    if valor is None:
        return None
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def _texto_decimal(valor):
    return str(valor) if valor is not None else None

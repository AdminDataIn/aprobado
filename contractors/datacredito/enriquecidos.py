"""Perfil indicativo PN de Prestadores. No habilita consumo ni decisiones reales."""

from collections.abc import Mapping
from dataclasses import replace
from decimal import Decimal

from django.conf import settings

from integrations.datacredito.dto import ESTADO_ERROR_TEMPORAL, ESTADO_EXITOSA_CON_INFORMACION
from integrations.datacredito.historial_client import _buscar_response_code
from integrations.datacredito.modulos_pn import _estado, _proyectar_campos, _validar_flags
from integrations.datacredito.normalizadores import (
    HDC_CUENTAS_CERRADAS, HDC_CUENTAS_VIGENTES, HDC_DESCRIPCIONES_VIGENTES,
    _codigos_midecisor, _extraer_campos_midecisor_pn, _midecisor_contiene_informacion,
    _normalizar_texto_hdc, _path, _sumar_importes_hdc, clasificar_estado_cuenta_hdc,
)
from integrations.datacredito.readiness import evaluar_readiness_datacredito


VERSION_INDICATIVA = 'pn-uat-indicativa-v3'
PERFIL_HDC = {
    'productId': '64', 'infoAccountType': '1',
    'originatorChannelName': 'CONEXRED-01', 'originatorChannelType': '42',
}


def referencia_uat_activa(solicitud_id):
    referencia = getattr(settings, 'PRESTADORES_CENTRALES_ENRIQUECIDAS_UAT_ID', '')
    return bool(referencia and solicitud_id and str(referencia) == str(solicitud_id))


def aplica_perfil(solicitud, config):
    return config.environment == 'uat' and referencia_uat_activa(getattr(solicitud, 'pk', None))


def perfil_valido(config):
    hdc = config.credenciales_servicio_historial
    return (
        config.environment == 'uat' and settings.DATACREDITO_ENVIRONMENT == 'uat'
        and evaluar_readiness_datacredito()['configuracion_completa']
        and hdc.product_id == PERFIL_HDC['productId']
        and hdc.info_account_type == PERFIL_HDC['infoAccountType']
        and not config.parametros_historial
    )


def _validar_origen(respuesta, endpoint):
    meta = respuesta.metadata_segura
    if (not 200 <= respuesta.status_code < 300 or meta.get('endpoint') != endpoint
            or meta.get('status_code') != respuesta.status_code
            or meta.get('titular_coincide') is not True):
        raise ValueError('origen_o_titular_no_verificado')


def _validar_nodos(*nodos):
    for nodo in nodos:
        if not isinstance(nodo, Mapping) or any(nodo.get(k) for k in (
            'error', 'errors', 'errorCode', 'msjExcepcion', 'exception',
        )):
            raise ValueError('respuesta_global_inconsistente')


def _sin_puntaje(modulo):
    for campo in ('descripcionScore', 'scoreDescription', 'descripcion', 'descripcionPuntaje'):
        texto = _normalizar_texto_hdc(modulo.get(campo))
        if any(marca in texto for marca in (
            'SIN INFORMACION', 'NO SE ENCUENTRA INFORMACION', 'NO DISPONIBLE',
            'SIN PUNTAJE', 'NO HAY INFORMACION', 'NO SE PUEDE CALCULAR',
        )):
            return True
    return False


def puntaje_pn(respuesta, oficial):
    """None significa módulo no utilizable. Los errores del sobre no son ausencia."""
    raw = respuesta.raw_sanitizado
    contenido = raw.get('content')
    info = _path(contenido, 'infoTransaccion')
    datos = _path(contenido, 'respuesta')
    if oficial.estado == ESTADO_ERROR_TEMPORAL:
        return oficial
    _validar_origen(respuesta, 'midecisor')
    _validar_nodos(raw, contenido, info)
    codigos = _codigos_midecisor(info)
    hc, tx = codigos.get('HC'), codigos.get('TX')
    if (respuesta.metadata_segura.get('tipo_persona') != 'persona_natural'
            or _estado(raw.get('status')) != 'ACCEPTED'
            or _estado(contenido.get('status')) != '202 ACCEPTED'
            or codigos.get('_invalido') or not hc or not tx
            or respuesta.codigo_funcional != f'HC{hc}_TX{tx}'
            or respuesta.response_code != hc):
        raise ValueError('transaccion_pn_inconsistente')
    # TX describe la transacción MiDecisor. Nunca interpretar TX14 como HC14.
    if (hc != '13' and (hc, tx) != ('14', '05')) or tx not in {f'{n:02}' for n in range(1, 9)}:
        return oficial
    if datos is None and hc == '14':
        return None
    _validar_nodos(datos)
    validacion = datos.get('validacion', {})
    _validar_nodos(validacion)
    if validacion.get('conInformacion') is not True:
        if _midecisor_contiene_informacion(datos):
            raise ValueError('validacion_pn_contradictoria')
        return None
    riesgo = datos.get('informacionRiesgo')
    if (not isinstance(riesgo, Mapping) or riesgo.get('conInformacion') is not True
            or _sin_puntaje(riesgo)):
        return None
    # No adoptar ingreso estimado ni cuota de MiDecisor. Los indicadores
    # auxiliares de mora no sustituyen las obligaciones de HDC+.
    try:
        _validar_nodos(riesgo)
        _validar_flags(riesgo)
        proyeccion = _proyectar_campos({'informacionRiesgo': riesgo})
    except (ValueError, ArithmeticError, TypeError):
        return None
    comportamiento = datos.get('comportamientoCrediticio')
    if isinstance(comportamiento, Mapping) and comportamiento.get('conInformacion') is True:
        try:
            _validar_nodos(comportamiento, comportamiento.get('indicadoresValores', {}),
                           comportamiento.get('comportamientoPago', {}))
            _validar_flags(comportamiento)
            proyeccion = _proyectar_campos({
                'informacionRiesgo': riesgo, 'comportamientoCrediticio': comportamiento,
            })
        except (ValueError, ArithmeticError, TypeError):
            pass  # Se conserva únicamente la proyección independiente de riesgo.
    return _extraer_campos_midecisor_pn(
        {'content': {'respuesta': proyeccion}}, estado=ESTADO_EXITOSA_CON_INFORMACION,
        con_informacion=True, codigo_hc=hc, codigo_tx=tx,
    )


def obligaciones_hdc(respuesta, oficial):
    raw = respuesta.raw_sanitizado
    informe = raw.get('ReportHDCplus')
    producto = _path(informe, 'productResult')
    if oficial.estado == ESTADO_ERROR_TEMPORAL:
        return oficial
    _validar_origen(respuesta, 'historial_credito')
    _validar_nodos(raw, informe, producto)
    esperados = {clave.lower(): valor for clave, valor in PERFIL_HDC.items()}
    for nodo in (raw, informe, producto, raw.get('transaction', {}), informe.get('transaction', {})):
        _validar_nodos(nodo)
        for clave, valor in nodo.items():
            if clave.lower() in esperados and str(valor) != esperados[clave.lower()]:
                raise ValueError('producto_o_canal_inconsistente')
    codigo = _buscar_response_code(raw)
    if codigo != respuesta.response_code or codigo != str(producto.get('responseCode', '')).zfill(2):
        raise ValueError('codigo_hdc_inconsistente')
    if codigo == '09':
        if informe.get('liabilities'):
            raise ValueError('obligaciones_sin_identificacion')
        return None
    if codigo not in ('13', '14'):
        return oficial
    resumen = oficial.metadata_segura['hdc_resumen']
    if (not informe.get('liabilities') or resumen.get('carga_mensual_completa') is not True
            or oficial.valor_cuota_total is None
            or not all(_obligacion_coherente(item) for item in informe['liabilities'])):
        return None
    return replace(oficial, estado=ESTADO_EXITOSA_CON_INFORMACION, disponible=True,
                   requiere_revision_manual=True, error_tipo=None)


def diagnosticar_carga_incompleta(respuesta):
    """Tras cotejar el origen, separar las cuotas para revisión sin certificar la carga."""
    cuentas = _path(respuesta.raw_sanitizado, 'ReportHDCplus', 'liabilities')
    if cuentas is None:
        return ('hdc:obligaciones_ausentes',), None
    if not isinstance(cuentas, list):
        return ('hdc:obligaciones_invalidas',), None
    if not cuentas:
        return ('hdc:obligaciones_vacias',), None
    motivos = set()
    vigentes = potenciales = Decimal('0')
    completa = True
    hay_00 = False
    for item in cuentas:
        if not isinstance(item, Mapping):
            motivos.add('hdc:obligacion_invalida')
            completa = False
            continue
        estado = _path(item, 'status', 'account')
        original = _path(estado, 'businessAccountStatus')
        texto = _normalizar_texto_hdc(_path(estado, 'businessAccountStatusDesc'))
        codigo, cerrada, vigente = clasificar_estado_cuenta_hdc(original, texto)
        sin_reporte = codigo == '00' and original != ''
        hay_00 |= sin_reporte
        if cerrada or vigente:
            grupo = 'cerrada' if cerrada else 'vigente'
        else:
            # Tabla 41: estos estados no determinan por sí solos el cierre.
            etiqueta = codigo if codigo in {'00', '04', '07', '10'} else ('otro' if codigo else 'ausente')
            grupo = f'estado_{etiqueta}'
        cuota, importe = _leer_cuota(item.get('values'))
        if cuota != 'presente' or not (cerrada or vigente):
            motivos.add(f'hdc:{grupo}:cuota_{cuota}')
        if not _obligacion_coherente(item):
            completa = False
            if cuota == 'presente':
                motivos.add('hdc:obligacion_incoherente')
        if cerrada:
            continue
        if cuota != 'presente':
            completa = False
            continue
        if vigente:
            vigentes += importe
        elif (sin_reporte and texto not in HDC_DESCRIPCIONES_VIGENTES
              and texto != 'PAGO TOTAL' and not texto.startswith('CANCELADA')):
            potenciales += importe
        else:
            completa = False
    # None: no aplica. Vacío: hay 00 pero falta algún dato; no conservar sumas parciales.
    cuotas = {} if hay_00 else None
    if completa and hay_00:
        cuotas = {'vigentes': str(vigentes), 'potenciales': str(potenciales)}
    return tuple(sorted(motivos)), cuotas


def _leer_cuota(valores):
    if valores is None or valores == []:
        return 'ausente', None
    if not isinstance(valores, list) or not all(isinstance(v, Mapping) for v in valores):
        return 'invalida', None
    if any(v.get('valueMonthlyPayment') in (None, '') for v in valores):
        return 'ausente', None
    if any(',' in str(v['valueMonthlyPayment']) for v in valores):
        return 'invalida', None
    importe = _sumar_importes_hdc(valores, 'valueMonthlyPayment')
    return ('presente', importe) if importe is not None else ('invalida', None)


def _obligacion_coherente(item):
    estado = _path(item, 'status', 'account') or {}
    codigo = str(_path(estado, 'businessAccountStatus') or '').zfill(2)
    texto = _normalizar_texto_hdc(_path(estado, 'businessAccountStatusDesc'))
    if ((codigo in HDC_CUENTAS_CERRADAS and texto in HDC_DESCRIPCIONES_VIGENTES)
            or (codigo in HDC_CUENTAS_VIGENTES and
                (texto == 'PAGO TOTAL' or texto.startswith('CANCELADA')))):
        return False
    for valor in item.get('values') or ():
        if not isinstance(valor, Mapping):
            return False
        if any(',' in str(valor.get(k)) for k in (
            'valueMonthlyPayment', 'businessValueBalanceOverdue', 'debtBalance',
        )):
            return False
    return True

"""Proyección tipada común. Extraer campos no determina su admisibilidad."""

from collections.abc import Mapping

from integrations.datacredito.normalizadores import _decimal, _normalizar_ausente


def _estado(valor):
    return ' '.join(valor.split()).upper() if isinstance(valor, str) else ''


def _tiene_datos(valor):
    if isinstance(valor, Mapping):
        return valor.get('conInformacion') is True or any(
            _tiene_datos(dato) for clave, dato in valor.items()
            if clave not in {'conInformacion', 'msjExcepcion'}
        )
    if isinstance(valor, list):
        return any(_tiene_datos(dato) for dato in valor)
    return _normalizar_ausente(valor) is not None


def _validar_flags(valor):
    if isinstance(valor, Mapping):
        if 'conInformacion' in valor:
            flag = valor['conInformacion']
            if flag is not None and not isinstance(flag, bool):
                raise ValueError('flag_invalido')
            if flag is not True and _tiene_datos(valor):
                raise ValueError('modulo_contradictorio')
        for clave, dato in valor.items():
            if clave != 'msjExcepcion':
                _validar_flags(dato)
    elif isinstance(valor, list):
        for dato in valor:
            _validar_flags(dato)


def _modulo(valor):
    if valor is None:
        return {}
    if not isinstance(valor, Mapping):
        raise ValueError('estructura_invalida')
    if valor.get('conInformacion') is not True:
        if _tiene_datos(valor):
            raise ValueError('informacion_no_confirmada')
        return {}
    return valor


def _numero(valor, *, entero=False):
    if _normalizar_ausente(valor) is None:
        return None
    if isinstance(valor, str) and ',' in valor:
        raise ValueError('numero_ambiguo')
    numero = _decimal(valor)
    if isinstance(valor, bool) or numero is None or not numero.is_finite() or numero < 0:
        raise ValueError('numero_invalido')
    if entero and numero != numero.to_integral_value():
        raise ValueError('entero_invalido')
    return numero


def _enum(valor, permitidos):
    if _normalizar_ausente(valor) is None:
        return None
    normalizado = _estado(valor)
    if normalizado not in permitidos:
        raise ValueError('categoria_invalida')
    return normalizado


def _proyectar_campos(respuesta):
    riesgo = _modulo(respuesta.get('informacionRiesgo'))
    score = _numero(riesgo.get('score'), entero=True)
    if score is None or not 0 <= score <= 1000:
        raise ValueError('score_fuera_de_rango_interno')
    alertas = riesgo.get('alertas')
    if alertas is not None and not isinstance(alertas, list):
        raise ValueError('estructura_invalida')
    deuda = _modulo(respuesta.get('endeudamiento'))
    comportamiento = _modulo(respuesta.get('comportamientoCrediticio'))
    indicadores = _modulo(comportamiento.get('indicadoresValores'))
    pagos = _modulo(comportamiento.get('comportamientoPago'))
    vector = pagos.get('vectorComportamiento')
    if vector is not None and not isinstance(vector, list):
        raise ValueError('estructura_invalida')
    vector_seguro = []
    for item in vector or []:
        if not isinstance(item, Mapping):
            raise ValueError('estructura_invalida')
        codigo = _enum(item.get('comportamiento'), set('N123456CD'))
        if codigo is not None:
            vector_seguro.append({'comportamiento': codigo})
    return {
        'informacionRiesgo': {
            'score': int(score),
            'viabilidad': _enum(riesgo.get('viabilidad'), {'ALTA', 'MEDIA', 'BAJA'}),
            'ratingRecaudos': _enum(riesgo.get('ratingRecaudos'), set('ABCDN')),
            'montoSugerido': _numero(riesgo.get('montoSugerido'), entero=True),
            'alertas': alertas,
        },
        'endeudamiento': {
            clave: _numero(deuda.get(clave))
            for clave in ('ingreso', 'porcentajeCuotaVsIngreso')
        },
        'comportamientoCrediticio': {
            'indicadoresValores': {
                clave: _numero(indicadores.get(clave), entero=clave.startswith('creditos'))
                for clave in ('saldoActual', 'saldoMora', 'valorCuota', 'creditosVigentes',
                              'creditosCerrados', 'porcentajeDeuda')
            },
            'comportamientoPago': {'vectorComportamiento': vector_seguro or None},
        },
    }

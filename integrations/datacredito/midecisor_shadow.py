"""In-memory diagnostic candidate. Never used by the provider adapter or scoring."""

from dataclasses import dataclass, field, replace

from integrations.datacredito.dto import (
    ESTADO_ERROR_TECNICO,
    ResultadoDatacreditoNormalizado,
)
from integrations.datacredito.modulos_pn import _estado, _proyectar_campos, _validar_flags
from integrations.datacredito.normalizadores import (
    _como_dict,
    _extraer_campos_midecisor_pn,
    _path,
    normalizar_midecisor_pn,
)


@dataclass(frozen=True, slots=True)
class DiagnosticoMiDecisorShadow:
    estado_oficial: str
    motivo: str
    candidato: ResultadoDatacreditoNormalizado | None = field(default=None, repr=False)
    alertas_disponibles: bool = False

    def como_dict_seguro(self):
        candidato = self.candidato
        campos = (
            'score_midecisor', 'score_normalizado_0_1000', 'viabilidad',
            'rating_recaudo', 'monto_sugerido', 'ingreso_estimado',
            'porcentaje_cuota_vs_ingreso', 'saldo_actual', 'saldo_mora',
            'valor_cuota_total', 'creditos_vigentes', 'creditos_cerrados',
            'porcentaje_deuda', 'mora_severa', 'mora_actual', 'cantidad_alertas',
            'alertas_resumen', 'requiere_revision_cumplimiento',
        )
        valores = (
            {nombre: getattr(candidato, nombre) for nombre in campos}
            if candidato is not None else {}
        )
        if candidato is not None and not self.alertas_disponibles:
            valores.update(cantidad_alertas=None, alertas_resumen=None,
                           requiere_revision_cumplimiento=None)
        return {
            'shadow': True,
            'utilizable_para_decision': False,
            'estado_oficial': self.estado_oficial,
            'motivo': self.motivo,
            'validez_contractual_score': 'NO_CONFIRMADA',
            'alertas_disponibles': self.alertas_disponibles,
            'campos_candidatos': valores,
        }


def diagnosticar_midecisor_pn(raw, *, shadow=False):
    if shadow is not True:
        raise ValueError('modo_shadow_explicito_requerido')
    datos = _como_dict(raw)
    oficial = normalizar_midecisor_pn(datos)
    metadata = oficial.metadata_segura
    if (
        oficial.estado != ESTADO_ERROR_TECNICO
        or metadata.get('codigo_hc') != '14'
        or metadata.get('codigo_tx') != '05'
    ):
        return DiagnosticoMiDecisorShadow(oficial.estado, 'combinacion_no_habilitada')

    try:
        if (
            _estado(_path(datos, 'status')) != 'ACCEPTED'
            or _estado(_path(datos, 'content', 'status')) != '202 ACCEPTED'
        ):
            raise ValueError('envelope_incoherente')
        respuesta = _path(datos, 'content', 'respuesta')
        if (
            _path(respuesta, 'validacion', 'conInformacion') is not True
            or _path(respuesta, 'informacionRiesgo', 'conInformacion') is not True
        ):
            raise ValueError('informacion_no_confirmada')
        _validar_flags(respuesta)
        proyeccion = _proyectar_campos(respuesta)
    except ValueError as error:
        return DiagnosticoMiDecisorShadow(oficial.estado, str(error))

    candidato = _extraer_campos_midecisor_pn(
        {'content': {'respuesta': proyeccion}},
        estado=oficial.estado, con_informacion=True, codigo_hc='14', codigo_tx='05',
    )
    candidato = replace(
        candidato, disponible=False, requiere_revision_manual=True, viable=None,
        descripcion_respuesta=None,
        metadata_segura={
            'shadow': True, 'utilizable_para_decision': False,
            'codigo_hc': '14', 'codigo_tx': '05',
            'estado': oficial.estado,
            'error_codigo': metadata.get('error_codigo'),
            'semantica_hc14': 'NO_CONFIRMADA',
        },
    )
    return DiagnosticoMiDecisorShadow(
        oficial.estado, 'hc14_tx05_semantica_no_confirmada', candidato,
        alertas_disponibles=isinstance(_path(respuesta, 'informacionRiesgo', 'alertas'), list),
    )

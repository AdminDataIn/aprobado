"""Read-only technical preview. It is not a contractual schedule or a receipt."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError

from contractors.services.documento_mutuo import conciliar_plan, validar_oferta_documental
from gestion_creditos.services.condiciones_financieras import (
    ComponentesFinancierosCredito, CuotaFinancieraCalculada, validar_paridad_componentes,
)
from gestion_creditos.services.libranza_rules import (
    calcular_primera_fecha_pago_libranza, sumar_meses_con_dia_ancla,
)


@dataclass(frozen=True)
class FilaAnexoTecnico:
    fecha_prevista: date
    cuota_core: CuotaFinancieraCalculada


@dataclass(frozen=True)
class AnexoMutuoTecnico:
    monto_solicitado: Decimal
    componentes: ComponentesFinancierosCredito
    fecha_activacion_prevista: date
    filas: tuple[FilaAnexoTecnico, ...]
    huella_financiera: str


def proyectar_anexo_tecnico(componentes, plan, *, monto_solicitado, fecha_activacion_prevista,
                            primera_cuota_forzada=None):
    """Attach the current Core date rule to an already calculated monetary plan."""
    if type(fecha_activacion_prevista) is not date or (
        primera_cuota_forzada is not None and type(primera_cuota_forzada) is not date
    ):
        raise ValidationError('MUTUO_ANEXO_FECHA_PREVISTA_REQUERIDA')
    if (not isinstance(monto_solicitado, Decimal) or not monto_solicitado.is_finite()
            or monto_solicitado <= 0):
        raise ValidationError('MUTUO_ANEXO_SOLICITADO_NO_ACREDITADO')

    plan = tuple(plan)
    if (not plan or len(plan) != componentes.plazo or plan[-1].saldo != 0
            or any(cuota.numero != numero or cuota.valor != cuota.capital + cuota.interes
                   for numero, cuota in enumerate(plan, start=1))):
        raise ValidationError('MUTUO_ANEXO_PLAN_NO_COINCIDE')
    validar_paridad_componentes(componentes, plan)
    primera = calcular_primera_fecha_pago_libranza(
        fecha_aprobacion=fecha_activacion_prevista, fecha_forzada=primera_cuota_forzada,
    )
    if primera < fecha_activacion_prevista:
        raise ValidationError('MUTUO_ANEXO_CUOTA_ANTERIOR_A_ACTIVACION')
    filas = tuple(FilaAnexoTecnico(
        fecha_prevista=sumar_meses_con_dia_ancla(primera, cuota.numero - 1, primera.day),
        cuota_core=cuota,
    ) for cuota in plan)
    return AnexoMutuoTecnico(monto_solicitado, componentes, fecha_activacion_prevista,
                             filas, componentes.calcular_hash())


def construir_anexo_tecnico(formalizacion, *, fecha_activacion_prevista):
    """Use the exact approved monetary snapshot. Never read request/session estimates."""
    anexo, _ = _anexo_y_oferta(formalizacion, fecha_activacion_prevista=fecha_activacion_prevista)
    return anexo


def _anexo_y_oferta(formalizacion, *, fecha_activacion_prevista):
    componentes, plan = conciliar_plan(formalizacion)
    gate = validar_oferta_documental(formalizacion, componentes)
    if formalizacion.credito.monto_solicitado != gate.monto_solicitado_snapshot:
        raise ValidationError('MUTUO_ANEXO_SOLICITADO_NO_COINCIDE')
    anexo = proyectar_anexo_tecnico(
        componentes, plan, monto_solicitado=gate.monto_solicitado_snapshot,
        fecha_activacion_prevista=fecha_activacion_prevista,
        primera_cuota_forzada=formalizacion.credito.fecha_primera_cuota_forzada,
    )
    return anexo, gate

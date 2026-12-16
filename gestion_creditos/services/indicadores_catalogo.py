"""Contrato de definiciones v1. Los estados describen evidencia, no permisos de giro."""
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Indicador:
    nombre: str
    definicion: str
    formula: str
    fuente: str
    fecha: str
    universo: str
    control: str
    estado: str = 'REPRODUCIDO'
    unidad: str = 'COP'


ABIERTOS = 'Credito ACTIVO/EN_MORA; no incluye solicitudes sin credito del Core.'
CUOTAS = 'CuotaAmortizacion sobre creditos abiertos; impagas con residuo positivo.'
PAGOS = 'HistorialPago EXITOSO; no sumar actas, remanentes ni pagos fallidos.'
DETALLES = 'DetalleContablePago del credito; no extrapolar a pagos sin detalle.'
STOCK = 'Saldo observado hoy. No permite saber cuánto se debía en una fecha anterior.'
FLUJO = 'Se usa la fecha en que el pago se aplicó al crédito. Puede ser distinta de la fecha de transferencia.'
C = Indicador
CATALOGO = {
    'cartera_cabecera': C('Cartera de cabecera', 'Saldo informado, no principal insoluto.', 'sum(saldo_pendiente)', 'Credito', STOCK, ABIERTOS, 'Comparar con plan por obligacion'),
    'cartera_plan': C('Saldo de cuotas', 'Residuo de cuotas del plan vigente.', 'sum(max(valor_cuota-coalesce(monto_pagado,0),0))', 'CuotaAmortizacion', STOCK, CUOTAS, 'Puente plan menos cabecera'),
    'capital_cabecera': C('Capital informado', 'Importe registrado en la ficha del crédito. Compáralo con el plan y los pagos antes de usarlo como capital pendiente.', 'sum(capital_pendiente)', 'Credito', STOCK, ABIERTOS, 'Contar no nulos y contrastar con origen e imputaciones', 'PARCIAL'),
    'capital_insoluto': C('Capital insoluto certificado', 'Principal efectivamente financiado menos amortizacion y ajustes autorizados.', 'requiere origen y trazabilidad completos', 'Liquidacion, plan y aplicaciones', STOCK, ABIERTOS, 'Conciliacion independiente de movimientos', 'NO_DISPONIBLE'),
    'mora_contractual': C('Cuotas vencidas', 'Residuo exigible por calendario, incluye interes.', 'sum(residuo donde vencimiento < hoy)', 'CuotaAmortizacion', STOCK, CUOTAS, 'Contrastar con listado de cuotas vencidas'),
    'mora_operativa': C('Mora operativa', 'Misma base con exclusiones de politica vigentes.', 'calcular_total_en_mora(creditos)', 'dashboard_metrics', STOCK, CUOTAS, 'Distinguir exclusion de Libranza del vencimiento real'),
    'antiguedad': C('Mayor antiguedad vencida', 'Dias desde el vencimiento impago mas antiguo.', 'hoy-min(vencimiento vencido con residuo)', 'CuotaAmortizacion', STOCK, CUOTAS, 'Sin cuota vencida: no aplica', unidad='dias'),
    'principal_a_riesgo': C('Exposicion de principal a riesgo', 'No equivale a sumar cuotas vencidas.', 'requiere principal certificado y definicion de exposicion', 'Liquidaciones y riesgo', STOCK, ABIERTOS, 'Ratificar exposicion y umbral', 'PENDIENTE_RATIFICACION'),
    'recaudo_nominal': C('Pagos registrados', 'Importe nominal en el Core, no extracto bancario.', 'sum(monto)', 'HistorialPago', 'Fecha en que se registró el pago, no la fecha bancaria.', PAGOS, 'Agrupar asientos por pago antes de comparar'),
    'recaudo_aplicado': C('Recaudo imputado', 'Importe contabilizado por fecha de aplicacion.', 'sum(monto_total_aplicado)', 'DetalleContablePago', FLUJO, DETALLES, 'Separar cohortes de registro y aplicacion'),
    'descuadre_componentes': C('Aplicado menos cuatro componentes', 'Control aritmetico, no asignacion de la diferencia.', 'aplicado-principal-interes-comision-iva', 'DetalleContablePago', FLUJO, DETALLES, 'Residuo total + residuo dentro de capital'),
    'aprobado_fechado': C('Aprobado con fecha de desembolso', 'Monto aprobado registrado, sin fallback a solicitado.', 'sum(monto_aprobado)', 'Credito', 'Fecha de desembolso registrada en el crédito. No acredita el giro.', 'Creditos fechados; no equivale a giros', 'Contar cabeceras sin monto'),
    'neto_girado': C('Neto girado acreditado', 'Transferencia efectiva vinculada a la obligacion.', 'sum(netos bancarios conciliados)', 'Movimiento bancario y conciliacion', 'fecha valor bancaria', 'Solo movimientos acreditados; no hay cobertura integral', 'No usar aprobado/solicitado como neto', 'NO_DISPONIBLE'),
}
for clave, campo in (
    ('principal_aplicado', 'capital_principal_aplicado'), ('interes_aplicado', 'interes_aplicado'),
    ('comision_aplicada', 'comision_aplicada'), ('iva_aplicado', 'iva_aplicado'),
):
    CATALOGO[clave] = C(clave.replace('_', ' ').capitalize(), 'Componente contabilizado, no utilidad ni giro.',
                        f'sum({campo})', 'DetalleContablePago', FLUJO, DETALLES, 'Puente de cuatro componentes')


def catalogo():
    return {k: dict(asdict(v), id=k, version=1, precision=2 if v.unidad == 'COP' else 0,
                    productos='Lineas de Credito del Core; no solicitudes independientes.',
                    detalle='empresas -> creditos -> cuotas -> aplicaciones')
            for k, v in CATALOGO.items()}

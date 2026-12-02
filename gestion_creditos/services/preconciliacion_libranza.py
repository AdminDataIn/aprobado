"""Preconciliacion de solo lectura. No es una orden ni una liquidacion contractual."""
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db.models import Sum
from django.utils import timezone

from gestion_creditos.credit_services import obtener_resumen_pagos_credito
from gestion_creditos.models import (
    Credito, DetalleContablePago, HistorialPago, IdentidadAplicacionLibranza,
    PagoBREB, calcular_hash_archivo,
)


CERO = Decimal('0.00')


def dinero(valor):
    if not isinstance(valor, Decimal) or not valor.is_finite() or valor <= 0 or valor != valor.quantize(Decimal('.01')):
        raise ValidationError('Se requiere un importe positivo y exacto en centavos.')
    return valor


def validar_libranza(c, empresa_id):
    detalle = getattr(c, 'detalle_libranza', None)
    if (c.linea != Credito.LineaCredito.LIBRANZA or not detalle or detalle.es_prestador_servicios
            or detalle.empresa_id != empresa_id):
        raise ValidationError('La obligacion no es Libranza de la empresa indicada.')


def preliquidar(credito, fecha):
    validar_libranza(credito, credito.detalle_libranza.empresa_id)
    if not isinstance(fecha, date) or fecha > timezone.localdate():
        raise ValidationError('La fecha valor debe ser una fecha efectiva.')
    if credito.estado not in (Credito.EstadoCredito.ACTIVO, Credito.EstadoCredito.EN_MORA):
        raise ValidationError('La obligacion no esta vigente.')
    pagos = HistorialPago.objects.filter(credito=credito, estado=HistorialPago.EstadoPago.EXITOSO)
    if pagos.filter(fecha_aplicacion__date__gt=fecha).exists():
        raise ValidationError('Hay pagos posteriores: el plan actual no representa ese corte.')
    cuotas = list(credito.tabla_amortizacion.order_by('numero_cuota'))
    if not cuotas:
        raise ValidationError('No hay un plan conciliable.')
    por_cuota = {}
    por_pago = {}
    for a in DetalleContablePago.objects.filter(pago__in=pagos):
        if a.credito_id != credito.pk or not a.cuota_id:
            raise ValidationError('Existe un asiento no conciliable con la cuota.')
        t, k, i = por_cuota.get(a.cuota_id, (CERO, CERO, CERO))
        por_cuota[a.cuota_id] = t+a.monto_total_aplicado, k+a.capital_aplicado, i+a.interes_aplicado
        por_pago[a.pago_id] = por_pago.get(a.pago_id, CERO) + a.monto_total_aplicado
    if dict(pagos.values_list('pk', 'monto')) != por_pago or set(por_cuota) - {q.pk for q in cuotas}:
        raise ValidationError('Pago y asientos no concilian.')
    interes_vencido = interes_programado = amortizado = CERO
    for q in cuotas:
        t, k, i = por_cuota.get(q.pk, (CERO, CERO, CERO))
        if (t != (q.monto_pagado or CERO) or (q.pagada and t != q.valor_cuota)
                or not CERO <= i <= q.interes_a_pagar or not CERO <= k <= q.capital_a_pagar):
            raise ValidationError('Los componentes no concilian con la cuota.')
        amortizado += k
        if q.fecha_vencimiento <= fecha:
            interes_vencido += q.interes_a_pagar-i
        else:
            interes_programado += q.interes_a_pagar-i
    resumen = obtener_resumen_pagos_credito(credito, exigir_traza_parcial=True)
    original = sum(q.capital_a_pagar for q in cuotas)
    insoluto = original-amortizado
    if insoluto != resumen['capital_pendiente']:
        raise ValidationError('La tabla y los asientos difieren en capital.')
    return dict(capital_plan=original, capital_amortizado=amortizado, capital_insoluto=insoluto,
                interes_vencido_pendiente=interes_vencido, interes_programado_no_vencido=interes_programado,
                saldo_cuotas=resumen['saldo_pendiente'],
                diferencia_plan=resumen['saldo_pendiente']-insoluto-interes_programado-interes_vencido)


def preconciliar(*, empresa_id, pago, comprobante, total, cuotas):
    """Distingue nominal, imputacion y sobrante; no decide el destino del remanente."""
    total = dinero(total)
    validar_libranza(pago.credito, empresa_id)
    if (pago.estado != HistorialPago.EstadoPago.EXITOSO or not pago.comprobante
            or pago.empresa_origen_id not in (None, empresa_id)):
        raise ValidationError('El movimiento anterior no permite el cotejo.')
    h = calcular_hash_archivo(comprobante)
    with pago.comprobante.open('rb') as f:
        if calcular_hash_archivo(f) != h:
            raise ValidationError('El soporte no coincide con el pago existente.')
    if set(IdentidadAplicacionLibranza.objects.filter(huella=h).values_list('pago_id', flat=True)) != {pago.pk}:
        raise ValidationError('Falta la identidad unica del pago previo en GUARD.')
    if PagoBREB.objects.filter(hash_comprobante=h).exists():
        raise ValidationError('Existe un reporte con este soporte; conciliarlo por separado.')
    movimientos = DetalleContablePago.objects.filter(pago=pago)
    if not movimientos.exists() or movimientos.exclude(credito=pago.credito).exists():
        raise ValidationError('Asientos previos sin correspondencia.')
    imputado = movimientos.aggregate(n=Sum('monto_total_aplicado'))['n']
    if not CERO < imputado <= pago.monto:
        raise ValidationError('El asiento previo no concilia con el nominal.')
    vistos = {pago.credito_id}
    distribucion = {}
    for q, valor in cuotas:
        validar_libranza(q.credito, empresa_id)
        if (q.credito_id in vistos or q.credito.estado not in ('ACTIVO', 'EN_MORA') or q.pagada
                or q.pk != q.credito.tabla_amortizacion.filter(pagada=False).order_by('numero_cuota','pk').first().pk
                or dinero(valor) > min(q.valor_cuota-(q.monto_pagado or CERO), q.credito.saldo_pendiente or CERO)):
            raise ValidationError('Distribucion duplicada, superior o no exigible.')
        vistos.add(q.credito_id)
        distribucion[q.credito_id] = valor
    if not distribucion or pago.monto + sum(distribucion.values()) > total:
        raise ValidationError('No cuadra el total recibido con las distribuciones.')
    return dict(total=total, registrado_previo=pago.monto, aplicado_previo=imputado,
                sin_imputar_previo=pago.monto-imputado, distribucion=distribucion,
                remanente_fuera_del_pago_previo=total-pago.monto-sum(distribucion.values()))

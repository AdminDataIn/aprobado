"""Administrative reconciliation of BRE-B with an existing Core payment."""

import re
from collections import defaultdict

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from gestion_creditos.models import (
    Credito, CuotaAmortizacion, DetalleContablePago, HistorialPago, LotePagoEmpresa,
    PagoBREB, PagoBREBDetalle, VinculoCierrePagoBREB, calcular_hash_archivo,
)
from gestion_creditos.services.breb_payments import (
    _decimal_positivo, _exigir_permiso_revision, _exigir_transferencia_breb_sin_resolver,
    _verificar_soporte_breb, usuario_puede_revisar_pago_breb,
)


ORIGENES = (
    HistorialPago.OrigenRegistro.REGISTRO_MANUAL_ADMIN,
    HistorialPago.OrigenRegistro.REGISTRO_MANUAL_PAGADOR,
    HistorialPago.OrigenRegistro.CARGA_MASIVA_EMPRESA,
)
METODOS = (HistorialPago.MetodoPago.OFFLINE_MANUAL, HistorialPago.MetodoPago.TRANSFERENCIA_DIRECTA)


def usuario_puede_cerrar_pago_breb(*, usuario, pago_breb=None):
    return (
        usuario_puede_revisar_pago_breb(usuario=usuario, pago_breb=pago_breb)
        and usuario.has_perm('gestion_creditos.close_pagobreb')
        and (pago_breb is None or usuario.pk != pago_breb.usuario_id)
    )


def aplicaciones_para_cierre(cuota_ids):
    return DetalleContablePago.objects.filter(
        cuota_id__in=cuota_ids, pago__estado=HistorialPago.EstadoPago.EXITOSO,
        pago__origen_registro__in=ORIGENES, pago__metodo_pago__in=METODOS,
        metodologia_calculo=DetalleContablePago.MetodologiaCalculo.CUOTA_INTERES_PRIMERO,
        cierre_breb__isnull=True,
    ).select_related('pago').order_by('cuota_id', '-fecha_aplicacion', '-id')


def _vinculos_solicitados(vinculos):
    try:
        if any(type(v) is not int and not (isinstance(v, str) and v.isascii() and v.isdecimal())
               for v in vinculos.values()):
            raise ValueError
        resultado = {int(detalle): int(asiento) for detalle, asiento in vinculos.items()}
    except (AttributeError, ValueError, TypeError):
        raise ValidationError('Selecciona un asiento existente para cada obligación.') from None
    if (not resultado or len(resultado) != len(vinculos) or any(pk <= 0 for pk in resultado.values())
            or len(set(resultado.values())) != len(resultado)):
        raise ValidationError('Cada obligación requiere un asiento diferente.')
    return resultado


def _misma_transferencia(movimiento, referencia, huella, lote, cache_soportes):
    if movimiento.referencia_pago.strip().upper() == referencia:
        return True
    # A shared original receipt is useful for batches with technical per-payment references.
    for soporte in (movimiento.comprobante, lote.comprobante if lote else None):
        if not soporte:
            continue
        clave = (soporte.storage, soporte.name)
        if clave not in cache_soportes:
            try:
                with soporte.open('rb') as archivo:
                    cache_soportes[clave] = calcular_hash_archivo(archivo)
            except (OSError, ValueError):
                cache_soportes[clave] = None
        if cache_soportes[clave] == huella:
            return True
    return False


@transaction.atomic
def cerrar_pago_breb(*, pago_breb, usuario, motivo, evidencia, referencia, importe, vinculos, confirmado):
    from .breb_contencion import admitir
    admitir()
    pago = PagoBREB.objects.select_for_update().get(pk=pago_breb.pk)
    _exigir_permiso_revision(usuario=usuario, pago_breb=pago)
    if not usuario_puede_cerrar_pago_breb(usuario=usuario, pago_breb=pago):
        raise PermissionDenied('Se requiere el permiso explícito de cierre BRE-B.')
    motivo, evidencia, referencia = (motivo or '').strip(), (evidencia or '').strip(), (referencia or '').strip().upper()
    if confirmado is not True or not motivo or len(motivo) > 1000:
        raise ValidationError('Indica el motivo y confirma expresamente el cierre sin aplicación.')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,119}', evidencia):
        raise ValidationError('Indica el folio del cotejo guardado en custodia autorizada.')
    if not referencia or len(referencia) > 120:
        raise ValidationError('Indica la referencia bancaria cotejada.')
    importe = _decimal_positivo(importe, mensaje='Indica el importe bancario completo.')
    solicitados = _vinculos_solicitados(vinculos)

    if pago.estado == PagoBREB.Estado.CERRADO_SIN_APLICACION:
        originales = dict(VinculoCierrePagoBREB.objects.filter(detalle__pago_breb=pago)
                          .values_list('detalle_id', 'asiento_id'))
        if (pago.revisado_por_id, pago.motivo_cierre, pago.evidencia_cierre, pago.referencia_conciliada,
                pago.importe_conciliado, originales) == (usuario.pk, motivo, evidencia, referencia, importe, solicitados):
            return pago, False
        raise ValidationError('Este reporte ya tiene un cierre diferente y no admite cambios.')
    if pago.estado != PagoBREB.Estado.PENDIENTE_VERIFICACION or pago.historial_pago_id or pago.valor_aprobado is not None:
        raise ValidationError('Solo se pueden cerrar reportes pendientes sin aplicación BRE-B.')
    if pago.referencia_reportada.strip() and pago.referencia_reportada.strip().upper() != referencia:
        raise ValidationError('La transferencia cotejada no coincide con la referencia reportada.')

    detalles = list(pago.detalles.select_for_update().order_by('credito_id', 'pk'))
    if set(solicitados) != {d.pk for d in detalles} or any(
            not d.cuota_id or d.historial_pago_id or d.aplicado_en or d.valor_aprobado is not None for d in detalles):
        raise ValidationError('Se requiere un asiento conciliado para cada obligación sin aplicación BRE-B.')
    if not pago.empresa_id or sum(d.valor_reportado for d in detalles) != importe or pago.valor_reportado != importe:
        raise ValidationError('El importe bancario, la cabecera y los detalles deben coincidir por completo.')

    seleccion = DetalleContablePago.objects.filter(pk__in=solicitados.values())
    movimiento_ids = set(seleccion.values_list('pago_id', flat=True))
    # Batch processing locks its parent before applying to loans; use the same order.
    lotes = {l.pk: l for l in LotePagoEmpresa.objects.select_for_update().filter(
        pk__in=set(seleccion.exclude(pago__lote_pago_id=None).values_list('pago__lote_pago_id', flat=True)),
        empresa_id=pago.empresa_id, estado=LotePagoEmpresa.EstadoLote.PROCESADO).order_by('pk')}
    creditos = {c.pk: c for c in Credito.objects.select_for_update().filter(
        pk__in={d.credito_id for d in detalles}).order_by('pk')}
    cuotas = {q.pk: q for q in CuotaAmortizacion.objects.select_for_update().filter(
        pk__in={d.cuota_id for d in detalles}).order_by('pk')}
    _verificar_soporte_breb(pago)
    _exigir_transferencia_breb_sin_resolver(pago, referencia)

    movimientos = {m.pk: m for m in HistorialPago.objects.select_for_update().filter(
        pk__in=movimiento_ids).order_by('pk')}
    asientos = {a.pk: a for a in DetalleContablePago.objects.select_for_update().filter(
        pago_id__in=movimientos).order_by('pk')}
    if set(solicitados.values()) != asientos.keys():
        raise ValidationError('Los pagos originales deben quedar conciliados en su totalidad.')
    if (VinculoCierrePagoBREB.objects.filter(asiento_id__in=asientos).exists()
            or PagoBREBDetalle.objects.filter(historial_pago_id__in=movimientos).exists()
            or PagoBREB.objects.filter(historial_pago_id__in=movimientos).exists()):
        raise ValidationError('Al menos un movimiento ya está ligado a otro reporte BRE-B.')

    totales = defaultdict(lambda: 0)
    for detalle in detalles:
        credito, cuota = creditos[detalle.credito_id], cuotas[detalle.cuota_id]
        libranza = getattr(credito, 'detalle_libranza', None)
        asiento = asientos[solicitados[detalle.pk]]
        if (credito.linea != Credito.LineaCredito.LIBRANZA or not libranza or libranza.es_prestador_servicios
                or libranza.empresa_id != pago.empresa_id
                or cuota.credito_id != detalle.credito_id
                or (asiento.cuota_id, asiento.credito_id) != (cuota.pk, credito.pk)
                or asiento.metodologia_calculo != DetalleContablePago.MetodologiaCalculo.CUOTA_INTERES_PRIMERO
                or asiento.monto_total_aplicado != detalle.valor_reportado
                or (cuota.monto_pagado or 0) < asiento.monto_total_aplicado):
            raise ValidationError('El asiento no corresponde a la empresa, obligación e importe reportados.')
        movimiento = movimientos[asiento.pago_id]
        if asiento.fecha_aplicacion != movimiento.fecha_aplicacion or movimiento.credito_id != credito.pk:
            raise ValidationError('La fecha o el crédito del asiento no coincide con el pago original.')
        totales[movimiento.pk] += asiento.monto_total_aplicado

    if HistorialPago.objects.filter(lote_pago_id__in=lotes).exclude(pk__in=movimientos).exists():
        raise ValidationError('La evidencia de un lote exige conciliar íntegramente sus pagos.')
    ahora = timezone.now()
    cache_soportes = {}
    for movimiento in movimientos.values():
        if (movimiento.estado != HistorialPago.EstadoPago.EXITOSO or movimiento.origen_registro not in ORIGENES
                or movimiento.metodo_pago not in METODOS or movimiento.wompi_intento_id
                or movimiento.empresa_origen_id not in (None, pago.empresa_id)
                or (movimiento.lote_pago_id and movimiento.lote_pago_id not in lotes)
                or (movimiento.origen_registro == HistorialPago.OrigenRegistro.CARGA_MASIVA_EMPRESA
                    and not movimiento.lote_pago_id)
                or not (pago.fecha_pago_reportada <= timezone.localdate(movimiento.fecha_aplicacion) <= timezone.localdate(ahora))
                or movimiento.fecha_aplicacion > ahora or totales[movimiento.pk] != movimiento.monto
                or not _misma_transferencia(movimiento, referencia, pago.hash_comprobante,
                                            lotes.get(movimiento.lote_pago_id), cache_soportes)):
            raise ValidationError('No se acredita la misma transferencia aplicada por otro canal por el importe completo.')

    VinculoCierrePagoBREB.objects.bulk_create([
        VinculoCierrePagoBREB(detalle_id=detalle, asiento_id=asiento) for detalle, asiento in solicitados.items()
    ])
    pago.estado = PagoBREB.Estado.CERRADO_SIN_APLICACION
    pago.revisado_por = usuario
    pago.revisado_en = ahora
    pago.motivo_cierre = motivo
    pago.evidencia_cierre = evidencia
    pago.referencia_conciliada = referencia
    pago.importe_conciliado = importe
    pago.save(update_fields=['estado', 'revisado_por', 'revisado_en', 'motivo_cierre',
                             'evidencia_cierre', 'referencia_conciliada', 'importe_conciliado'])
    return pago, True

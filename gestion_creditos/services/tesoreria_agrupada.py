"""Distribuciones internas de un solo abono bancario, por el Core de recaudo."""
from decimal import Decimal
from contextlib import nullcontext

from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone

from gestion_creditos import credit_services as core
from gestion_creditos.models import Credito, HistorialPago, IdentidadAplicacionLibranza, OperacionTesoreriaLibranza, PagoBREB
from .breb_payments import _resolver_obligaciones_bajo_lock
from .preconciliacion_libranza import CERO, preconciliar, validar_libranza


def resumen(a):
    seleccion = a.seleccion['cuotas']
    ids = [pk for pk,_,_ in seleccion]
    if not ids or len(ids)!=len(set(ids)):
        raise ValidationError('Selecciona una cuota exigible por obligacion.')
    previo_id = a.seleccion['previo']
    extras = a.seleccion.get('adicionales', [])
    if extras and (not previo_id or a.seleccion.get('referencia_cotejada') != a.referencia):
        raise ValidationError('Coteja la referencia bancaria en cada comprobante antes de vincular pagos.')
    anteriores = ([previo_id] if previo_id else []) + extras
    if len(anteriores) != len(set(anteriores)):
        raise ValidationError('Un movimiento previo no puede contarse dos veces.')
    previos = HistorialPago.objects.filter(pk__in=anteriores)
    list(Credito.objects.select_for_update().filter(pk__in=ids+list(previos.values_list('credito_id',flat=True)))
         .order_by('pk').values_list('pk',flat=True))
    detalles = _resolver_obligaciones_bajo_lock(empresa=a.empresa, obligaciones=[
        dict(credito_id=pk,cuota_id=cuota,monto=valor) for pk,cuota,valor in seleccion])
    for d in detalles:
        q = d['cuota']
        if d['credito'].tabla_amortizacion.filter(pagada=False).order_by('numero_cuota','pk').first().pk != q.pk:
            raise ValidationError('Selecciona la primera cuota exigible.')
    nominal = imputado = CERO
    asientos = []
    trazas = []
    bloqueados = list(previos.select_for_update().order_by('pk'))
    if len(bloqueados) != len(anteriores):
        raise ValidationError('No se encontraron todos los pagos previos.')
    for previo in bloqueados:
        validar_libranza(previo.credito,a.empresa_id)
        if OperacionTesoreriaLibranza.objects.exclude(pk=a.pk).filter(aplicado_en__isnull=False).filter(
                Q(pago_previo=previo) | Q(seleccion__adicionales__contains=[previo.pk])).exists():
            raise ValidationError('Un movimiento previo ya fue conciliado con otra transferencia.')
        if (not previo.comprobante or previo.origen_registro not in ('REGISTRO_MANUAL_ADMIN','REGISTRO_MANUAL_PAGADOR')
                or previo.lote_pago_id or previo.wompi_intento_id or previo.metodo_pago not in ('OFFLINE_MANUAL','TRANSFERENCIA_DIRECTA')
                or timezone.localdate(previo.fecha_aplicacion)<a.fecha_valor):
            raise ValidationError('El movimiento previo no acredita una aplicacion manual compatible.')
        principal = previo.pk == previo_id
        with ((a.comprobante.open('rb') if a.pk else nullcontext(a.comprobante.file)) if principal
              else previo.comprobante.storage.open(previo.comprobante.name,'rb')) as soporte:
            r = preconciliar(empresa_id=a.empresa_id,pago=previo,comprobante=soporte,total=a.recibido,
                            cuotas=[(d['cuota'],d['valor_reportado']) for d in detalles])
        nominal += r['registrado_previo']
        imputado += r['aplicado_previo']
        asientos.extend(previo.detalles_contables.order_by('pk').values_list('pk',flat=True))
        if extras:
            trazas.append(dict(pago=previo.pk,huella=previo.identidad_breb_guard.huella,
                               registrado=str(r['registrado_previo']),imputado=str(r['aplicado_previo'])))
    if not bloqueados and IdentidadAplicacionLibranza.objects.filter(huella=a.huella).exists():
        raise ValidationError('El soporte tiene un movimiento previo sin cotejar.')
    if PagoBREB.objects.filter(hash_comprobante=a.huella).exists():
        raise ValidationError('El soporte ya pertenece a un reporte BRE-B.')
    total = sum(d['valor_reportado'] for d in detalles)
    libre = a.recibido-nominal-total
    if libre < 0:
        raise ValidationError('La suma supera la transferencia acreditada.')
    return dict(total=format(total,'.2f'),diferencia=format(libre+nominal-imputado,'.2f'),
                nominal=str(nominal),imputado=str(imputado),residuo_previo=str(nominal-imputado),
                libre=format(libre,'.2f'),asientos=asientos,**({'previos':trazas} if extras else {}),
                vigencia=[[d['cuota'].pk,str(d['cuota'].monto_pagado or CERO),str(d['credito'].saldo_pendiente),
                           d['credito'].estado] for d in detalles])


def aplicar(a,actor,ahora):
    if a.seleccion['previo']:
        a.pago_previo_id = a.seleccion['previo']
        a.save(update_fields=['pago_previo'])
    pagos = []
    for pk,cuota,valor in a.seleccion['cuotas']:
        c = Credito.objects.get(pk=pk)
        monto = Decimal(valor)
        p,nuevo = core.registrar_pago_credito(credito=c,monto=monto,referencia_pago=None,
            origen_registro=HistorialPago.OrigenRegistro.RECAUDO_ADMIN_AGRUPADO,
            metodo_pago=HistorialPago.MetodoPago.TRANSFERENCIA_DIRECTA,usuario=actor,empresa=a.empresa,
            fecha_aplicacion=ahora,grupo_conciliacion=f'tesoreria:{a.pk}',huella_conciliacion=a.huella,
            transferencia_admin=a,notas=f'Distribucion de transferencia, acta {a.pk}')
        filas = list(p.detalles_contables.all())
        if (not nuevo or len(filas)!=1 or filas[0].credito_id!=pk or filas[0].cuota_id!=cuota
                or filas[0].monto_total_aplicado!=monto):
            raise ValidationError('La aplicacion del Core no concilia con la distribucion.')
        f = filas[0]
        residuo = monto-f.capital_aplicado-f.interes_aplicado
        if residuo and not (residuo==Decimal('.01') and f.cuota.pagada and
                f.cuota.valor_cuota-f.cuota.capital_a_pagar-f.cuota.interes_a_pagar==residuo):
            raise ValidationError('Los componentes del asiento no concilian.')
        pagos.append(p.pk)
    return pagos

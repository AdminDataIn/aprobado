"""Transferencias administrativas: preparacion privada y aplicacion atomica."""
import hashlib
import json
from decimal import Decimal
from pathlib import Path

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from gestion_creditos import credit_services as core
from gestion_creditos.models import (
    Credito, DetalleContablePago, HistorialPago, OperacionTesoreriaLibranza as Acta, calcular_hash_archivo,
)
from . import breb_contencion, breb_guard
from .accounting import _split_capital_components
from .preconciliacion_libranza import CERO, dinero, preliquidar, validar_libranza


def es_operador(actor):
    return (actor.is_authenticated and actor.pk == 1 and actor.is_staff and actor.is_superuser
            and actor.is_active and not hasattr(actor, 'perfil_pagador'))


def exigir_operador(actor):
    if not es_operador(actor):
        raise PermissionDenied


def revision(a):
    data = [a.pk,a.tipo,a.empresa_id,a.actor_id,a.huella,a.referencia,str(a.fecha_valor),
            format(a.recibido,'.2f'),a.seleccion,a.resumen]
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()


def _cancelacion(a):
    c = Credito.objects.select_for_update().get(pk=a.seleccion['credito'])
    validar_libranza(c,a.empresa_id)
    anterior = timezone.localdate(c.fecha_desembolso) if c.fecha_desembolso else None
    if anterior and anterior > a.fecha_valor:
        raise ValidationError('Fecha valor anterior al desembolso.')
    cuotas = list(c.tabla_amortizacion.select_for_update().order_by('numero_cuota'))
    r = preliquidar(c,a.fecha_valor)
    if (c.monto_aprobado or CERO)+(c.comision or CERO)+(c.iva_comision or CERO) != r['capital_plan']:
        raise ValidationError('Conceptos de originacion sin conciliar.')
    if c.estado == Credito.EstadoCredito.EN_MORA:
        raise ValidationError('Falta liquidacion acreditada de cargos de mora.')
    dist = []
    for q in cuotas:
        prev = q.detalles_contables_pago.filter(pago__estado='EXITOSO').aggregate(k=Sum('capital_aplicado'),i=Sum('interes_aplicado'))
        k = q.capital_a_pagar-(prev['k'] or CERO)
        i = q.interes_a_pagar-(prev['i'] or CERO)
        if q.fecha_vencimiento > a.fecha_valor and i and (not anterior or anterior < a.fecha_valor):
            raise ValidationError('Corte intraperiodo con interes abierto sin regla contractual acreditada.')
        exigible = i if q.fecha_vencimiento <= a.fecha_valor else CERO
        if not q.pagada:
            dist.append([q.pk,str(k),str(exigible),str(i-exigible)])
        anterior = q.fecha_vencimiento
    total = r['capital_insoluto'] + r['interes_vencido_pendiente']
    if total <= 0 or sum(Decimal(k)+Decimal(i) for _,k,i,_ in dist) != total:
        raise ValidationError('La liquidacion por cuota no concilia.')
    return dict(capital=str(r['capital_insoluto']),interes=str(r['interes_vencido_pendiente']),
                futuro=str(r['interes_programado_no_vencido']),otros='0.00',total=str(total),
                diferencia=format(a.recibido-total,'.2f'),cuotas=dist)


def _resumen(a):
    if a.tipo == 'AGRUPADO':
        from .tesoreria_agrupada import resumen
        return resumen(a)
    if a.tipo == 'CANCELACION':
        return _cancelacion(a)
    raise ValidationError('Tipo de operacion no valido.')


@transaction.atomic
def preparar(*, actor, tipo, empresa_id, seleccion, referencia, fecha_valor, recibido, comprobante):
    exigir_operador(actor)
    referencia = breb_guard.normalizar_ref(referencia)
    if not referencia or len(referencia)>100 or fecha_valor > timezone.localdate():
        raise ValidationError('Referencia o fecha valor no valida.')
    if not comprobante or not 0 < comprobante.size <= 8*1024*1024:
        raise ValidationError('Se requiere un comprobante de hasta 8 MB.')
    head = comprobante.read(12)
    comprobante.seek(0)
    ext = Path(comprobante.name).suffix.lower()
    if not ((ext == '.pdf' and head.startswith(b'%PDF-')) or
            (ext in ('.jpg','.jpeg') and head.startswith(b'\xff\xd8\xff')) or
            (ext == '.png' and head.startswith(b'\x89PNG\r\n\x1a\n'))):
        raise ValidationError('Formato de comprobante no valido.')
    h = calcular_hash_archivo(comprobante)
    with connection.cursor() as cur:
        for clave in ('tesoreria:ref:'+referencia,'tesoreria:pdf:'+h):
            cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',[clave])
    campos = dict(actor_id=actor.pk,tipo=tipo,empresa_id=empresa_id,referencia=referencia,
                  fecha_valor=fecha_valor,recibido=dinero(recibido),huella=h)
    a = Acta.objects.select_for_update().filter(Q(referencia=referencia)|Q(huella=h)).first()
    if a and (any(getattr(a,k)!=v for k,v in campos.items()) or
              (a.seleccion != seleccion and (tipo != 'AGRUPADO' or a.aplicado_en))):
        raise ValidationError('La referencia o el soporte ya identifican otra instruccion.')
    if a and a.aplicado_en:
        return a
    a = a or Acta(**campos,seleccion=seleccion)
    a.seleccion = seleccion
    if not a.pk:
        a.comprobante = comprobante
    a.resumen = _resumen(a)
    a.save()
    return a


def _aplicar_cancelacion(a,actor,ahora):
    c = Credito.objects.select_for_update().get(pk=a.seleccion['credito'])
    total = Decimal(a.resumen['total'])
    if a.recibido < total:
        raise ValidationError('El recaudo no cubre la liquidacion.')
    cuotas = {q.pk:q for q in c.tabla_amortizacion.all()}
    plan = [(cuotas[pk],Decimal(k)+Decimal(i),True,CERO) for pk,k,i,_ in a.resumen['cuotas']]
    op = breb_guard.operacion_pago(credito=c,plan=plan,monto=total,referencia=a.referencia,huella=a.huella,
        origen=breb_guard.ADMIN,metodo=HistorialPago.MetodoPago.TRANSFERENCIA_DIRECTA,
        usuario=actor,fecha=ahora,clase='CANCELACION_ANTICIPADA')
    usos = breb_guard.validar_guarda(op)
    pago = HistorialPago.objects.create(credito=c,empresa_origen_id=a.empresa_id,registrado_por=actor,acta_tesoreria=a,
        monto=total,referencia_pago=a.referencia,estado='EXITOSO',origen_registro=breb_guard.ADMIN,
        metodo_pago=op['metodo'],fecha_aplicacion=ahora,capital_abonado=Decimal(a.resumen['capital']),
        intereses_pagados=Decimal(a.resumen['interes']),notas=f'Acta de cancelacion {a.pk}')
    for seq,(pk,k,i,_) in enumerate(a.resumen['cuotas'],1):
        cuota = cuotas[pk]
        k,i = Decimal(k),Decimal(i)
        if k+i:
            DetalleContablePago.objects.create(pago=pago,credito=c,cuota=cuota,secuencia_aplicacion=seq,
                fecha_aplicacion=ahora,monto_total_aplicado=k+i,capital_aplicado=k,interes_aplicado=i,
                metodologia_calculo='CANCELACION_ANTICIPADA',**_split_capital_components(c,k))
        cuota.monto_pagado = (cuota.monto_pagado or CERO)+k+i
        cuota.pagada = True  # Closed to collection; monto_pagado records cash only.
        cuota.fecha_pago = ahora
        cuota.extincion_anticipada_id = a.pk
        cuota.save(update_fields=['monto_pagado','pagada','fecha_pago','extincion_anticipada'])
    c.capital_pendiente = c.saldo_pendiente = CERO
    c.fecha_proximo_pago = None
    core.gestionar_cambio_estado_credito(c,Credito.EstadoCredito.PAGADO,
        f'Cancelacion anticipada, acta {a.pk}',usuario_modificacion=actor,diferir_aviso_pago=True)
    breb_guard.registrar_uso(pago,op,usos)
    return [pago.pk]


@transaction.atomic
def aplicar(*, actor, acta_id, revision_confirmada):
    exigir_operador(actor)
    a = Acta.objects.select_for_update().get(pk=acta_id,actor=actor)
    if revision(a) != revision_confirmada:
        raise ValidationError('La confirmacion no corresponde a la previsualizacion.')
    if a.aplicado_en:
        return a
    breb_contencion.admitir()
    with a.comprobante.open('rb') as f:
        if calcular_hash_archivo(f) != a.huella:
            raise ValidationError('El soporte ya no corresponde al cotejado.')
    # Serialize all attested receipt variants against other payment channels before revalidation.
    if a.tipo == 'AGRUPADO' and a.resumen.get('previos'):
        breb_guard.bloquear_transferencias([a.referencia],[a.huella]+[p['huella'] for p in a.resumen['previos']])
    if _resumen(a) != a.resumen:
        raise ValidationError('La cartera cambio. Revisa la liquidacion.')
    breb_guard.bloquear_transferencias([a.referencia],[a.huella])
    ahora = timezone.now()
    if a.tipo == 'AGRUPADO':
        from .tesoreria_agrupada import aplicar as distribuir
        a.pagos_generados = distribuir(a,actor,ahora)
    else:
        a.pagos_generados = _aplicar_cancelacion(a,actor,ahora)
    a.aplicado_en = ahora
    a.save(update_fields=['aplicado_en','pagos_generados'])
    return a

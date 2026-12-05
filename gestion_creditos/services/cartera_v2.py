"""Read projections: never join installments to payments or company payers."""
from decimal import Decimal
from django.db.models import Count, F, Q, Sum, OuterRef, Subquery, Value
from django.db.models.functions import Coalesce
from gestion_creditos.models import Empresa, CuotaAmortizacion, DetalleContablePago
from gestion_creditos.services.dashboard_metrics import ESTADOS_CARTERA
from gestion_creditos.services.indicadores_v1 import RESIDUO, grupo_empresa, periodo
from usuarios.models import PerfilPagador

ZERO=Decimal('0.00')

def directory(qs, term, agreement, order):
    companies=Empresa.objects.all()
    if term:
        companies=companies.filter(nombre__icontains=term)
    if agreement:
        companies=companies.filter(convenio_activo=agreement=='activo')
    if term or agreement:
        condition=Q(grupo__in=companies.values('id'))
        if term.casefold() in 'sin empresa' and not agreement:
            condition |= Q(grupo__isnull=True)
        qs=qs.filter(condition)
    active=Q(estado__in=ESTADOS_CARTERA)
    rows=qs.order_by().values('grupo').annotate(
        nombre=Coalesce(Subquery(Empresa.objects.filter(pk=OuterRef('grupo')).values('nombre')[:1]),Value('Sin empresa')),
        creditos=Count('pk'),abiertos=Count('pk',filter=active),
        conocidos=Count('saldo_pendiente',filter=active),cab=Sum('saldo_pendiente',filter=active))
    return rows.order_by({'nombre':'nombre','-nombre':'-nombre','creditos':'-creditos','-creditos':'creditos','id':'grupo'}[order],'grupo')

def detail_batch(qs, keys, group, today, since, cutoff):
    # One query per fact table, even on a page of unrelated companies.
    if group:
        filt=Q(grupo__in=[k for k in keys if k is not None])
        if None in keys: filt |= Q(grupo__isnull=True)
        qs=qs.filter(filt)
    else:
        qs=qs.filter(pk__in=keys)
    active=qs.filter(estado__in=ESTADOS_CARTERA) if group else qs
    key=grupo_empresa('credito__') if group else F('credito_id')
    unpaid=Q(pagada=False,res__gt=0)
    plans=CuotaAmortizacion.objects.filter(credito__in=active).annotate(
        clave=key,res=RESIDUO).order_by().values('clave').annotate(
        cubiertos=Count('credito_id',distinct=True),pendientes=Count('pk',filter=unpaid),
        plan=Sum('res',filter=unpaid),vencido=Sum('res',filter=unpaid & Q(fecha_vencimiento__lt=today)))
    apps=periodo(DetalleContablePago.objects.filter(credito__in=qs),'fecha_aplicacion',since,cutoff)
    applied=apps.annotate(clave=key).order_by().values('clave').annotate(total=Sum('monto_total_aplicado'))
    return {r['clave']:r for r in plans},{r['clave']:r['total'] for r in applied}

def enrich(rows, qs, *, group, today,since,cutoff,payers=False):
    keys=[r['grupo' if group else 'id'] for r in rows]
    if not keys:return
    plans,apps=detail_batch(qs,keys,group,today,since,cutoff)
    orgs=Empresa.objects.in_bulk({r['grupo'] for r in rows if r['grupo']})
    counts=dict(PerfilPagador.objects.filter(empresa_id__in=keys,es_pagador=True).order_by().values_list(
        'empresa_id').annotate(n=Count('pk'))) if group and payers else {}
    for r,k in zip(rows,keys):
        org=orgs.get(r['grupo'])
        r.update(empresa=org.nombre if org else 'Sin empresa',convenio=org.convenio_activo if org else None)
        p=plans.get(k,{})
        complete=p.get('cubiertos',0)==(r['abiertos'] if group else 1)
        for field in ('pendientes','plan','vencido'):
            r[field]=(p.get(field) or ZERO) if complete else None
        if group:
            r['saldo']=(r['cab'] or ZERO) if r['abiertos']==r['conocidos'] else None
            r['pagadores']=counts.get(k,0) if payers and org else None
        else:r['saldo']=r['saldo_pendiente']
        r['aplicado']=apps.get(k,ZERO)
        r['delta']=None if None in (r['plan'],r['saldo']) else r['plan']-r['saldo']

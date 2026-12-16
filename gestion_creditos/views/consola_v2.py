"""Staging console: HTML presentation of the same authorized, read-only V1 selectors."""
import json
from collections import Counter
from copy import copy
from calendar import monthrange
from datetime import date, datetime, timedelta
from decimal import Decimal
from gestion_creditos.services.indicadores_v1 import universo
from gestion_creditos.services.reportes_v2 import project, Refinar
from urllib.parse import urlencode

from django.db.models import Count, Q
from django.http import QueryDict
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.vary import vary_on_headers

from gestion_creditos.models import Credito, DetalleContablePago, PagoBREB
from gestion_creditos.services.breb_payments import usuario_puede_revisar_pago_breb
from gestion_creditos.services.indicadores_catalogo import catalogo
from gestion_creditos.services.tesoreria_libranza import es_operador
from gestion_creditos.services.reporte_sme import ZONA
from gestion_creditos.templatetags.consola_lab import estado_indicador
from gestion_creditos.services.analitica_panel import SERIES, capital_con_plan, seleccion
from gestion_creditos.services.reporte_sme import cierre_solo_lectura
from .consola_acceso import API, BASE as ASSETS, private
from .indicadores_v1 import indicadores
from .reporte_sme import PERMISO

BASE = '/gestion/v2/'
FILTERS = ('producto', 'desde', 'corte')
CATEGORIES = {
    'Saldos al corte': ('cartera_plan','cartera_cabecera','capital_cabecera','mora_contractual','mora_operativa','antiguedad'),
    'Flujos del período': ('recaudo_nominal','recaudo_aplicado','principal_aplicado','interes_aplicado','comision_aplicada','iva_aplicado','descuadre_componentes','aprobado_fechado'),
    'Por certificar': ('capital_insoluto','principal_a_riesgo','neto_girado'),
}
HEAD = [('cartera_plan','Saldo pendiente según cuotas','layers'),('cartera_cabecera','Saldo registrado','wallet'),
        ('mora_contractual','Vencimiento contractual','files'),('recaudo_aplicado','Recaudo aplicado','bank')]
COMP = [('principal_aplicado','Capital'),('interes_aplicado','Intereses'),
        ('comision_aplicada','Comisión'),('iva_aplicado','IVA')]
TITLES = {'resumen':'Resumen financiero', 'catalogo':'Catálogo de indicadores'}

def mes_completo(month, since, cut, today):
    first=date.fromisoformat(month+'-01')
    last=first.replace(day=monthrange(first.year,first.month)[1])
    return (not since or since<=first) and last<=cut and last<today


def partes_conciliadas(values,total,descuadres):
    if descuadres != 0 or total is None or any(v is None for v in values):
        return False
    amounts = [Decimal(v) for v in values]
    return Decimal(total)>0 and all(v>=0 for v in amounts) and sum(amounts)==Decimal(total)


def comparar_meses(rows, since, cut, today):
    completos=[]
    for month,_,amount in rows:
        first=date.fromisoformat(month+'-01')
        if mes_completo(month,since,cut,today):
            completos.append((first,amount))
    if len(completos)>=2 and (completos[-1][0]-timedelta(days=1)).replace(day=1)==completos[-2][0]:
        return completos[-1][0],completos[-2][0],completos[-1][1]-completos[-2][1]
    return None


def operations(user):
    links = [('Solicitudes','gestion:solicitudes'),('Pago individual · elegir crédito','gestion:v2t-individual'),
             ('Cartera y mora','gestion:cartera_mora'),('Obligaciones pendientes','gestion:obligaciones_pendientes')]
    if es_operador(user):
        links.append(('Registro de pago agrupado','gestion:v2t-agrupado'))
    breb = user.has_perm('gestion_creditos.review_pagobreb') and usuario_puede_revisar_pago_breb(usuario=user,pago_breb=None)
    if breb:
        links.append(('Revisión y conciliación BRE-B','gestion:v2t-breb'))
    if user.has_perm(PERMISO):
        links.append(('Reportes DataCrédito SME','gestion:cartera_sme'))
    if user.has_perms(('gestion_creditos.view_asesorcomercial','gestion_creditos.view_pagocomisionejecutivo')):
        links.append(('Ejecutivos','gestion:v2-ejecutivos'))
    links.extend([('Billetera','billetera:gestion_dashboard'),
                  ('Exportar reporte · consola original','gestion:dashboard'),('Configuración técnica','admin:index')])
    return [(label,reverse(name)) for label,name in links],breb

@private
@vary_on_headers('HX-Request', 'HX-History-Restore-Request')
def console(request, nivel='resumen'):
    q = request.GET
    filters = {k:q[k] for k in FILTERS if q.get(k)}
    def link(level):
        path = BASE + {'resumen':'','catalogo':'catalogo/','empresas':'empresas/'}[level]
        return path + ('?' + urlencode(filters) if filters else '')

    partial = request.headers.get('HX-Request')=='true' and request.headers.get('HX-History-Restore-Request')!='true'
    ctx = dict(base=ASSETS, console_base=BASE, title=TITLES[nivel], level=nivel, filters=filters,
               products=[*Credito.LineaCredito.choices,('PRESTADORES','Prestadores')],
               home=link('resumen'), directory=link('empresas'), catalog=link('catalogo'))
    def respond(status=200):
        return render(request,'consola_v2/content.html' if partial else 'consola_v2/layout.html',ctx,status=status)

    options = {'grafica','capital'} if nivel=='resumen' else set()
    if q.get('grafica', 'flujos') not in SERIES or q.get('capital', '1') != '1' or set(q)-set(FILTERS)-options or any(len(q.getlist(k))!=1 for k in q):
        ctx['error']='Parámetros de consulta no válidos.'
        return respond(400)
    inner = copy(request)
    inner.GET=QueryDict(mutable=True)
    inner.GET.update(filters)
    response=indicadores(inner, 'resumen')
    data=json.loads(response.content)
    if response.status_code!=200:
        ctx['error']=('No existe una instantánea para consultar ese detalle histórico.' if response.status_code==422
                      else 'Revisa las fechas, el producto y el cursor de la consulta.')
        return respond(response.status_code)
    ctx['data']=data
    ctx['observed_local']=datetime.fromisoformat(data['observado']).astimezone(ZONA)
    ctx['historic']=False
    # The API, not the client's timezone, determines whether stocks can be reconstructed.
    if 'indicadores' in data:
        ctx['historic']=data['indicadores']['cartera_plan']['motivo']=='SIN_SNAPSHOT_DE_STOCK_AL_CORTE'
    crumbs=[('Resumen',ctx['home'])]
    if nivel=='catalogo':
        crumbs.append(('Catálogo',ctx['catalog']))
    ctx['crumbs']=crumbs
    ops,breb=operations(request.user)
    ctx['ops']=ops
    ctx['portfolio']=BASE+'cartera/'+('?' + urlencode(filters) if filters else '')
    ctx['operation_groups']=[(label,[ops[i] for i in range(len(ops)) if ops[i][0] in names]) for label,names in (
        ('Originación y cartera',{'Solicitudes','Cartera y mora','Obligaciones pendientes','Ejecutivos'}),
        ('Tesorería',{'Pago individual · elegir crédito','Registro de pago agrupado','Revisión y conciliación BRE-B','Billetera'}),
        ('Reportes y configuración',{'Reportes DataCrédito SME','Exportar reporte · consola original','Configuración técnica'}))]
    if nivel in ('resumen','catalogo'):
        m=data['indicadores']
        defs=catalogo()
        ctx['categories']=[(name,[(defs[k],m[k]) for k in keys]) for name,keys in CATEGORIES.items()]
        ctx['distribution']=sorted(Counter(v['estado'] for _,rows in ctx['categories'] for _,v in rows).items())
        if nivel=='catalogo':
            ctx['quality_chart']=dict(labels=[estado_indicador(k) for k,_ in ctx['distribution']],
                                      values=[n for _,n in ctx['distribution']],unit='indicadores')
        ctx['cards']=[(label,icon,m[k],defs[k]) for k,label,icon in HEAD]
        if nivel=='resumen':
            ctx['components']=[(label,m[k]['valor']) for k,label in COMP]
            ctx['chart']={'labels':[s for _,s in COMP],'values':[m[k]['valor'] for k,_ in COMP]}
            ctx['chart']['total']=m['recaudo_aplicado']['valor']
            ctx['chart']['partes']=partes_conciliadas(ctx['chart']['values'],m['recaudo_aplicado']['valor'],
                m['descuadre_componentes'].get('apuntes_sin_cuadre'))
            observed=datetime.fromisoformat(data['observado'])
            cut=date.fromisoformat(data['corte'])
            since=date.fromisoformat(data['desde']) if data.get('desde') else None
            flows=project('flujos',universo(filters.get('producto')),since,cut,observed,request.user)
            for key,month in flows.chart['meses'].items():
                month['partial'] = (not mes_completo(key,since,cut,observed.astimezone(ZONA).date())
                                    or (since is None and key == min(flows.chart['meses'])))
                month['partes'] = partes_conciliadas(month['values'],month['total'],month['fallos'])
                month['residual'] = month['total'] - sum(month['values']) if None not in month['values'] else None
            ctx['meses_recaudo'] = flows.chart['meses']
            ctx['chart']['residual'] = m['descuadre_componentes']['valor']
            series_key = q.get('grafica', 'flujos')
            scope = universo(filters.get('producto'))
            with cierre_solo_lectura():
                try:
                    ctx['analysis_series'] = seleccion(series_key, scope, since, cut, observed, request.user, filters.get('producto'), flows)
                except Refinar as exc:
                    ctx['error'] = str(exc)
                    return respond(422)
                if not ctx['historic']:
                    ctx['vigentes'] = scope.aggregate(
                        activos=Count('pk', filter=Q(estado=Credito.EstadoCredito.ACTIVO)),
                        mora=Count('pk', filter=Q(estado=Credito.EstadoCredito.EN_MORA)),
                    )
                if not ctx['historic'] and ('capital' in q or (m['cartera_plan']['universo'] or 0)<=40):
                    ctx['capital_plan'] = capital_con_plan(scope, cut)
            if series_key in ('flujos','solicitudes','colocacion'):
                first_observed = next((r[0] for r in ctx['analysis_series']['rows'] if r[1] is not None), None)
                ctx['analysis_series']['partial'] = [
                    not mes_completo(month,since,cut,observed.astimezone(ZONA).date()) or
                    (since is None and month == first_observed) for month in ctx['analysis_series']['labels']]
            series=ctx['analysis_series']
            drill=[]
            for month,value,n in series['rows']:
                link=None
                if series_key=='colocacion' and n:
                    start=date.fromisoformat(month+'-01')
                    args=dict(estado='TODOS',col_desde=max(since or start,start),observado=observed.isoformat(),
                              col_hasta=min(cut,start.replace(day=monthrange(start.year,start.month)[1])))
                    if filters.get('producto'):args['producto']=filters['producto']
                    link=BASE+'cartera/?'+urlencode(args)
                drill.append(link)
            series['links']=drill
            ctx['serie_detalle']=[(*row,link,partial) for row,link,partial in zip(series['rows'],drill,series.get('partial',[False]*len(drill)))]
            ctx['chart_links'] = [(k, {'flujos':'Recaudo','empresas':'Empresas','estados':'Estados','vencimientos':'Vencimientos'}.get(k,label), icon, '?' + urlencode({**q.dict(),'grafica':k})) for k,(label,icon) in SERIES.items()]
            ctx['capital_link'] = '?' + urlencode({**q.dict(), 'capital':'1'})
            partial_months=[not mes_completo(row[0],since,cut,observed.astimezone(ZONA).date()) for row in flows.rows]
            ctx.update(trend={**flows.chart,'partial':partial_months},flow_rows=flows.rows,comparison=None,
                       meses_visibles=[(*r,p) for r,p in zip(flows.rows,partial_months)],
                       report_params=urlencode(filters))
            # Compare consecutive, fully observed calendar months only.
            ctx['comparison']=comparar_meses(flows.rows,since,cut,observed.astimezone(ZONA).date())
            plan,header=(m[k]['valor'] for k in ('cartera_plan','cartera_cabecera'))
            ctx['delta']=None if None in (plan,header) else Decimal(plan)-Decimal(header)
            overdue=m['mora_contractual']
            stock=m['cartera_plan']
            if (plan is not None and Decimal(plan)>0 and overdue['valor'] is not None and
                    stock['universo'] is not None and stock['universo']==stock['con_fuente']==overdue['universo']==overdue['con_fuente']):
                ctx['vencido_pct']=Decimal(overdue['valor'])*100/Decimal(plan)
            ctx['groups']=[(label,data['puente_registros'][k]) for k,label in
                           [('igual','Coincidente'),('distinto','Importe distinto'),('sin_detalle','Sin detalle')]
                           if k in data['puente_registros']]
            # These operational queues are current, cross-product, not part of the period metrics.
            if not filters:
                ctx['solicitudes']=Credito.objects.filter(estado=Credito.EstadoCredito.EN_REVISION).exclude(
                    linea=Credito.LineaCredito.ADELANTO_NOMINA).count()
                if breb:
                    ctx['breb']=PagoBREB.objects.filter(estado=PagoBREB.Estado.PENDIENTE_VERIFICACION).count()
    return respond()

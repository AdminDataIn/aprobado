"""Private staging workspaces. GET only; all financial reads share one read-only snapshot."""
from datetime import date, datetime
import secrets
import time
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseBadRequest, HttpResponseRedirect
from django.views.decorators.http import require_POST
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from .indicadores_v1 import puede_consultar
from .consola_tablas import navigation,page_size
from urllib.parse import urlencode

from django.core.paginator import Paginator, EmptyPage
from django.db import transaction
from django.db.models import Q,F,Sum,Count,Min
from django.http import Http404
from django.shortcuts import get_object_or_404,render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.vary import vary_on_headers

from usuarios.models import PerfilPagador
from gestion_creditos.models import (Credito,Empresa,CuotaAmortizacion,DetalleContablePago,
    HistorialPago,HistorialEstado,OperacionTesoreriaLibranza as Acta,ReestructuracionCredito)
from gestion_creditos.services import cartera_v2 as projection
from gestion_creditos.services.indicadores_v1 import universo,puente,resumen,periodo,RESIDUO
from gestion_creditos.services.reporte_sme import ZONA,cierre_solo_lectura,fin_exclusivo
from gestion_creditos.services.dashboard_metrics import ESTADOS_CARTERA
from gestion_creditos.services.documentos_privados import exigir_acceso_credito
from gestion_creditos.services.tesoreria_libranza import es_operador
from .consola_acceso import BASE as ASSETS,private
from .consola_v2 import BASE,operations

SIZE=10
COMPANY={'creditos':'Créditos','indicadores':'Indicadores','pendientes':'Cuotas pendientes',
         'pagadores':'Pagadores','recaudos':'Recaudos'}
FILE={'resumen':'Resumen','cuotas':'Plan y cuotas','pagos':'Pagos y aplicaciones',
      'documentos':'Documentación','historial':'Historial','conciliacion':'Conciliaciones'}
PERIOD=('producto','desde','corte')
DKEYS=('filas','q','orden','convenio','pe')
INTERVALOS=('col_desde','col_hasta','recaudo_hasta','observado')
PKEYS=INTERVALOS+('seleccion','filas','buscar','empresa','estado','orden_c','pc')
ALLOWED=set(PERIOD+DKEYS+PKEYS+('tab','pagina','origen','de','pp','pa','pq','exportar'))
def url(path,args):
    query=urlencode({k:v for k,v in args.items() if v not in ('',None)})
    return path+('?' + query if query else '')

def clean(query,today):
    if set(query)-ALLOWED or any(len(query.getlist(k))!=1 for k in query):
        raise ValueError
    p={k:v.strip() for k,v in query.items() if v.strip()}
    rules={'producto':[*Credito.LineaCredito.values,'PRESTADORES'],'estado':['TODOS',*Credito.EstadoCredito.values], 'exportar':['xlsx'],
           'orden':['nombre','-nombre','creditos','-creditos','id'],'orden_c':['id','reciente','numero','-numero','saldo','-saldo','estado','-estado'],
           'convenio':['activo','inactivo'],'origen':['cartera','empresas'],'de':['plan','pagos']}
    if any(k in p and p[k] not in values for k,values in rules.items()):raise ValueError
    if any(len(p.get(k,''))>80 for k in ('q','buscar')):raise ValueError
    for k in ('empresa','pe','pc','pagina','pp','pa','pq'):
        if k in p and (not p[k].isascii() or not p[k].isdigit() or len(p[k])>10 or (k!='empresa' and int(p[k])<1)):
            raise ValueError
    page_size(p)
    cut=date.fromisoformat(p['corte']) if 'corte' in p else today
    since=date.fromisoformat(p['desde']) if 'desde' in p else None
    if cut>today or since and since>cut:raise ValueError
    for start,stop in [('col_desde','col_hasta'),('desde','recaudo_hasta')]:
        lo=date.fromisoformat(p[start]) if start in p else None
        hi=date.fromisoformat(p[stop]) if stop in p else cut
        if hi>cut or lo and lo>hi:raise ValueError
    if 'observado' in p:
        stamp=datetime.fromisoformat(p['observado'])
        if not stamp.tzinfo or stamp>timezone.now():raise ValueError
    return p,cut,since

def data_page(ctx, qs, p, key, path):
    n=int(p.get(key,1))
    page=Paginator(qs,page_size(p)).page(n)
    ctx['pager']=navigation(page,p,key,path)
    ctx['prev']=url(path,{**p,key:n-1}) if page.has_previous() else None
    ctx['next']=url(path,{**p,key:n+1}) if page.has_next() else None
    ctx.update(page=n,pages=page.paginator.num_pages,total=page.paginator.count)
    return list(page.object_list)

def person(c,identity):
    detail=c.detalle
    product='Prestadores' if getattr(detail,'es_prestador_servicios',False) else c.get_linea_display()
    name=(c.nombre_cliente if detail else c.usuario.get_full_name()) or 'Titular sin nombre registrado'
    dtype=getattr(getattr(detail,'vinculo_laboral',detail),'tipo_documento','') if identity else ''
    return dict(holder=name,initials=''.join(x[0] for x in name.split()[:2]),product=product,
                doc_type=dtype,doc_number=c.cliente_documento if identity else '')


@never_cache
@require_POST
@sensitive_post_parameters('termino')
def find_holder(request):
    if not settings.ADMIN_CONSOLA_V2: raise Http404
    if not request.user.is_authenticated or not puede_consultar(request.user): raise PermissionDenied
    if settings.SESSION_ENGINE == 'django.contrib.sessions.backends.signed_cookies': raise PermissionDenied
    term=request.POST.get('termino','').strip()
    if len(term)>80: return HttpResponseBadRequest('Búsqueda demasiado extensa.')
    params={k:request.POST[k] for k in (*PERIOD,*INTERVALOS,'estado','empresa','orden_c','filas') if request.POST.get(k)}
    if term:
        token=secrets.token_urlsafe(16)
        history=request.session.get('cartera_consultas',{})
        now=time.time()
        history={k:v for k,v in list(history.items())[-7:] if v[0]>now}
        history[token]=[now+900,term]
        request.session['cartera_consultas']=history
        params['seleccion']=token
    if request.POST.get('destino')=='individual':
        if not request.user.has_perm('gestion_creditos.add_historialpago'):raise PermissionDenied
        return HttpResponseRedirect(url(reverse('gestion:v2t-individual'),{k:v for k,v in params.items() if k in ('seleccion','empresa','filas')}))
    return HttpResponseRedirect(url(BASE+'cartera/',params))


def narrow(qs,term,identity):
    search=Q(numero_credito__icontains=term)|Q(grupo__in=Empresa.objects.filter(nombre__icontains=term).values('pk'))
    if identity:
        search|=Q(detalle_libranza__cedula=term)|Q(detalle_emprendimiento__numero_cedula=term)|Q(detalle_adelanto_nomina__vinculo_laboral__documento_empleado=term)
    words=Q()
    for w in term.split():
        words &= (Q(detalle_libranza__nombres__icontains=w)|Q(detalle_libranza__apellidos__icontains=w)|
                  Q(detalle_emprendimiento__nombre__icontains=w)|Q(detalle_adelanto_nomina__vinculo_laboral__nombre_empleado__icontains=w)|
                  Q(usuario__first_name__icontains=w)|Q(usuario__last_name__icontains=w))
    return qs.filter(search|words)


def credit_rows(ctx,qs,p,key,path,now,since):
    sorts={'id':'id','reciente':'-id','numero':'numero_credito','-numero':'-numero_credito',
           'saldo':'saldo_pendiente','-saldo':'-saldo_pendiente','estado':'estado','-estado':'-estado'}
    current=p.get('orden_c','id')
    ctx['sorts']={k:url(path,{**p,key:1,'orden_c':'-'+k if current==k else k}) for k in ('numero','saldo','estado')}
    items=qs.select_related('usuario','detalle_libranza','detalle_emprendimiento',
                            'detalle_adelanto_nomina__vinculo_laboral').order_by(sorts[current],'pk')
    fields=['pk','linea','numero_credito','estado','capital_pendiente','saldo_pendiente','usuario__first_name',
            'fecha_desembolso','monto_aprobado','usuario__last_name','usuario__username','detalle_libranza__nombres','detalle_libranza__apellidos',
            'detalle_libranza__es_prestador_servicios','detalle_emprendimiento__nombre',
            'detalle_adelanto_nomina__vinculo_laboral__nombre_empleado']
    if ctx['identity']:
        fields.extend(('detalle_libranza__cedula','detalle_libranza__tipo_documento','detalle_emprendimiento__numero_cedula',
                       'detalle_adelanto_nomina__vinculo_laboral__documento_empleado','detalle_adelanto_nomina__vinculo_laboral__tipo_documento'))
    items=items.only(*fields)
    rows=[]
    for c in data_page(ctx,items,p,key,path):
        r={k:getattr(c,k) for k in ('id','numero_credito','grupo','estado','capital_pendiente','saldo_pendiente','fecha_desembolso','monto_aprobado')}
        r.update(person(c,ctx['identity']))
        rows.append(r)
    projection.enrich(rows,qs,group=False,today=now.astimezone(ZONA).date(),since=since,cutoff=flow_end(p,now))
    for r in rows:
        r['estado_label']=Credito.EstadoCredito(r['estado']).label if r['estado'] in Credito.EstadoCredito.values else 'Sin clasificar'
        r['url']=url(BASE+f"empresas/{r['grupo'] or 0}/creditos/{r['id']}/",
            {k:v for k,v in p.items() if k not in ('tab','pagina','de')})
    return rows

def flow_end(p,now):
    return min(now,fin_exclusivo(date.fromisoformat(p['recaudo_hasta']))) if 'recaudo_hasta' in p else now

def ledger_rows(ctx,qs,p,path,now,since):
    m=resumen(qs,now.astimezone(ZONA).date(),since,now,fin_flujos=flow_end(p,now))
    ctx['metrics']=m['indicadores']
    ctx['cohorts']=m['puente_registros']
    ctx['residual']=m['indicadores']['descuadre_componentes']

def trace_actas(credit,actor):
    # An acta's free balance belongs to the transfer, not to each linked credit.
    payments=HistorialPago.objects.filter(credito=credit)
    q=Q(pk__in=payments.exclude(acta_tesoreria=None).values('acta_tesoreria_id')) | Q(pago_previo__credito=credit)
    q |= Q(tipo='CANCELACION',seleccion__credito=credit.pk)
    from django.db.models import Exists,OuterRef
    # Correlate additional previous payments by explicit numeric ID, never by amount/date.
    # The additional payment IDs live in the structured acta, not in free text.
    from django.db.models import Func,JSONField
    witnessed=payments.annotate(extra=Func(F('pk'),function='jsonb_build_array',output_field=JSONField()))
    # Use the acta's structured selection; no document paths or references are returned.
    witnessed=witnessed.filter(extra__contained_by=OuterRef('seleccion__adicionales'))
    return Acta.objects.filter(empresa_id=credit.grupo,actor=actor).filter(q|Exists(witnessed)).order_by('-pk')

@transaction.non_atomic_requests
@private
@vary_on_headers('HX-Request','HX-History-Restore-Request')
def workspace(request,kind,grupo=None,credito=None,cuota=None):
    now=timezone.now()
    today=now.astimezone(ZONA).date()
    partial=request.headers.get('HX-Request')=='true' and request.headers.get('HX-History-Restore-Request')!='true'
    ctx=dict(base=ASSETS,console_base=BASE,home=BASE,directory=BASE+'empresas/',catalog=BASE+'catalogo/',
             portfolio=BASE+'cartera/',level=kind,title={'empresas':'Empresas','cartera':'Cartera'}.get(kind,'Expediente financiero'),
             products=[*Credito.LineaCredito.choices,('PRESTADORES','Prestadores')],states=Credito.EstadoCredito.choices)
    def response(status=200):
        return render(request,'cartera_v2/workspace.html' if partial else 'cartera_v2/layout.html',ctx,status=status)
    try:p,cut,since=clean(request.GET,today)
    except (ValueError,OverflowError):
        ctx['error']='Revisa los filtros, las fechas y la página solicitada.';return response(400)
    if cut!=today:
        ctx['error']='Sin instantánea de cartera para el corte histórico. Consulta los flujos en el resumen.';return response(422)
    if (grupo is not None and grupo>2**63-1 or credito is not None and credito>2**63-1 or cuota is not None and cuota>2**63-1):
        raise Http404
    period={k:p[k] for k in PERIOD if k in p}
    origin=p.get('origen','cartera' if kind=='cartera' else 'empresas')
    p['origen']=origin
    baseline={k:v for k,v in p.items() if k not in ('tab','pagina','de')}
    folder=BASE+f'empresas/{grupo}/' if grupo is not None else ctx['directory']
    file=folder+f'creditos/{credito}/' if credito else None
    tab=p.get('tab','creditos' if kind=='empresa' else 'resumen')
    if kind=='plan':tab='cuotas'
    if kind in ('aplicaciones','sin_cuota'):tab='pagos'
    if ('tab' in p and (kind=='empresa' and tab not in COMPANY or kind=='credito' and tab not in FILE
                        or kind not in ('empresa','credito','plan','aplicaciones','sin_cuota'))):
        ctx['error']='Sección no disponible.';return response(400)
    ctx.update(filters=p,cut=cut,since=since,origin=origin,tab=tab,home=url(BASE,period),
               directory=url(BASE+'empresas/',{**period,**{k:p[k] for k in DKEYS if k in p}}),
               portfolio=url(BASE+'cartera/',{**period,**{k:p[k] for k in PKEYS if k in p}}),
               catalog=url(BASE+'catalogo/',period))
    ctx['crumbs']=[('Resumen',ctx['home'])]
    try:
        with cierre_solo_lectura():
            ctx['identity']=request.user.has_perm('gestion_creditos.view_identity_documents')
            ctx['ops']=operations(request.user)[0]
            qs=universo(p.get('producto'))
            pays=request.user.has_perm('usuarios.view_perfilpagador')
            if kind=='empresas':
                ctx['crumbs'].append(('Empresas',ctx['directory']))
                groups=list(projection.directory(qs,p.get('q',''),p.get('convenio'),p.get('orden','nombre')))
                for offset in range(0,len(groups),500):
                    projection.enrich(groups[offset:offset+500],qs,group=True,today=today,since=since,cutoff=now,payers=pays)
                ctx['sumas'] = {key:sum(r[key] for r in groups) if all(r[key] is not None for r in groups) else None
                                for key in ('creditos','abiertos','pendientes','saldo','plan','vencido','aplicado','delta')}
                ctx['sumas']['empresas'] = sum(r['grupo'] is not None for r in groups)
                rows=data_page(ctx,groups,p,'pe',request.path)
                for r in rows:r['url']=url(BASE+f"empresas/{r['grupo'] or 0}/",{**baseline,'origen':'empresas'})
                ctx['company_name_sort']=url(request.path,{**p,'pe':1,'orden':'-nombre' if p.get('orden','nombre')=='nombre' else 'nombre'})
                ctx['company_count_sort']=url(request.path,{**p,'pe':1,'orden':'-creditos' if p.get('orden')=='creditos' else 'creditos'})
                ctx['rows']=rows
            elif kind=='cartera':
                ctx['crumbs'].append(('Cartera',ctx['portfolio']))
                if 'empresa' in p:qs=qs.filter(grupo=int(p['empresa']) or None)
                if not p.get('estado'):qs=qs.filter(estado__in=ESTADOS_CARTERA)
                elif p['estado']!='TODOS':qs=qs.filter(estado=p['estado'])
                if 'col_desde' in p or 'col_hasta' in p:
                    stop=min(fin_exclusivo(date.fromisoformat(p.get('col_hasta',today.isoformat()))),now)
                    if 'observado' in p:stop=min(stop,datetime.fromisoformat(p['observado']))
                    qs=periodo(qs,'fecha_desembolso',date.fromisoformat(p['col_desde']) if 'col_desde' in p else None,stop)
                if 'recaudo_hasta' in p or since:
                    apps=periodo(DetalleContablePago.objects.all(),'fecha_aplicacion',since,flow_end(p,now))
                    qs=qs.filter(pk__in=apps.values('credito_id'))
                if 'seleccion' in p:
                    record=request.session.get('cartera_consultas',{}).get(p['seleccion'])
                    if not record or record[0]<time.time():
                        ctx['error']='La búsqueda privada caducó. Inicia una nueva consulta.';return response(400)
                    qs=narrow(qs,record[1],ctx['identity'])
                    ctx['term']=record[1]
                if 'buscar' in p:
                    search=Q(numero_credito__icontains=p['buscar'])
                    if p['buscar'].isascii() and p['buscar'].isdigit() and len(p['buscar'])<19:search|=Q(pk=int(p['buscar']))
                    qs=qs.filter(search)
                ctx['export_url']=url(request.path,{**p,'exportar':'xlsx'})
                if p.get('exportar'):
                    from .reportes_v2 import workbook,adjunto
                    from gestion_creditos.services.reportes_v2 import Table,bounded,Refinar
                    try:
                        from gestion_creditos.services.contexto_credito_v2 import contexto,identificados
                        rows=bounded(identificados(qs).order_by('pk'))
                    except Refinar as exc:
                        ctx['error']=str(exc);return response(422)
                    table=Table(('Crédito','Titular','Empresa','Estado actual','Desembolso registrado (Bogotá)','Aprobado (COP)'),
                        [(*contexto(c),c.estado,c.fecha_desembolso.astimezone(ZONA).isoformat() if c.fecha_desembolso else None,c.monto_aprobado) for c in rows],
                        'Misma selección de obligaciones; el aprobado no acredita el neto girado.')
                    labels=[(k,v) for k,v in p.items() if k not in ('seleccion','buscar','exportar')]
                    return adjunto(workbook(table,request.user,labels),'CARTERA_ADMIN_NO_REMITIR.xlsx')
                ctx['companies']=Empresa.objects.filter(pk__in=universo(p.get('producto')).values('grupo')).order_by('nombre').values('pk','nombre')
                ledger_rows(ctx,qs,p,request.path,now,since)
                ctx['rows']=credit_rows(ctx,qs,p,'pc',request.path,now,since)
            else:
                scoped=qs.filter(grupo=grupo or None)
                if 'empresa' in p and int(p['empresa'])!=grupo:raise Http404
                org=get_object_or_404(Empresa,pk=grupo) if grupo else None
                if not scoped.exists():raise Http404
                orgname=org.nombre if org else 'Sin empresa'
                ctx['crumbs'] += [('Cartera',ctx['portfolio'])] if origin=='cartera' else [('Empresas',ctx['directory'])]
                ctx['crumbs'].append((orgname,url(folder,baseline)))
                ctx['org']=org
                if kind=='empresa':
                    ctx['title']=orgname
                    ctx['tabs']=[(key,label,url(folder,{**baseline,'tab':key})) for key,label in COMPANY.items() if key!='pagadores' or pays]
                    if tab=='pagadores' and not pays:
                        from django.core.exceptions import PermissionDenied
                        raise PermissionDenied
                    if tab=='creditos':
                        ctx['rows']=credit_rows(ctx,scoped,p,'pp',request.path,now,since)
                    elif tab in ('indicadores','recaudos'):
                        ledger_rows(ctx,scoped,p,request.path,now,since)
                    elif tab=='pagadores':
                        ctx['rows']=data_page(ctx,PerfilPagador.objects.filter(empresa_id=grupo,es_pagador=True).order_by('pk').values(
                            'pk','nivel_aprobacion_libranza','usuario__is_active'),p,'pagina',request.path)
                    elif tab=='pendientes':
                        ctx['rows']=data_page(ctx,CuotaAmortizacion.objects.filter(credito__in=scoped.filter(estado__in=ESTADOS_CARTERA),
                            pagada=False).annotate(res=RESIDUO).filter(res__gt=0).order_by('fecha_vencimiento','pk').values(
                            'pk','credito_id','fecha_vencimiento','numero_cuota','res'),p,'pagina',request.path)
                    if org and es_operador(request.user):
                        ctx['grouped']=reverse('gestion:v2t-grupo',args=[grupo])
                else:
                    c=get_object_or_404(scoped.select_related('usuario','detalle_emprendimiento','detalle_libranza','detalle_adelanto_nomina__vinculo_laboral'),pk=credito)
                    exigir_acceso_credito(request.user,c)
                    ctx.update(person(c,ctx['identity']))
                    open_due=Q(pagada=False,res__gt=0)
                    ctx['schedule']=c.tabla_amortizacion.annotate(res=RESIDUO).aggregate(
                        total=Count('pk'),pending=Count('pk',filter=open_due),
                        overdue=Count('pk',filter=open_due & Q(fecha_vencimiento__lt=today)),
                        upcoming=Min('fecha_vencimiento',filter=open_due & Q(fecha_vencimiento__gte=today)))
                    from .originacion_v2 import L, P, permitted, qs_for
                    allowed = permitted(request.user)
                    case = None
                    relation = getattr(c, 'origen_prestador', None)
                    if P in allowed and relation and relation.estado == 'COMPLETADO':
                        prod = P
                        case = qs_for(P).filter(aprobaciones_internas__pk=relation.gate_id).first()
                    elif L in allowed and c.linea == 'LIBRANZA' and not relation:
                        prod = L
                        case = qs_for(L).filter(pk=c.pk).first()
                    if case:
                        ctx.update(case_ref=case.numero_credito if prod==L else f'PS-{case.pk}',
                                   case_status=case.get_estado_display(), counterpart_label='Ver expediente de originación',
                                   counterpart=reverse('gestion:v2o-file',args=(prod,case.pk)))
                    ctx.update(title=c.numero_credito,credit=c,company=orgname)
                    ctx['crumbs'].append((c.numero_credito,url(file,baseline)))
                    ctx['tabs']=[(key,label,url(file,{**baseline,'tab':key})) for key,label in FILE.items()]
                    ctx['plan_url']=url(file,{**baseline,'tab':'cuotas'})
                    ctx['pay_url']=url(file,{**baseline,'tab':'pagos'})
                    ctx['management']=reverse('gestion:v2t-pago' if request.user.has_perm('gestion_creditos.add_historialpago') else 'gestion:credito_detalle',args=[c.pk])
                    ctx['manual_contextual']=c.estado in ESTADOS_CARTERA and request.user.has_perm('gestion_creditos.add_historialpago')
                    if org and es_operador(request.user) and c.linea=='LIBRANZA' and getattr(c.detalle,'es_prestador_servicios',True) is False:
                        ctx['grouped']=reverse('gestion:v2t-grupo',args=[grupo])
                        if c.estado in ('ACTIVO','EN_MORA'):ctx['cancel']=reverse('gestion:v2t-cancelar',args=[c.pk])
                    if kind in ('aplicaciones','sin_cuota'):
                        if cuota is not None:get_object_or_404(c.tabla_amortizacion,pk=cuota)
                        ctx['title']='Aplicaciones sin cuota' if cuota is None else f'Aplicaciones · cuota #{cuota}'
                        ctx['crumbs'] += [('Plan y cuotas',ctx['plan_url']),(ctx['title'],request.path)]
                        ctx['entries']=data_page(ctx,periodo(c.detalles_contables_pago.filter(cuota_id=cuota),'fecha_aplicacion',since,now).order_by('pk'),p,'pagina',request.path)
                    elif tab=='cuotas':
                        ctx['rows']=data_page(ctx,c.tabla_amortizacion.order_by('numero_cuota','pk').values('id','numero_cuota','fecha_vencimiento','valor_cuota','capital_a_pagar','interes_a_pagar','monto_pagado','pagada','extincion_anticipada_id'),p,'pq',request.path)
                        for row in ctx['rows']:row['url']=url(file+f"cuotas/{row['id']}/aplicaciones/",baseline)
                    elif tab=='pagos':
                        ctx['rows']=data_page(ctx,periodo(HistorialPago.objects.filter(credito=c),'fecha_pago',since,now).order_by('-pk'),p,'pagina',request.path)
                        entries=periodo(c.detalles_contables_pago.all(),'fecha_aplicacion',since,now).order_by('-pk')
                        ctx['entry_page']=Paginator(entries,SIZE).page(int(p.get('pa',1)))
                        ep=ctx['entry_page'];ctx['entries']=list(ep)
                        ctx['older']=url(file,{**p,'pa':ep.next_page_number()}) if ep.has_next() else None
                        ctx['newer']=url(file,{**p,'pa':ep.previous_page_number()}) if ep.has_previous() else None
                    elif tab=='documentos':
                        ctx['rows']=data_page(ctx,HistorialPago.objects.filter(credito=c).exclude(comprobante='').exclude(comprobante=None).order_by('-pk').values('pk','fecha_pago'),p,'pagina',request.path)
                        if request.user.has_perm('gestion_creditos.view_identity_documents'):
                            ctx['docs']=reverse('gestion:credito_documentacion',args=[c.pk])
                    elif tab=='historial':
                        ctx['rows']=data_page(ctx,HistorialEstado.objects.filter(credito=c).order_by('-fecha','-pk').values('pk','fecha','estado_anterior','estado_nuevo'),p,'pagina',request.path)
                    else:
                        ctx['bridge']=puente(c,today)
                        if tab=='conciliacion':
                            ctx['changes']=ReestructuracionCredito.objects.filter(credito=c).order_by('-pk').values('pk','tipo_abono','monto_abonado','fecha_reestructuracion')
                            if es_operador(request.user):
                                ctx['acts']=list(trace_actas(c,request.user).values('id','tipo','aplicado_en','fecha_valor','recibido','resumen'))
                                for a in ctx['acts']:
                                    a['libre']=a['resumen'].get('libre' if a['tipo']=='AGRUPADO' else 'diferencia')

            return response()
    except EmptyPage:
        ctx['error']='Página fuera del intervalo disponible.';return response(404)

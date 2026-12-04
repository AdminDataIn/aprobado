"""Read models for administrative originations. Stages group native states; they never advance them."""
from collections import Counter
from datetime import date
from urllib.parse import urlencode

from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator, EmptyPage
from django.db import transaction
from django.db.models import Case, Count, Exists, F, OuterRef, Q, Subquery, Value, CharField, When
from django.db.models.functions import Cast, Concat
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.urls import reverse

from contractors.models import ContractorApplication as App, ContractorApplicationDocument as Doc
from contractors.models import DOCUMENTOS_OBLIGATORIOS_PRESTADOR, AprobacionInternaPrestador as Gate, RequerimientoSubsanacionPrestador
from contractors.services.capacidad_contractual import obtener_configuracion_simulador_prestador
from contractors.services.horizonte_simulacion import horizonte_para_solicitud
from gestion_creditos.models import Credito, OrigenCreditoPrestador
from gestion_creditos.services.documentos_privados import DOCUMENTOS, exigir_acceso_credito, url_documento
from gestion_creditos.services.indicadores_v1 import universo
from gestion_creditos.services.reporte_sme import cierre_solo_lectura
from .consola_acceso import BASE as ASSETS, private
from .consola_v2 import BASE

L, P = 'libranza', 'prestadores'
PRODUCTS = {L: 'Libranza', P: 'Prestadores'}
PERMS = {L: 'gestion_creditos.view_credito', P: 'contractors.can_view_contractor_review_queue'}
LABELS = {L: dict(Credito.EstadoCredito.choices), P: dict(App.Estado.choices)}
STAGES = {
    'revision': ('Revisión', ('SOLICITUD','EN_REVISION'), ('EN_REVISION','BORRADOR')),
    'documentos': ('Documentación y subsanaciones', (), ('DOCUMENTOS_PENDIENTES','DOCUMENTOS_CARGADOS','SUBSANACION')),
    'evaluacion': ('Evaluación', (), ('EVALUACION_PENDIENTE','EN_EVALUACION','EVALUACION_COMPLETADA')),
    'aprobaciones': ('Aprobaciones', ('PENDIENTE_APROBACION_FINAL','APROBADO_PAGADOR','APROBADO'), ('PENDIENTE_APROBACION_PAGADOR','APROBADO_POR_PAGADOR','GATE_INTERNO')),
    'firma': ('Formalización y firma', ('PENDIENTE_FIRMA','FIRMADO'), ('PENDIENTE_FIRMA','FIRMADO')),
    'desembolso': ('Desembolso pendiente', ('PENDIENTE_TRANSFERENCIA',), ('PENDIENTE_TRANSFERENCIA',)),
    'cartera': ('En cartera o pagadas', ('ACTIVO','EN_MORA','PAGADO'), ('ACTIVO','EN_MORA','PAGADO')),
    'cierre': ('Rechazadas o anuladas', ('RECHAZADO','ANULADO'), ('NO_APROBADO','ANULADO')),
}
TABS = dict(resumen='Resumen', solicitante='Solicitante', documentos='Documentación', evaluacion='Evaluación',
            aprobaciones='Aprobaciones', firma='Formalización y firma', desembolso='Desembolso', historial='Historial')
HOME = BASE+'originacion/'


def qs_for(product):
    if product == L:
        return universo('LIBRANZA').filter(origen_prestador__isnull=True)
    return App.objects.activas()


def permitted(user):
    return [k for k, perm in PERMS.items() if user.has_perm(perm)]


def link(path, params, **update):
    values = {k:v for k,v in {**params, **update}.items() if v not in ('', None)}
    return path + ('?' + urlencode(values) if values else '')


def filters(query, allowed):
    keys = {'q','producto','empresa','estado','desde','hasta','etapa','orden','pagina','tab'}
    if set(query)-keys or any(len(v)!=1 for _,v in query.lists()):
        raise ValueError
    p = {k:v.strip() for k,v in query.items() if v.strip()}
    states = {k for prod in allowed for k in LABELS[prod]}
    for key, choices in [('producto',allowed),('estado',states),('etapa',STAGES),('tab',TABS),('orden',('atencion','reciente','antigua','numero'))]:
        if key in p and p[key] not in choices:
            raise ValueError
    for k in ('empresa','pagina'):
        if k in p and (not p[k].isascii() or not p[k].isdigit() or not 0<int(p[k])<=2147483647):
            raise ValueError
    for k in ('desde','hasta'):
        if k in p:
            p[k]=date.fromisoformat(p[k]).isoformat()
    if len(p.get('q',''))>70 or p.get('desde','')>p.get('hasta','9999'):
        raise ValueError
    return p


def context():
    return dict(base=ASSETS,home=BASE,directory=BASE+'empresas/',catalog=BASE+'catalogo/',
                origin_active=True,title='Centro de Originación')


def projected(qs, product):
    if product==L:
        return qs.annotate(bucket=F('estado'))
    origin=OrigenCreditoPrestador.objects.filter(gate_id=OuterRef('pk'),estado='COMPLETADO',credito__isnull=False)
    gates=Gate.objects.filter(solicitud_id=OuterRef('pk')).annotate(fin=Subquery(origin.values('credito__estado')[:1])).exclude(fin__isnull=True).order_by('-pk')
    pending=RequerimientoSubsanacionPrestador.objects.filter(solicitud_id=OuterRef('pk'),estado='PENDIENTE')
    latest=Gate.objects.filter(solicitud_id=OuterRef('pk')).order_by('-creada_en','-pk')
    qs=qs.annotate(fin=Subquery(gates.values('fin')[:1]),ultima=Subquery(latest.values('estado')[:1])).annotate(bucket=Case(
        When(fin__in=['PENDIENTE_TRANSFERENCIA','ACTIVO','EN_MORA','PAGADO','ANULADO'],then=F('fin')),
        When(Exists(pending) & ~Q(estado='NO_APROBADO'),then=Value('SUBSANACION')),
        When(estado__in=['EVALUACION_COMPLETADA','EN_REVISION'],ultima__in=['PENDIENTE','EN_ANALISIS'],then=Value('GATE_INTERNO')),
        default=F('estado'),output_field=CharField()))
    return qs


def listing(p, allowed):
    totals=Counter()
    selects=[]
    companies={}
    for prod in allowed:
        if p.get('producto',prod)!=prod:
            continue
        lib=prod==L
        org='detalle_libranza__empresa' if lib else 'empresa'
        created='fecha_solicitud' if lib else 'created_at'
        qs=qs_for(prod).order_by()
        companies.update(qs.exclude(**{org:None}).values_list(org+'__pk',org+'__nombre').distinct())
        qs=qs.annotate(ref=F('numero_credito') if lib else Concat(Value('PS-'),Cast('pk',CharField())))
        for key, field in [('empresa',org),('estado','estado'),('desde',created+'__date__gte'),('hasta',created+'__date__lte')]:
            if key in p:
                qs=qs.filter(**{field:p[key]})
        if 'q' in p:
            qs=qs.filter(Q(ref__icontains=p['q'])|Q(**{org+'__nombre__icontains':p['q']}))
        idx=1 if lib else 2
        qs=projected(qs,prod)
        counts=dict(qs.values_list('bucket').annotate(n=Count('pk')))
        for stage, cfg in STAGES.items():
            totals[stage]+=sum(counts.get(k,0) for k in cfg[idx])
        if p.get('etapa'):
            qs=qs.filter(bucket__in=STAGES[p['etapa']][idx])
        prior=Case(When(bucket__in=STAGES['cartera'][idx]+STAGES['cierre'][idx],then=Value(1)),default=Value(0))
        selects.append(qs.annotate(prior=prior,ident=F('pk'),tipo=Value(prod),empresa_label=F(org+'__nombre'),native=F('estado'),
                                  fecha=F(created),importe=F('monto_solicitado')).values_list(
                                      'ident','tipo','ref','empresa_label','native','fecha','importe','prior'))
    if not selects:
        raise PermissionDenied
    combined=selects[0].union(*selects[1:],all=True) if len(selects)>1 else selects[0]
    order={'antigua':['fecha'],'numero':['ref'],'reciente':['-fecha']}.get(p.get('orden'),['prior','-fecha'])
    rows=combined.order_by(*order,'tipo','ident')
    page=Paginator(rows,15).page(p.get('pagina',1))
    items=[(PRODUCTS[prod],ref,org,LABELS[prod].get(state,state),dt,amount,link(f'{HOME}{prod}/{pk}/',p))
           for pk,prod,ref,org,state,dt,amount,_ in page]
    return dict(items=items,page=page,companies=sorted(companies.items(),key=lambda v:v[1]),
        stages=[(k,cfg[0],totals[k],link(HOME,p,etapa=k,pagina=None)) for k,cfg in STAGES.items()],
        prev=link(HOME,p,pagina=page.previous_page_number()) if page.has_previous() else None,
        nxt=link(HOME,p,pagina=page.next_page_number()) if page.has_next() else None)


def cash(v):
    return None if v is None else '$ '+format(v,',.2f').translate(str.maketrans(',.','.,'))


def lib_detail(o,user,tab):
    exigir_acceso_credito(user,o)
    d=getattr(o,'detalle_libranza',None)
    prom=getattr(o,'pagare',None)
    hx=o.historial_estados.select_related('usuario_modificacion').order_by('-fecha','-pk')
    fields=[]; docs=[]; events=[]
    hint={'SOLICITUD':'La decisión corresponde al pagador autorizado.',
          'PENDIENTE_APROBACION_FINAL':'Falta la decisión del nivel final.',
          'PENDIENTE_FIRMA':'La aprobación no acredita firma ni desembolso.',
          'PENDIENTE_TRANSFERENCIA':'Finanzas debe cotejar la transferencia y su comprobante.'}.get(o.estado)
    if tab=='resumen':
        fields=[('Monto solicitado',cash(o.monto_solicitado)),('Monto aprobado registrado',cash(o.monto_aprobado)),
                ('Plazo solicitado (meses)',o.plazo_solicitado),('Plazo aprobado (meses)',o.plazo),('Tasa mensual (%)',o.tasa_interes)]
    elif tab=='solicitante':
        fields=[('Titular',o.usuario.get_full_name() or f'Titular #{o.usuario_id}'),('Empresa',getattr(d,'empresa',None))]
    elif tab=='documentos':
        for field in DOCUMENTOS['libranza'][1]:
            if field.startswith('cedula_') and not user.has_perm('gestion_creditos.view_identity_documents'):
                continue
            file=getattr(d,field,None)
            na=field=='contrato_prestacion_servicios' and d is not None and not d.es_prestador_servicios
            docs.append((field.replace('_',' ').capitalize(), 'Recibido' if file else 'No aplica' if na else 'Sin archivo registrado',url_documento(file) if file else None,None,'No consta fecha individual de carga.'))
    elif tab=='evaluacion':
        fields=[('Etapa nativa',o.get_estado_display()),('Tipo de regla',o.get_tipo_regla_credito_display())]
    elif tab=='aprobaciones':
        events=[(a.created_at,f'{a.get_nivel_display()}: {a.get_decision_display()}',a.usuario_id)
                for a in o.aprobaciones_pagador_libranza.order_by('-created_at','-pk')]
        hint='La decisión por niveles se registra en el portal del pagador; el titular no puede autoaprobarse.'
    elif tab=='firma':
        fields=[('Envío documental registrado','Sí' if o.documento_enviado else 'No'),('Pagaré',prom.get_estado_display() if prom else None),
                ('Fecha de firma registrada',getattr(prom,'fecha_firma',None))]
    elif tab=='desembolso':
        fields=[('Fecha efectiva registrada',o.fecha_desembolso),('Estado del crédito',o.get_estado_display())]
    elif tab=='historial':
        events=[(h.fecha,h.get_estado_nuevo_display(),h.usuario_modificacion_id) for h in hx]
    return dict(fields=fields,documents=docs,events=events,hint=hint,credit=o,
                empresa=getattr(d,'empresa',None),ref=o.numero_credito,created=o.fecha_solicitud)


def pre_detail(o,user,tab):
    fields=[];docs=[];events=[]
    audit=o.auditorias_predecision.order_by('-created_at','-pk').first()
    approvals=o.aprobaciones_internas.order_by('-creada_en','-pk')
    gate=approvals.first()
    origin=OrigenCreditoPrestador.objects.filter(gate_id__in=approvals.values('pk'),estado='COMPLETADO',credito__isnull=False).select_related('credito').order_by('-pk').first()
    credit=origin.credito if origin else None
    formal=getattr(origin,'formalizacion_prestador',None)
    can_approval=user.has_perm('contractors.can_view_contractor_internal_approval')
    if tab=='resumen':
        fields=[('Monto solicitado',cash(o.monto_solicitado)),('Monto aprobado registrado',cash(credit.monto_aprobado) if credit else None),
                ('Plazo solicitado (meses)',o.plazo_meses),('Escenario',o.get_escenario_credito_display())]
    elif tab=='solicitante':
        fields=[('Titular',o.nombre_completo),('Empresa',o.empresa.nombre),('Tipo de contrato',o.get_tipo_contrato_display())]
    elif tab=='documentos':
        by_type={d.tipo_documento:d for d in o.documentos.order_by('pk')}
        for key in DOCUMENTOS_OBLIGATORIOS_PRESTADOR:
            doc=by_type.get(key)
            docs.append((dict(Doc.TipoDocumento.choices).get(key,key),'Recibido' if doc else 'Pendiente de documentación' if o.estado in ('BORRADOR','DOCUMENTOS_PENDIENTES') else 'Sin registro histórico',url_documento(doc.archivo) if doc else None,doc.created_at if doc else None,None))
        fields=[('Subsanación',x.get_estado_display()) for x in o.requerimientos_subsanacion.order_by('-pk')]
    elif tab=='evaluacion':
        inc=o.ingresos_netos_verificados.order_by('-version').first()
        fields=[('Análisis contractual',o.get_estado_analisis_contractual_display()),('Inicio contractual',o.fecha_inicio_contrato),
                ('Fin contractual',o.fecha_fin_contrato),('Periodicidad declarada',o.get_forma_pago_display()),
                ('Última decisión sobre ingreso',inc.get_accion_display() if inc else None),
                ('Importe del registro de ingreso',cash(inc.monto) if inc else None),('Monto simulado',cash(o.monto_simulado)),
                ('Simulación registrada',o.simulada_en),('Política de simulación',o.version_politica_simulacion)]
        if user.has_perm('contractors.can_view_contractor_score_details'):
            fields.extend([('Resultado de evaluación',audit.get_resultado_display() if audit else None),
                           ('Fuente HDC+ registrada',audit.estado_hdcplus if audit else None),
                           ('Fuente MiDecisor registrada',audit.estado_midecisor if audit else None),
                           ('Versión de política aplicada',audit.version_politica if audit else None),
                           ('Versión de score',audit.version_score if audit else None)])
        calendar=(o.metadata_analisis_contractual or {}).get('forma_pago_contractual') or {}
        periods=calendar.get('periodos_documentados_v1')
        fields.extend([('Fuente de periodicidad',o.fuente_forma_pago),
                       ('Períodos documentados',len(periods) if isinstance(periods,list) else None),
                       ('Calendario confirmado en el análisis','Sí' if calendar.get('calendario_confirmado_v1') else 'No consta')])
        horizonte=horizonte_para_solicitud(o,obtener_configuracion_simulador_prestador())
        if horizonte and horizonte.disponible:
            fields.extend([('Corte del calendario',horizonte.corte),('Flujos futuros al corte',len(horizonte.flujos_futuros))])
            fields.extend((f'Flujo contractual · {flujo.fecha_pago:%d/%m/%Y}',cash(flujo.valor)) for flujo in horizonte.flujos)
        else:
            fields.append(('Flujos futuros',horizonte.motivo if horizonte and horizonte.motivo else 'Sin calendario calculable'))
    elif tab=='aprobaciones' and can_approval:
        fields=[('Decisión interna',gate.get_estado_display() if gate else None),
                ('Oferta registrada (monto autorizado)',cash(gate.monto_autorizado) if gate else None),
                ('Oferta registrada (meses)',gate.plazo_autorizado if gate else None)]
        events=[(a.decidida_en,a.get_estado_display(),a.decidida_por_id) for a in approvals if a.decidida_en]
        events.extend((a.decidida_en,a.get_estado_display(),a.decidida_por_id) for a in o.aprobaciones_pagador.filter(decidida_en__isnull=False))
        events.sort(key=lambda x:x[0],reverse=True)
    elif tab=='firma' and user.has_perm('contractors.can_view_contractor_formalization'):
        fields=[('Formalización',formal.get_estado_display() if formal else None),('Firma registrada',formal.firmada_en if formal else None),
                ('Autenticación facial comercial','No acreditada para la habilitación comercial')]
    elif tab=='desembolso':
        fields=[('Crédito vinculado',credit.numero_credito if credit else None),('Fecha de desembolso registrada',credit.fecha_desembolso if credit else None)]
    elif tab=='historial':
        events=[(e.created_at,e.get_tipo_evento_display(),e.creado_por_id) for e in o.timeline_operativo.order_by('-created_at','-pk')]
    hint='Habilitación comercial pendiente: ratificación de Mutuo V2 y R1, pilotos de proveedores y evidencia facial vinculada. V3 no se activa desde esta consola.'
    return dict(fields=fields,documents=docs,events=events,hint=hint,credit=credit,empresa=o.empresa,ref=f'PS-{o.pk}',created=o.created_at,gate=gate)


@transaction.non_atomic_requests
@private
def center(request,product=None,pk=None):
    allowed=permitted(request.user)
    if product and (product not in PRODUCTS or pk>2**63-1):
        raise Http404
    if not allowed or product and product not in allowed:
        raise PermissionDenied
    ctx=context()
    try:
        p=filters(request.GET,allowed)
        with cierre_solo_lectura():
            ctx.update(p=p,back=link(HOME,p,tab=None),products=[(k,PRODUCTS[k]) for k in allowed],
                       states=sorted({k:v for prod in allowed for k,v in LABELS[prod].items()}.items()))
            if product is None:
                ctx.update(listing(p,allowed))
            else:
                tab=p.get('tab','resumen')
                obj=get_object_or_404(projected(qs_for(product),product),pk=pk)
                ctx['stage_label']=next((cfg[0] for cfg in STAGES.values() if obj.bucket in cfg[1 if product==L else 2]),None)
                ctx.update((lib_detail if product==L else pre_detail)(obj,request.user,tab))
                ctx.update(title=ctx['ref'],product=PRODUCTS[product],status=obj.get_estado_display(),tab=tab,
                    tabs=[(k,label,link(request.path,p,tab=k)) for k,label in TABS.items()])
                c=ctx['credit']
                if c and request.user.has_perm('gestion_creditos.view_credito'):
                    org=getattr(getattr(c,'detalle_libranza',None),'empresa_id',None)
                    ctx['financial']=link(BASE+f'empresas/{org or 0}/creditos/{c.pk}/',{'producto':product.upper()})
            return render(request,'originacion_v2/center.html',ctx)
    except (ValueError,EmptyPage):
        return render(request,'originacion_v2/center.html',dict(ctx,error='Filtros o página no válidos.'),status=400)

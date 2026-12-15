"""Presentation adapters for the local treasury console. Financial writers remain shared."""
import time
from decimal import Decimal
from gestion_creditos.services.contexto_credito_v2 import identificados,contexto
from hashlib import sha256
from urllib.parse import urlsplit

from django import forms
from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.http import HttpResponseBadRequest
from .consola_tablas import page_size,navigation
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import Http404, HttpResponseNotAllowed
from django.http import HttpResponseRedirect, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import resolve, reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache

from gestion_creditos.models import CuotaAmortizacion, Credito, DetalleContablePago, Empresa, HistorialPago, PagoBREB, OperacionTesoreriaLibranza as Acta
from gestion_creditos.services import breb_contencion
from gestion_creditos.services.breb_payments import usuario_puede_revisar_pago_breb
from gestion_creditos.services.documentos_privados import exigir_acceso_credito
from gestion_creditos.services.tesoreria_libranza import es_operador, exigir_operador
from . import breb, tesoreria
from .admin import agregar_pago_manual_view
from .consola_acceso import BASE as ASSETS, operaciones_habilitadas
from .consola_v2 import BASE
from .indicadores_v1 import puede_consultar

SECTIONS = {'resumen':'Resumen','individual':'Pago individual','agrupado':'Pago agrupado',
            'breb':'Recaudos BRE-B','actas':'Conciliaciones','cancelaciones':'Cancelaciones anticipadas',
            'excedentes':'Excedentes'}
SAL = 'tesoreria-v2-revision-individual'

def route(name, *args):
    return reverse('gestion:v2t-'+name, args=args)


class Abono(forms.Form):
    monto = forms.DecimalField(label='Importe a aplicar (COP)',min_value=Decimal('.01'),max_digits=12,decimal_places=2)
    referencia_pago = forms.CharField(label='Referencia del pago',max_length=100)
    metodo_pago = forms.ChoiceField(label='Método',choices=[('TRANSFERENCIA_DIRECTA','Transferencia directa'),('OFFLINE_MANUAL','Manual')])

def update_destination(response, c=None):
    if response.status_code != 302:
        return response
    target=urlsplit(response.url)
    if target.netloc or target.scheme:
        raise ValueError('Unexpected redirect')
    match=resolve(target.path)
    dest={'tesoreria_acta':'acta','tesoreria_agrupado':'grupo','pagos_breb':'breb'}.get(match.url_name)
    if dest:
        url=route(dest,*match.kwargs.values())
        return redirect(url+('?' + target.query if target.query else ''))
    if c is not None and match.url_name=='credito_detalle':
        return redirect(route('pago',c.pk))
    return response

def snapshot(c):
    rows = c.tabla_amortizacion.order_by('numero_cuota', 'pk').values_list(
        'pk', 'numero_cuota', 'fecha_vencimiento', 'pagada', 'monto_pagado',
        'valor_cuota', 'capital_a_pagar', 'interes_a_pagar', 'saldo_capital_pendiente',
    )
    plan = sha256()
    for row in rows:
        plan.update(('|'.join(map(str, row)) + '\n').encode('ascii'))
    return [str(c.saldo_pendiente), str(c.capital_pendiente), c.estado, plan.hexdigest()]

def individual(request,c,present):
    exigir_acceso_credito(request.user,c)
    if not request.user.has_perm('gestion_creditos.add_historialpago'):
        raise PermissionDenied
    form=Abono(request.POST or None)
    ctx={'credito':c,'manual':form,'ultimos':HistorialPago.objects.filter(credito=c).order_by('-pk')[:5]}
    if request.method=='POST':
        action=request.POST.get('paso')
        if action=='revisar' and form.is_valid():
            fields={k:str(v) for k,v in form.cleaned_data.items()}
            ctx.update(preview=fields,token=signing.dumps([request.user.pk,c.pk,snapshot(c),fields],salt=SAL))
        elif action=='confirmar':
            try:
                actor,pk,observed,fields=signing.loads(request.POST.get('revision',''),salt=SAL,max_age=900)
                if actor!=request.user.pk or pk!=c.pk:
                    raise signing.BadSignature
                with transaction.atomic():
                    breb_contencion.admitir_creditos([c.pk])
                    locked=Credito.objects.select_for_update().get(pk=c.pk)
                    if snapshot(locked)!=observed:
                        raise ValidationError('Cambió la obligación. Revise el saldo y la aplicación antes de confirmar.')
                    # Only signed fields and the newly supplied private evidence/key go to the classic controller.
                    from copy import copy
                    submitted=copy(request)
                    submitted.POST=QueryDict(mutable=True)
                    submitted.POST['auth_key']=request.POST.get('auth_key','')
                    submitted.POST.update(fields)
                    return update_destination(agregar_pago_manual_view(submitted,c.pk),c)
            except (signing.BadSignature,ValidationError) as exc:
                ctx['error']='Revisión inválida o vencida. Revise nuevamente.' if isinstance(exc,signing.BadSignature) else '; '.join(exc.messages)
                return present(request,None,ctx,status=409)
        elif action!='revisar':
            return present(request,None,dict(ctx,error='Paso de pago no reconocido.'),status=400)
    return present(request,None,ctx)

@staff_member_required
@never_cache
def center(request,section='resumen',pk=None,action=None):
    if not settings.ADMIN_CONSOLA_V2:raise Http404
    writable=operaciones_habilitadas()
    if action and not writable:raise Http404
    if not writable and request.method!='GET':return HttpResponseNotAllowed(['GET'])
    if action and request.method!='POST':return HttpResponseNotAllowed(['POST'])
    if not puede_consultar(request.user):raise PermissionDenied
    write_route=(pk is not None and section in ('individual','agrupado','cancelaciones','actas')) or action
    if request.method not in (('GET','POST') if write_route else ('GET',)):
        return HttpResponseNotAllowed(['GET','POST'] if write_route else ['GET'])
    operator=es_operador(request.user)
    can_breb=request.user.has_perm('gestion_creditos.review_pagobreb') and usuario_puede_revisar_pago_breb(usuario=request.user,pago_breb=None)
    allowed={'resumen'}
    if request.user.has_perm('gestion_creditos.add_historialpago'):allowed.add('individual')
    if operator:allowed.update(('agrupado','cancelaciones','actas','excedentes'))
    if can_breb:allowed.add('breb')
    if section not in allowed:raise PermissionDenied
    if not writable and pk is not None and section!='breb':
        classic={'individual':'credito_detalle','agrupado':'tesoreria_agrupado','actas':'tesoreria_acta','cancelaciones':'tesoreria_cancelar'}
        return redirect('gestion:'+classic[section],pk)
    ctx=dict(title=('Centro de Tesorería' if section=='resumen' else SECTIONS[section]),section=section,base=ASSETS,home=BASE,directory=BASE+'empresas/',
             portfolio=BASE+'cartera/',catalog=BASE+'catalogo/',moment=timezone.now(),writable=writable,
             menu=[(s,title,route(s)) for s,title in SECTIONS.items() if s in allowed])
    def present(req,template,values,status=200):
        if section == 'breb' and pk is not None:
            for report in values['pagos_breb']:
                details = list(report.detalles.all())
                parties = {c.pk: contexto(c) for c in identificados(
                    Credito.objects.filter(pk__in=[d.credito_id for d in details]))}
                entries = DetalleContablePago.objects.filter(
                    pago_id__in=[d.historial_pago_id for d in details if d.historial_pago_id]
                ).values('pago_id','credito_id','cuota_id').annotate(total=Sum('monto_total_aplicado'))
                posted = {(e['pago_id'],e['credito_id'],e['cuota_id']): e['total'] for e in entries}
                for d in details:
                    d.party = parties.get(d.credito_id)
                    d.posted = posted.get((d.historial_pago_id,d.credito_id,d.cuota_id))
                report.review_rows = details
        if (record := values.get('acta')) is not None:
            if record.tipo=='AGRUPADO' and all(record.resumen.get(k) is not None for k in ('libre','total')):
                values['remanente_actual']=Decimal(record.resumen['libre'])+(0 if record.aplicado_en else Decimal(record.resumen['total']))
            if record.tipo=='CANCELACION':
                difference=Decimal(record.resumen['diferencia'])
                values['diferencia_estado']='Insuficiente' if difference<0 else 'Excedente' if difference>0 else 'Coincide'
            selection=record.seleccion.get('cuotas',[])
            installments={str(q.pk):q for q in CuotaAmortizacion.objects.filter(pk__in=[i for _,i,_ in selection]).select_related('credito')}
            values['distribution']=[]
            for cid,qid,amount in selection:
                q=installments.get(str(qid))
                linked=q is not None and str(q.credito_id)==str(cid)
                values['distribution'].append((q.credito.numero_credito if linked else None,q.numero_cuota if linked else None,amount))
            values['accounting']=DetalleContablePago.objects.filter(Q(pago__acta_tesoreria=record)|
                Q(pk__in=record.resumen.get('asientos',[]))).order_by('pk').values('pk','pago_id','credito_id','credito__numero_credito','cuota__numero_cuota','monto_total_aplicado')
        form=values.get('form')
        if section=='agrupado' and form is not None:
            selected={str(v) for v in (form['adicionales'].value() or [])}
            values['previous_rows']=[(pk,label,str(pk) in selected) for pk,label in form.fields['adicionales'].choices]
            parties={c.pk:contexto(c) for c in identificados(Credito.objects.filter(pk__in=[q.credito_id for q in form.cuotas]))}
            values['allocation_rows']=[(q,form[f'cuota_{q.pk}'],parties[q.credito_id]) for q in form.cuotas]
        if section=='agrupado' and form is not None and form.is_bound and form.non_field_errors():
            recovery=tesoreria.recuperacion_empresa(request.user,pk,form.cleaned_data.get('referencia'),
                                                    form.cleaned_data.get('comprobante'))
            if recovery:
                values['recovery']=update_destination(HttpResponseRedirect(recovery)).url
        c=values.get('credito')
        if c is not None:
            from gestion_creditos.services.indicadores_v1 import universo
            named=identificados(universo().filter(pk=c.pk)).get()
            group=named.grupo or 0
            values['party']=contexto(named)
            values['cuotas_abiertas']=c.tabla_amortizacion.filter(pagada=False).order_by('numero_cuota').values('numero_cuota','fecha_vencimiento','valor_cuota')
            values['file_url']=BASE+f'empresas/{group}/creditos/{c.pk}/'
        if section=='agrupado' and pk is not None:
            values['company_url']=BASE+f'empresas/{pk}/'
        return render(req,'tesoreria_v2/center.html',{**ctx,**values},status=status)
    if section in ('actas','excedentes','cancelaciones','agrupado'):exigir_operador(request.user)
    if section=='breb':
        if action:
            fn={'resolver':breb.admin_resolver_conflicto_breb_view,'decidir':breb.admin_decidir_pago_breb_view}[action]
            return update_destination(fn(request,pk))
        if request.method!='GET':return HttpResponseNotAllowed(['GET'])
        ctx['report_id']=pk
        return breb.admin_pagos_breb_view(request,present=present,report_id=pk)
    if pk is not None:
        if section=='individual':
            c=get_object_or_404(Credito,pk=pk)
            return individual(request,c,present)
        fn={'actas':tesoreria.acta,'agrupado':tesoreria.agrupado,'cancelaciones':tesoreria.cancelar}[section]
        return update_destination(fn(request,pk,present=present))
    acts=Acta.objects.filter(actor=request.user).order_by('-pk')
    term=request.GET.get('q','').strip()[:80]
    if section in ('individual','cancelaciones'):
        qs=identificados(Credito.objects.filter(estado__in=('ACTIVO','EN_MORA'))).order_by('-pk')
        if section=='cancelaciones':qs=qs.filter(linea='LIBRANZA',detalle_libranza__es_prestador_servicios=False)
        if section=='individual':
            from .cartera_v2 import narrow
            token=request.GET.get('seleccion')
            if token:
                saved=request.session.get('cartera_consultas',{}).get(token)
                if not saved or saved[0]<time.time():return HttpResponseBadRequest('La búsqueda privada caducó.')
                qs=narrow(qs,saved[1],request.user.has_perm('gestion_creditos.view_identity_documents'))
            company=request.GET.get('empresa','')
            if company:
                if not company.isascii() or not company.isdigit() or len(company)>18:return HttpResponseBadRequest('Empresa inválida.')
                qs=qs.filter(grupo=int(company))
            ctx['company_choices']=Empresa.objects.filter(pk__in=identificados(Credito.objects.filter(estado__in=('ACTIVO','EN_MORA'))).values('grupo')).order_by('nombre')
        if term:
            condition=Q(numero_credito__icontains=term)
            if term.isascii() and term.isdigit() and len(term)<19:condition |= Q(pk=int(term))
            qs=qs.filter(condition)
    elif section=='agrupado':qs=Empresa.objects.filter(nombre__icontains=term).order_by('nombre','pk')
    elif section in ('actas','excedentes'):
        qs=acts.select_related('empresa').filter(empresa__nombre__icontains=term)
        if section=='excedentes':
            # The Core stores formatted decimals as JSON strings. Compare as NUMERIC, not lexically.
            from django.db.models.fields.json import KT
            from django.db.models.functions import Cast
            from django.db.models import DecimalField
            qs=qs.filter(aplicado_en__isnull=False).annotate(libre=Cast(KT('resumen__libre'),DecimalField(max_digits=14,decimal_places=2)),
                    dif=Cast(KT('resumen__diferencia'),DecimalField(max_digits=14,decimal_places=2))).filter(Q(tipo='AGRUPADO',libre__gt=0)|Q(tipo='CANCELACION',dif__gt=0))
    else:
        from gestion_creditos.services.indicadores_v1 import resumen, universo, ZONA
        observed=ctx['moment']
        metrics=resumen(universo(),observed.astimezone(ZONA).date(),None,observed)['indicadores']
        for target,source in [('recorded','recaudo_nominal'),('posted','recaudo_aplicado')]:
            metric=metrics[source]
            ctx[target]={'n':metric['con_fuente'],'value':metric['valor']}
        if operator:
            ctx['received']=acts.filter(aplicado_en__isnull=False).aggregate(n=Count('pk'),value=Sum('recibido'))
            ctx['recent']=acts.select_related('empresa')[:6]
        if can_breb:ctx['pending']=PagoBREB.objects.filter(estado='PENDIENTE_VERIFICACION').aggregate(n=Count('pk'),value=Sum('valor_reportado'))
        return present(request,None,{})
    try:
        size=page_size(request.GET)
    except ValueError:
        return HttpResponseBadRequest('Tamaño de página no permitido.')
    sort=request.GET.get('orden','')
    field='nombre' if section=='agrupado' else 'pk' if section in ('actas','excedentes') else 'numero_credito'
    if sort not in ('','asc','desc'): return HttpResponseBadRequest('Orden no permitido.')
    if sort: qs=qs.order_by(('-' if sort=='desc' else '')+field,'pk')
    page=Paginator(qs,size).get_page(request.GET.get('page'))
    params={'q':term,'filas':size,'orden':sort,**{k:request.GET[k] for k in ('empresa','seleccion') if request.GET.get(k)}}
    order_query=request.GET.copy()
    order_query['orden']='desc' if sort=='asc' else 'asc'
    order_query.pop('page',None)
    return present(request,None,{'page':page,'pager':navigation(page,params,'page',request.path),
                                 'sort':sort,'sort_url':'?'+order_query.urlencode(),'q':term})

from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from gestion_creditos.models import Credito, Empresa, PagoBREB, OperacionTesoreriaLibranza as Acta
from gestion_creditos.services.breb_payments import usuario_puede_revisar_pago_breb
from gestion_creditos.services.tesoreria_libranza import es_operador
from . import breb
from .consola_acceso import BASE as ASSETS, private
from .consola_v2 import BASE

SECTIONS = {'resumen':'Resumen','individual':'Pago individual','agrupado':'Pago agrupado',
            'breb':'Recaudos BRE-B','actas':'Conciliaciones','cancelaciones':'Cancelaciones anticipadas',
            'excedentes':'Excedentes'}

def route(name, *args):
    return reverse('gestion:v2t-'+name, args=args)

@private
def center(request,section='resumen',pk=None):
    operator=es_operador(request.user)
    can_breb=request.user.has_perm('gestion_creditos.review_pagobreb') and usuario_puede_revisar_pago_breb(usuario=request.user,pago_breb=None)
    allowed={'resumen'}
    if request.user.has_perm('gestion_creditos.add_historialpago'):allowed.add('individual')
    if operator:allowed.update(('agrupado','cancelaciones','actas','excedentes'))
    if can_breb:allowed.add('breb')
    if section not in allowed:raise PermissionDenied
    ctx=dict(title=('Centro de Tesorería' if section=='resumen' else SECTIONS[section]),section=section,base=ASSETS,home=BASE,directory=BASE+'empresas/',
             portfolio=BASE+'cartera/',catalog=BASE+'catalogo/',moment=timezone.now(),writable=False,
             menu=[(s,title,route(s)) for s,title in SECTIONS.items() if s in allowed])
    def present(req,template,values,status=200):
        return render(req,'tesoreria_v2/center.html',{**ctx,**values},status=status)

    if section=='breb':
        ctx['report_id']=pk
        return breb.admin_pagos_breb_view(request,present=present,report_id=pk)
    if pk is not None:
        # Hand off to the authorized classic workflow via a GET redirect, never replay a POST.
        classic={'individual':'credito_detalle','agrupado':'tesoreria_agrupado',
                 'actas':'tesoreria_acta','cancelaciones':'tesoreria_cancelar'}
        return redirect('gestion:'+classic[section],pk)
    acts=Acta.objects.filter(actor=request.user).order_by('-pk')
    term=request.GET.get('q','').strip()[:80]
    if section in ('individual','cancelaciones'):
        qs=Credito.objects.filter(estado__in=('ACTIVO','EN_MORA')).order_by('-pk')
        if section=='cancelaciones':qs=qs.filter(linea='LIBRANZA',detalle_libranza__es_prestador_servicios=False)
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
    return present(request,None,{'page':Paginator(qs,15).get_page(request.GET.get('page')),'q':term})

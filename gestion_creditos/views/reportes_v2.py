"""Administrative staging views. No reporting request writes or contacts a provider."""
from dataclasses import replace
from gestion_creditos.services.contexto_credito_v2 import participantes
from calendar import monthrange
from datetime import date
from decimal import Decimal
from hashlib import sha256
import json
from urllib.parse import urlencode

from django.core import signing
from django.core.exceptions import PermissionDenied
from django.core.paginator import EmptyPage, Paginator
from django.db import transaction
from django.http import Http404, JsonResponse
from django.db.models import Q
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.vary import vary_on_headers
from openpyxl import Workbook

from gestion_creditos.models import CierreCarteraSME, Credito, Empresa
from gestion_creditos.services import reportes_v2 as reports, sme_mensual
from gestion_creditos.services.facilidat_xlsx import _bytes, _control, _filas_internas
from gestion_creditos.services.indicadores_catalogo import CATALOGO
from gestion_creditos.services.indicadores_v1 import universo
from gestion_creditos.services.reporte_sme import ZONA, cierre_solo_lectura
from gestion_creditos.services.tesoreria_libranza import es_operador
from .consola_acceso import BASE as ASSETS, private
from .consola_v2 import BASE
from .reporte_sme import PERMISO, adjunto

from .consola_tablas import navigation, page_size

HOME=BASE+'reportes/'
PRODUCTS=dict([*Credito.LineaCredito.choices,('PRESTADORES','Prestadores')])
MISSING='Sin dato'
SALT='reportes-v2-preview-v1'


def url(path, params=None, **changes):
    args={k:v for k,v in {**(params or {}),**changes}.items() if v not in (None,'')}
    return path+('?' + urlencode(args) if args else '')


def integer(v):
    if not v.isascii() or not v.isdigit() or not 0<int(v)<2**63:
        raise ValueError
    return int(v)


def workbook(table,user,labels):
    book=Workbook()
    sheet=book.active
    sheet.title='Reporte administrativo'
    _filas_internas(sheet,table.columns,table.rows)
    # Keep untrusted strings literal and high-precision decimals exact beyond Excel's 15 digits.
    for i,row in enumerate(table.rows,2):
        for j,v in enumerate(row,1):
            if isinstance(v,(Decimal,int)) and len(str(abs(v)).replace('.','').lstrip('0'))<=15:
                cell=sheet.cell(i,j)
                cell.value=v
                cell.number_format='#,##0.00' if isinstance(v,Decimal) else '0'
            elif v is None:
                cell=sheet.cell(i,j)
                cell.value=MISSING
                cell.data_type='s'
    _control(book,[*labels,('Alcance',table.note),('Filas',len(table.rows)),('Uso','Administrativo. NO REMITIR.')])
    return _bytes(book)


def sme(request,ctx):
    if not request.user.has_perm(PERMISO):
        raise PermissionDenied
    q=request.GET
    if set(q)-{'mes'} or len(q.getlist('mes'))>1:
        raise ValueError
    month=q.get('mes') or timezone.now().astimezone(ZONA).strftime('%Y-%m')
    cut,_=sme_mensual.periodo(month)
    ctx.update(month=month,months=list(sme_mensual.ARCHIVOS)[:6],latest=timezone.now().astimezone(ZONA).strftime('%Y-%m'),
               archived=[(key,reverse('gestion:sme_archivo',args=[key])) for key in sme_mensual.ARCHIVOS],
               pending=sme_mensual.PENDIENTES,
               editions=CierreCarteraSME.objects.filter(corte__year=cut.year,corte__month=cut.month,producto='LIBRANZA').only('pk','corte','sha256').order_by('-pk'),
               practice=False)


@private
def lookup(request,kind):
    if kind not in ('empresa','credito'):
        raise Http404
    q=request.GET.get('q','').strip()
    product=request.GET.get('producto','')
    if len(q)>70 or (product and product not in PRODUCTS):
        return JsonResponse({'items':[]},status=400)
    qs=universo(product or None)
    try:
        if kind=='empresa':
            items=Empresa.objects.all()
            if product: items=items.filter(pk__in=qs.values('grupo'))
            pred=Q(nombre__icontains=q)
            if q.isascii() and q.isdigit() and len(q)<19: pred|=Q(pk=int(q))
            pairs=items.filter(pred).order_by('nombre','pk').values_list('pk','nombre')
        else:
            if request.GET.get('empresa'): qs=qs.filter(grupo=integer(request.GET['empresa']))
            pred=Q(numero_credito__icontains=q)
            if q.isascii() and q.isdigit() and len(q)<19: pred|=Q(pk=int(q))
            pairs=qs.filter(pred).order_by('numero_credito','pk').values_list('pk','numero_credito')
        rows=list(pairs[:26])
        return JsonResponse({'items':rows[:25],'more':len(rows)>25})
    except ValueError:
        return JsonResponse({'items':[]},status=400)


def rowlink(item,p):
    kind,*ids=item
    if kind=='indicador':
        return rowlink(('informe', reports.DETAILS[ids[0]][0]), {**p, 'indicador':ids[0]})
    if kind=='mes':
        start=ids[0]
        last=start.replace(day=monthrange(start.year,start.month)[1])
        return url(HOME+'financieros/',p,informe='asientos',desde=max(p.get('desde') or '',start.isoformat()),corte=min(p['corte'],last.isoformat()))
    if kind=='cohorte':
        return url(HOME+'control/',p,informe='pagos',cohorte=ids[0])
    if kind=='informe':
        section=next(k for k,items in reports.MENU.items() if ids[0] in items)
        return url(HOME+section+'/',p,informe=ids[0])
    if kind=='asientos':
        return url(HOME+'financieros/',p,informe='asientos',credito=ids[0])
    if kind=='credito':
        if p.get('corte')!=timezone.now().astimezone(ZONA).date().isoformat():
            return url(HOME+'financieros/',p,informe='asientos',credito=ids[0])
        return url(HOME+'control/',p,informe='obligacion',credito=ids[0])
    if kind=='acta':
        return reverse('gestion:v2t-acta',args=ids)
    dest=BASE+f'empresas/{ids[-1]}/'
    if kind=='empresa' and p.get('credito'):
        dest+=f"creditos/{p['credito']}/"
    if kind=='expediente':
        dest+=f'creditos/{ids[0]}/'
    return url(dest,{k:p[k] for k in ('producto','desde','corte') if k in p})


@transaction.non_atomic_requests
@private
@vary_on_headers('HX-Request')
def center(request,section='financieros',download=False):
    if section not in reports.SECTIONS or download and section=='centrales':
        raise Http404
    user=request.user
    menu=dict(reports.MENU.get(section,{}))
    if not es_operador(user):
        menu.pop('actas',None)
    ctx=dict(base=ASSETS,home=BASE,directory=BASE+'empresas/',catalog=BASE+'catalogo/',reports_active=True,
             title=reports.SECTIONS[section],report_section=section,sections=reports.SECTIONS,products=PRODUCTS)
    template='reportes_v2/content.html' if request.headers.get('HX-Request')=='true' and request.headers.get('HX-History-Restore-Request')!='true' else 'reportes_v2/layout.html'
    def respond(status=200):
        return render(request,template,ctx,status=status)
    try:
        with cierre_solo_lectura():
            q=request.GET
            common={}
            ctx['tabs']=[(k,v,HOME+k+'/') for k,v in reports.SECTIONS.items() if k!='centrales' or user.has_perm(PERMISO)]
            if section=='centrales':
                sme(request,ctx)
                return respond()
            if set(q)-{'producto','desde','corte','empresa','credito','informe','pagina','filas','orden','cohorte',
                       'indicador','origen',*(['revision'] if download else [])} or any(len(q.getlist(k))!=1 for k in q):
                raise ValueError
            observed=timezone.now()
            today=observed.astimezone(ZONA).date()
            cut=date.fromisoformat(q['corte']) if q.get('corte') else today
            since=date.fromisoformat(q['desde']) if q.get('desde') else None
            product=q.get('producto','')
            if (product and product not in PRODUCTS) or cut>today or (since and since>cut):
                raise ValueError
            company=integer(q['empresa']) if q.get('empresa') else None
            credit=integer(q['credito']) if q.get('credito') else None
            key=q.get('informe') or next(iter(menu))
            if key=='actas' and key not in menu: raise PermissionDenied
            if key not in menu: raise ValueError
            common=dict(producto=product,corte=cut.isoformat(),desde=since.isoformat() if since else '',empresa=company,credito=credit)
            qs=universo(product or None)
            if company:
                ctx['firm_name']=get_object_or_404(Empresa,pk=company).nombre
                qs=qs.filter(grupo=company)
            if credit:
                ctx['loan_name']=get_object_or_404(qs.only('numero_credito'),pk=credit).numero_credito
                qs=qs.filter(pk=credit)
            focus={**common,'informe':key}
            indicator = q.get('indicador','')
            size = page_size(q)
            if 'origen' in q and (not indicator or q['origen'] != 'resumen'):
                raise ValueError
            if indicator:
                focus['indicador'] = indicator
                if q.get('origen') and not (company or credit):
                    focus['origen'] = 'resumen'
            cohort=q.get('cohorte','')
            if cohort:
                if cohort not in {'pagos': ('sin_detalle','igual','distinto'), 'asientos': ('sin_cuadre',)}.get(key, ()):
                    raise ValueError
                focus['cohorte']=cohort
                ctx['cohort']=cohort
            pageurl=HOME+section+'/'
            ctx.update(tabs=[(k,v,url(HOME+k+'/',common if k!='centrales' else {})) for k,v,_ in ctx['tabs']],
                       filters=common,menu=[(k,v,url(pageurl,common,informe=k)) for k,v in menu.items()],key=key,
                       name=menu[key],directory=url(BASE+'empresas/',{k:common[k] for k in ('producto','desde','corte')}),
                       catalog=url(BASE+'catalogo/',{k:common[k] for k in ('producto','desde','corte')}),
                       portfolio=url(BASE+'cartera/',{k:common[k] for k in ('producto','desde','corte','empresa')}))
            table=reports.project(key,qs,since,cut,observed,user,company=company,product=product,credit=credit,
                                  cohort=cohort,indicator=indicator)
            metric_labels = []
            if indicator:
                spec = CATALOGO[indicator]
                total = reports.indicator_total(table, indicator)
                stock = key in ('obligaciones', 'obligacion')
                if focus.get('origen'):
                    back = url(BASE,common)
                else:
                    back = url(HOME+'financieros/',common,informe='indicadores',filas=size,
                               pagina=list(CATALOGO).index(indicator)//size+1)
                ctx.update(indicator=indicator, name=spec.nombre, metric=spec, metric_total=total,
                           metric_column=reports.DETAILS[indicator][1], stock=stock,
                           back=back, from_summary=bool(focus.get('origen')))
                metric_labels = [('Indicador',spec.nombre), ('Fuente',spec.fuente), ('Criterio temporal',spec.fecha),
                                 ('Columna',ctx['metric_column']), ('Total · '+spec.unidad,total if total is not None else MISSING)]
            if key=='indicadores' or indicator:
                ctx['observed_date'] = today.isoformat()
                metric_labels.append(('Observación Bogotá',today))
            parties=participantes(key,table,qs)
            fingerprint=sha256(json.dumps([user.pk,section,focus,table.columns,table.rows,parties,table.note],
                ensure_ascii=False,sort_keys=True,default=str).encode()).hexdigest()
            if download:
                try:
                    valid=signing.loads(q.get('revision',''),salt=SALT,max_age=900)==fingerprint
                except signing.BadSignature:
                    valid=False
                if not valid:
                    ctx.update(error='La vista previa cambió o caducó. Revisa el informe antes de descargar.',refresh=url(pageurl,focus))
                    return respond(409)
                labels=[('Informe',menu[key]),*metric_labels,('Producto',PRODUCTS.get(product,'Todos')),('Corte Bogotá',cut),
                        ('Flujos desde' if indicator or key=='indicadores' else 'Desde',since or 'Todo'),
                        ('Empresa ID',company or 'Todas'),('Crédito ID',credit or 'Todos'),('Cohorte',cohort or 'Todas')]
                if parties is not None:
                    idx=table.columns.index('Crédito')
                    technical=key!='recaudo'
                    columns=tuple('ID crédito' if j==idx and technical else h for j,h in enumerate(table.columns))
                    table=replace(table,columns=columns+(('Crédito',) if technical else ())+('Titular','Empresa'),
                        rows=[tuple(row)+(party if technical else party[1:]) for row,party in zip(table.rows,parties)])
                return adjunto(workbook(table,user,labels),f'ADMIN_{key}_{cut}_NO_REMITIR.xlsx')
            money_start={'asientos':4,'recaudo':1}.get(key)
            indexes=list(range(len(table.rows)))
            order=q.get('orden','')
            allowed={f'{sign}{i}' for sign in ('','-') for i in range(len(table.columns))} if money_start else set()
            if order and order not in allowed: raise ValueError
            if order:
                col=int(order.lstrip('-'))
                known=[i for i in indexes if table.rows[i][col] is not None]
                indexes=sorted(known,key=lambda i:table.rows[i][col],reverse=order.startswith('-'))+[
                    i for i in indexes if table.rows[i][col] is None]
            page=Paginator(indexes,size).page(integer(q.get('pagina','1')))
            nav={**focus,'filas':size,'orden':order}
            ctx['pager']=navigation(page,nav,'pagina',pageurl)
            ctx['columns']=[(h,url(pageurl,nav,orden='-'+str(i) if order==str(i) else str(i)) if money_start else None,
                             'ascending' if order==str(i) else 'descending' if order=='-'+str(i) else '',
                             money_start is not None and i>=money_start) for i,h in enumerate(table.columns)]
            ctx['money_start']=money_start
            if money_start and table.rows:
                ctx['totals']=[sum((r[i] for r in table.rows),Decimal(0)) if all(r[i] is not None for r in table.rows) else None
                               for i in range(money_start,len(table.columns))]
            link_filters = {**common,'filas':size} if key=='indicadores' else common
            rows=[(table.rows[i],rowlink(table.links[i],link_filters) if i in table.links else None) for i in page]
            ctx.update(table=table,rows=rows,display_rows=[(*r,parties[i] if parties is not None else None) for r,i in zip(rows,page)],page=page,
                       prev=url(pageurl,nav,pagina=page.number-1) if page.has_previous() else None,
                       nxt=url(pageurl,nav,pagina=page.number+1) if page.has_next() else None,
                       export=url(pageurl+'exportar/',focus,revision=signing.dumps(fingerprint,salt=SALT)),
                       report_path=pageurl,origin=url(BASE+'originacion/',dict(producto=product.lower(),empresa=company,desde=since,hasta=cut)) if product in ('','LIBRANZA','PRESTADORES') and not credit else None)
            return respond()
    except reports.Refinar as exc:
        ctx.update(error=str(exc),refresh=HOME+section+'/')
        return respond(422)
    except (ValueError,OverflowError,EmptyPage):
        ctx.update(error='Revisa el informe, las fechas, el producto y los identificadores.',refresh=HOME+section+'/')
        return respond(400)

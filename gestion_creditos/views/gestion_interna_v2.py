from django.db.models import Q
from .cuentas_v2 import profiles, manageable, permitted_grants
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import HttpResponseBadRequest
from django.shortcuts import render, get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from gestion_creditos.models import RestriccionEmpresa, AsesorComercial
from gestion_creditos.services.dashboard_metrics import get_admin_obligaciones_context
from gestion_creditos.services.restriccion_empresa import exigir_gestor
from .consola_acceso import BASE, private


def contexto(title):
    return dict(title=title, base=BASE, home='/gestion/v2/', catalog='/gestion/v2/catalogo/',
                directory='/gestion/v2/empresas/', portfolio='/gestion/v2/cartera/')


@private
def panel(request, area):
    if area == 'usuarios':
        if not request.user.has_perm('auth.view_user'):
            raise PermissionDenied
        q = request.GET.get('q','').strip()[:100]
        roles = {'pagador':'perfil_pagador', 'ejecutivo':'asesor_comercial', 'inversionista':'investor_account','marketplace':'perfil_marketing'}
        rows = get_user_model().objects.select_related('perfil_pagador__empresa','asesor_comercial','perfilusuario',
            'investor_account','perfil_marketing__empresa','product_access_profile').prefetch_related('groups').order_by('username','pk')
        if q:
            rows = rows.filter(Q(username__icontains=q)|Q(first_name__icontains=q)|Q(last_name__icontains=q)|
                               Q(perfil_pagador__empresa__nombre__icontains=q)|Q(asesor_comercial__nombre__icontains=q))
        role=request.GET.get('perfil','')
        if role in roles:
            rows=rows.filter(**{roles[role]+'__isnull':False})
        elif role=='staff':
            rows=rows.filter(is_staff=True)
        state=request.GET.get('estado','')
        if state in ('activa','inactiva'):
            rows=rows.filter(is_active=state=='activa')
        ctx = dict(contexto('Usuarios'), q=q, page=Paginator(rows,20).get_page(request.GET.get('page')))
        ctx.update(roles=(*roles,'staff'),cuentas=settings.ADMIN_CONSOLA_V2_CUENTAS)
        for row in ctx['page']:
            row.perfiles=profiles(row)
        if request.GET.get('cuenta','').isdigit() and request.GET['cuenta'].isascii() and len(request.GET['cuenta'])<19:
            subject = get_object_or_404(get_user_model(),pk=int(request.GET['cuenta']))
            ctx.update(subject=subject,perfiles=profiles(subject),gestionar_clave=manageable(request.user,subject))
            ctx['delegar']=ctx['gestionar_clave'] and request.user.has_perm('auth.change_permission') and any(request.user.has_perm(c) for c in permitted_grants(subject))
            if request.user.has_perm('usuarios.view_perfilusuario'):
                ctx['identificacion']=getattr(getattr(subject,'perfilusuario',None),'documento_identidad','')
            from usuarios.models import SuspensionAcceso
            ctx['reactivar'] = not subject.is_active and SuspensionAcceso.objects.filter(usuario=subject).exists() and manageable(request.user,subject,suspended=True)
            if not ctx.get('identificacion') and request.user.has_perm('gestion_creditos.view_asesorcomercial'):
                ctx['identificacion']=getattr(getattr(subject,'asesor_comercial',None),'cedula','')
            if request.user.has_perm('auth.view_permission') and not subject.is_superuser:
                ctx['grants'] = sorted(subject.get_all_permissions())
            if request.user.has_perm('admin.view_logentry'):
                from django.contrib.admin.models import LogEntry
                from django.contrib.contenttypes.models import ContentType
                ctx['events'] = LogEntry.objects.filter(content_type=ContentType.objects.get_for_model(subject),
                    object_id=str(subject.pk)).order_by('-action_time').values('action_time','action_flag','user_id','change_message')[:20]
    elif area == 'restricciones':
        exigir_gestor(request.user)
        rows = RestriccionEmpresa.objects.select_related('empresa').order_by('-inicio','-pk')
        ctx = dict(contexto('Restricciones empresariales'), now=timezone.now(), gestion=settings.ADMIN_CONSOLA_V2_RESTRICCIONES, page=Paginator(rows,20).get_page(request.GET.get('page')))
    else:
        from gestion_creditos.services.reporte_sme import cierre_solo_lectura
        with cierre_solo_lectura():
            from gestion_creditos.services.reportes_v2 import Table, MAX_ROWS
            from .reportes_v2 import workbook, adjunto
            exporting = request.GET.get('exportar') == 'xlsx'
            if exporting and request.GET.get('page') not in (None,'','1'):
                return HttpResponseBadRequest('Exporta el universo filtrado desde la primera página.')
            size = request.GET.get('filas','20')
            if size not in ('10','20','50') or request.GET.get('orden','') not in ('','referencia'):
                return HttpResponseBadRequest('Parámetros no válidos.')
            ctx = dict(contexto('Obligaciones pendientes por gestionar'),
                       **get_admin_obligaciones_context(request, filas=MAX_ROWS if exporting else int(size),
                                                       orden=request.GET.get('orden'), por_ejecutivo=request.GET.get('vista')=='ejecutivo'))
            summary = ctx['resumen_gerencial']
            ctx['obligation_kpis'] = [(label,summary[key],unit) for key,label,unit in (
                ('obligacion_periodo','Obligación del período','COP'),('recaudo_periodo','Recaudo del período','COP'),
                ('total_pendiente','Pendiente actual','COP'),('total_vencido','Vencido actual','COP'),
                ('empresas_con_mora','Empresas con mora',''),('creditos_con_mora','Créditos con mora',''),
                ('vencido_mas_30','Cartera vencida superior a 30 días','COP'),('mora_maxima','Mayor mora','días'))]
            ctx['asesores'] = AsesorComercial.objects.filter(activo=True).order_by('nombre').values('pk','nombre')
            if exporting:
                if ctx['filtros_errores'] or ctx['pagina_obligaciones'].paginator.count > MAX_ROWS:
                    return HttpResponseBadRequest('Revisa los filtros o reduce la selección para exportar.')
                if ctx['vista_obligaciones']=='ejecutivo':
                    columns=('Ejecutivo','Grupos empresariales','Créditos','Obligación del período','Recaudo','Pendiente')
                    keys=('asesor','grupos','creditos','obligacion_periodo','recaudo_periodo','total_pendiente')
                elif ctx['vista_obligaciones']=='empresa':
                    columns=('Empresa','Créditos','Clientes en la empresa','Obligación del período','Recaudo','Pendiente','Vencido','Mora máxima (días)')
                    keys=('empresa_nombre_reporte','creditos','clientes','obligacion_periodo','recaudo_periodo','total_pendiente','total_vencido','mora_maxima')
                else:
                    columns=('Crédito','Titular','Empresa','Cuota','Vencimiento','Pendiente','Cuota COP','Pagado COP','Estado')
                    keys=('numero_credito','cliente','empresa','numero_cuota','fecha_vencimiento','valor_pendiente','valor_cuota','monto_pagado','estado_label')
                rows=[tuple(r[k] for k in keys) for r in ctx['pagina_obligaciones']]
                if ctx['vista_obligaciones']=='empresa':
                    rows.append(('Total filtrado',summary['creditos'],None,*(summary[k] for k in keys[3:])))
                table=Table(columns,rows,'Obligaciones por gestionar. Fuente operativa del informe administrativo.')
                return adjunto(workbook(table,request.user,[('Observado',str(timezone.localdate()))]),'Obligaciones_NO_REMITIR.xlsx')
            ctx['page'] = ctx['pagina_obligaciones']
            return render(request,'consola_v2/gestion_interna.html',dict(ctx,area=area))
    return render(request,'consola_v2/gestion_interna.html',dict(ctx,area=area))

@never_cache
@csrf_protect
@require_http_methods(['GET','POST'])
def restriccion_form(request, pk=None):
    from django.core.exceptions import ValidationError
    from django.http import Http404
    from django.shortcuts import get_object_or_404, redirect
    from gestion_creditos.admin_restricciones import LevantamientoForm, RestriccionForm
    from gestion_creditos.services.restriccion_empresa import crear_restriccion, levantar_restriccion
    from .indicadores_v1 import puede_consultar

    if not (settings.ADMIN_CONSOLA_V2 and settings.ADMIN_CONSOLA_V2_RESTRICCIONES):
        raise Http404
    exigir_gestor(request.user)
    if not puede_consultar(request.user):
        raise PermissionDenied
    registro = get_object_or_404(RestriccionEmpresa.objects.select_related('empresa'),pk=pk) if pk else None
    cls = LevantamientoForm if registro else RestriccionForm
    form = cls(request.POST if request.method=='POST' else None)
    if request.method=='POST' and form.is_valid():
        values = dict(form.cleaned_data)
        try:
            if registro:
                levantar_restriccion(actor=request.user,restriccion_id=registro.pk,**values)
            else:
                empresa = values.pop('empresa')
                crear_restriccion(actor=request.user,empresa_id=empresa.pk,**values)
        except ValidationError as exc:
            form.add_error(None,'; '.join(exc.messages))
        else:
            return redirect('gestion:v2-restricciones')
    ctx = contexto('Levantar restricción' if registro else 'Crear restricción manual')
    return render(request,'consola_v2/gestion_interna.html',dict(ctx,area='form',form=form,registro=registro))

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import HttpResponseBadRequest
from django.shortcuts import render
from django.utils import timezone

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
        rows = get_user_model().objects.filter(username__icontains=q).prefetch_related('groups').order_by('username','pk')
        ctx = dict(contexto('Usuarios'), q=q, page=Paginator(rows,20).get_page(request.GET.get('page')))
    elif area == 'restricciones':
        exigir_gestor(request.user)
        rows = RestriccionEmpresa.objects.select_related('empresa').order_by('-inicio','-pk')
        ctx = dict(contexto('Restricciones empresariales'), now=timezone.now(), page=Paginator(rows,20).get_page(request.GET.get('page')))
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
                                                       orden=request.GET.get('orden')))
            ctx['asesores'] = AsesorComercial.objects.filter(activo=True).order_by('nombre').values('pk','nombre')
            if exporting:
                if ctx['filtros_errores'] or ctx['pagina_obligaciones'].paginator.count > MAX_ROWS:
                    return HttpResponseBadRequest('Revisa los filtros o reduce la selección para exportar.')
                if ctx['vista_obligaciones']=='empresa':
                    columns=('Empresa','Créditos','Obligación del período','Recaudo','Pendiente')
                    keys=('empresa_nombre_reporte','creditos','obligacion_periodo','recaudo_periodo','total_pendiente')
                else:
                    columns=('Crédito','Empresa','Cuota','Vencimiento','Pendiente')
                    keys=('numero_credito','empresa','numero_cuota','fecha_vencimiento','valor_pendiente')
                rows=[tuple(r[k] for k in keys) for r in ctx['pagina_obligaciones']]
                table=Table(columns,rows,'Obligaciones por gestionar. Fuente operativa del informe administrativo.')
                return adjunto(workbook(table,request.user,[('Observado',str(timezone.localdate()))]),'Obligaciones_NO_REMITIR.xlsx')
            ctx['page'] = ctx['pagina_obligaciones']
            return render(request,'consola_v2/gestion_interna.html',dict(ctx,area=area))
    return render(request,'consola_v2/gestion_interna.html',dict(ctx,area=area))

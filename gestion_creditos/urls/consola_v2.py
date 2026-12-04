"""Read-only console; mounted only when explicitly enabled."""
from django.urls import path
from gestion_creditos.views.cartera_v2 import workspace
from gestion_creditos.views.consola_v2 import console
from gestion_creditos.views import originacion_v2 as orig
from gestion_creditos.views import reportes_v2 as reports

company = 'empresas/<int:grupo>/'
credit = company + 'creditos/<int:credito>/'
urlpatterns = [
    path(route, console, {'nivel': level}) if level in ('resumen','catalogo') else
    path(route, workspace, {'kind': {'creditos':'empresa','cuotas':'plan'}.get(level,level)})
    for route, level in (
        ('', 'resumen'), ('catalogo/', 'catalogo'), ('empresas/', 'empresas'), ('cartera/','cartera'),
        (company, 'creditos'), (credit, 'credito'), (credit+'cuotas/', 'cuotas'),
        (credit+'cuotas/<int:cuota>/aplicaciones/', 'aplicaciones'),
        (credit+'sin-cuota/', 'sin_cuota'),
    )
]

from gestion_creditos.views.tesoreria_v2 import center, SECTIONS

urlpatterns += [path('tesoreria/'+('' if s=='resumen' else s+'/'),center,{'section':s},name='v2t-'+s) for s in SECTIONS]
urlpatterns += [path('tesoreria/'+s+'/<int:pk>/',center,{'section':s},name='v2t-'+n)
                for s,n in [('individual','pago'),('agrupado','grupo'),('cancelaciones','cancelar'),('actas','acta'),('breb','reporte')]]
urlpatterns += [
    path('reportes/buscar/<slug:kind>/', reports.lookup, name='v2r-lookup'),
    path('reportes/', reports.center, name='v2r-home'),
    path('reportes/<slug:section>/', reports.center, name='v2r-section'),
    path('reportes/<slug:section>/exportar/', reports.center, {'download':True}, name='v2r-export'),
    path('originacion/', orig.center, name='v2o-list'),
    path('originacion/<slug:product>/<int:pk>/', orig.center, name='v2o-file'),
]

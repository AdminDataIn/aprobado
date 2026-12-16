"""Mount administrative writers independently of the consultation console."""
from django.conf import settings
from django.urls import path
from gestion_creditos.views.cartera_v2 import workspace, find_holder
from gestion_creditos.views.consola_v2 import console
from gestion_creditos.views.advisors import executives
from gestion_creditos.views import originacion_v2 as orig
from gestion_creditos.views import reportes_v2 as reports

from gestion_creditos.views.cuentas_v2 import alta, permisos, password as account_password
from gestion_creditos.views.gestion_interna_v2 import panel, restriccion_form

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

urlpatterns.append(path('ejecutivos/', executives, name='v2-ejecutivos'))

urlpatterns += [path(route, panel, {'area':area}, name='v2-'+area) for route,area in [
    ('administracion/usuarios/','usuarios'), ('administracion/restricciones/','restricciones'),
    ('cartera/obligaciones/','obligaciones')]]

urlpatterns += [
    path('administracion/usuarios/<int:pk>/permisos/',permisos,name='v2-cuenta-permisos'),
    path('administracion/usuarios/nueva/',alta,name='v2-cuenta-alta'),
    path('administracion/usuarios/<int:pk>/suspender/',account_password,{'action':'suspender'},name='v2-cuenta-suspender'),
    path('administracion/usuarios/<int:pk>/activar/',account_password,{'action':'activar'},name='v2-cuenta-activar'),
    path('administracion/usuarios/<int:pk>/clave/',account_password,name='v2-cuenta-clave'),
    path('administracion/restricciones/nueva/', restriccion_form, name='v2-restriccion-nueva'),
    path('administracion/restricciones/<int:pk>/levantar/', restriccion_form, name='v2-restriccion-levantar'),
]

from gestion_creditos.views.tesoreria_v2 import center, SECTIONS

urlpatterns += [path('tesoreria/'+('' if s=='resumen' else s+'/'),center,{'section':s},name='v2t-'+s) for s in SECTIONS]
urlpatterns += [path('tesoreria/'+s+'/<int:pk>/',center,{'section':s},name='v2t-'+n)
                for s,n in [('individual','pago'),('agrupado','grupo'),('cancelaciones','cancelar'),('actas','acta'),('breb','reporte')]]
urlpatterns += [
    path('cartera/buscar/', find_holder, name='v2c-buscar'),
    path('reportes/buscar/<slug:kind>/', reports.lookup, name='v2r-lookup'),
    path('reportes/', reports.center, name='v2r-home'),
    path('reportes/<slug:section>/', reports.center, name='v2r-section'),
    path('reportes/<slug:section>/exportar/', reports.center, {'download':True}, name='v2r-export'),
    path('originacion/', orig.center, name='v2o-list'),
    path('originacion/<slug:product>/<int:pk>/', orig.center, name='v2o-file'),
]
if settings.ADMIN_CONSOLA_V2_OPERACIONES:
    urlpatterns += [path('tesoreria/breb/<int:pk>/'+action+'/',center,{'section':'breb','action':action},name='v2t-'+action) for action in ('resolver','decidir')]
    urlpatterns += [
        path('originacion/prestadores/<int:pk>/decision/', orig.internal, name='v2o-internal'),
        path('originacion/libranza/<int:pk>/accion/<slug:action>/', orig.decide, name='v2o-decide'),
    ]

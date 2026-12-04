"""
URLs de GESTIÓN (Analistas de Crédito)
Prefijo: /gestion/

Rol: Staff members que aprueban/rechazan créditos
"""
from django.urls import include, path
from django.conf import settings
from django.views.generic import RedirectView
from .. import views
from ..views import reporte_sme
from ..views import tesoreria
from ..views.indicadores_v1 import indicadores
from sme_operaciones import views as operaciones_sme

app_name = 'gestion'

v2_patterns = [
    path('v2/', include('gestion_creditos.urls.consola_v2')),
    path('api/v1/indicadores/', indicadores, name='indicadores_resumen'),
    path('api/v1/indicadores/catalogo/', indicadores, {'nivel':'catalogo'}, name='indicadores_catalogo'),
    path('api/v1/indicadores/empresas/', indicadores, {'nivel':'empresas'}, name='indicadores_empresas'),
    path('api/v1/indicadores/empresas/<int:grupo>/', indicadores, {'nivel':'creditos'}, name='indicadores_creditos'),
    path('api/v1/indicadores/empresas/<int:grupo>/resumen/', indicadores, {'nivel':'resumen_empresa'}, name='indicadores_resumen_empresa'),
    path('api/v1/indicadores/empresas/<int:grupo>/creditos/<int:credito>/', indicadores, {'nivel':'credito'}, name='indicadores_credito'),
    path('api/v1/indicadores/empresas/<int:grupo>/creditos/<int:credito>/cuotas/', indicadores, {'nivel':'cuotas'}, name='indicadores_cuotas'),
    path('api/v1/indicadores/empresas/<int:grupo>/creditos/<int:credito>/sin-cuota/', indicadores, {'nivel':'sin_cuota'}, name='indicadores_sin_cuota'),
    path('api/v1/indicadores/empresas/<int:grupo>/creditos/<int:credito>/cuotas/<int:cuota>/aplicaciones/', indicadores, {'nivel':'aplicaciones'}, name='indicadores_aplicaciones'),
] if getattr(settings, 'ADMIN_CONSOLA_V2', False) else []

urlpatterns = v2_patterns + [
    path('tesoreria/recaudo-agrupado/',tesoreria.empresas_agrupado,name='tesoreria_empresas'),
    path('tesoreria/actas/<int:pk>/soporte/',tesoreria.soporte,name='tesoreria_soporte'),
    path('empresa/<int:empresa_id>/recaudo-agrupado/',tesoreria.agrupado,name='tesoreria_agrupado'),
    path('credito/<int:credito_id>/cancelacion-anticipada/',tesoreria.cancelar,name='tesoreria_cancelar'),
    path('tesoreria/actas/<int:pk>/',tesoreria.acta,name='tesoreria_acta'),
    path('reportes/centrales/datacredito/<uuid:cierre_id>/trabajo/lotes/', operaciones_sme.lote, name='sme_lote'),
    path('reportes/centrales/datacredito/<uuid:cierre_id>/casos/<int:pk>/', operaciones_sme.caso, name='sme_caso'),
    path('reportes/centrales/datacredito/<uuid:cierre_id>/trabajo/<slug:accion>/', operaciones_sme.bandeja, name='sme_trabajo'),
    # ========================================
    # DASHBOARDS ADMINISTRATIVOS
    # ========================================
    path('', views.admin_dashboard_view, name='dashboard'),
    path(
        'obligaciones-pendientes/',
        views.admin_obligaciones_pendientes_view,
        name='obligaciones_pendientes',
    ),
    path('exportar-reporte/', views.admin_dashboard_export_view, name='dashboard_export'),
    path('reportes/centrales/datacredito/', reporte_sme.cartera_sme, name='cartera_sme'),
    path('reportes/centrales/datacredito/mes/', reporte_sme.generar_mes, name='sme_mes'),
    path('reportes/centrales/datacredito/archivos/<slug:clave>/', reporte_sme.archivo_privado, name='sme_archivo'),
    path('reportes/centrales/datacredito/<uuid:cierre_id>/revision/', reporte_sme.revisar_fila, name='sme_revision'),
    path('reportes/centrales/datacredito/<uuid:cierre_id>/', reporte_sme.cartera_sme, name='cartera_sme_detalle'),
    path('reportes/centrales/datacredito/<uuid:cierre_id>/<str:clase>/',
         reporte_sme.descargar_cartera_sme, name='cartera_sme_descarga'),
    path('pagos-breb/', views.admin_pagos_breb_view, name='pagos_breb'),
    path('pagos-breb/<int:pago_id>/decidir/', views.admin_decidir_pago_breb_view, name='pago_breb_decidir'),
    path('pagos-breb/<int:pago_id>/resolver-conflicto/', views.admin_resolver_conflicto_breb_view, name='pago_breb_resolver_conflicto'),
    path(
        'pagos-breb/<int:pago_id>/comprobante/',
        views.admin_comprobante_pago_breb_view,
        name='pago_breb_comprobante',
    ),
    path(
        'pagos-breb/<int:pago_id>/comprobante/ver/',
        views.admin_previsualizar_comprobante_pago_breb_view,
        name='pago_breb_comprobante_preview',
    ),
    path('ejecutivos/', views.admin_asesores_dashboard_view, name='ejecutivos'),
    path('asesores/', RedirectView.as_view(pattern_name='gestion:ejecutivos', permanent=False), name='asesores'),
    path('solicitudes/', views.admin_solicitudes_view, name='solicitudes'),
    path('adelantos-nomina/', views.admin_adelantos_nomina_view, name='adelantos_nomina'),
    path('creditos/', views.admin_creditos_activos_view, name='creditos_activos'),
    path('cartera/', views.admin_cartera_view, name='cartera_mora'),
    path('libranza/casos-especiales/simular/', views.admin_libranza_special_case_simulator_view, name='libranza_special_case_simulator'),
    path('libranza/casos-especiales/<int:audit_id>/originar/', views.admin_libranza_special_case_originate_view, name='libranza_special_case_originate'),

    # ========================================
    # DETALLE Y GESTIÓN DE CRÉDITOS
    # ========================================
    path('credito/<int:credito_id>/', views.detalle_credito_view, name='credito_detalle'),
    path('credito/<int:credito_id>/aprobar/', views.procesar_solicitud_view, name='credito_aprobar'),
    path('credito/<int:credito_id>/rechazar/', views.procesar_solicitud_view, name='credito_rechazar'),
    path('credito/<int:credito_id>/desembolsar/', views.confirmar_desembolso_view, name='credito_desembolsar'),
    path('credito/<int:credito_id>/agregar-pago/', views.agregar_pago_manual_view, name='credito_agregar_pago'),
    path('pago/<int:pago_id>/comprobante/', views.comprobante_pago_manual_view, name='pago_comprobante'),
    path('pago/<int:pago_id>/comprobante/actualizar/', views.actualizar_comprobante_pago_manual_view, name='pago_comprobante_actualizar'),
    path('pago/<int:pago_id>/reconciliar-redondeo/', views.reconciliar_pago_manual_view, name='pago_reconciliar_redondeo'),
    path('credito/<int:credito_id>/saldar/', views.saldar_credito_formalmente_view, name='credito_saldar'),
    path('credito/<int:credito_id>/documentos/', views.descargar_documentos_view, name='credito_documentos'),
    path('credito/<int:credito_id>/documentacion/', views.documentacion_credito_view, name='credito_documentacion'),
    path('documento/preview/', views.documento_preview_view, name='documento_preview'),

    # Desarrollo (simulación)
]

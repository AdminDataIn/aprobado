# V2-07A | Candidato administrativo de consulta (no desplegado)

Base productiva comunicada: 5329f33e. Publicar primero, únicamente con autorización, el hotfix independiente d963a31de11835d1d1763995c56fe44d32e158eb. Esta rama es descendiente del hotfix; toma por lista de inclusión los módulos administrativos del acumulado 159167d8, no su historia de laboratorio.

## Contrato de activación

Sin APROBADO_ADMIN_CONSOLA_V2=1, ni /gestion/v2/ ni /gestion/api/v1/indicadores/ están en el URLconf. /gestion/ conserva la consola anterior. Con el opt-in las pantallas V2 son GET: resumen, catálogo, empresas/cartera, expediente, originación, reportes y Tesorería. Se conservan autenticación Django, siete permisos de consulta, exclusión de PerfilPagador y controles por módulo. Los enlaces a documentos conservan las vistas de acceso privado. Las operaciones de escritura continúan exclusivamente por las rutas centrales anteriores y con sus permisos, CSRF y contención. Los enlaces de Tesorería al detalle operativo redirigen por GET; no convierten el POST en una escritura.

No se publica la infraestructura de los puertos 19443–19445, configuración staging, directorio frontend-lab, seeds, adaptadores comerciales, transporte de firma de ensayo, endpoints de práctica, CSR, llaves, credenciales ni el expediente demo. No hay nueva tarea, comando de semilla ni proveedor. Se conservan las pruebas unitarias ordinarias y sus datos sintéticos, no mecanismos comerciales utilizables por la aplicación. Los simuladores de negocio preexistentes no son simuladores de demo y no se modifican.

## Artefacto y promoción futura

Fuente y lock en frontend-consola; build sin runtime Node en el VPS. Desde ese directorio: npm ci y npm run build. Verificar con python verificar_artefacto.py. Los seis archivos validados están en static/consola_v2/r1/assets; publicar exactamente esos bytes, bajo un prefijo inmutable; una versión posterior con bytes distintos requiere otro prefijo. No reconstruir en el VPS. Aplicar collectstatic en un destino aislado primero y comparar las huellas de los nombres sin hash que referencian las plantillas; conservar los estáticos de /gestion/. Sin migraciones.

07B requiere revisión del PM de ambos SHA, respaldo restaurable, ensayo de la configuración de destino, HTTPS del host administrativo y política de caché, elección de operadores que ya tengan permisos, ventana para el flag y postchecks autenticados de solo lectura. No se conceden permisos automáticamente. Ante regresión de la consola, apagar únicamente el opt-in y renovar los lectores afectados; seguir usando /gestion/. No revertir el bloqueo financiero del hotfix.

V2-02 conserva sus límites de cobertura y discrepancias históricas: estas pruebas no certifican saldos productivos. Sin cambios de esquema, políticas ni datos de Tesorería, disparadores BRE-B, SEC-01-MON, SME, Prestadores, V3 o retención. No se activan proveedores. No se resolvió ni se repitió TLS de demo. Hosting remoto y activación productiva no autorizados.

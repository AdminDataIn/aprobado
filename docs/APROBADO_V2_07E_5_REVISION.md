# V2-07E.5 | Revisión local

Base: 926d172972addac5b1c187e0148d745750778c60. Continúa E.4; no la sustituye en producción. Sin migraciones ni cambios de flags, escritores, políticas o activos r1–r5. Identificador reservado en el roadmap documental separado.

## Colocaciones y empresas

Corte solicitado: 05/12/2026. Lectura del PostgreSQL del VPS con transaction_read_only=on, SHA comprobado antes de consultar. Selector real: gestion_creditos/services/analitica_panel.py::seleccion('colocacion'), universo sin restricción de estado, TruncMonth en America/Bogota y SUM(monto_aprobado) por fecha_desembolso. No es dinero neto girado. Detalle extraído con el mismo universo e intervalo. No se consultaron comprobantes ni identidades.

Todas las referencias son CR-2026- con el sufijo de cinco dígitos indicado. Todos: Libranza (no Prestadores), empresa #4, fecha_solicitud de creación 30/03/2026, estado actual PAGADO. La fecha de la columna es a la vez la registrada como desembolso y la usada en el indicador. Coinciden **en los once registros** la marca exacta LEGACY_IMPORT_OBSERVATION del comando importar_creditos_especiales_libranza y el motivo estructural esperado en HistorialEstado. Esto acredita el origen en la importación controlada de cartera especial legacy; no valida por sí solo la fecha valor bancaria.

| Referencia | Fecha Bogotá | Aprobado COP |
|---|---|---:|
| 00017 | 03/04/2025 | 2.625.000 |
| 00013 | 11/08/2025 | 2.100.000 |
| 00014 | 11/08/2025 | 2.100.000 |
| 00015 | 11/08/2025 | 2.100.000 |
| 00016 | 11/08/2025 | 2.100.000 |
| 00011 | 12/08/2025 | 2.100.000 |
| 00012 | 12/08/2025 | 2.100.000 |
| 00010 | 13/08/2025 | 2.100.000 |
| 00009 | 07/09/2025 | 2.100.000 |
| 00018 | 10/09/2025 | 2.100.000 |
| 00019 | 14/09/2025 | 2.100.000 |

Abril: 1 / 2.625.000; agosto: 7 / 14.700.000; septiembre: 3 / 6.300.000. **11 / COP 23.625.000; diferencia con el PM: 0 créditos, COP 0.**

| Consulta sin filtros | Resultado | Inclusión |
|---|---:|---|
| Maestro Empresa | 33 | 33 convenios activos; no es el universo del ranking. |
| Directorio V2 | 29 empresas identificadas | Agrupa los créditos de cualquier estado por empresa del producto. Cuatro empresas del maestro no tienen crédito vinculado a esta agrupación. |
| Gerencial | 30 filas | Las 29 anteriores y un grupo sin empresa con 2 créditos EN_REVISION. El top 8 es solo una vista del universo. |
| Obligaciones por empresa | 27 grupos | Unión de empresas con cuotas o aplicaciones exitosas elegibles. #23 (4 créditos ANULADO), #33 (6 ANULADO) y el grupo sin empresa tienen cero cuotas y cero aplicaciones exitosas. No faltan empresas por paginación. |

Fuentes: cartera_v2.directory, reportes_v2.project('empresas'), dashboard_metrics.get_admin_obligaciones_context(vista=empresa), _obligaciones_por_empresa. Los estados y convenios son los observados al consultar; no se reconstruye un stock a partir de la fecha de alta. Se comprobaron además los 14 triggers habilitados, sin activar contención.

## Observaciones de revisión

Correspondencia por contenido, no por identificadores de marcadores. Las nueve primeras observaciones y las seis de la revisión E.4 tienen sus actas en APROBADO_V2_07E_REVISION.md y APROBADO_V2_07E_4_PUBLICACION.md. Evidencia histórica no se cuenta como prueba nueva.

| # | Observación | Tratamiento acumulativo |
|---:|---|---|
| 1 | Acciones del centro de atención | Conserva icono, texto y contador enlazados. |
| 2 | Accesos desalineados | Grupos visibles, sin expandir columnas sueltas. |
| 3 | Rótulo lateral redundante | Sigue retirado. |
| 4 | Estados sin jerarquía | Texto y tono semántico; el color no es la única señal. |
| 5 | Paginación de Cartera | Conserva tamaño, filtros, orden y retorno. Vigentes de entrada; Pagado y Todos explícitos. |
| 6 | Estados del catálogo | Conserva definiciones; reproducido no equivale a conciliado. |
| 7 | Indicadores | Conserva gráfica por clasificación; no suma unidades distintas. |
| 8 | Tabla financiera | Encabezados, unidades y corte explícito; sin dato no se convierte en cero. |
| 9 | Selectores y totales | Iconos y total filtrado en reportes aditivos, no en el catálogo. |
| 10 | Meses técnicos | Ejes abreviados, tooltip en español, marca parcial; intervalos de Bogotá. |
| 11 | Seis selectores | Misma ruta HTMX; solicitudes como área sin interpolación, estados como conteos, ranking horizontal. |
| 12 | Composición | Donut solo con partes acreditadas; en otro caso barras y diferencia contable explícita. |
| 13 | Reporte de obligaciones incompleto | Conserva enlace operativo y ocho KPI clásicos. |
| 14 | Detalle y totales empresariales | Universo completo antes de paginar; 27, 29 y 30 explicados arriba. |
| 15 | Identidad visual | V2.1; gráficas más altas, tabla en diálogo con teclado y retorno del foco. |

Adicionales E.5: acceso gráfico y tabular a la colocación del mes, conservando pagos históricos y producto; intervalos independientes en Cartera, exportación limitada a 2.500 referencias sin datos identificativos del titular; estados actuales y saldos al día de consulta. Directorio sin columna Pagadores (permiso y pestaña intactos). Filtros de originación junto a las etapas. Actas distinguen distribución revisada de asientos vinculados, con número de cuota del plan, importe y referencia comercial. Confirmar y revisar siguen separados.

## Paridad operativa

Prefijo V2 /gestion/v2/tesoreria/. Rutas en gestion_creditos/urls/consola_v2.py; adaptador views/tesoreria_v2.py::center. Consulta de recursos exige staff autorizado; la presencia del botón no otorga permisos.

| Acción visible | Ruta relativa / controlador | Gate y operación |
|---|---|---|
| Pago individual | individual/<credito>/; individual → agregar_pago_manual_view | add_historialpago, acceso al crédito, revisión firmada actor/crédito/plan y controles clásicos. |
| Abono parcial ordinario | Misma ruta, importe ordinario | Mismo escritor y contención; sin recálculo de plazo. |
| Recaudo agrupado | agrupado/<empresa>/; tesoreria.agrupado | es_operador: ID 1 activo, staff, superusuario, sin PerfilPagador. Revisión de soporte/distribución antes de confirmar acta. |
| BRE-B | breb/<reporte>/; resolver/ y decidir/ | admin_pagos_breb_view y sus dos controladores de decisión/conflicto conservan sus permisos específicos. Excepción nominal limitada a BRE-B; #7 no intervenido. |
| Actas y conciliaciones | actas/<acta>/; tesoreria.acta | Acta propia; preparar/aplicar en tesoreria_libranza. Huella de revisión, contención, idempotencia y bloqueo financiero del Core. |
| Cancelación anticipada | cancelaciones/<credito>/; tesoreria.cancelar | Titular financiero elegible de Libranza, ACTIVO o EN_MORA; operador, liquidación vigente y acta. |
| Excedentes | excedentes/ | Consulta de actas propias aplicadas con saldo libre/positivo. No habilita devolución. |
| Extraordinario a capital | Sin escritor V2 | Excluido en Libranza/Prestadores. En Emprendimiento, simulación clásica no acredita dinero ni autoriza confirmar desde titular. Sin nueva habilitación. |

Con operaciones apagadas el selector devuelve al clásico en las rutas ya previstas; BRE-B conserva consulta. No se alteran los controladores financieros. Servicios de referencia: tesoreria_libranza.preparar/aplicar, breb_contencion.admitir y registrar_pago_credito.

## Revisión local

Abrir http://127.0.0.1:19452/gestion/v2/ con revision-07e5. Solo loopback y PostgreSQL sintético. Usar el mecanismo privado del laboratorio: en PowerShell, `docker exec v207e5-v207e5-web-1 cat /tmp/clave-revision | Set-Clipboard`; no imprimir ni compartir la clave. Limpiar el portapapeles después.

Comparación de presentación: output/v207e4/resumen-final.png frente a output/v207e5/dashboard-1440.png, y output/v207e4/empresas.png frente al ranking E.5. Capturas sintéticas; E.5 añade grupos para ejercitar los ocho rótulos. No comparar importes entre fixtures como si fueran variación de cartera. No usar las capturas productivas del directorio E.4.

Sin publicación, consultas a proveedores o cambios financieros. Capital global no certificado. El estado máximo es revisión local por el PM.

## Archivos y verificación

- Datos y navegación: gestion_creditos/views/cartera_v2.py, consola_v2.py, tesoreria_v2.py, consola_acceso.py; services/indicadores_v1.py solo acepta un límite de flujo opcional, sin desplazar la observación del stock. No se modificó el cálculo de imputación ni los modelos.
- Presentación: templates/cartera_v2/{filters,directory,workspace}.html, consola_v2/summary.html, originacion_v2/center.html, reportes_v2/content.html y tesoreria_v2/acta.html. Gráficas/teclado: frontend-consola/src/console.js y refinement.css.
- Construcción: frontend-consola/build.mjs, verificar_artefacto.py, manifest-r6.json, .gitattributes y static/consola_v2/r6/assets/. Verificación independiente contra seis manifiestos: 6/6 en r1 y 7/7 en cada prefijo r2 a r6.
- Pruebas focales nuevas: gestion_creditos/tests/test_panel_e5.py; aserción de distribución comercial en test_tesoreria_v2.py. Regresión del caso E.4 de ocho KPI y totales, idempotencia clásico/V2, CSRF, permisos, cierres y revisión bancaria; sin escrituras productivas.
- Edge local: 1868, 1440, 1024 y 390 px, cambios sucesivos de los seis selectores, teclado, Escape, retorno del foco, cinco vistas sin desborde global y sin excepciones JS. Segunda página del diálogo, desglose a Cartera y las ocho etiquetas del canvas verificados. Scripts de revisión y PNG sintéticos: output/v207e5/. Los datos comerciales del VPS no alimentan el laboratorio.
- Limitaciones: los saldos son actuales. Un filtro de colocación reconstruye el universo por fecha registrada; no congela un libro mayor ante correcciones futuras. Una agrupación sin empresa no es una persona jurídica adicional. No se realizaron operaciones financieras reales. La aceptación visual y la autorización de publicación siguen a cargo del PM.

Resultado final: **39/39 PostgreSQL** (5 E.5, paridad E.4, Tesorería, Originación y caso focal de composición). Se incluye el caso de dos aplicaciones en una obligación antes de medianoche Bogotá frente a una fuera del intervalo: no duplica el crédito y mantiene el saldo de hoy. Django check sin incidencias, makemigrations --check --dry-run sin cambios, git diff --check limpio. Siete de siete recursos r6 servidos por HTTP local coinciden con el manifiesto. Edge: mes/acumulado conservado al alternar selectores. No se contabilizan como nuevas las homologaciones históricas.

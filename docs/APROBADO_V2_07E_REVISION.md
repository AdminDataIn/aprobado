# V2-07E | Revisión del PM

Candidato local derivado de `5f7853f1b04f5c4f213d3e5f376201a8150be804`. No es una publicación. Sin migraciones, cambios de política ni cambios en la confirmación del Core. El archivo estático r1 continúa disponible; r2 tiene manifiesto independiente y siete recursos.

## Recorrido de revisión

En el PC de Aprobado: http://127.0.0.1:19447/gestion/v2/. Cuenta exclusiva de ensayo: `revision-07e`. La clave aleatoria reside en el contenedor local, fuera de Git. En PowerShell, `docker exec v207e-web cat /tmp/clave-revision | Set-Clipboard` permite pegarla en el login sin imprimirla; limpiar el portapapeles después. No usar credenciales de producción. Django usa una base PostgreSQL sintética separada; web y base están en una red interna, detrás de un proxy limitado al loopback del PC.

Desde Resumen abrir Ver diferencias y Ver recaudo. En Recaudo por crédito, ordenar Total, cambiar tamaño, ir a la última página y cotejar el pie con el Excel. En Cartera, buscar «Alba Muestra» o un documento sintético de una fila visible; abrir la persona y revisar Documentación e Historial. En Indicadores, comparar el gráfico de conteos con los grupos y abrir una definición. En Originación y Tesorería revisar estados y controles sin confirmar operaciones. La decisión de aceptación corresponde al PM.

## Matriz de observaciones

| Observación del PM | Implementación y comprobación |
|---|---|
| 1. Alertas indistinguibles de texto | Acciones con icono Lucide, descripción, contador y flecha; destinos y permisos originales. |
| 2. Grupos desalineados al expandir | Tres grupos visibles con encabezados y enlaces, apilados en móvil. No hay expansión que desplace una sola columna. |
| 3. Bloque lateral redundante | Retirado en el layout común. Se conservan la marca, el usuario y la navegación por permisos. |
| 4. Estados grises | Badges con texto y color semántico; el estado no depende solo del color. |
| 5. Cartera sin tamaño seleccionable | 10/20/50/100, rango, total y navegación numerada, primera y última. Filtro y orden viajan con el paginador. |
| 6. «Reproducido» no se entiende | Clasificaciones con definición contextual. No se equiparan reproducción y conciliación. |
| 7. Indicadores sin gráfica | Gráfico de número de indicadores por clasificación, con desglose accesible. Mantiene los 17 indicadores; no suma COP con días. |
| 8. Tabla financiera sin jerarquía | Encabezados contrastados, importes tabulares y alineados, estado separado de importe y unidad; desconocido no se transforma en cero. |
| 9. Selectores sin iconos, falta de totales | Selectores con icono y selección activa. Totales del universo filtrado para Recaudo y Aplicaciones, antes de paginar. No se totaliza el catálogo. |
| KPI, movimiento y carga | Diferencia cuotas/cabecera y variaciones acreditadas visibles. Fuente y cobertura por control accesible. Comparación entre meses completos, período parcial marcado y donut condicionado al cuadre. Transición de Chart.js y estados de carga vinculados a consultas; movimiento reducido y cifras exactas sin interpolación. |
| Titular y expediente | Nombre de la persona según el detalle del Core, identificación solo con permiso; empresa y producto separados. Búsqueda privada con CSRF y referencia temporal limitada a la sesión. Cabecera con iniciales, crédito, saldo, cuotas y vencimiento; seis pestañas e historial real. |
| Documentación | Sin carga hasta solicitar la vista previa. Imagen en diálogo; PDF por apertura/descarga privada nativa. El PDF embebido no se acredita. Se conservan los permisos por objeto y las cabeceras privadas del servidor. |
| Tesorería y Originación | Formularios, importes, estados, navegación y listas con componentes compartidos. No se fusionan revisión y confirmación, ni se reintentan POST financieros. |

## Cobertura y límites

Cartera conserva inicialmente todos los estados: priorizar automáticamente solo los activos ocultaría cerrados en una consulta sin filtros. Estado del crédito y vencimiento de cuotas se muestran por separado. Stock y flujo conservan las definiciones del Core. La búsqueda por persona no amplía permisos de exportación; el Excel corresponde al filtro propio del reporte. Las proyecciones de reportes mantienen el límite existente de 2.500 filas; si se supera, se pide refinar, no se presenta un total truncado.

Paginación y orden de Cartera, Empresas, Originación y listas de Tesorería se aplican en servidor antes de seleccionar página. Recaudo y Aplicaciones ordenan la proyección completa ya acotada de la que se genera Excel; el enlace de detalle conserva su fila de origen. Los demás reportes conservan su orden financiero nativo. El catálogo usa categorías fijas; no pagina sus 17 definiciones.

Evidencias fuera del candidato: carpeta `output/v207e-local` del espacio de trabajo. Las capturas «antes» corresponden al SHA base sobre los mismos datos sintéticos; las de revisión cubren escritorio (1440), tablet (768) y móvil (390), además del expediente, tema oscuro, documentos y consulta HTMX en curso. No son capturas productivas. La prueba de carga retuvo una respuesta en el navegador de ensayo, no en el código de la consola.

## Validación focal

- PostgreSQL aislado: 72/72 pruebas en una sola ejecución de refinamiento, documentos privados, Originación, Tesorería y segregación de abonos. Incluye búsqueda de documento autorizada/no autorizada, búsqueda por persona y empresa, aislamiento de selecciones entre sesiones, totales vs. Excel con y sin filtro de crédito, paginación, orden y crecimiento de consultas. Ningún test financiero contra producción.
- Django check sin incidencias; makemigrations --check --dry-run sin cambios. Se constataron los 14 triggers breb_fence en la base sintética.
- Edge: 24 cargas del candidato (8 vistas por 3 anchos), más 3 capturas comparativas de base. Sin errores JavaScript ni desbordamiento horizontal del documento en esa muestra. Comprobación adicional del expediente, un PNG y un PDF ficticios y un filtro HTMX antes/después de su respuesta.
- Integridad estática: 6/6 recursos r1 y 7/7 r2. El verificador acepta `--version r2`. La clave de la cuenta de revisión, el material sintético y los procesos de ensayo no forman parte del candidato.

## Medición local

Misma base sintética (24 créditos), mismo equipo, cliente Django autenticado. Mediana de tres lecturas después del calentamiento; no es una prueba de capacidad ni un SLA.

| Vista | Consultas antes / después | Milisegundos antes / después |
|---|---:|---:|
| Resumen | 19 / 19 | 44 / 38 |
| Cartera | 22 / 22 | 44 / 57 |
| Recaudo por crédito | 11 / 11 | 19 / 18 |

Cartera muestra más datos por fila sin incrementar el número de consultas en esta muestra. El ensayo de crecimiento compara 10 con hasta 100 filas por página (12 créditos disponibles en ese test), no acredita latencia con una cartera productiva. Los tiempos de navegador por ruta están en `browser.json`. El expediente y los documentos no se incorporan al repositorio.

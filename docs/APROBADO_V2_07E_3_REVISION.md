# V2-07E.3 | Revisión funcional local

Base E.2: 5fdde7253fa8695c0b097d8472c12cdc87cec230. Referencia visual: 89265d7a. No es autorización para publicar.
Consola sintética: http://127.0.0.1:19450/gestion/v2/ . Usuario: revision-07e3. Copiar sin imprimir la clave:
`docker exec v207e3-v207e3-web-1 cat /tmp/clave-revision | Set-Clipboard`. PostgreSQL y web en red interna; el proxy solo escucha en loopback. No utilizar credenciales productivas.

## Revisión del PM

1. En Resumen, alternar rápidamente entre dos series y volver a Recaudo. Seleccionar una barra; comprobar mes, importes y acumulado. La leyenda cambia la visibilidad, no la base del total.
2. Cambiar a Colocación y comprobar que el mes del recaudo no cambia. Colocación es monto aprobado con fecha de desembolso registrada, no transferencia neta. Probar Atrás y cambiar tema. En móvil el selector temporal no depende del puntero.
3. Revisar Capital informado y su cobertura, los filtros del directorio de empresas y su pie. Reportes financieros conserva el informe operativo con sus tres perspectivas y exportaciones, distinto del listado de cuotas del informe contable.
4. En Usuarios, buscar `muestra-pagador` o `muestra-ejecutivo`. Las cuentas del ensayo están nominadas únicamente en este laboratorio. La ficha permite restablecer una clave, suspender y reactivar con una clave nueva. El rol institucional no se infiere de una etiqueta ni del nombre de usuario.

## Observaciones por contenido (no son IDs originales)

| Revisión anterior | Resultado |
|---|---|
| Administración propia de usuarios y restricciones | Directorio, ficha, alta inactiva, cambios auditados; restricciones manuales E.2 sin cambios. Altas de perfil empresarial reutilizan su administración existente. |
| Capital total | Parcial: todo el informado se muestra, solo el saldo respaldado se acredita. Ver matriz. |
| Leyendas circulares y gráficas modernas | Cuatro componentes en Chart.js 4.4.8; ejes separados en colocación. |
| Espaciado del paginador / iconos de etapas | Componentes E.2 preservados, sin afirmar otra revisión visual exhaustiva de originación. |
| Obligaciones por gestionar | En Reportes financieros; detalle, empresa, ejecutivo y Excel. |
| Retirar segunda gráfica de cobertura | Conservada una sola en Catálogo. |
| Iconos informativos / ayudas sin desplazar | Ayuda flotante heredada también en KPI, foco, toque, Escape. |
| Lenguaje y fechas | Saldos observados, aplicación en Bogotá, no fecha valor. |
| Selector activo / sin subrayado | Contraste y borde de selección, enlace contextual diferenciado. |
| Navegación redundante | Retiradas la botonera superior duplicada y la acción aislada de Cartera. |
| Selector de gráficas | Seis destinos, último GET prevalece, navegación directa y retorno. |

| Nueva revisión | Resolución o límite |
|---|---|
| 1. Congelación | En E.2, una respuesta deliberadamente tardía de empresas sustituía estados. En E.3 HTMX cancela la lectura obsoleta. Montaje tras asentamiento y animación de cuadro, destrucción al retirar canvas, historia privada sin caché con recarga completa. El defecto reproducido no explica necesariamente cada observación previa. |
| 2. Analítica clásica | Sumas desde DetalleContablePago por fecha_aplicacion y zona Bogotá, no desde el navegador. Separación de cantidad y COP. |
| 3. Composición | Selector mensual/acumulado independiente; meses sin observaciones no se completan con cero. Si hay descuadre por asiento, valores y diferencia sin porcentajes, aunque las diferencias neteen a cero. |
| 4. KPI | Importes, 4 tarjetas, acción contextual, fuente flotante y advertencia de cobertura visible. Vigentes dentro del indicador de capital. |
| 5. Capital | Parcial. Cabecera y conciliado se calculan y muestran por separado. |
| 6. Empresas | Totales de todos los grupos filtrados antes de paginar. Grupos sin empresa se incluyen en importes, no como empresa. Si falta una fuente no se promociona suma parcial a total. Prueba 12 empresas, 2 páginas, filtro y cuadre con reporte de recaudo. |
| 7. Navegación | Menú lateral y selectores propios, sin eliminar los informes ni las exportaciones. |
| 8. Cuentas | Escrituras apagadas por defecto. Auditoría con LogEntry, permisos específicos, objetivo nominal independiente del operador; sin contraseñas universales ni concesiones generales. |
| 9. Consolidación | Matriz anterior por contenido; no se recibió exportación de IDs originales. |
| 10. Derechos de geometría | No acreditados para esta copia; excluida de git archive. Alternativa y límites abajo. |

## Capital, sin extrapolación productiva

| Producto | Vigentes | Informado COP | Acreditado COP | Diferencia comparable | Cobertura | Explicación |
|---|---:|---:|---:|---|---:|---|
| Libranza | 25 | 5.000.000 | 200.000 | 0 solo para el crédito acreditado | 1/25 | 24 planes tienen una de dos cuotas pactadas; 100.000 de capital en plan contra 200.000 de capital inicial por obligación. Además la carga de asientos sintéticos no actualizó monto_pagado de esas cuotas. |
| Prestadores, Emprendimiento, Adelanto de nómina | 0 cada uno | Sin población | No aplica | No aplica | 0/0 | El laboratorio no acredita comportamiento de su cartera real. |
| Total | 25 | 5.000.000 | 200.000 parciales | No determinada a nivel global | 1/25 | No interpretar 4.800.000 como faltante financiero. |

Para todas las líneas, la métrica informada observa Credito.capital_pendiente de ACTIVO/EN_MORA. Credito.capital_financiado suma aprobado, comisión e IVA: es capital inicial, no saldo ni neto girado. Prestadores se distingue dentro de Libranza por su detalle. Para Libranza sin cambio de plan, el puente usa plan completo, origen documentado y preliquidar: pagos exitosos, asientos, cuotas y capital deben concordar. Capital aplicado no equivale en general a capital principal aplicado.
Para reemplazos por abono extraordinario se acepta también un caso demostrable: único pago desde originación, vínculo y capital anterior acreditados, componentes conciliados, plan_nuevo coincidente con las cuotas vigentes, sin aplicaciones posteriores y saldo coincidente con el servicio central. No sumar capital anterior y nuevo. Reestructuraciones sucesivas o sin traza, extinciones no reconstruibles y otros productos no homologados siguen sin certificarse. Cancelaciones pagadas no son capital vigente; una cuota extinguida no acredita un recaudo. No hubo cambios de fórmula ni reconstrucción de históricos.
Contraste opcional, solo con autorización independiente: resumen de vigentes por línea y detalle Prestadores, conteos con/sin cabecera, suma de cabeceras conocidas y distribución de causas del puente en una restauración aislada; sin nombres ni identificadores en la salida. No se consultó producción.

## Cuentas y migración

`usuarios.0008_suspensionacceso`: tabla vacía sin backfill. Un alta aún no activada no equivale a una suspensión. Al suspender, el hash anterior deja de servir para sesiones y tokens anteriores se invalidan; los flujos clásicos de activación/recuperación comprueban la suspensión antes de aceptar una nueva contraseña. Reactivar exige una clave validada; no se recupera el hash antiguo.
`APROBADO_ADMIN_CONSOLA_V2_CUENTAS` apagado por defecto e independiente del flag financiero. Lista nominal de objetivos en `APROBADO_ADMIN_CONSOLA_V2_CUENTAS_NOMINALES`. Sin esta lista no hay mantenimiento de claves para cuentas existentes. Para delegar una lectura funcional se requiere, además, la pareja ID:permiso en `APROBADO_ADMIN_CONSOLA_V2_DELEGACIONES`, facultad de gestionar permisos y posesión del propio permiso. No se delegan escrituras financieras, grupos, permisos arbitrarios, superusuario ni cuentas sin perfil funcional acreditado. Las cuentas híbridas o privilegiadas no se habilitan por inferencia. La creación V2 no adjudica perfiles; la asignación institucional de ejecutivo o pagador usa los flujos técnicos existentes con sus permisos originales. Los enlaces no otorgan esos permisos.
El visor solo habilita las acciones sobre dos cuentas sintéticas. La cuenta de revisión no es un ejemplo de nivel de acceso por defecto. No se enviaron comunicaciones.

## Evidencias y alcance de redistribución

Evidencias locales sin datos reales: `output/v207e3/reproduccion-r3.json`, `graficas-r4.json`, imágenes consecutivas de las seis selecciones, `resumen-final.png`, `interacciones-r4.json`, `lectura.sql`. Pixel checks: dimensiones lógicas frente a backing store y estabilidad del área coloreada después del tiempo de animación, no solo consola sin errores. No representan una prueba de Android físico ni carga en el VPS.
Artefactos inmutables r4: `frontend-consola/manifest-r4.json`; comprobar con `python frontend-consola/verificar_artefacto.py --version r4`. Los assets r1-r3 se conservan.

`static/maps/colombia.geo.json`: SHA-256 1ab4d3b4d5687c1ce551a0429ed0c8c0b151bb3390e353e2ee015980ff9409c5. Los centroides DANE no licencian este contorno. La copia permanece local; export-ignore la omite en archivos Git. Un paquete construido con collectstatic/copia directa **no** respeta export-ignore: excluir también ese recurso al empaquetar y verificar su ausencia antes de entrega. El selector y tabla territorial funcionan sin la geometría. Alternativa: obtener límites Admin-1 de Natural Earth de su distribución oficial, documentar versión y huella y contrastar la correspondencia departamental antes de sustituirlos. Los [términos de Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/) cubren sus propios datos, no demuestran procedencia de esta copia.

## Acta de homologación

- PostgreSQL: una corrida conjunta, 62/62 (panel E.3, panel y restricciones E.2, refinamiento, indicadores v1 y usuarios). Sin sumar las corridas de desarrollo.
- Edge: 12/12 renders completos y estables de las seis series en dos tamaños/modos de movimiento; carrera con respuesta tardía superada. 10/10 interacciones complementarias, incluida ficha del pagador nominal. Evidencia en el directorio local indicado, fuera del release.
- Django check sin incidencias. Detección de cambios de modelo limpia respecto de la migración incluida. 7/7 huellas r4. No hay modificaciones en r1, r2 ni r3.
- Base del visor: 14/14 triggers breb_fence activos; 24 pagos y 24 asientos, COP 285.600 nominales y aplicados. Pruebas de escritura solo contra la base de tests. Sin operaciones financieras ni lectura productiva.
- Estado del ticket: PARCIAL, disponible para revisión del PM. No se certifica el saldo recuperable global productivo ni se licencia el contorno anterior. No se recomienda publicar automáticamente este candidato.

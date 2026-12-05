# V2-07E.2 | Revisión local de la consola

Base local: 89265d7afa5b77088c2ed42edca8ff59347cbba3. No hubo cambios en producción.
Abrir http://127.0.0.1:19449/gestion/v2/ en el PC del laboratorio. Usuario: revision-07e2.
Copiar la clave temporal sin imprimirla: `docker exec v207e2-v207e2-web-1 cat /tmp/clave-revision | Set-Clipboard`.
No compartir el portapapeles. El proxy escucha solo en loopback; PostgreSQL y Django están en una red interna sin proveedores.
Las etiquetas, los casos y los importes de revisión son sintéticos; no constituyen instrucciones de operación.

## Matriz funcional

La numeración de esta tabla es de seguimiento local. No se recibió un export independiente de las 14 marcas de la segunda revisión. No se atribuye a cada fila un ID de anotación original.

| Observación | Resultado comprobable |
|---|---|
| 1. Capital protagonista | Primera tarjeta: saldo **financiado** conciliado con el plan, cobertura, exclusiones y cabecera por separado. Ensayo: COP 200.000 sobre 1 de 25 créditos abiertos; no es un total global certificado. |
| 2. Saldos y vigencia | Saldo total según cuotas, vencimiento, recaudo y cantidad vigente. Se mantienen cuotas, cabecera y diferencia en conciliación. No se reconstruye el stock en cortes pasados. |
| 3. Selector de análisis | Seis series; respeta selección de producto, período y alcance de originación. Colocación = aprobado con fecha de desembolso registrada; cantidad en eje separado. Los meses sin observación no son cero. |
| 4. Composición y concentración | Donut únicamente si se verifica el cuadre; total central, leyenda y desglose. Para empresas, hasta ocho saldos conocidos. Sin saldos o solo ceros, mensaje en el informe, sin lienzo vacío; la tabla conserva los valores. No se pudo atribuir la captura productiva a una causa única. |
| 5. Movimiento | Entrada 300 ms, inicio 1.020 ms, actualización 520 ms; sin animar cifras. Gráficas destruidas antes de sustituir el contenido. Edge: navegación HTMX y regreso, 30 estados de píxeles frente a 1 en movimiento reducido. |
| 6. Paginación y etapas | Espaciado interior del paginador común, etapas con icono, cantidad, selección y foco. |
| 7. Indicadores | Una gráfica metodológica, conteos accesibles sin segundo medidor. Ayudas flotantes de texto con iconos Lucide y cierre por Escape. No cambia la altura de la fila. |
| 8. Reportes | Selectores con iconos y estado activo. Retirada la navegación inferior que repetía el menú; se conservan filtros, exportación y acciones de detalle. |
| 9. Lenguaje financiero | Se diferencia saldo observado hoy de movimientos por fecha de aplicación y de fecha valor bancaria. Reproducir un valor no lo concilia. |
| 10. Expediente | Cabecera compartida y enlaces entre originación y cartera cuando hay relación y permiso. En Prestadores se utiliza el gate completado. No se enlaza por coincidencia de cédula, nombre o empresa. |
| 11. Obligaciones | Detalle de la siguiente cuota gestionable; consolidado de empresa por período; agrupación de ese consolidado por asesor comercial, con grupo sin asignar. No se suman titulares únicos entre empresas. Filtros, orden, paginación, detalle y Excel administrativo del universo filtrado. |
| 12. Territorio | Mapa local de departamentos con focos agrupados por municipio, selector, nombres de empresas y tabla ordenada. El punto describe la empresa, nunca el domicilio del titular. En el ensayo, Medellín, Villavicencio y Cali. |
| 13. Usuarios | Búsqueda, estados, grupos, permisos efectivos y eventos de Admin según permisos separados. No se ofrecen alta general, bloqueo, cambios de rol, restablecimiento por terceros ni suplantación por escritura directa. No se acreditó un servicio general con salvaguardas para esas operaciones; quedan fuera del gate. |
| 14. Restricciones | Consulta y trazabilidad; creación y levantamiento por los servicios APROBADO-04. El gate APROBADO_ADMIN_CONSOLA_V2_RESTRICCIONES está apagado por defecto, incluso con operaciones financieras habilitadas. Ensayo de ciclo completo en PostgreSQL, no en el visor ni producción. |

## Capital y paridad

`gestion_creditos/services/indicadores_v1.py`: el puente por obligación y la agrupación usan la misma condición y la misma preliquidación. Solo se añade un saldo por obligación abierta con plan congruente, sin reestructuración y con conciliación de pagos y asientos aceptada por el Core. Si ninguno califica, se muestra «No disponible». Los créditos cerrados no están en el denominador; otros productos abiertos y planes que no pasan forman parte de las exclusiones. Los cortes anteriores sin instantánea no presentan el saldo actual.

Hasta 40 créditos vigentes se consulta en la carga inicial. Para universos mayores se calcula expresamente bajo lectura consistente, sin muestreo; el límite de carga inicial no es una regla de crédito. No se certifica capacidad ni tiempo de respuesta a escala productiva.

Solicitado = petición del cliente; aprobado = importe autorizado; neto girado = transferencia bancaria acreditada. Capital financiado corresponde al principal inicial según el Core; la cabecera es un dato operativo, no una prueba independiente. El capital insoluto no incluye interés futuro. El vencimiento mostrado es residuo de cuotas vencidas, **no** capital vencido segregado. No se modificaron políticas ni se ajustaron diferencias.

`dashboard_metrics.get_admin_obligaciones_context` sigue siendo la fuente del reporte clásico. Las aplicaciones y las cuotas se agrupan por separado. El ejecutivo agrupa la relación comercial de la empresa; no se crean ni cambian atribuciones, permisos o comisiones. El detalle de la siguiente cuota no se suma como equivalente a toda la obligación del período. El Excel está limitado a 2.500 filas; para más registros pide reducir la selección, sin entregar un total truncado.

## Motor y evidencia

La consola original invoca Chart.js desde una URL sin versión en `templates/gestion_creditos/admin_dashboard.html`. No se puede reconstruir su versión histórica exacta desde ese template. R3 conserva Chart.js 4.4.8 (MIT), empaquetado localmente. El laboratorio comparó dos configuraciones de Chart.js 4.4.8 y Apache ECharts 5.6.0 (Apache-2.0) sobre los mismos datos de barras/línea y donut. ECharts no forma parte del paquete ni de sus dependencias.

| Banco en Edge | JS completo gzip | Medida central de creación síncrona sin animación |
|---|---:|---:|
| Chart.js, configuración compacta | 70.019 bytes | 6,6 ms |
| Chart.js, aproximación controlada a la configuración clásica | 70.019 bytes | 9,1 ms |
| ECharts completo | 336.173 bytes | 7,6 ms |

No son tamaños mínimos teóricos ni tiempos de carga en el VPS. El banco mide construcción, no latencia de red ni entrega del primer fotograma. En este alcance el motor existente cubre ejes separados, leyendas, donut y actualización HTMX; cambiarlo no justifica otra dependencia. Desgloses HTML, navegación por teclado y selección accesible complementan el canvas.

La geometría se reutiliza de `static/maps/colombia.geo.json`, presente desde 07408b7d; los centroides de DANE/DIVIPOLA proceden de MGN 2024, extracción 25/08/2026, EPSG:4326. **Pendiente documental:** no se encontró licencia explícita adjunta a la copia del contorno departamental. La procedencia del catálogo de centroides no suple la licencia de esa copia. No se incorporó otra cartografía ni un geocodificador.

## Verificación y alcance

- PostgreSQL aislado: 36 pruebas conjuntas y una focal adicional sobre la representación de empresas sin saldos o en cero. Incluye paridad de fuentes, Excel, permisos y CSRF, restricciones auditadas, tesorería, concurrencia y documentación privada.
- Edge: 25 comprobaciones sobre navegación local, consultas, capital, mapa, catálogo, exportación y móvil/tablet; sin errores JavaScript observados. Movimiento comprobado adicionalmente mediante lectura de píxeles. No es una homologación de todos los navegadores ni de producción.
- Django check y detección de migraciones: sin incidencias, sin migraciones nuevas. PostgreSQL de revisión: 14 triggers breb_fence activos y un trigger aparte de inmutabilidad del acta.
- r1 6/6, r2 7/7 y r3 7/7. Huellas exactas nuevas: `frontend-consola/manifest-r3.json`.
- Evidencia privada fuera del release: `output/v207e2/` (comparacion.json, navegacion-final.json, motion.json, revision-*.png, oscuro.png, transicion-inicial.png y transicion-final.png). Comparación previa: `output/v207e-local/despues-1440-0.png`.
- No hay publicación autorizada. Quedan pendientes el cotejo de las marcas originales y la acreditación de derechos del contorno para redistribución comercial. Los cambios sensibles de cuentas sin procedimiento seguro siguen excluidos.

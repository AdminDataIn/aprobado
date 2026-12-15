# E.5 · revisión del PM del 14/12/2026 · R9 local

Base R8 DONE_PROD 322ebad5312fb5118dff4859dda7360194c47aa7. No cambia su acta.
Candidato y resultado de revisión separados en el roadmap. No es autorización de publicación.
Referencias: contrato E.5, acta COMPOSICION_R8, 00/01/02/03 y tres vistas de 04_REFERENCIA_COMPOSICION del paquete del PM.
En el laboratorio local output/e5-revision-1412: comparacion.html, MATRIZ.md, control.txt, interaccion.txt y comprobaciones de Edge; no distribuir credenciales ni perfiles.

## Contrato de detalle · 11 y 16

En gestion_creditos/services/reportes_v2.py DETAILS identifica proyección y columna. Alcance:
universo de indicadores restringido por producto, empresa y crédito. El detalle de saldos requiere la
observación actual de Bogotá, no reconstruye saldos pasados. Los movimientos usan el intervalo del
filtro, fin exclusivo del día siguiente. Cortes históricos sin detalle actual no se convierten en ceros.
La revisión firmada vincula filas, participantes, filtros y usuario; si cambia, pedir nueva vista (409).
Máximo 2.500 filas antes de paginar: acotar ante exceso. Excel incluye Control. Sin cambios de fórmulas.

| Indicador | Identidad, fuente y columna | Fecha / predicado |
|---|---|---|
| Saldo registrado / capital informado | Credito.pk, saldo_pendiente / capital_pendiente, COP | Observación, estados de cartera. No certifica principal. |
| Saldo de cuotas | CuotaAmortizacion.pk y crédito, residuo COP | Impagas de cartera con residual positivo, incluso futuras. |
| Cuotas vencidas | Misma unidad e IDs | Anterior estricto al día observado, no incluye hoy. |
| Mora operativa | Mismos IDs y COP | Conforme al control de Libranza y cálculo central; rechazar detalle si difiere. |
| Mayor antigüedad | Mismas cuotas, días | Máximo de vencidas, no suma. |
| Pagos registrados | HistorialPago.pk, monto COP | EXITOSO, fecha_pago de registro. |
| Aprobado con desembolso fechado | Credito.pk, monto_aprobado COP | fecha_desembolso; no es neto girado. |
| Aplicado, principal, intereses, comisión, IVA y residual | DetalleContablePago.pk, pago y crédito; total, cuatro componentes y diferencia COP | fecha_aplicacion; el residual de la serie no equivale al número de apuntes descuadrados. |

Centro de atención: cohorte sin_cuadre aplica el mismo predicado que el conteo, incluso cuando dos discrepancias internas se anulan. No usar la diferencia neta como filtro. Origen: vistas reportes_v2, plantilla consola_v2/summary, servicio indicadores_v1.

## Otros contratos

- 03–05: Originación ordena sobre UNION ALL por etiqueta visible de estado (colación PostgreSQL) o registro, desempata por producto e ID antes de paginar. Sin prioridad nueva. Nombre de la página por relación del producto, sin añadir correo, contacto ni exportador.
- 06–10: expediente y BRE-B leen transiciones, estado contractual, vencidas y asientos por pago, crédito y cuota; no imputan. Identidad visible sujeta a los controles de acceso existentes.
- V: el sufijo de un comprobante no demuestra contenido. Tras autorizar la misma ruta privada, limitar formato por bytes, índice PDF o decodificación raster. Fallback de descarga sin previsualización ante incertidumbre. No equivale a validación de un PDF bancario. En el cliente un GET privado sin redirecciones, liberación de object URL al cerrar. Sin backfill.
- L: static/animations/loading.json (10de33f45), capas y tiempos reutilizados sin ejecutar expresiones. El shell de consola es independiente de base/loader_global; el estado busy-panel anterior se limitaba a una parte del ciclo. No hay evidencia suficiente para afirmar que la consola ya mostrase idéntica animación ni para atribuir la incidencia a caché. HTMX 2.0.8: beforeSend, cierre por XHR y loadend, navegación y pageshow. Movimiento reducido.
- 01–02/12–16: composición, estados, controles y paleta en refinement.css y console.js. Sin nuevas dependencias. 390/413 es participación de pagos por cohorte, no progreso de carga.

## Publicación futura solo con autorización expresa del SHA

1. Revalidar HEAD en VPS y remoto, diff acumulado y relación fast-forward. Si difieren, detener. Verificar respaldo vigente y restauración aislada, plan vacío, espacio, permisos y operaciones en vuelo.
2. Aplicar procedimiento de APROBADO_V2_07E_5_COMPOSICION_R8.md solo con el SHA autorizado y el prefijo r9. Verificar las siete huellas de frontend-consola/manifest-r9.json con verificar_artefacto.py --version r9. Instalar solo esos siete recursos del candidato y comprobar por HTTPS antes del cambio. No borrar r1–r8 ni mapa; no recompilar en VPS.
3. Sin migraciones. Validar Django y web alterna, flags efectivos 1/1/0/0 en master y workers, cambiar upstream validado, drenar y renovar pool canónico. Conservar clásica, callbacks, Celery y Beat. Sin pruebas de escritura productivas.
4. Lectura autenticada: visor autorizado y respuesta privada tras proxy, ambos detalles y Excel, BRE-B, temas, modales, HTMX, 14 triggers e integridad. Verificar errores y sesiones. No abrir escrituras de cuentas o restricciones.
5. Ante fallo detener, volver al pool R8 conocido y sus assets intactos, drenar R9, revalidar flags, rutas y huellas. Conservar evidencia, conciliar lo admitido antes de reintentos; no restaurar BD ni forzar ramas ni reactivar escritores vulnerables. Si se afecta el Core, protocolo institucional de contención selectiva.

# APROBADO-V2-07D | Operaciones administrativas

Base: `008cee24c6300461105eafc793ebf0ce51c28248`. Entrega local, sin migraciones ni cambios de políticas. Mantener el destino de `/gestion/`. No hay dependencia de semillas, URLconf de práctica o proveedores simulados en el código de publicación.

## Decisión y paridad

| Recorrido | V2 con operaciones | Autoridad y efecto |
|---|---|---|
| Pago individual, incluida una fracción de cuota | Tesorería > Pago individual; también desde el expediente | Revisión sin recaudo. La confirmación firmada vincula operador, crédito, importe, método, referencia y estado del plan. Revalida bajo bloqueo. La clave y el comprobante pasan al controlador clásico; el Core imputa y contabiliza una sola vez. |
| Agrupado y cancelación anticipada | Tesorería, empresa y expediente según producto | El operador de Tesorería prepara un acta persistente, no un pago. Fecha valor, soporte nuevo o anterior, pagos vinculados y distribución se revalidan antes de aplicar. Cancelar anticipadamente excluye intereses futuros según el servicio. Sin devolución automática. |
| Actas y excedentes | Tesorería > Conciliaciones / Excedentes | Acta propia, comprobante privado y asientos. El sobrante proyectado no es un remanente aplicado. |
| BRE-B | Bandeja, comprobante, aprobación/rechazo, resolución y cierre sin aplicación | Reutiliza los controladores clásicos. Resolver no recauda; cierre sin aplicación no crea pago. Excepción nominal y consumo único solo en el servicio BRE-B. |
| Originación Libranza | Expediente, documentos, seguimiento de firma, anulación por error y confirmación de desembolso | El pagador conserva su decisión por niveles. Anulación y desembolso tienen estado, actor y guardas centrales; la propia solicitud no puede autorizarse aquí. |
| Originación Prestadores | Seguimiento y decisión interna de oferta con permisos existentes | No abre firma comercial, consulta externa, piloto V3, activación o desembolso. |
| Extraordinario a capital / reducción de plazo | **Excluido por decisión del PM para Libranza y Prestadores** | No se ofrece proyección, confirmación ni instrucción al titular. El flujo existente de Emprendimiento permanece sin cambios. No reinterpretar un abono parcial como una restructuración. |
| Procedimientos especializados | Permanecen en sus rutas autorizadas | Gestión detallada de obligaciones y redondeos, mantenimiento de restricciones de empresa y consulta histórica de reestructuraciones: no duplicar mantenimiento ni crear un escritor de planes. Las operaciones externas de firma siguen en el flujo de su producto. |

## Revisión del candidato

Los dos flags requieren el literal `1`. Con el maestro apagado las rutas V2 no se montan. Maestro encendido y operaciones apagadas: consulta, enlaces al clásico y rechazo de POST. Con ambos encendidos: permisos propios de cada flujo, CSRF, exclusión de pagadores y controles centrales. No conceder permisos por habilitar un flag.

Regresiones focales: pruebas de Tesorería y Originación V2, topología 07A, abonos del Core, contención, acta agrupada, cancelación, anulación frente a desembolso, protección de saldado y cierre BRE-B. En PostgreSQL aislado se confrontan ambas interfaces con la misma referencia y se comprueban pago y asiento. Se comprueban cambios de una cuota posterior, rollback, exclusión del extraordinario y los 14 triggers. Evidencia sintética; no representa operaciones de clientes ni postchecks productivos.

El manifiesto vigente es `frontend-consola/manifest.json`; se conservan los seis archivos de `static/consola_v2/r1/assets/`. Verificar con `python frontend-consola/verificar_artefacto.py`. No se genera r2.

## Ventana futura (no ejecutada)

1. Requerir autorización para el SHA exacto. Revalidar base, ascendencia, diff, checkout, hashes r1, permisos efectivos y plan vacío de migraciones. Verificar respaldo protegido y restauración en aislamiento.
2. Publicar únicamente mediante fast-forward. Mantener `APROBADO_ADMIN_CONSOLA_V2=1` y `APROBADO_ADMIN_CONSOLA_V2_OPERACIONES=0`. Mantener rutas y escritura clásica. Sin migraciones, reconstrucción de estáticos, renovación de Beat ni de workers ajenos.
3. Verificar el nuevo proceso web fuera del upstream antes de conmutar, siguiendo 07C. Drenar los procesos anteriores y confirmar que no quedan escritores antiguos. Verificar Django, lectura autenticada, ausencia de rutas de decisión y POST V2 rechazados. Sin operaciones financieras reales de prueba.
4. Solo bajo autorización independiente, habilitar el segundo flag, renovar todos los procesos web y comprobar su entorno efectivo. Conciliar operaciones en vuelo y actas antes de alternar operadores entre interfaces. Mantener las protecciones del Core, los 14 triggers y los gates de los productos.
5. Ante incidencia, impedir nuevos POST V2 desactivando operaciones en todos los procesos, drenar peticiones admitidas y reconciliar referencia, acta, pago y asientos antes de cualquier reintento. Conservar consulta y procedimientos clásicos seguros. Si el fallo afecta también al escritor central, aplicar el protocolo institucional de contención selectiva. No revertir asientos, purgar tareas ni volver a código vulnerable.

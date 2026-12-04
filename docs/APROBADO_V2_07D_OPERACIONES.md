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

## Salvedad clásica: segregación del abono del titular

Base `d57ae5e5`. Las dos rutas de `usuarios/urls_emprendimiento.py` resolvían el crédito
por ID y titular, no por línea. El Core genérico no establece el producto del canal.
Se contrastó ese selector con créditos sintéticos en PostgreSQL: admitía tanto Libranza
como Prestadores del mismo titular. No se ejecutó el escritor vulnerable ni se atribuye
una operación histórica al defecto.

Análisis y confirmación ahora exigen Emprendimiento y titular; no hay excepción para
staff, pagador ni operador BRE-B. La revisión en sesión caduca a los 15 minutos y
vincula titular, crédito, línea, modalidad, importe y referencia. Antes de aplicar
se relee y bloquea el crédito dentro de la misma transacción. El formulario anterior
al recambio deberá repetir el análisis si aún no inició el pago. Un intento ya
admitido se concilia por referencia, importe e ID de transacción: no volver a enviarlo.

El botón público de capital continúa por Wompi. En ese canal, una revisión no es
un recaudo: el resultado debe corresponder al intento del titular. La confirmación
clásica directa, distinta del botón, conserva para Emprendimiento su comportamiento
previo de registro por el Core; la revisión por sí sola no acredita un ingreso
bancario. No se habilita esa vía para otros productos ni se presenta como operación V2.

**Una sola ventana posterior, con dos puntos de decisión.** Ejecutar los pasos 1–3
anteriores con el SHA final autorizado, flags 1/0 y las seis huellas r1. Comprobar
que no quedan procesos web anteriores, que la consola clásica responde y que los
14 triggers siguen habilitados. Revalidar en lectura la cuenta Aprobado ID 1 y sus
permisos efectivos por operación; sin concesiones, sin autoaprobación en originación,
sin sustituir decisiones del pagador. Solo entonces, y con autorización expresa
para habilitar, ejecutar el paso 4. Si falla algún control, permanecer en 1/0.
Para desactivar únicamente escrituras V2, ejecutar el paso 5 sin retirar este
correctivo. No probar rechazos financieros con POST en producción.

### Confirmación directa sin recepción acreditada

El candidato posterior a `9f85125c` conserva el análisis del titular como simulación
y devuelve 403 en el POST de confirmación directa de un crédito propio de
Emprendimiento. Este controlador no dispone de evidencia independiente que lo
autorice a contabilizar: no acepta excepciones por rol, referencia ni revisión.
No se ha cambiado el Core, el procesamiento Wompi, el recaudo administrativo ni
el plan de ningún crédito. No se atribuyen pagos históricos a esta vía.

Hasta publicar este segundo SHA, el bloqueo por producto **no** corrige el riesgo
para el propio crédito de Emprendimiento. Mantener V2 en 1/0. Si se requiere
contención previa, solicitar autorización independiente para denegar únicamente
POST en la ruta clásica de confirmación del host de Emprendimiento. Excluir
análisis, preparación de pasarela y callbacks; no usar la contención global BRE-B.
Tras autorizar el correctivo, publicar primero en 1/0; comprobar el nuevo proceso,
drenar los antiguos y verificar el SHA y la integridad. Habilitar operaciones solo
con autorización adicional, permisos revalidados y postchecks conformes; ante
incidencia volver a 1/0 sin volver al escritor vulnerable ni repetir cobros.

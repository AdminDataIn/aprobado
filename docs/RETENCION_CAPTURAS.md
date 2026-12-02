# APROBADO-03-RETENCION: capturas temporales

Base: `15ba5aef121f4a1c28f94f16574524229fafd62c`. P0-2.1 ya define la
caducidad; P0-2.2 ya implementa el comando, el worker y el calendario. Este
candidato cambia el modo de operación de ese mismo servicio, no crea otro
scheduler ni una política de archivo contractual.

| Material | Tratamiento |
| --- | --- |
| Captura abierta/canjeada | Conservar mientras esté vigente el TTL de la sesión. |
| Finalizada sin consumir | Conservar hasta superar estrictamente `CAPTURA_DOCUMENTAL_FINALIZADA_RETENTION_HOURS` desde `finalizado_en` (72 h por defecto). No inferir la antigüedad si falta ese dato. |
| Utilizada, vinculada, archivada, compartida con otro registro o con comparación asociada a un expediente | Excluir. El contexto inicial de una solicitud sin vínculo definitivo no convierte un temporal en documento contractual. |
| Evidencia bajo reserva institucional | Excluir las sesiones indicadas en `CAPTURA_DOCUMENTAL_SESIONES_EN_CONSERVACION` (UUID separados por coma, en configuración privada). Lista mal formada: abortar. Sin vencimiento automático. |
| Contratos, anexos, firmas, recibos, archivos históricos y respaldos | Fuera del alcance. No hay inventario destructivo por carpeta ni antigüedad del archivo. No se define aquí su plazo legal. |

## Operación

1. Sin habilitación expresa, tanto Beat como el comando manual **solo simulan**.
   Ejecutar `python manage.py purgar_capturas_expiradas --simular`. El resultado
   cuenta sesiones, archivos y resultados OCR previstos, omitidos y errores.
   No cambia estados, grants, auditorías, archivos ni contenido OCR.
2. Seguridad y Operaciones documentan la autorización del entorno, revisan
   el alcance, los errores y las reservas de conservación. Para cambiar las
   reservas, suspender y drenar **solo la purga**, actualizar la configuración
   en todos sus ejecutores y volver a simular antes de habilitarla.
3. Solo con aprobación independiente: `CAPTURA_DOCUMENTAL_PURGA_AUTORIZADA=1`
   en los ejecutores autorizados. La ejecución manual exige además
   `python manage.py purgar_capturas_expiradas --aplicar`. La tarea existente
   usa el mismo servicio; no lanzar manualmente una segunda pasada si Beat ya
   la está procesando. No se habilitó esta opción en el VPS.
4. Cada aplicación calcula primero su plan. Bajo lock vuelve a comprobar
   vínculos, nombres privados y conjunto de archivos y resultados. Omite
   sesiones modificadas. Expira y revoca la sesión en una transacción que
   termina **antes** del primer borrado físico. Un fallo en el segundo archivo
   no reabre la sesión. Reintentar por el mismo servicio, nunca mediante SQL ni
   borrado manual. Las marcas de archivo cuentan referencias finalizadas,
   no bytes necesariamente eliminados en esa pasada (un reintento puede
   encontrar un archivo ya ausente).
5. Comprobar el resumen agregado y los eventos técnicos. El logging no debe
   contener rutas, UUID de sesión, tokens, nombres, archivos o texto extraído.
   No se borran filas de auditoría ni se habilita el acceso HTTP al storage.

## Evidencia

Antes del candidato: en producción, unidad Beat activa, una entrada habilitada
en DatabaseScheduler a las 03:00 Bogotá, contador 70 y un worker en la cola
`celery`. El log del worker contenía `94 candidatos / 0 purgados / 94 omitidos /
0 archivos purgados / 0 errores`. Es evidencia del servicio previo, no de un
borrado ni del despliegue de este cambio.

Candidato: 35/35 pruebas en PostgreSQL 16 aislado, con archivos sintéticos;
incluyen simulación, reserva, vínculo contractual, límites de tiempo, archivo
fuera de alcance, saneamiento, fallo parcial, idempotencia y carreras con
consumo y otra pasada. Sin migraciones. Tras un eventual despliegue verificar
el **nuevo** resumen de simulación en el worker sin alterar la entrada de Beat.

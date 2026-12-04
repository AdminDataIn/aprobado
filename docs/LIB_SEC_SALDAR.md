# LIB-SEC-SALDAR | Correctivo de integridad de Libranza

Base de publicación: `1850e64fae8fc41a9972a68a2e6c64b562a7acd2`. Candidato de código independiente; sin consola V2, migraciones ni nuevos tratamientos contables.

## Superficie y decisión

Antes: el POST de `gestion:credito_saldar` en `/gestion/credito/<id>/saldar/` aceptaba una sesión staff y la clave compartida de pagos manuales para créditos activos o en mora, sin permiso nominal de cierre ni soporte bancario. No distinguía línea. El comando homónimo con `--apply` llamaba al mismo servicio, sin operador y sin las restricciones de estado de la vista. El servicio marcaba cuotas pendientes como pagadas, asignaba sus importes nominales, ponía saldos a cero y registraba una transición PAGADO; ese recorrido no creaba pagos ni asientos. La prueba original se reprodujo sobre la base de referencia en PostgreSQL efímero sin conectividad externa.

Ahora: la vista devuelve 403 para la línea persistida LIBRANZA antes de examinar la clave o el motivo. El servicio vuelve a leer y bloquear el crédito antes de evaluar el producto o el estado, también para llamadas internas y CLI. No existe excepción de superusuario o BRE-B. El comando conserva el diagnóstico sin escritura; aplicar devuelve error. El detalle no ofrece la acción. La restricción cubre todos los registros con esa línea, incluidos subtipos que compartan la cabecera; no depende de campos del formulario. Las líneas EMPRENDIMIENTO y ADELANTO_NOMINA conservan su política preexistente: no se certifica su cierre administrativo como financieramente conciliado.

Llamantes localizados en la base: vista y comando. La fachada `gestion_creditos/services/__init__.py` y el alias histórico en `credit_services.py` apuntan al mismo servicio. No se halló dependencia de renovación, compensación ni del circuito central de extinción. El cierre por recaudo ordinario y por redondeo sigue en `credit_services.py`; la cancelación con exclusión de intereses futuros y el agrupado siguen en `services/tesoreria_libranza.py`. No se cambia ninguno de esos servicios ni la anulación. No se habilitan cierres excepcionales: requerirán política, autorización nominal, causa, soporte, conciliación, auditoría y tratamiento financiero aprobados.

## Histórico: lectura focal, no reconstrucción de cartera

Consulta de transiciones Libranza a PAGADO en una transacción PostgreSQL de solo lectura, con tiempo acotado. Se contrastaron los motivos por defecto del servicio y del comando, las coincidencias de «saldado» / «cierre administrativo» y sus movimientos. No se extrajeron motivos libres ni datos personales. HistorialEstado no identifica el llamante; los motivos son editables al usar el cierre. Cero coincidencias por defecto **no** demuestra cero usos históricos.

| Evidencia | Clasificación |
|---|---|
| #99, acta de cancelación #1 aplicada, con pago #371 y detalle contable del crédito | Cierre soportado por el circuito central. La exclusión de interés futuro no es ingreso. |
| #61, transición #302, motivo del Core de pago automático, pago registrado en el mismo minuto y detalle contable que cubre el importe | Cierre soportado por recaudo; la coincidencia textual no identifica al servicio manual. |
| #28, transición #82, un pago registrado, sin asiento asociado y sin coincidencia con los motivos predeterminados | Discrepancia de conciliación; origen del cierre indeterminado. No inferir ausencia de pago, fraude ni uso de la acción. |
| Extinción manual sin recaudo | Comportamiento de la implementación anterior demostrado en aislamiento. Ningún caso productivo atribuible de forma concluyente en esta lectura. |

Los cuatro casos históricos ya registrados y las diferencias V2-02 no se reclasificaron ni modificaron. No se crearon entradas retrospectivas.

## Verificación y futura publicación

53/53 pruebas PostgreSQL en seis módulos de `gestion_creditos.tests`: `test_saldar_libranza`, `test_credit_lifecycle`, `test_pagos_offline`, `test_tesoreria_cancelacion`, `test_tesoreria_agrupada`, `test_breb_contencion`. El rechazo conserva cabecera, cuotas, historial, pagos y asientos; probado con staff, pagador staff, superusuario, datos de producto/estado discordantes, servicio y CLI. Se acreditaron pago total ordinario, parcial y agrupado, redondeo, cancelación anticipada con acta, contención y 14 triggers activos. La prueba anterior de referencia no se suma al total del candidato. Django check limpio; makemigrations sin cambios.

Para publicación independiente: comprobar base, ascendencia, diff y respaldo; publicar únicamente el SHA aprobado, sin migraciones. Renovar los procesos que cargan el código con el procedimiento vigente. Verificar el SHA, Django check, el detalle sin formulario, disponibilidad de los servicios legítimos y ausencia de errores. No confirmar operaciones sobre créditos reales para probar el bloqueo. No revertir a la exposición anterior como contingencia; mantener la vía directa bloqueada. Integrar el delta en V2 únicamente después de publicación autorizada.

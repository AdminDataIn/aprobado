# Tesoreria Libranza: publicacion y operacion

Alcance: cancelacion anticipada y recaudo agrupado administrativo. Son dos
commits consecutivos; el segundo utiliza el acta y el control de confirmacion
del primero. Base de produccion: d7afb093b1a904349416af0d1cc4becd69115420.
No hay autorizacion de despliegue ni de aplicacion de casos reales en esta fase.

## Uso

### Actualizacion de navegacion y conciliacion multiple (base NOTIF 6f5654a7)

Desde Dashboard o Cartera, abrir **Registro de pago agrupado** y elegir la
empresa. Desde un credito de Libranza o la lista de empresas del Admin,
el enlace conserva el contexto. La entrada general es
`/gestion/tesoreria/recaudo-agrupado/`; incluye el historial paginado.
El registro manual que reconoce una referencia o soporte no aplica otro pago.

1. Elegir el pago con el comprobante principal o cargar el soporte de un
   nuevo giro. Registrar la referencia bancaria real, fecha e importe total.
2. Para vincular otras aplicaciones, abrir sus soportes privados, cotejar
   folio bancario, origen, beneficiario, fecha e importe. Si algun dato
   contradice la identidad del giro, **detenerse**. Dos archivos distintos
   no se equiparan automaticamente. Seleccionar solo los pagos cotejados y
   transcribir el folio comun. Se conserva evidencia por pago y operador.
3. Introducir unicamente la distribucion pendiente en la primera cuota
   abierta de la obligacion. Revisar el nominal previo, los asientos, los
   importes ya imputados y el resto no distribuido. Un residuo **dentro**
   de un pago anterior no vuelve a quedar disponible para un abono nuevo.
4. Una confirmacion posterior requiere decision humana. El acta vuelve a
   cotejar soportes, pagos y cuota bajo lock. No modificar actas aplicadas,
   pagos previos ni comprobantes. Ante respuesta incierta, consultar el acta.

Publicacion prioritaria solo con autorizacion independiente: comprobar base
exacta, diff, respaldo recuperable y plan de migraciones vacio; publicar
por fast-forward, ejecutar Django check y renovar solo los escritores web
afectados. No migrar Prestadores ni cambiar permisos, triggers o contencion.
Postcheck sin pagos: navegacion con operador autorizado, historial y salud
de ambos productos. Si se revierte despues de usar conciliaciones multiples,
no permitir confirmaciones con el codigo anterior, que desconoce los vinculos
adicionales. Conservar actas y aplicar una correccion hacia adelante.

- Solo el operador interno activo ID 1, staff y superusuario sin PerfilPagador.
  No se crean cuentas, permisos globales ni excepciones a la contencion.
- Cancelacion: gestion del credito, **Cancelar anticipadamente**. Registrar
  referencia bancaria, fecha valor, recibido y soporte. Revisar capital,
  interes causado pendiente, interes futuro excluido y diferencia. No confirmar
  faltantes, mora sin liquidacion acreditada ni un corte intraperiodo con
  interes abierto sin regla contractual. No se usa la cabecera como liquidacion.
- Agrupado: listado de empresas del Admin, **Registrar pago agrupado**.
  Seleccionar la primera cuota abierta de cada obligacion; registrar un unico
  giro y, si procede, el ID del pago previo. El PDF o imagen del giro debe
  coincidir con el soporte del previo. No confundir referencia interna y
  bancaria. Verificar el reparto con la instruccion del pagador **antes**
  de confirmar. La revision no aplica dinero.
- Una confirmacion final revalida la evidencia y los importes bajo lock. Si
  cambia la cartera, volver a preparar. Si el navegador pierde la respuesta,
  abrir el acta reciente y consultar sus aplicaciones antes de cualquier otra
  accion. No generar otra referencia para el mismo giro.
- Las fechas de giro, preparacion y aplicacion se conservan por separado. Un
  excedente queda identificado en el acta sin imputar a ingresos ni generar
  devolucion. La extincion de una cuota no representa cobro de su interes futuro.

## Ventana propuesta

1. Obtener autorizacion para el SHA final exacto. En el repositorio de release
   y el VPS verificar base, ascendencia, integridad del checkout y diff; no
   mezclar candidatos. Si hay divergencia, detenerse.
2. Proteger copia de PostgreSQL, configuracion y almacenamiento privado de
   comprobantes, conservando permisos. Comprobar restauracion en aislamiento,
   consistencia de pagos/asientos y controles BRE-B. No transferir recibos a Git.
3. Verificar espacio, escritor/es activos, contencion y 14 triggers habilitados;
   coordinar que no se utilicen **los nuevos flujos** hasta terminar los
   postchecks. Mantener los servicios comerciales. Establecer limite corto
   de espera por locks para las operaciones DDL: ante bloqueo, abortar y
   reprogramar, no cancelar transacciones financieras.
4. Fast-forward al SHA autorizado. Revisar `manage.py migrate --plan`.
   Aplicar unicamente `manage.py migrate gestion_creditos 0059_identidad_distribucion_tesoreria`
   si el plan desde la base contiene exclusivamente:
   - 0057_tesoreria_cancelacion: acta del recaudo, soporte privado y vinculo
     con cuotas extinguidas sin alterar el plan contractual.
   - 0058_enlace_recaudo_agrupado: pago previo protegido y unico, trazabilidad
     de nuevas aplicaciones al acta y clasificacion de su origen.
   - 0059_identidad_distribucion_tesoreria: integridad de una aplicacion por
     acta/credito. En una distribucion la referencia bancaria reside en el
     acta; otros pagos mantienen su referencia individual no nula y unica.
   No hay migracion de datos, reproceso ni backfill de capital.
5. Ejecutar `manage.py check` y `manage.py migrate --check`. Recambiar
   Gunicorn de forma gradual; drenar y renovar solo otros procesos que carguen
   el servicio de pagos afectado. No reiniciar PostgreSQL, Redis o Beat. No
   hay assets nuevos ni necesidad de collectstatic para este diff.
6. Postchecks sin ejecutar pagos: SHA, versiones de los procesos, plan vacio,
   triggers, contencion y permisos. Con el operador autorizado abrir ambos
   formularios (solo GET); verificar exclusion del pagador, comprobantes
   privados y ausencia de 5xx. Comparar el historial del periodo con las
   operaciones comerciales legitimas; no interpretar sus cambios como producto
   del despliegue. La prueba de concurrencia y de asientos se ejecuta en QA.
7. No aplicar operaciones reales hasta la validacion de Tesoreria por caso.
   Registrar por separado confirmacion de reparto y tratamiento de excedentes.

## Contingencia

Ante un resultado incierto, preservar acta, comprobante y auditoria y conciliar
por referencia, credito y asientos. No duplicar transferencias. Si falla la
integridad, utilizar la contencion financiera institucional para las escrituras
afectadas, drenar y corregir hacia adelante. No revertir migraciones con actas
reales, borrar movimientos, restaurar la base sobre operaciones posteriores ni
volver a un escritor que ignore la extincion anticipada o la identidad del giro.

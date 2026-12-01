# BRE-B consolidado: ventana de publicación propuesta

Base: `217b12a417334b4aa7353a2623884095d5bfea29`. Segundo padre homologado:
`081892ea1d979f1fb0870124e16a07accf1f7aea` (141/141 PostgreSQL). El SHA a
autorizar es el commit de integración registrado en el roadmap. No ejecutar por
la sola existencia de este documento.

## Operación autorizable

Lectura productiva 2026-12-01: ID 1, login Aprobado, activo, staff, superusuario,
sin PerfilPagador. Permiso de revisión efectivo. No crear usuarios ni conceder
permisos. La aceptación del PM cubre la falta de revisión independiente, no
acredita qué persona física utilizó una cuenta compartida.

En la ventana, configurar en todos los escritores `BREB_OPERADOR_UNIVERSAL_ID=1`
y `BREB_PERMITIR_MISMO_OPERADOR=true`. Ausentes por defecto. El ID habilita
al superusuario designado para las transiciones de contención; el segundo ajuste
solo permite revisar y después aplicar una operación propia. Los titulares de
reportes y los perfiles pagador permanecen excluidos. No cambian los permisos
ordinarios ni los controles de otros productos.

La casilla no premarcada confirma la resolución excepcional; **no aplica dinero**.
El operador aplica por la acción financiera habitual, en otra actuación. Exigir
folio bancario, referencias, motivo, obligación e importe. La clave del Core
vincula ejecutor, canal, importe, crédito, cuotas y saldo. La resolución registra
`alcance.excepcion_segregacion=MISMO_OPERADOR_V1`, revisor y fecha. El consumo
añade pago y fecha en la misma transacción financiera. Expira a las 24 horas.
El duplicado confirmado no es conciliable como abono distinto. Consultar en
**Pagos BRE-B > Resoluciones entre canales**.

Para volver a revisión independiente: contener y drenar los escritores
afectados, poner `BREB_PERMITIR_MISMO_OPERADOR=false`, renovar todos los
escritores y verificar su configuración efectiva antes de retirar la contención.
Las resoluciones propias no consumidas ya no habilitan pagos. Conservar el ID
mientras este operador deba administrar la contención; retirarlo solo al
disponer de responsables autorizados de relevo. No borrar ni editar actas.

## Secuencia para una sola autorización

1. Revalidar SHA exacto en VPS/remoto, fast-forward desde la base, ausencia de
   cambios no previstos y exclusividad de la ventana. Acreditar nuevamente el
   ID, flags y ausencia de PerfilPagador. Exigir PostgreSQL READ COMMITTED,
   conexión directa o pool por sesión, triggers habilitados y generación no
   prefijada en el rol/DSN. Mantener SME 0001 y su consentimiento deshabilitado.
2. Antes de publicar, obtener respaldo protegido de Git, configuración y
   PostgreSQL. Restaurar el dump **en otra base aislada** sin workers ni salidas;
   comparar migraciones y manifiesto consistente de pagos, cuotas, asientos,
   reportes, conciliaciones, permisos y tablas SME. Conservar auditorías.
   No contar el ensayo sintético como restauración del respaldo productivo.
3. Inventariar escritores web, comandos, tareas e intenciones en curso. Coordinar
   solo la sección financiera afectada; drenar sin cancelar ni purgar. Conservar
   consultas, recepción de reportes, archivos y otros productos. Publicar solo
   el SHA ratificado mediante fast-forward y preparar un árbol verificado, sin
   servir solicitudes con el nuevo runtime antes del acta de contención.
4. Desde ese árbol, ejecutar `manage.py check` y `manage.py preparar_corte_breb`.
   El plan debe contener solo 0054 (cierre), 0055 (guarda), 0056 (contención).
   Ejecutar una vez `manage.py preparar_corte_breb --aplicar`: instalación
   atómica y comprobación de los 14 triggers; sin 0057 ni backfill. Ante un
   timeout o pérdida de conexión releer el esquema y el estado antes de actuar.
5. En acceso privado del candidato, ID 1 registra **Contener** con motivo,
   ticket y revisión actual en `/admin/gestion_creditos/transicioncontencionbreb/`.
   Verificar el acta por otra conexión. Renovar Gunicorn con continuidad y
   Celery general con salida cálida; verificar configuración efectiva en cada
   proceso y conexiones con `guard-v1`. No basta enviar una señal si el proceso
   padre conserva un entorno anterior. No tocar Beat, OCR, Redis, Nginx o
   PostgreSQL. No hay nuevos estáticos que publicar.
6. Postchecks: SHA, Django check, plan vacío, 14 triggers activos, cero escritores
   antiguos admitidos, conciliación de intenciones y manifiesto financiero.
   Verificar lectura de bandejas BRE-B y SME, permisos, continuidad del handoff,
   recepción y ausencia de nuevos errores. No crear pagos, cierres, alertas ni
   solicitudes reales como smoke. Solo entonces **Retirar** con revisión vigente
   y nueva acta. Conciliar las primeras operaciones legítimas, sin reenvíos.

**Detenerse** ante diferencias de SHA, restauración, plan, permisos, saldos,
generaciones, o resultados inciertos. Mantener o activar contención, comprobar
el acta de drenaje, conciliar trabajos externos aparte y corregir hacia adelante.
No regresar al binario anterior para escribir, deshacer migraciones ni restaurar
la base sobre operaciones nuevas. Sin #4 reaplicado, #7 resuelto, #91 ajustado
ni reenvíos de ALERT #2/#9. Sin remisión a centrales o cambios en Prestadores.

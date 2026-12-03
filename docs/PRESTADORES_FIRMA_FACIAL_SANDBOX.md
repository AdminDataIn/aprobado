# APROBADO-03-FIRMA-01: firma facial de Prestadores

Este candidato agrega una modalidad Sandbox explícita. No activa producción,
no cambia Libranza y no retira el circuito previo. El cotejo nominal de
`19ebbdc` permanece en su candidato; no se fusionó ni se usa como sustituto
automático ante una falla facial.

## Comportamiento

1. El motor existente prepara el expediente luego de los gates internos y de
   la aprobación vigente del pagador. En la modalidad Sandbox solo prepara el
   PDF privado no contractual con huella fijada por el operador. No sustituye
   instrumentos existentes. Las capturas y los controles documentales
   conservan su papel original; no se comparte una URL de cédula.
2. El titular acepta por POST autenticado y CSRF en Mi crédito. La aceptación
   es específica al expediente, documento, firmante y finalidad del ensayo;
   **no envía**. El operador autorizado realiza el envío existente dentro de
   48 horas. El adaptador solicita `liveness-document-match`, protege nombre
   y correo, usa un único firmante, envía el PDF en base64 y no activa avisos
   automáticos por correo o WhatsApp. La invocación real requiere custodiar
   el enlace de Sandbox, obtenerlo del panel sin publicarlo y entregarlo
   exclusivamente al participante.
3. Antes del POST se registra una reserva irreversible ante resultado incierto;
   no repetirla. Conciliar manualmente por la referencia única en el panel
   Sandbox, conservando registro técnico y sin reemitir ni cambiar firmantes.
4. El receptor autenticado de Prestadores verifica propiedad del documento,
   la referencia de la solicitud y el único firmante original, incluyendo
   token protegido por HMAC, nombre/correo bloqueados y método. Reconsulta el
   documento y, si el proveedor confirma firma, su historial JSON oficial.
   Revalida el contexto local bajo bloqueo antes de aplicar una sola transición.
5. Firma sin evidencia suficiente queda en verificación pendiente, no en
   `FIRMADO`. `signer_authentication_failed` debe correlacionarse con el
   firmante original y un documento aún pendiente; registra fallo, nunca
   restablece intentos, cambia el método ni dispara un nuevo envío. El rechazo
   oficial prevalece sobre eventos tardíos; duplicados no repiten transiciones.
6. La bitácora conserva estado, origen del historial, tiempo y huellas HMAC.
   No guarda respuestas crudas, imágenes, direcciones, tokens ni motivos
   textuales del proveedor. La evidencia de coincidencia facial no certifica
   la autenticidad documental. El ensayo bloquea transferencia y desembolso;
   Mi crédito confirma únicamente el resultado Sandbox.

## Contrato externo pendiente

- [Creación del documento](https://docs.zapsign.com.br/documentos/criar-documento):
  método, referencia del firmante y bloqueos de nombre/correo.
- [Detalle oficial](https://docs.zapsign.com.br/documentos/detalhar-documento):
  estado y firmantes. `signed` no es por sí mismo un resultado facial.
- [Historial oficial](https://docs.zapsign.com.br/documentos/historico-de-atividades-do-documento):
  la muestra incluye tipo de actividad, fecha y usuario, pero no un veredicto
  explícito ni el token del firmante en esa fila. La descripción o una foto
  no son prueba de éxito.
- [Evento de fallo](https://docs.zapsign.com.br/webhooks/eventos/signer/authentication_failure):
  agotamiento comunicado para el firmante correlacionado.

Por defecto `ZAPSIGN_PRESTADORES_FACIAL_PERFIL` se deja **vacío**. El perfil
versionado `signer-log-success-only-v1` no está acreditado para esta cuenta.
Para habilitarlo, obtener evidencia oficial de la cuenta de que la actividad
exacta del historial se genera **solo al superar** el cotejo del método
exigido, se atribuye al firmante original identificado en el documento y
nunca se emite así tras una falla, sustitución o cambio de método. Contrastar
respuestas sanitizadas positivas y negativas con el detalle oficial. Si
ZapSign expone un veredicto distinto o no permite acreditar esa semántica y
correlación, mantener el perfil vacío y el cierre bloqueado; no inferir éxito.
El perfil se fija al reservar: no reinterpretar retroactivamente un envío.

## Ventana Sandbox

La migración aditiva `contractors.0024` crea un campo de evidencia por
formalización. No reescribe registros. El runtime de homologación actual
sigue fijado al candidato anterior; no fue cambiado ni recreado.

Antes de una ventana autorizada: verificar PostgreSQL de loopback con base
`prestadores_homologacion_firma`, rol `homologacion_firma` y un único caso
de prueba; reservar receptor HTTPS exclusivo y secretos Sandbox separados.
Conservar `ZAPSIGN_PRESTADORES_FACIAL_SANDBOX=false` hasta esa ventana.
Configurar `ZAPSIGN_PRESTADORES_FACIAL_SOLICITUD`, `ZAPSIGN_PRESTADORES_FACIAL_PDF`
y `ZAPSIGN_PRESTADORES_FACIAL_PDF_SHA256` con el ID y artefacto autorizados
en almacenamiento privado. Provicionar credencial Sandbox desde custodia y
verificar entrega al receptor de Prestadores, incluidas las suscripciones
`doc_signed`, `doc_refused`, `doc_viewed` y `signer_authentication_failed`,
solo en ese entorno. No alterar webhooks históricos, educativos ni del
ensayo independiente. No compartir cookies, tokens, enlaces ni biometría.

El cierre externo requiere participante voluntario, autorización puntual,
identidad facial real con evidencia verificable y callback auténtico aislado.
Ningún test con transporte interceptado acredita ese cierre.

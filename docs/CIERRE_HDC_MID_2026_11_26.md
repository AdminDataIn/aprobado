# APROBADO-03-HDC-MID: cierre local y punto de entrada UAT (26/11/2026)

**Resultado:** evaluación y decisión utilizables con fuentes sintéticas completas; no se acredita una evaluación conjunta live de un expediente elegible. Ningún cambio al motor o a las reglas. Sin consumo externo, escrituras productivas ni remisión SME.

| Fuente / caso | Transporte y disponibilidad | Entrada efectiva del Core | Decisión |
|---|---|---|---|
| HDC+ 13 | Con información; hay evidencia UAT histórica de obligaciones y cuota. El código solo no acredita completitud. | Obligaciones vigentes, cuota mensual completa y mora utilizables solo si el normalizador las acredita. | Permite calcular capacidad junto con ingreso verificado, contrato y horizonte; no aprueba por sí solo. |
| HDC+ 14 | Observado en UAT. El adaptador lo clasifica como éxito sin información. | No hay carga mensual acreditada; no sustituir por cero ni por MiDecisor. | Revisión, no rechazo. |
| MiDecisor PN HC13/TX01 o TX02 | Casos utilizables demostrados en fixtures; no equivalen a un consumo live conjunto. | Score y módulos válidos, asociados a la misma autorización; nunca el parser experimental. | Oferta solo si ambas fuentes, ingreso, capacidad, política y contrato permiten. |
| MiDecisor PN HC14/TX05 | Observado HTTP 200, envelope ACCEPTED, módulos y score presentes. TX05 no acredita validez individual. | Sin score oficial utilizable en el flujo; no heredar la semántica HDC. | No evaluable/revisión, sin aprobación ni rechazo automático. |
| Timeout, respuesta parcial o contradictoria | No acredita lectura válida. | No inventar un valor ni duplicar un consumo incierto. | Revisión o conciliación según el estado técnico. |

**Política leída en producción, transacción READ ONLY:** V1 ID 1 activa; `prestadores-score-prod-v3-decision` ID 4 publicada inactiva. Bandas efectivas (score; techo COP / meses): Premium 850–1000, 10M/8; Alta 750–849, 8M/8; Media 680–749, 5M/8; Entrada 600–679, 3M/6; Revisión 0–599, 0/0. Son techos, no ofertas. La [matriz de decisión](PRESTADORES_DECISOR_V3.md) documenta la relación cuota/ingreso 0,30 y la revisión por exceso; el ingreso, las cuotas existentes y el horizonte contractual pueden reducir la oferta hasta dejarla sin viabilidad. Catálogo real de exclusiones vacío en el mandato versionado; el rechazo ejercitado usa causal exclusivamente sintética.

**8/8 PostgreSQL aislado:** decisión favorable V3 y confirmación del pagador sin originación; ingreso insuficiente sin oferta; fuente indeterminada con replay; rechazo sintético con replay (un consumo simulado por fuente y una auditoría); payload de firma ordinaria de Libranza sin selfie/documento; documento de Libranza ignorado por el receptor Prestadores; solicitud de Libranza conserva recálculo del snapshot; activación de Libranza respeta su snapshot. Sin contacto con proveedores. El fixture publica V3 inactiva y la adopta solo en su base efímera. No se reensayó Mutuo ni FIRMA-02.

**Separación por producto:** el candidato facial `5dbfbe0` añade entradas optativas exclusivas de Prestadores, sin cambiar el ajuste general de Libranza. Los candidatos `888a3eb` y `0e21c0f` no activan autenticación facial, ni cambian el método ordinario o agregan un requisito facial a la solicitud de Libranza. La regresión usa configuración ordinaria sin selfie y transporte interceptado; no es una lectura de los flags ni un ensayo de firma en producción. No cambiar el ajuste global para habilitar Prestadores. Libranza: considerar identidad a mediados de enero de 2027 **solo con una nueva decisión**, sin disparador por fecha. Captura, recorte y OCR continúan vigentes.

**Ruta crítica:** (1) Acreditar para un caso la modalidad y alcance HDC+/MiDecisor PN en el canal UAT, su identidad autorizada y consentimiento aplicable, sin reabrir #1. (2) Obtener autorización específica de consumo. Con datos completos oficialmente utilizables, validar un único recorrido hasta decisión y pagador. HC14/TX05 no impide ensayar un caso válido distinto: solo exige aclaración de validez de módulos, modelo/escala/vigencia y obligaciones si se quiere **usar esa respuesta**. Sin evidencia, el resultado correcto sigue siendo revisión. (3) Por separado, Riesgos/PM autorizan adopción y operación real de V3. Para firma real quedan Cámara, representante legal, Aptos y evidencia facial externa; no son prerrequisitos para calcular un score sintético.

Evidencia previa: [UAT financiera](PRESTADORES_UAT_FINANCIERA_2026_10.md), [pipeline y correcciones](PRESTADORES_PIPELINE_FINANCIERO_E2E.md), [histórico de las tres respuestas UAT](ZAPSIGN_WEBHOOK_HOTFIX_SEGURIDAD.md). No se consultaron expedientes personales.

## Cierre de ingeniería (26/11/2026)

**A. Local: READY** para el contrato técnico cubierto. **B. Homologación conjunta externa: PENDIENTE. C. Producción: BLOCKED.** El estado de las políticas arriba es la lectura previa, no una nueva comprobación en producción. Ningún DNS, OAuth, consulta, adopción o envío a proveedores formó parte de esta validación.

Fuentes primarias **locales** de la custodia DataCredito (no redistribuir): `WS_REST_MI_DECISOR/Token/swagger-api-externa.yaml` y `DecisorToken.pdf` pp. 5, 13–14; `WS_REST_MI_DECISOR/Servicio/Swagger MiDecisor.yaml` y `DecisorServicio.pdf` pp. 7–12; `WS_HPN/WS_HPN/manuales/rest/Swagger.yaml` e `HistorialCreditoServicio.pdf` pp. 6, 9–13, 17. Un ejemplo de credencial, titular o canal no es una habilitación contractual.

| Control | Evidencia existente | Prueba | Estado | Acción pendiente |
|---|---|---|---|---|
| Destino y ambiente | POST HTTPS. UAT: `uat-api.datacredito.com.co`; mapa PROD local: `api.datacredito.com.co` para OAuth/HDC, `prod-api.datacredito.com.co` para MiDecisor. Swagger OAuth usa host parametrizado; el manual HDC distingue UAT y PROD. | Los cuatro POST rechazan una redirección sin seguirla; destino cruzado/desconocido se rechaza antes del transporte. | PASS local | Acreditar por producto la URL OAuth/servicio asignada a la cuenta, canal y salida contratados. No sustituir el host a prueba y error. |
| OAuth, renovación y revocación | `/spla/oauth2/v1/token`, `/spla/oauth2/v1/revokeToken`; headers de cliente, usuario/password en JSON, header token en revocación. Caché por ambiente, servicio y credenciales, margen 60 s. | Tipo Bearer/TTL, caché corta, 401, rotación concurrente, revocación y flags; el siguiente intento autorizado puede obtener otra credencial, no repetir el consumo anterior. | PASS local | Custodia diferenciada, caché privada y vigencias reales. |
| Petición HDC+ | `/cs/credit-history/v1/hdcplus`: Bearer, Client_id/Client_secret, ProductId, InfoAccountType y serverIpAddress; usuario/password de servicio, UUID/fecha/canal, tipo numérico, número y apellido. userIpAddress y parameters según contrato. | Sesión/proxy, parámetros, tipo homologado y titular incompleto sin consulta. | PASS local | Confirmar producto, tipo de cuenta, IP de salida, canal, parámetros y finalidad para la cuenta real. |
| Petición MiDecisor PN | `/co/cs/midecisor/v1/client`: Bearer y JSON, tipo como texto, numeroIdentificacion y apellidoRazonSocial obligatorios. | Adaptador PN; identificación o apellido vacío no llega al POST. | PASS local | Acreditar configuración PN, modelo, rango y vigencia contratados. |
| HTTP y códigos funcionales | Estados de transporte separados del contenido. HDC 13 condicionado a datos; 14 no aporta cuota; 23 ya clasificado temporal por el normalizador. MiDecisor HC13/TX01–02 solo con módulos válidos. | JSON/estructura inválidos o contradictorios; HDC 23 conserva HTTP y código sin resultado financiero; HC14/TX05 no produce score oficial. | PASS local | Solo si se pretende aprovechar HC14/TX05: evidencia oficial de validez de cada módulo. No es requisito para conservar revisión. |
| Fuentes parciales y decisión | HDC aporta deuda/cuota, MiDecisor score válido. Política, bandas, horizonte e ingreso según cierre previo. | HDC fallida con MiDecisor utilizable y viceversa; sin preaprobación. Favorable/revisión/rechazo sintético con repetición en la homologación previa. | PASS local | Riesgos autoriza el mandato para el caso; catálogo real de exclusiones sin ampliar. |
| Timeout, indisponibilidad y límites | Timeouts acotados, 401 invalida token, 429 y 5xx no prueban que el consumo no ocurrió. | Un único intento de transporte; error final controlado, sin reenvío automático incluso si se repite la evaluación. | PASS local | Acreditar cuota/tarifa contractual. La prueba de 429 no acredita un cupo global contratado ni un limitador mensual. |
| Reservas y recuperación | Huella por servicio, ambiente y autorización; locks PostgreSQL, snapshot y vencimiento; transacción de reserva separada de la red. | Cuatro carreras PostgreSQL, lectura tardía, caché, recuperación tras caída y protección del intento incierto. | PASS local | Conciliar un timeout con evidencia de entrega antes de autorizar otro consumo. |
| Consentimiento, auditoría y privacidad | Autorización vigente, expediente, referencia de ambas fuentes, versión de política, evaluación y timeline; snapshot financiero por lista de campos permitidos; HMAC y enmascaramiento. | Consentimiento ausente, actor, payload/tokens excluidos, DTO de entrada sin identificación en repr, error sin texto libre; históricos inmutables. | PASS local | Antes de operar: verificar ACL de BD, caché y respaldos, cifrado/retención y que el proxy o APM no registre cuerpos ni headers. |
| Aislamiento | Solo adaptadores de centrales y consumidores de Prestadores; no se modifica Libranza, la firma, el scoring ni el mandato. | Diff focal y cuatro regresiones de separación en el cierre previo. | PASS local | Identidad facial de Libranza sigue diferida; ningún cambio por calendario. |

**Pruebas del cambio:** 75/75 en Django con PostgreSQL 16 desechable local; transporte simulado, cero consultas externas. Incluye suites de contrato de transporte, OAuth, proxy, hardening, HDC dual, clasificación PN, snapshots y reservas, más casos focales del pipeline dual y recuperación del worker. No se contó dos veces la corrida intermedia ni se sumaron las 8/8 del cierre anterior. El chequeo de Django no reportó incidencias. Esto no certifica capacidad, permisos ni conectividad del VPS.

### Único procedimiento futuro de habilitación y reversión (no ejecutado)

1. **Antes de abrir la ventana.** Integraciones/Contratación acreditan por ambiente ambos productos, finalidad, uso permitido de datos, canal/IP, cuota y configuración; Riesgos y PM autorizan por escrito caso, política y presupuesto (máximo una consulta por fuente). Resolver primero la homologación externa en UAT con caso elegible. No usar el expediente #1 ni inferir autorización de ejemplos Postman.
2. **Preparar el release y la salida.** Sobre el HEAD productivo entonces vigente (línea declarada: `e5180b2`), integrar y revisar solo el delta autorizado y sus dependencias. **No publicar por fast-forward esta rama de homologación:** contiene también candidatos de Mutuo y firma. Preparar backup/restauración, reversión de configuración y egress HTTPS restringido a destinos contractuales. Credenciales OAuth bajo `DATACREDITO_{HDC,DECISOR}_{CLIENT_ID,CLIENT_SECRET,TOKEN_USERNAME,TOKEN_PASSWORD}`; HDC usa además SERVICE_USER/PASSWORD, SERVER_IP_ADDRESS, PRODUCT_ID e INFO_ACCOUNT_TYPE explícitos, CHANNEL_NAME/TYPE y parámetros pactados. Clave HMAC propia de al menos 32 bytes aleatorios; no imprimir valores.
3. **Preflight sin consumo.** En el contexto real de aplicación y worker: `manage.py verificar_readiness_datacredito --json`, `manage.py operar_evaluacion_prestadores estado` y Django check; validar mismo release, actor nominal/permisos, DB, caché, cola y flags. Comprobar V1 operativa, V3 publicada inactiva, empresa/identidad, consentimiento vigente del mismo expediente, ausencia de conflictos, reservas o consumos previos. Conservar un inventario sanitizado. Un dry-run no valida la adopción ni el contrato.
4. **Conectividad y aislamiento.** Solo en ventana autorizada: validar DNS, TLS válido y autenticación OAuth por producto, sin consultas de crédito de smoke. Si no se puede limitar la ejecución al caso autorizado y evitar consumidores/dispatcher ajenos, **no habilitar**. No encender los flags globales del portal para probar un solo expediente. El proceso autorizado requiere ambas guardas DataCrédito; no activar timer, recuperación o adopción masiva. No reenviar el token a otro host.
5. **Ejecutar una sola vez.** Con un actor habilitado y motivo auditable, usar `gestionar_politica_ingreso adoptar` con solicitud, política verificada y `--reservar-al-adoptar`; aplicar solo en la ventana autorizada. Adoptar y reservar antes del despacho al commit; no publicar de nuevo la política. Seguir un único job y hasta un consumo por fuente, vinculados a la misma autorización. Nunca usar FORZAR_CONSULTA para salir de un timeout. No cambiar pesos, topes, exclusiones ni condiciones contractuales.
6. **Aceptar o detener.** Conciliar job, autorización, snapshots por servicio, HTTP/códigos funcionales, política, auditoría de decisión y estado público. Verificar límites de capacidad/contrato: favorable no equivale a originación; rechazo solo ante causal aprobada; datos incompletos o contradictorios van a revisión. Alertar por 401/403, 429, 5xx, reserva vencida, doble consumo o job sin cierre. Registrar solo contadores, códigos y referencias técnicas autorizadas.
7. **Revertir sin repetir consumos.** Cerrar el acceso del piloto a nuevos despachos/consultas, drenar lo ya reservado, restaurar la configuración previa y verificar V1 activa/V3 inactiva globalmente. No borrar ni editar decisiones, autorizaciones o snapshots; no asumir que cancelar un job revierte una consulta facturable. Conciliar intentos inciertos antes de cualquier nuevo permiso; sin purgar colas, restaurar BD sobre operaciones nuevas ni pausar el negocio. Una ampliación de alcance requiere ventana separada.

**Siguiente ticket recomendado, no iniciado:** APROBADO-03-V3, preparación de la adopción individual y sus controles operativos. Puede avanzar sin consultas externas; su activación sigue condicionada a Riesgos, PM y fuentes acreditadas.

## Inventario al corte (extracto del maestro, no otro backlog)

SHA = evidencia atribuible; «—» significa no individualizado, no ausencia de trabajo. READY se reserva a una ventana autorizable con controles acreditados; EN CIERRE o PASS LOCAL no significan READY. Único frente de desarrollo activo: HDC-MID; sin release productivo propuesto.

| ID | Alcance | Estado real | SHA | Dependencia pendiente | Prioridad | Siguiente acción |
|---|---|---|---|---|---|---|
| APROBADO-DATACREDITO-REPORTE-01 | Administración y exportación SME | DONE PROD parcial | e5180b2 | Conciliación institucional | P0 | No remitir |
| GOV-00 | Roadmap maestro | PASS LOCAL | eb0daf2 | Sin autorización para publicar | P0 | Mantener el tablero único |
| APROBADO-03-FIRMA-01 | Facial Prestadores | BLOCKED EXTERNO | 5dbfbe0 | Veredicto facial oficial | P0 | Correlacionar evidencia sin repetir la firma |
| APROBADO-ID-00 | Log documental | DONE PROD | 8620d5e | Históricos y E2E autenticado separados | P0 | Tratar históricos bajo autorización |
| LIB-ZAPSIGN-LEGACY | Autenticación del receptor Libranza | PASS LOCAL / corte pendiente | 3369be6 | Unicidad de headers y ventana | P1 | Mantener conciliación sin tocar firmas |
| APROBADO-03-FIRMA-02 | Firma integrada | PASS LOCAL | 0e21c0f | Evidencia externa e institucional | P0 | Mantener bloqueada la firma real |
| APROBADO-03-MUTUO-V2 | Expediente congelado | PASS LOCAL | 888a3eb / 0e21c0f | Ratificación legal, Cámara, Aptos y facial | P0 | No enviar el borrador |
| APROBADO-03-HDC-MID | Evaluación conjunta y pagador | PASS LOCAL / BLOCKED EXTERNO | este commit | Alcance e información utilizable | P0 | Seleccionar caso habilitado solo con evidencia |
| APROBADO-03-V3 | Adopción individual de la política | PASS LOCAL / publicación inactiva | 3828171 (soporte) | Mandato y autorización operativa | P0 | No activar |
| APROBADO-03-RIESGO | Política y exclusiones | BLOCKED EXTERNO | sin SHA propio | Riesgos y Finanzas | P0 | Ratificar causales si se desean |
| APROBADO-03-POSTFIRMA | Transferencia y activación | PASS LOCAL / cierre real pendiente | 0e21c0f | Expediente legítimo y firma | P0 | Conciliar soporte antes de activar |
| BRE-B-FIN-V1 | Aplicación financiera | EN CIERRE | 9322c24 (base) | Caso autorizado | P0 | Conciliar cuotas e historial |
| BRE-B-ALERT-01 | Entrega de alerta | EN CIERRE | 9322c24 | Buzón autorizado | P1 | Verificar recepción |
| BRE-B-CLOSE-01 | Cierre sin aplicación | PENDIENTE | — | Reglas de tesorería | P1 | Definir caso pagado por otro canal |
| BRE-B-GUARD-01 | Guarda de aplicación manual | PENDIENTE | — | Decisión de Tesorería | P1 | Definir advertencia o bloqueo |
| APROBADO-SEC-01-MON | Control concurrente de desembolso | EN CIERRE | b9365b0 | Caso autorizado | P1 | Mantener regresiones de segregación |
| APROBADO-ID-01D-ANDROID | Calidad en Android físico | PENDIENTE | 2978e54 | Dispositivo autorizado | P1 | Probar ambas caras |
| APROBADO-ID-01E | OCR y asociación espacial | DONE PROD | 7327bae | Nombres incompletos en un formato | P1 | Ampliar cobertura sin verificar identidad |
| APROBADO-ID-01F | Recorte y minimización | DONE PROD | 4024b63 | Android físico | P1 | Monitorizar sin alterar históricos |
| APROBADO-03-RETENCION | Retención | EN CIERRE | — | Política y evidencia operativa | P1 | Verificar TTL y auditoría |
| APROBADO-03-PDF-4F | PDF bancario cifrado | PENDIENTE | — | Política de archivos | P1 | Definir manejo seguro |
| APROBADO-03-CALENDARIO-REG | Calendario contractual | DONE PROD base / seguimiento | 68cc57b / ad62328 / 8eef0f5 | Fixtures autorizados | P1 | Regresión ante cambios |
| APROBADO-03-UX | Portal Prestadores | PASS LOCAL parcial | 2a8dffd | Separar overlay UAT | P1 | Validar candidato focal |
| APROBADO-03-AUTH | Acceso del titular | EN CIERRE | — | Cuenta controlada | P1 | Validar recuperación y subdominios |
| APROBADO-03-NOTIF | Mensajes operativos | EN CIERRE | — | Matriz de canales | P1 | Probar entrega única |
| APROBADO-04-FECHAS | Fechas de restricción | CANDIDATO LOCAL | f98b601 | Integración independiente | P1 | Validar zona y permisos |
| APROBADO-04-AUTO | Restricción por mora | DIFERIDO | — | Política y BRE-B conciliado | P2 | No automatizar |
| LIB-CORE-MANT | Mantenimiento Libranza | EN CIERRE | 4c6019f / f1060cd / a1a2e2a | Ventana autorizada | P2 | Conservar regresiones |
| WHATSAPP-01 | Sesiones y API de canal | EN CIERRE | — | Core estable y OTP | P2 | Validar correlación |
| WHATSAPP-02 | Flows | PENDIENTE | — | Publicación en Meta | P2 | Probar retorno al Core |
| WHATSAPP-03 | Media privada | EN CIERRE | — | Política de archivo | P2 | Verificar expiración |
| WHATSAPP-04 | Orquestación de firma | PENDIENTE | — | Gates del Core | P2 | Evitar doble originación |
| WHATSAPP-05 | Observabilidad | EN CIERRE | — | Correlación y alertas | P2 | Completar trazas mínimas |
| WHATSAPP-IA | IA de canal | DIFERIDO | — | Priorización posterior | P3 | No iniciar |
| WOMPI | Pagos | DIFERIDO | — | Contrato y conciliación | P3 | Esperar autorización |
| APROBADO-01 / 01.1 | Geografía y presentación | DONE PROD | — | Sin pendiente de release | Mantenimiento | Preservar DANE/DIVIPOLA |
| APROBADO-02 / 02.1 / 02.2 / 02.3 / 02.4 / 02.4.1 | Reportería y conciliación | DONE PROD | — | Sin pendiente de release | Mantenimiento | Conservar trazabilidad contable |
| APROBADO-03 | Prestadores, ticket padre | DONE PROD parcial / EN DESARROLLO | 01263e5 / dc96715 / 3828171 / 80063b1 | HDC-MID, Riesgos y formalización | P0 | Ruta crítica anterior |
| APROBADO-04 | Restricción manual | DONE PROD | 9916be1 | Automatización separada | Mantenimiento | Preservar control por producto |
| APROBADO-05 | Ecosistema institucional | DONE PROD | 69f3c6b | Sin pendiente de release | Mantenimiento | Conservar segregación |
| APROBADO-SEC-01 | Segregación y anulación | DONE PROD según cierre histórico | b9365b0 (evidencia local) | Seguimiento MON | Mantenimiento | Mantener prueba de concurrencia |
| APROBADO-ID-01 / ID-01A / B / C / D | Captura, handoff y calidad | DONE PROD en alcance documental | 2978e54 (D) | Android físico | P1 | No confundir OCR con identidad |
| Identidad facial Libranza (sin ID nuevo) | Adopción futura, no captura/OCR | DIFERIDO | — | Decisión PM de enero 2027 | Diferida | No habilitar por calendario |

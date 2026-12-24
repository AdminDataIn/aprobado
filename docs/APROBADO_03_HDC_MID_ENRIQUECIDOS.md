# APROBADO-03-HDC-MID | Adaptador oficial de Prestadores, perfil indicativo PN

Base R14 `5804161319f7ceeac52ec7aef5026cc8d5b13f7d`. Antecedente documental
`4f8f1f31:docs/APROBADO_03_HDC_MID_FICHA_PN_UAT_02.md`, §§ de soportes y
contraste, y `docs/CIERRE_HDC_MID_2026_11_26.md`. Las 26 pruebas anteriores
son del contraste en memoria, no de esta versión del adaptador. PN-UAT-02
sigue sin titular, sin reserva y sin autorización de gasto. Ninguna cifra de
este documento procede de un titular real.

## Qué decide el adaptador

1. `contractors/services/datacredito_evaluacion.py` mantiene autorización,
   permisos, vigencia, reserva y reutilización. En el perfil acotado añade
   versión, solicitud y validez del perfil a la clave de caché. No reescribe
   evidencias antiguas. Los clientes en `integrations/datacredito/{decisor_client,historial_client}.py`
   comparan tipo y número antes de sanitizar. `identificacion.py` solo devuelve
   coincidencia; no se usa la máscara para acreditar identidad. Se exige
   `content.infoTransaccion.{tipoIdDigitado,numeroIdDigitado}` en MiDecisor y
   `ReportHDCplus.identifyingAttributes` (directo o bajo `personId`, campos
   `personIdType` y `personIdNumber`) en HDC+. Estas rutas se probaron con
   respuestas sintéticas: confirmar el eco efectivamente disponible antes de
   homologar un caso externo. El esquema de la petición no prueba el de la respuesta.
2. `integrations/datacredito/modulos_pn.py` contiene la proyección que antes
   estaba en `midecisor_shadow.py`. El diagnóstico sigue sin ser una entrada
   de decisión. `contractors/datacredito/adapter.py` clasifica mediante
   `enriquecidos.py` solo en el alcance declarado. Se conservan código funcional,
   servicio, versión y fecha; sin JSON original, mensajes libres ni datos personales
   adicionales en el resultado. EXITOSO del perfil significa módulo admisible para
   cálculo **indicativo**, no validez contractual del score.
3. HDC+: se admite la carga mensual de obligaciones identificadas y completas
   (13 o 14), no una cuota estimada de MiDecisor. Lista vacía, importes ambiguos
   o incompletos y estados incompatibles no producen cuota cero. El 14 sigue
   identificado como tal. MiDecisor PN: solo `informacionRiesgo.score` con
   validación, módulo y sobre coherentes, HC13/TX01–08 o el caso HC14/TX05.
   No se traduce HC14 a HC13 ni se admite TX14 como éxito. No se usa
   `puntajeScore` ni un número descrito como sin información. El ingreso
   estimado no sustituye al neto verificado. Un error de origen, integridad o
   transacción no se convierte en ausencia de datos.
4. `contractors/services/{centrales_riesgo,predecision}.py` entrega al motor
   existente los módulos admitidos. Un módulo ausente mantiene la trazabilidad
   en el snapshot, no un objeto vacío disponible. El perfil no certifica las
   fuentes para decisión definitiva, ni permite decidir con fuente única.
   El expediente queda para revisión manual aun con ambos insumos, porque
   la semántica y vigencia contractual del modelo no están ratificadas.

## Matriz sintética

Caso base: ingreso verificado de COP 10.000.000; cuotas HDC+ explícitas de
500.000 y 0; puntaje PN 667. El cálculo es del Core, no una fórmula nueva.
En cada fila calculable se verifica también revisión operativa, repetición
sin nueva petición, ausencia de aprobación interna y de originación.

| Respuesta de prueba | Capacidad mensual COP | Externo MiDecisor | Score interno | Resultado |
|---|---:|---:|---:|---|
| HDC+ 13 completo y HC14/TX05 enriquecido | 2.500.000 | 667 | 710,76 | Revisión manual |
| HDC+ 14 con las mismas obligaciones y HC14/TX05 enriquecido | 2.500.000 | 667 | 710,76 | Revisión manual |
| Solo obligaciones; score ausente, marcado sin información o módulo contradictorio | 2.500.000 | No usable | Indeterminado | Revisión manual |
| Solo puntaje; obligaciones ausentes, parciales, ambiguas o incoherentes | Indeterminada | 667 | Indeterminado | Revisión manual |
| HDC+ 14 y HC14/TX05 sin módulos | Indeterminada | No usable | Indeterminado | Revisión manual |
| TX contradictorios | No se admite el par | Error permanente | No calculado | Sin aprobación |
| TX23 | No se admite el par | Error transitorio | No aplica | Sin reintento en el cliente |

La predecisión de las primeras cinco filas es `REQUIERE_REVISION_MANUAL`;
la solicitud persiste `EN_REVISION` (constante `Estado.EN_REVISION_MANUAL`).
No se acredita un resultado externo.

## Parámetros para revisión, no para activar

| Ambiente | Perfil y controles |
|---|---|
| Laboratorio | Configuración de prueba sobre Django, SQLite en memoria, respuestas JSON sintéticas en el transporte y OAuth simulado. Bloqueo de conexiones de red. Identificador de la solicitud temporal únicamente dentro de la prueba. |
| DEMO/UAT | `DATACREDITO_ENVIRONMENT=uat`. `PRESTADORES_CENTRALES_ENRIQUECIDAS_UAT_ID` vacío por defecto. Solo una referencia exacta activa el tratamiento indicativo; no habilita consultas. Exige configuración explícita, endpoints del ambiente y el perfil de abajo, sin parámetros HDC adicionales. Mantener ambos flags de consumo apagados para esta preparación. |
| Producción | `DATACREDITO_ENVIRONMENT=prod`. Dejar la referencia UAT vacía. El perfil enriquecido no opera en prod, incluso si se copia esa referencia. Conservar los flags y la clasificación R14. Revisión de parámetros pendiente; no hay habilitación ni cambio del servidor. |

- HDC+ PN: ficha DEMO HPN REST, líneas 39–41 y 67–68, acredita
  `CONEXRED-01` / `42` en UAT. El perfil local anterior declaraba `Canal-01`.
  Manual HistorialCreditoServicio pp. 13 y 29: cabeceras obligatorias y
  consulta efectiva sin información entregable por canal para 14. Swagger
  REST líneas 43–58 y colección HPN REST EJEMPLO muestran
  `DATACREDITO_HDC_PRODUCT_ID=64` e `DATACREDITO_HDC_INFO_ACCOUNT_TYPE=1`.
  Son ejemplos y valores del perfil sintético; falta el anexo o registro de
  alta que los asigne, con canal, parámetros, IP y vigencia productivos.
- MiDecisor PN: ficha DEMO líneas 9–19, Swagger MiDecisor líneas 409–418
  y 2003–2005 y DecisorServicio p. 12: ruta PN, datos digitados, score
  numérico y semántica transaccional de TX. No trasladar 42. Falta registro
  de parametrización del suscriptor con modelo y versión, escala y sentido,
  excepciones y vigencia. 0–1000 es el intervalo interno de ensayo y 30 días
  es una referencia local de reutilización, no garantías del producto.
- Endpoints R14 en `integrations/datacredito/settings.py`: UAT en
  `uat-api.datacredito.com.co`; producción HDC+ en `api.datacredito.com.co`
  y MiDecisor en `prod-api.datacredito.com.co`. Rutas respectivas
  `/cs/credit-history/v1/hdcplus` y `/co/cs/midecisor/v1/client`.
  Tener las rutas en código no acredita la suscripción productiva.
- Verificación local sin consumo: `python manage.py verificar_readiness_datacredito`.
  Revisar `DATACREDITO_{HDC,DECISOR}_{CLIENT_ID,CLIENT_SECRET,TOKEN_USERNAME,TOKEN_PASSWORD}`,
  `DATACREDITO_HDC_{SERVICE_USER,SERVICE_PASSWORD,SERVER_IP_ADDRESS,CHANNEL_NAME,CHANNEL_TYPE,PARAMETERS_JSON}`,
  clave documental propia y consentimiento. Según la ficha faltaban usuario
  y contraseña explícitos del token DECISOR. No copiar valores heredados.
  La verificación técnica no sustituye la acreditación contractual.
- Operación futura: recuperar los soportes de alta en custodia de Aprobado,
  verificar contrato e ingreso vigentes, consentimiento para ambas fuentes,
  operador, IP, finalidad, ventana y presupuesto. Como máximo una consulta
  por fuente previa autorización; detenerse y conciliar si el resultado es
  incierto. No existe autorización de ejecución en este cambio.

## Evidencia reproducible del candidato

Django: 131/131 pruebas, sin incidencias en system check, SQLite en memoria
con migraciones de prueba; conexión externa bloqueada y archivos temporales
de ensayo. Sin prueba en PostgreSQL ni validación de cuenta o tráfico externo.
Sin migraciones nuevas, despliegue, llamadas reales ni cambios de fórmulas.

| Suite | Aprobadas |
|---|---:|
| contractors.tests.test_enriquecidos (nuevas) | 22 |
| integrations.tests.test_midecisor_clasificacion | 31 |
| integrations.tests.test_midecisor_shadow | 23 |
| integrations.tests.test_hdcplus_normalizacion_dual | 5 |
| integrations.tests.test_datacredito_snapshot_v2 | 22 |
| contractors.tests.test_pipeline_financiero_e2e | 28 |

Resultado de esta ejecución: 22 nuevas y 109 regresiones. No sumar las 26
del antecedente. Para reproducir, usar esas seis etiquetas con el runner
Django en un entorno aislado sin .env, con red denegada y base desechable.
Las pruebas nuevas simulan exclusivamente sesión HTTP y token: ejecutan clientes,
sanitización, normalización, adaptador, persistencia, motor y revisión. No se
ha probado la parametrización productiva ni se ha asignado un expediente real.

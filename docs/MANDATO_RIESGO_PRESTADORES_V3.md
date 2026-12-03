# Mandato crediticio de Prestadores de Servicios

**Versión de revisión R1 · 27/11/2026 · No constituye autorización de operación.** Una respuesta favorable de V3 es una aprobación interna condicionada a la confirmación del pagador. Ni el score, ni una simulación, ni esa aprobación prueban firma, originación o transferencia.

**Identidad del mandato:** política `prestadores-score-prod-v3-decision`, decisión `prestadores-decision-v1`, score `prestadores-score-dual-v2`, financiera `prestadores-prod-v1`. Último checkpoint acreditado: V1 ID 1 activa, V2 conservada, V3 ID 4 publicada inactiva, financiera ID 2. Base productiva declarada `e5180b2`; piloto individual local `4c60ab4f`; cierre técnico de centrales `ccf39438`. No hubo lectura ni escritura productiva en este cierre. La fecha del documento no activa la política. V2 de ingreso no es la versión del algoritmo de score.

## Expediente y fuentes

Persona natural prestadora bajo contrato de servicios vigente, con empresa pagadora identificada y convenio aplicable. Deben concordar titular, contratante, fechas, honorarios, periodicidad y saldo contractual; el último flujo documentado debe respaldar la última cuota. Saldo por cobrar y efectivo recibido no son equivalentes. Se requieren frente/reverso de cédula, contrato y certificado bancario, análisis contractual completo y coherente, simulación confirmada compatible y consentimiento de centrales vigente para el titular/expediente. La captura/OCR no verifica identidad por sí sola. Para el piloto individual, además: solicitud elegible sin gates incompatibles, adopción y reserva auditadas, sin activar globalmente V3.

**Ingreso (orden efectivo):**

1. Primero, ingreso neto documental `MANUAL_VERIFICADA` del mismo expediente: registro vigente a la fecha de corte, versión no invalidada, evidencias disponibles y hashes coincidentes. Se usa su monto, **sin descuento del 25 %**. Es el único ingreso que permite aprobación definitiva automatizada.
2. Sin él, únicamente bajo política de ingreso publicada/adoptada y contrato utilizable (honorarios positivos, fechas, análisis y hash, horizonte y plazo válidos): MiDecisor solo puede aportar estimado si la semántica publicada es `NETO_MENSUAL_ESTIMADO` y el módulo válido está vinculado a un snapshot autorizado. Se usa el menor entre neto estimado y honorarios mensuales; vence al primero entre contrato y snapshot. En la definición de origen la semántica es `NO_CONFIRMADA`: no habilitar esta rama por encontrar un número en el payload.
3. En ausencia de ese estimado admisible, **honorarios mensuales × 0,75**; descuento contractual aprobado del 25 %, redondeo hacia abajo a centavos, vigencia hasta fin de contrato y revalidación del contexto. Es estimación para evaluación preliminar, no gasto cobrado, ingreso acreditado, umbral de capacidad ni permiso de aprobar. Sin evidencia suficiente el ingreso no es determinable.

**HDC+** acredita obligaciones, carga mensual completa y señales de mora; no suma puntos de score por sí mismo. Un HDC 13 exige comprobar la completitud; 14/SIN_INFORMACION no es deuda cero. **MiDecisor PN** aporta el score del proveedor y módulos válidos. HC13/TX01–02 requiere contenido utilizable; HTTP 200, HC14/TX05 o un score experimental no satisfacen el requisito. No sumar cuotas de ambas fuentes. Vigencia parametrizada: 30 días por fuente, no una licencia para consultar o reutilizar sin consentimiento. Reservar por huella; cotejar ambiente, servicio, titular, autorización y evidencia de uso; ambas fuentes deben ser utilizables para el mismo caso. Una respuesta parcial, contradictoria o incierta no habilita aprobación; conciliar sin repetición automática de consumo.

## Cálculo efectivo

**Score interno, 0–1000.** MiDecisor 45 %, capacidad 30 %, comportamiento documental/digital 8 %, riesgo/coherencia 12 %, referencias opcionales 5 %. HDC directo, DataCrédito legacy y geografía: 0 %. Comportamiento puntúa seis señales del expediente (documentos, análisis, autorización, coincidencia documental, capturas y formulario). Riesgo usa hechos de concordancia documental y análisis contractual, no un puntaje ficticio de IP/dispositivo. Componentes opcionales no disponibles redistribuyen su peso proporcionalmente entre los puntuables; nunca sustituyen una central obligatoria. El motor suma componentes por sus pesos efectivos y redondea a dos decimales; la banda usa la parte entera del score final. Mora/consultas recientes se tratan conforme a las señales del Core: 90 días y 6 consultas son referencias históricas, no exclusiones automáticas.

**Capacidad: dos cifras que no deben intercambiarse.** Sea I el ingreso evaluable mensual, H la cuota mensual HDC acreditada y Q la cuota nueva real simulada, con cargos financiados. Hoy el componente no incorpora otros compromisos adicionales a H. En el **score**, la relación es (H + Q) / I; queda para una nueva cuota como máximo max(0; 0,30 × I − H). El componente puntúa max(0; 1 − relación/0,30) × 1000, con los redondeos del Core. Exceso de capacidad lleva a revisión, no rechazo. Para dimensionar la **oferta**, la función separada calcula max(0; I − H) × 0,30. Así, con I=$10M y H=$100.000, la capacidad del score es $2.900.000 y el techo de oferta $2.970.000; en el caso probado la cuota fue $616.147,46. El segundo techo no rescata una predecisión no favorable.

| Banda | Score interno entero | Máximo base COP | Máximo meses |
|---|---:|---:|---:|
| Premium | 850–1000 | 10.000.000 | 8 |
| Alta | 750–849 | 8.000.000 | 8 |
| Media | 680–749 | 5.000.000 | 8 |
| Entrada | 600–679 | 3.000.000 | 6 |
| Revisión | 0–599 | Sin oferta automática | 0 |

**De tope a oferta.** La sugerencia del score contempla solicitud, política, banda, saldo contractual pendiente y capacidad teórica. La oferta sobre predecisión favorable comprueba evidencias vigentes; acota plazo por solicitud, producto, política, banda y último flujo contractual. Sobre el menor monto entre solicitado y límites de producto/política/banda, busca en centavos la mayor base cuya cuota real cabe. Si ni el mínimo cabe, no eleva el monto para alcanzar el piso. La sugerencia, la oferta calculada y el monto desembolsado son distintos.

**Financiera vinculada:** base de $1M a $10M, de 1 a 8 meses; tasa fija **2,20 % mensual**. Sobre la base: originación 10 %, fondo de garantía 2 %, seguro de vida 0,3711 % (componente único financiado, no una prima mensual recurrente). IVA 19 % **sobre originación**, no sobre capital. El Core redondea cada componente a centavos y los suma al monto base para obtener capital financiado. Simulador y oferta llaman a la misma función de cuota fija sobre ese capital; total proyectado = cuota × plazo. El plan del Core distribuye intereses y amortización por periodo y cierra el saldo final. Sin otras retenciones acreditadas, neto **previsto** = base finalmente ofertada/aceptada, no capital financiado ni necesariamente el monto inicialmente pedido. Solo el comprobante conciliado acredita el desembolso efectivo. No añadir interés moratorio ni cargos por incumplimiento; saldo vencido/días de mora son seguimiento, no un precio nuevo.

## Matriz de decisión

| Condición | Fuente | Regla efectiva | Resultado | Justificación | Ratificación |
|---|---|---|---|---|---|
| Caso elegible, mandato y actor válidos, predecisión favorable completa, oferta vigente, ingreso documental, sin revisiones/subsanaciones | Auditoría, contrato, ingreso y decisor V3 | Todos los requisitos, no alternativas | FAVORABLE interno → pendiente de confirmación de empresa | La decisión no sustituye pagador, firma ni transferencia | Mandato técnico aprobado 18/10; operación pendiente |
| Falta o contradicción en fuente obligatoria, ingreso o evidencia | Snapshots oficiales y auditoría | No imputar cero, puntos ni ingreso | NO_EVALUABLE en la capa correspondiente; V3 deriva a REVISIÓN | Faltan hechos utilizables | Tratamiento conservador acreditado |
| Error temporal, demora o intento incierto | Reserva y auditoría técnica | No repetir consumo ni resolver en sentido crediticio | Conciliación/revisión; no rechazo | Un timeout no acredita ausencia de consumo | Acreditada |
| Conflicto contractual, revisión/subsanación abierta, banda de revisión o carga excesiva | Contrato, score y gates | No emitir aprobación definitiva | REQUIERE_REVISION | Revisión permite subsanar, no omitir fuentes ni aprobar un no evaluable | Acreditada |
| Banda sin oferta, plazo insuficiente o cuota del mínimo inviable | Motor de oferta/horizonte | No hay combinación admisible | SIN_OFERTA en cálculo; puede quedar NO_EVALUABLE si el wrapper exige predecisión favorable | No hay monto/plazo otorgables; no es denegación definitiva | Acreditada |
| Causal explícitamente aprobada, versionada y publicada | Catálogo del mandato | Hoy **[]** | RECHAZO automático no habilitado por causal real | Score bajo, error, mora o incertidumbre no crean causales | No aplica hoy; ninguna ampliación propuesta |

## Discrepancias comprobadas

- Las copias Excel del repositorio original y Descargas difieren en las entradas ilustrativas B17 y B19 (2,4M/10M frente a 2,8M/1,8M); no son parámetros. En ambas, «Bandas y Reglas» menciona 25 % de carga; B10 y el Core usan 30 %. El 25 % contractual de V3 tiene otra base y finalidad.
- En «Simulador Fintech», la tabla auxiliar usa Alta 7,5M, Media 6 meses y Entrada 2,5M/4; sus propias fórmulas B24/B27 y la definición ratificada usan 8M, 8 meses y 3M/6, respectivamente. La preselección «Rechazado» bajo 600, la resta geográfica de 80 bajo 600 y la recomendación de enviar a firma no son reglas operativas V3.
- El Excel usa PV/PMT sobre la base y saldo disponible; el Core financia cargos y comprueba la cuota efectiva además del control de carga total del score. El libro ilustra device/IP/OTP y consultas a 90 días: el componente real usa evidencia del expediente y el resumen HDC disponible cuenta huellas del semestre. No usar esas sugerencias como puntaje o causal.
- La configuración preliminar 500.000–3M al 1 % mensual y los plazos DEMO no son condiciones ratificadas. La documentación del decisor habla de un límite del 30 %; no implica que las dos fórmulas de capacidad sean idénticas. No se modificó ninguna.

## Casos sintéticos

COP; I = ingreso documental disponible como evidencia, H = carga usada en auditoría, C = capacidad mensual **del score**, no la cuota ofrecida. Los guiones son valores no determinados/no emitidos, no ceros. Todos solicitaban a 6 meses. No hubo consumos externos, aprobación del pagador, creación de crédito ni transferencia.

| Caso | I | H | C | Score interno / banda | Solicitado | Oferta / meses | Cuota | Resultado y motivo |
|---|---:|---:|---:|---|---:|---|---:|---|
| Premium | 10.000.000 | 0 acreditado | 3.000.000 | 921,12 / Premium | 3.000.000 | 3.000.000 / 6 | 616.147,46 | Favorable interno; fuentes completas, cuota viable |
| Buen score externo sin capacidad | 1.100.000 | 100.000 | 230.000 | 669,70 / Entrada | 3.000.000 | — | — | MiDecisor 999 no compensa la cuota solicitada; revisión |
| Contrato próximo a terminar | — | — | — | — | 3.000.000 | — | — | A un día del fin, el validador rechaza el plazo de 6 meses antes de auditar score; no es rechazo crediticio |
| Endeudamiento elevado | 10.000.000 | 4.000.000 | 0 | 646,49 / Entrada | 3.000.000 | — | — | La deuda existente ya supera el límite; revisión |
| HDC sin información | 10.000.000 | — | — | — | 3.000.000 | — | — | Sin cuota acreditada: no evaluable/revisión |
| MiDecisor HC14/TX05 | 10.000.000 | — | — | — | 3.000.000 | — | — | Aunque el fixture HDC contiene cuota, no se concluye evaluación dual; sin score utilizable |
| Solicitud superior a la banda | 10.000.000 | 100.000 | 2.900.000 | 616,12 / Entrada | 9.500.000 | 3.000.000 / 6 | 616.147,46 | Favorable por monto acotado; no se confirman 9,5M |
| Banda sin oferta | 10.000.000 | 100.000 | 2.900.000 | 436,92 / Revisión | 3.000.000 | — | — | Motor de oferta: SIN_OFERTA; proyección formal: NO_EVALUABLE; decisión: revisión, no rechazo |
| Favorable sujeto al pagador | 10.000.000 | 100.000 | 2.900.000 | 863,23 / Premium | 3.000.000 | 3.000.000 / 6 | 616.147,46 | Se crea el gate interno; confirmación de empresa PENDIENTE, sin originación |

Reproducción: `python manage.py test contractors.tests.test_mandato_riesgo`, únicamente en base de pruebas aislada. `MANDATO_MOSTRAR_CASOS=1` muestra solo resultados sintéticos. Las pruebas reutilizan el simulador, snapshots, score, oferta y decisor; el caso de horizonte ejercita la validación previa, no simula una evaluación que el canal no permite.

## Matriz de ratificación

| Regla | Valor actual | Fuente | Decisión requerida |
|---|---|---|---|
| Producto y cargos | 1M–10M, 1–8, 2,20 % mensual; 10 % + IVA sobre comisión, 2 %, 0,3711 % | [Cierre de negocio P0-4C.3](PRESTADORES_P0_4_SIMULADOR.md); [parámetros](parametros_prestadores_prod_aprobados.json) | YA RATIFICADA CON EVIDENCIA; no votar nuevamente |
| Score, bandas, fuentes y capacidad | Pesos, bandas y tratamientos anteriores; 30 % con bases de score y oferta distintas | [Definición ratificada](parametros_score_prestadores_prod_pendientes.json); [comparativo de parámetros](PRESTADORES_P0_5B1_HARDENING.md) | YA RATIFICADA CON EVIDENCIA; no sustituir por Excel |
| Ingreso y descuento | Prioridad documental; descuento 25,00 % solo en estimación contractual | Autorización PM P0-D2, financiera 2; `ingreso_evaluable.py` y publicación versionada | YA RATIFICADA CON EVIDENCIA; conservar vigencias y controles |
| Mandato interno y límites | Favorable solo con evidencia completa; pagador separado; exclusiones vacías; no introducir mora adicional | [Decisor](PRESTADORES_DECISOR_V3.md), [reglas](politica_decision_prestadores_v3.json), checkpoint Mutuo/roadmap | YA RATIFICADA CON EVIDENCIA en el alcance documentado; no equivale a operación live |
| Texto institucional consolidado R1 y autoridad del primer caso | Política 4 + financiera 2 + versiones anteriores; sin facultad global | Este mandato, [piloto individual](PRESTADORES_V3_PILOTO_INDIVIDUAL.md), cierre HDC-MID | IMPLEMENTADA, PENDIENTE DE RATIFICACIÓN: registrar conformidad con esta versión, responsables efectivos y referencia/fecha. La ventana exige autorización separada |
| Aplicar estimación MiDecisor como si fuera documental, introducir exclusiones, mora o cargos | No habilitado | Reglas de ingreso, catálogo vacío y decisión PM | NO APLICA. PROPUESTA NUEVA: ninguna |

**Quién decide y qué falta.** Presentar R1 al representante legal con quien ejerza efectivamente la responsabilidad financiera y el PM. Registrar identidad funcional de quienes ratifican, fecha, versión/commit y alcance; consignar reservas expresas. No se presume un comité ni se firma por ellos. No solicitar reaprobar parámetros ya ratificados. Antes de autorizar operación real siguen separados: habilitación de producto/canal/finalidad y caso con consentimiento para ambas fuentes, facultades del operador/técnico, presupuesto y aislamiento. Ni esta ratificación ni la homologación local levantan esos controles.

**Trazabilidad.** Excel rector contrastado en lectura: `Score_Ajustado_Politica_Aprobado.xlsx` del proyecto original, SHA-256 `c36283d8d9f181e0f025d129a7789db3cd36745fefbc1a9a3ac0a1a59029fdde`. Fuentes de ejecución: `contractors/score/{motor,componentes,politica}.py`, `contractors/services/{ingreso_evaluable,endeudamiento,politica_financiera_prestador,oferta_financiera,decision_definitiva}.py` y `gestion_creditos/services/condiciones_financieras.py`. Publicación y prueba dual previas: `docs/CIERRE_HDC_MID_2026_11_26.md` en `ccf39438`. Ningún valor de un fixture sustituye a una publicación efectiva.

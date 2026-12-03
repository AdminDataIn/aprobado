# APROBADO-03-MUTUO-V2 | Matriz contractual vigente al 24/11/2026

Base `7327bae01e5b5382bc2c79cfaea483a91255d8b8`. Original conservado sin
editar: `templates/pagares/mutuo_prestadores_v2.0.docx`, SHA-256
`40a13fc05b1acbb948df8725fd92d735b737e9eb25dbde148b09312ee994d00e`.
Esta matriz actualiza el mapeo de los informes históricos del 7 de noviembre.
No acredita autorización para firma real.

## Variables del original

`RESUELTO` identifica una ruta implementada; exige evidencia vigente y no
certifica que todos los expedientes tengan el dato. Hay 19 rutas resueltas
(18 datos y el espacio reservado de firma) y 14 pendientes.

| Sección | Variable | Origen Django | Fuente autorizada | Formato | Validación | Estado |
| --- | --- | --- | --- | --- | --- | --- |
| I · Mutuante; mandato | `mutuante_nombre` | `identidad_acreedor_documental().nombre` | Identidad institucional del generador vigente | Razón social | Texto no vacío; no toma del solicitante | RESUELTO |
| I · Mutuante; mandato | `mutuante_nit` | `identidad_acreedor_documental().nit` | Identidad institucional del generador vigente | NIT con DV | Literal institucional existente; no inferir del pagador | RESUELTO |
| I · Mutuante | `mutuante_ciudad` | `PRESTADORES_MUTUO_ACREEDOR` / `APROBADO_DOMICILIO` | Evidencia de domicilio institucional | Texto | Configuración aprobada explícita; no valor por defecto | REQUIERE_DECISIÓN_DOCUMENTAL |
| I · Mutuante | `mutuante_representante` | `PRESTADORES_MUTUO_ACREEDOR` / `APROBADO_REPRESENTANTE_LEGAL` | Representación vigente acreditada | Nombre | No aceptar un marcador de cargo como nombre | REQUIERE_DECISIÓN_DOCUMENTAL |
| I · Mutuario; mandato | `mutuario_nombre` | `CreditoLibranza.nombre_completo` | Expediente originado y versionado | Nombre completo | Concordancia de origen y versión; no se usa OCR como identidad | RESUELTO |
| I · Mutuario; mandato | `mutuario_documento` | `CreditoLibranza.cedula` | Identificación del expediente originado | Texto documental | Titular del mismo origen; no inferir ni corregir | RESUELTO |
| I · Mutuario; mandato | `tipo_vinculo` | `CreditoLibranza.tipo_contrato` | Contrato de servicios del expediente | Texto | No vacío; versión aprobada | RESUELTO |
| I · Contratante | `empresa_contratante` | `CreditoLibranza.empresa.nombre` | Empresa vinculada al expediente y pagador | Texto | Misma empresa del origen | RESUELTO |
| I · Vinculación; mandato | `numero_contrato` | Sin atributo verificado en el DTO | Referencia auténtica del contrato del prestador | Texto | No usar ID técnico u OCR sin acreditación | FALTA_IMPLEMENTACIÓN |
| I · Vinculación | `cargo` | `CreditoLibranza.cargo_actividad_contractual` | Expediente aprobado | Texto | Texto no vacío | RESUELTO |
| I · Vinculación | `ingreso_neto` | `obtener_ingreso_neto_vigente` | Ingreso neto verificado, vigente y ligado al expediente | COP a dos decimales | Positivo; no sustituir por honorarios brutos o inferidos | RESUELTO |
| I · Contacto | `direccion` | `CreditoLibranza.direccion` | Dato persistido del titular | Texto | No vacío, sin marcadores | RESUELTO |
| I · Contacto; mandato | `ciudad` | Sin domicilio municipal acreditado en el expediente | Domicilio verificado del titular | Municipio | No usar municipio de la empresa o inferir de la dirección | FALTA_IMPLEMENTACIÓN |
| I · Contacto | `telefono` | `CreditoLibranza.telefono` | Contacto del titular persistido en el origen | Texto | Reutiliza el dato aprobado; no rellena un faltante | RESUELTO |
| I · Contacto | `correo` | `CreditoLibranza.correo_electronico` | Contacto del titular persistido en el origen | Correo | Sin sustitución; no constituye validación del firmante | RESUELTO |
| II · Monto desembolsado; mandato · monto total | `monto_desembolsado` | Sin abono efectuado antes de la firma | Transferencia conciliada; no `OrigenCreditoPrestador.monto_base` | COP a dos decimales | No equiparar efectivo entregado, base autorizada y total financiado | REQUIERE_DECISIÓN_DOCUMENTAL |
| II · Valor en letras | `monto_letras` | `numero_a_letras` sobre el importe autorizado para ese campo | Misma fuente que el importe correspondiente | Letras, sin duplicar el sufijo fijo M/Cte | Depende del significado aprobado del dato anterior | REQUIERE_DECISIÓN_DOCUMENTAL |
| II · Tasa corriente | `tasa_interes` | `OrigenCreditoPrestador.componentes_financieros().tasa_mensual` | Snapshot y gate de la oferta | % efectivo mensual, 4 decimales | Coincidencia con crédito y gate, no tasa actual recalculada | RESUELTO |
| II · Tasa de mora | `tasa_mora` | Sin fuente contractual versionada acreditada | Expresión o valor aprobados y fecha de vigencia | Según texto ratificado | No deducir de tasa corriente ni de máximos no persistidos | REQUIERE_DECISIÓN_DOCUMENTAL |
| II · Plazo; mandato | `numero_cuotas` | Snapshot `plazo` | Oferta autorizada y originada | Entero positivo | Paridad con crédito, gate y filas del plan | RESUELTO |
| II · Cuota; mandato | `valor_cuota` | Snapshot `cuota_aprobada` | Plan del Core | COP a dos decimales | Paridad con crédito y última cuota del plan; no recalcular | RESUELTO |
| II · Día de pago | `dia_pago` | Sin plan crediticio aprobado antes de firma | Regla del cronograma de crédito autorizado | Entero 1–31 en el original | No usar día de cobro de honorarios si no es la misma regla | FALTA_IMPLEMENTACIÓN |
| II · Inicio; mandato | `fecha_primer_descuento` | `CuotaAmortizacion` se materializa después de la firma | Plan previo a firma por aprobar | DD/MM/AAAA | Fecha válida; no usar fecha de generación o próxima cuota mutable | FALTA_IMPLEMENTACIÓN |
| II · Vencimiento; mandato | `fecha_ultimo_pago` | `CuotaAmortizacion` se materializa después de la firma | Plan previo a firma por aprobar | DD/MM/AAAA | Desde plan versionado; igual o posterior al primer pago | FALTA_IMPLEMENTACIÓN |
| II · Forma de pago | `forma_pago` | `ContractorApplication.forma_pago` solo indica periodicidad de honorarios | Mecanismo de recaudo ratificado | Texto | No convertir periodicidad en mandato bancario | REQUIERE_DECISIÓN_DOCUMENTAL |
| II · Cuenta de abono; mandato · giro beneficiario | `cuenta_abono` | `fuentes_cuentas`, extracción del certificado y configuración del acreedor separadas | Cuentas verificadas para roles distintos | Identificador de cuenta según decisión | No usar dato extraído como prueba de titularidad; no intercambiar cuentas | REQUIERE_DECISIÓN_DOCUMENTAL |
| Mandato · Sede | `empresa_ciudad` | `Empresa.ciudad` del expediente | Empresa del pagador | Texto | No usar como domicilio del titular | RESUELTO |
| Mandato · Acto | `fecha_firma` | `FormalizacionCreditoPrestador.firmada_en` solo después del acto | Evento de firma correlacionado, o semántica pre-firma por decidir | DD/MM/AAAA | No presentar fecha de preparación como firma realizada | REQUIERE_DECISIÓN_DOCUMENTAL |
| Mandato · Destinatario | `empresa_nombre` | `Empresa.nombre` del expediente | Empresa aprobada por el pagador | Texto | Mismo contexto que el contratante | RESUELTO |
| Mandato · Destinatario | `empresa_nit` | `Empresa.nit` | Identificador institucional administrado | NIT | No extraer del PDF como nuevo dato oficial | RESUELTO |
| Mandato · Destinatario | `empresa_representante` | `Empresa.representante_legal` | Registro vinculado al expediente | Nombre | Presencia obligatoria; sin nombre genérico | RESUELTO |
| Mandato · Beneficiario | `runeol_registro` | `PRESTADORES_MUTUO_ACREEDOR.runeol_registro` si se acredita | Constancia institucional vigente o tratamiento jurídico aprobado | Texto | Sin marcador ni registro inferido | REQUIERE_DECISIÓN_DOCUMENTAL |
| Mandato · Firma | `firma_mutuario` | Área reservada del DOCX | Solo acto de firma del titular correlacionado | Vacío al preparar | Toda firma insertada por renderizador se rechaza | RESUELTO |

## Coherencia financiera y anexos

| Dato u obligación | Fuente y control técnico | Límite documental |
| --- | --- | --- |
| Solicitado frente a autorizado | `AprobacionInternaPrestador`: monto/plazo solicitados y monto/plazo autorizados. `construir_expediente_originacion_prestador` exige oferta vigente con el servicio existente; Mutuo comprueba versión de datos/auditoría, configuración, política, monto, plazo y tasa contra el origen. | Los importes pueden diferir; no renderizar el solicitado como aprobado. No reejecutar scoring. |
| Capital financiado, comisión, IVA, fondo, seguro y otros cargos | `OrigenCreditoPrestador.componentes_financieros()` valida huella e integridad. Se verifica paridad de los campos duplicados en `Credito`; `NULL` no es cero. | El DOCX no tiene variables separadas para estos importes. No asumir consentimiento contractual por paridad contable. |
| Valor neto entregado | El monto base es autorización, no evidencia de abono. No se alimentan los dos campos de entrega. | Pendiente resolver cláusula de recibido y distinguir el monto total del crédito en el mandato. |
| Cuotas, redondeos, última cuota y total | `conciliar_plan()` usa exclusivamente `generar_plan_financiero` y `validar_paridad_componentes`: saldos, capital e intereses del Core, con cierre en cero. | El plan monetario no es un anexo jurídico ni acredita fechas de cobro. |
| Calendario | `horizonte_para_solicitud` y `validar_plazo_contractual` controlan en el Core los flujos de honorarios y el límite prudencial del plazo, incluidos aniversarios y parciales documentados. | Esos vencimientos no son las fechas aprobadas de cuotas del crédito. No hay cronograma crediticio versionado pre-firma en este expediente. |
| Anexo n.º 1 | La cláusula segunda exige el plan detallado. Montos calculables sin duplicar fórmulas. | No figura en el DOCX. Pendiente formato aprobado, desglose y fechas. |
| Documento n.º 1 | La cláusula décima cuarta referencia pagaré en blanco y carta de instrucciones. | No están en el original aportado. No adjuntar el pagaré legacy por inferencia. |
| Documento n.º 2 | El original contiene Autorización y Mandato de Pago. | La aprobación del pagador no sustituye el consentimiento del titular ni resuelve los campos ambiguos del mandato. |

### Separación acreditada

| Concepto | Fuente exacta y límite |
| --- | --- |
| Monto solicitado | `AprobacionInternaPrestador.monto_solicitado_snapshot` y `Credito.monto_solicitado`; el anexo rechaza divergencias. |
| Monto aprobado | `AprobacionInternaPrestador.monto_autorizado`, `OrigenCreditoPrestador.monto_base` y `Credito.monto_aprobado`; se exige paridad y versión de oferta, no se reevalúa scoring. |
| Capital financiado | `OrigenCreditoPrestador.capital_total_financiado`, snapshot inmutable validado por el Core. |
| Costos e impuestos | `comision`, `iva`, `seguro_vida`, `fondo_garantia`, `otros_componentes` / `otros_costos_total` del mismo snapshot. Integran el capital financiado; el plan no los cobra de nuevo ni acredita reparto de seguro por cuota. |
| Neto previsto | `monto_base` se muestra solo como escenario de entrega sin otra retención acreditada. No se halló campo de neto conciliado independiente; no completar el marcador de entrega. |
| Efectivamente desembolsado | `confirmar_desembolso_credito_prestador` exige `HistorialEstado.comprobante_pago` para activar. El monto bancario no está estructurado en ese evento. `Credito.fecha_desembolso` es la fecha operativa registrada, no un comprobante de importe ni de fecha valor bancaria. |
| Cuenta beneficiaria de abono | `CreditoLibranza.certificado_bancario` y su metadata de extracción, sin convertir extracción en titularidad verificada. |
| Cuenta/mecanismo de recaudo | Fuente institucional a ratificar por separado; `fuentes_cuentas` no combina extracción bancaria del titular con configuración del acreedor. |

El [texto original y contrapropuesta](PRESTADORES_MUTUO_V2_PROPUESTA_2026_11_24.md)
dejan intacto el DOCX. El Anexo 1 técnico en `services.anexo_mutuo` enlaza la
oferta con la huella y el plan del Core, y muestra fechas proyectadas con una
activación explícita y las reglas existentes. No persiste cuotas, no
autoriza el cronograma y no actualiza un documento firmado.

### Cierre de los 14 pendientes del DOCX vigente

Se acreditaron fuentes y una proyección técnica adicionales, pero ninguna
autoriza completar uno de estos 14 marcadores en el original pre-firma.
Por eso el conteo de variables del DOCX sigue en **19/33**. Las decisiones
A–D se agrupan abajo y no se resuelven añadiendo un valor de ejemplo.

| Variable | Ubicación | Evidencia encontrada | Decisión y recomendación | Si no se resuelve |
| --- | --- | --- | --- | --- |
| `mutuante_ciudad` | Sección I | Configuración documental admite domicilio, sin valor respaldado | D: versión con domicilio institucional certificado | No se produce documento operativo |
| `mutuante_representante` | Sección I | Existe ruta de configuración; el literal genérico no identifica persona | D: designar y acreditar representación vigente | Identificación del acreedor incompleta |
| `runeol_registro` | Mandato II | Campo y fuente de configuración, sin constancia validada | D: confirmar aplicabilidad y constancia o tratamiento aprobado | Mandato no listo para firma |
| `numero_contrato` | Sección I y mandato I | Solo IDs de crédito/pagaré, no número del contrato de servicios | D: obtenerlo del contrato verificado y conservar referencia; no reutilizar ID de crédito | No se identifica el vínculo al que se dirige el descuento |
| `ciudad` | Sección I y mandato I | Dirección libre y municipio de la empresa no acreditan domicilio del titular | D: registrar municipio acreditado por expediente | No rellenar por inferencia |
| `monto_desembolsado` | Sección II, cláusula primera y mandato II | Base aprobada, capital financiado y comprobante posterior son conceptos distintos | A/B: variables distintas para neto previsto, capital y entrega posterior | No afirmar una recepción que no existe ni usar el total equivocado |
| `monto_letras` | Sección II | Helper existente, sin importe jurídicamente apto para ese marcador | A/B: usar el helper sobre la variable que Jurídica ratifique, sin duplicar M/Cte | No convertir a letras un importe no acreditado |
| `tasa_mora` | Sección II | Texto de pagarés generales; sin política específica de V2 | C: adoptar expresión y vigencia de política; sin porcentaje inferido | No se completa la condición de mora |
| `dia_pago` | Sección II | Regla del Core basada en activación o primera cuota forzada | C: aprobar ancla contractual y cómo tratar un cambio de activación | Solo proyección, no fecha de cobro |
| `fecha_primer_descuento` | Sección II y mandato II | Fecha prevista del anexo, y fecha oficial al activar | C: aprobar reconciliación/reconfirmación ante diferencia | No iniciar descuentos con fecha estimada |
| `fecha_ultimo_pago` | Sección II y mandato II | La proyección sigue el mismo ancla mensual; puede cambiar completa | C: ratificar el cronograma definitivo | El anexo no se vuelve exigible |
| `forma_pago` | Sección II | Periodicidad de honorarios no determina mecanismo autorizado de recaudo | B: ratificar canal contractual y su relación con el pagador | No instruir un giro no autorizado |
| `cuenta_abono` | Sección II y mandato II | Referencias de abono y recaudo separables; el marcador actual las mezcla | B: validar cuentas por rol y cambiar el mapeo solo en la nueva versión | No tratar una cuenta como si tuviera ambos destinos |
| `fecha_firma` | Mandato I | `FormalizacionCreditoPrestador.firmada_en` existe solo tras el acto | A: documentar la fecha con evidencia correlacionada; no poner fecha de render | No afirmar firma realizada antes de existir |

## Contradicciones y decisiones para PM, Jurídica y Finanzas

1. **A · Secuencia y fecha del acto.** La cláusula primera dice que el mutuario
   «declara recibir a su entera satisfacción mediante el desembolso
   efectuado». El flujo prepara y firma antes del desembolso. Propuesta
   técnica, sin editar el original: distinguir en el documento previo el
   importe autorizado y las condiciones para la entrega, y acreditar el
   recibo con evidencia posterior de la transferencia. ¿Se autoriza ese
   tratamiento en una versión nueva y qué fecha debe figurar en el mandato?
2. **B · Monto y cuentas del mandato.** El párrafo «Monto total del crédito»
   reutiliza `monto_desembolsado`, y «Cuenta de giro del beneficiario»
   reutiliza `cuenta_abono` de la Sección II. ¿Qué conceptos y cuentas
   verificadas van en cada lugar y cuál es el mecanismo formal de recaudo?
3. **C · Anexos y mora.** ¿Cuál es la versión exacta del pagaré y carta, el
   formato y evento de anclaje del cronograma anterior a la firma, y la
   expresión/valor y vigencia de mora? No se crea un instrumento sustitutivo.
4. **D · Fuentes faltantes.** ¿Qué evidencias acreditan domicilio, representante
   y RUNEOL del acreedor, y dónde deberá registrarse el domicilio municipal
   y número de contrato del titular con procedencia verificable?

Se mantienen separados aprobación interna, confirmación del pagador,
preparación, firma, formalización y desembolso. Seleccionar V2 no desbloquea
la creación de un PDF operativo ni su envío. No hay bypass de configuración.

## Evidencia técnica del candidato

- Respaldo privado de los ocho cambios históricos, con hashes y restauración
  de la base verificada. Se preservaron el DOCX original y los informes de
  39 regresiones previas; no se modificó el worktree histórico.
- 62 pruebas focales acreditadas en PostgreSQL aislado: 61 en la suite y el
  escenario opt-in de calendario completado aparte, con 4/4 casos Chromium.
  En la regresión final de custodia, titular 200, tercero/anónimo 404 y huella
  del PDF íntegra. El selector legacy y Libranza conservan su comportamiento.
  `manage.py check` sin observaciones en la suite y sin nuevas migraciones.
- LibreOffice 7.4.7.2, Docker sin red: original y ensayo sintético, siete
  páginas cada uno, sin pérdida de párrafos ni diferencias alfanuméricas.
  Preservados membrete, tablas y espacio de firma; ningún marcador pendiente
  en el ensayo. No equivale a provisionar el conversor en el VPS.
- Se registran las huellas de plantilla, DOCX renderizado, contexto,
  snapshot financiero y PDF generado. La reutilización vuelve a cotejar
  la custodia; no reemplaza documentos previos ni convierte dos veces.
- Configuración futura: `PRESTADORES_DOCUMENT_VERSION` (por defecto
  `prestadores-1.0`) y ruta absoluta de
  `PRESTADORES_DOCX_PDF_EXECUTABLE`. Configurar no autoriza la firma.

Gate de preparación técnica local: PASS. Gate de publicación para
formalización real: BLOCKED por las decisiones anteriores. No se usaron
datos personales, servicios externos, firmas reales ni desembolsos.

## Seguimiento 24/11/2026

Anexo 1 técnico, texto de propuesta y expediente sintético preparados sobre
`410978c`. PostgreSQL aislado: 22/22, incluida vinculación a la oferta,
desalineación rechazada, fecha requerida, corte 14/15, ancla del día 31 y
bloqueo de envío real intacto. Sin migraciones.

Expediente `APROBADO_Mutuo_V2_Borrador_20261124.pdf`, fuera de Git, 11
páginas revisadas: liquidación, Anexo 1, siete páginas de Mutuo/mandato
originales con campos sintéticos y dos de pagaré/carta 1.0 de referencia.
SHA-256 `206b7b8d6f05496bccb3454435b050bf7da7ff3491faf09be261d4d9a6e04f60`.
Generado por `diagnosticos/generar_expediente_mutuo_v2.py` con la imagen
local acreditada de LibreOffice sin red; todas las páginas identifican el
borrador como no firmable. Plan y sección II concilian las cuotas y las fechas
del ensayo; la carátula advierte dónde el original aún mezcla los importes.
No hay comprobante ni constancia de desembolso fabricados.

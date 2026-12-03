# Mutuo V2 | Propuesta para revisión

**BORRADOR NO AUTORIZADO PARA FIRMA.** No sustituye el DOCX custodiado.
Las secciones propuestas requieren aprobación expresa y versión documental
nueva. Para revisión de la secuencia, véase el [Código Civil, artículos
2221 y 2222](https://www.cancilleria.gov.co/sites/default/files/Normograma/docs/codigo_civil_pr069.htm).

## Matriz de decisión para Jurídica, Finanzas y PM

Los fragmentos de la primera columna son citas literales del DOCX maestro.
Los saltos HTML separan líneas no necesariamente consecutivas. Las propuestas
de esta matriz no están incorporadas en el archivo que genera Django.

| Texto original exacto | Texto propuesto | Motivo | Impacto | Decisión requerida |
| --- | --- | --- | --- | --- |
| CLÁUSULA PRIMERA – OBJETO: El MUTUANTE entrega al MUTUARIO en calidad de préstamo la suma de dinero descrita en la Sección II, valor que el MUTUARIO declara recibir a su entera satisfacción mediante el desembolso efectuado en la cuenta o medio de pago indicado. La entrega efectiva del dinero constituye plena prueba de la obligación dineraria aquí contraída y habilita la exigibilidad de la presente obligación. | «Este documento registra las condiciones de la oferta de crédito aceptada, con el monto autorizado, el capital financiado, los cargos discriminados y el valor neto previsto. La autenticación del firmante y la firma no constituyen constancia de entrega ni declaración de recibo. El desembolso se realizará después de la firma y de los controles de formalización, mediante abono a la cuenta del titular previamente verificada. La entrega se acreditará mediante el comprobante conciliado, asociado al crédito, con fecha, referencia e importe efectivamente abonado. Antes de esa entrega no se registrará el crédito como desembolsado ni se iniciará el cobro.» | Firma anterior a transferencia; el monto de oferta no acredita entrega. | Se separan oferta y comprobante; el texto de mérito ejecutivo también requiere revisión de coherencia antes de publicar. | **A · Jurídica/Finanzas:** aprobar tenor y momento del acto, evidencia de abono y relación con exigibilidad. |
| Ciudad y fecha: {{empresa_ciudad}}, {{fecha_firma}} | «Ciudad del pagador: [sede acreditada]. Fecha y hora de firma: las que consten en la evidencia electrónica correlacionada.» | La fecha de generación no es la de firma. | Se distingue campo de preparación de auditoría posterior, sin reescribir el PDF firmado. | **A · Jurídica:** aprobar cómo consta la fecha y su zona horaria. |
| Monto desembolsado: $ {{monto_desembolsado}}<br>Valor en letras: {{monto_letras}} M/Cte<br>Monto total del crédito: $ {{monto_desembolsado}} | «Monto aprobado: […]. Capital financiado: […]. Total a pagar: […]. Neto previsto para entrega: […] ([…] M/Cte).» El importe efectivamente abonado consta en el comprobante conciliado posterior. | Un mismo marcador representa conceptos incompatibles. | Los importes no se intercambian ni se multiplican cargos. Conversión a letras del importe que se ratifique. | **B · Jurídica/Finanzas:** ratificar importes, rótulos y fuente del neto, por separado. |
| Forma de pago principal: {{forma_pago}}<br>Cuenta de abono: {{cuenta_abono}}<br>Cuenta de giro del beneficiario: {{cuenta_abono}}<br>Autorizo de forma EXPRESA, IRREVOCABLE y PERMANENTE a su entidad para que descuente de mi salario o mis honorarios netos, en cada período de pago, la suma de $ {{valor_cuota}} a favor de la entidad operadora de libranza indicada en la Sección II. Esta autorización comprende tanto los ingresos derivados de relaciones laborales (salarios) como de relaciones civiles o comerciales (honorarios), según el tipo de vínculo marcado en la Sección I. | «El titular autoriza al pagador identificado a descontar de los honorarios los importes del cronograma aplicable y girarlos al acreedor por el mecanismo de recaudo autorizado. El recaudo se ejecutará después de acreditar el desembolso y comunicar el cronograma definitivo. La cuenta de abono al titular es distinta del mecanismo de recaudo.» | La periodicidad del servicio y la cuenta del titular no acreditan instrucciones de recaudo. | Preserva roles y fuentes; no cambia autorización, irrevocabilidad o duración de facto. | **B · Jurídica/Finanzas:** aprobar alcance, duración, cuenta por rol, canal y ejecución de la instrucción; armonizar cláusulas relacionadas. |
| Día de pago mensual: Día {{dia_pago}} de cada mes<br>Fecha primer descuento: {{fecha_primer_descuento}}<br>Fecha último pago: {{fecha_ultimo_pago}}<br>Fecha inicio descuento: {{fecha_primer_descuento}}<br>Fecha fin descuento: {{fecha_ultimo_pago}}<br>El plan de pagos detallado hace parte integral de este contrato como Anexo N.° 1. | «El Anexo N.° 1 identifica el cronograma y la condición de activación. Si varían las fechas previstas, se aplicará el calendario definitivo solo después de comunicarlo y de obtener la ratificación exigida por la regla aprobada.» | Activación posterior y posible cambio de tramo de vencimiento. | Anexo técnico reproducible, no exigible; no se altera ningún cronograma firmado. | **C · Jurídica/Finanzas:** ratificar formato, ancla, tratamiento de fecha forzada y cuándo se requiere nueva aceptación. |
| Tasa de interés de mora: {{tasa_mora}} — no pactable por encima de la tasa máxima legal certificada<br>En caso de mora —definida como el no pago de cualquier cuota en la fecha pactada— se causarán adicionalmente intereses moratorios a la tasa máxima legal vigente, liquidados día a día sobre los saldos en mora, sin necesidad de requerimiento ni constitución en mora previa, por virtud de la estipulación expresa de este contrato (Art. 1617 C.C.). | «La mora se rige por [expresión contractual aprobada y vigente], aplicable a [base y fechas acreditadas].» No fijar porcentaje en este borrador. | El pagaré legacy no acredita política de mora de V2 ni su vigencia. | No parametrizar la mora mediante la tasa corriente. | **C · Jurídica/Finanzas:** aprobar texto, base, momento y fuente versionada de la tasa. |
| CLÁUSULA DÉCIMA CUARTA – INTEGRALIDAD DEL ACUERDO: El presente contrato, junto con: (i) el Pagaré en Blanco y Carta de Instrucciones (Documento N.° 1) y (ii) la Autorización y Mandato de Pago (Documento N.° 2), constituyen una unidad jurídica inescindible que regula integralmente la operación de crédito. La invalidez de una cláusula no afecta las demás. | Conservar la referencia hasta ratificar la versión del Documento N.° 1 y el alcance del paquete. No adoptar el archivo 1.0 por defecto. | El DOCX no trae pagaré/carta, y la revisión no autoriza anexarlos. | Separación de revisión, pieza contractual y paquete de firma. | **C · Jurídica/PM:** aprobar texto y versión del pagaré/carta, secuencia y manifiesto de piezas. |
| Domicilio: {{mutuante_ciudad}}<br>Representante Legal: {{mutuante_representante}}<br>N.° Registro RUNEOL: {{runeol_registro}}<br>N.° Contrato / Vinculación: {{numero_contrato}}<br>domiciliado(a) en {{ciudad}} | Mantener el texto y completar solo con datos acreditados: domicilio y representación del acreedor, registro cuando corresponda, número del contrato de servicios y domicilio del titular. La referencia del crédito se identifica por separado. | Sin fuentes acreditadas para los cinco campos; pagador, acreedor y titular no son intercambiables. | No se rellena usando IDs técnicos, el municipio del pagador ni valores de ejemplo. | **D · Operación/Jurídica:** aportar certificaciones y referencias del expediente; ratificar aplicabilidad del registro. |

## Cláusula primera

**Original exacto:**

> CLÁUSULA PRIMERA – OBJETO: El MUTUANTE entrega al MUTUARIO en calidad de préstamo la suma de dinero descrita en la Sección II, valor que el MUTUARIO declara recibir a su entera satisfacción mediante el desembolso efectuado en la cuenta o medio de pago indicado. La entrega efectiva del dinero constituye plena prueba de la obligación dineraria aquí contraída y habilita la exigibilidad de la presente obligación.

**Propuesta, no aprobada:**

> CLÁUSULA PRIMERA – OBJETO Y ENTREGA DE FONDOS: Este documento registra las condiciones de la oferta de crédito aceptada, con el monto autorizado, el capital financiado, los cargos discriminados y el valor neto previsto. La autenticación del firmante y la firma no constituyen constancia de entrega ni declaración de recibo. El desembolso se realizará después de la firma y de los controles de formalización, mediante abono a la cuenta del titular previamente verificada. La entrega se acreditará mediante el comprobante conciliado, asociado al crédito, con fecha, referencia e importe efectivamente abonado. Antes de esa entrega no se registrará el crédito como desembolsado ni se iniciará el cobro.

**Justificación y fuente:** la oferta se origina con
`AprobacionInternaPrestador`, autorización del pagador y
`OrigenCreditoPrestador`. La firma se registra en
`FormalizacionCreditoPrestador.firmada_en`. `preparar_transferencia_credito_prestador`
exige firma e identidad y marca `PENDIENTE_TRANSFERENCIA`; después
`confirmar_desembolso_credito_prestador` exige comprobante y crea el
`HistorialEstado` de activación. Este último guarda el archivo y
`Credito.fecha_desembolso` registra la fecha operativa de confirmación.
No hay importe bancario conciliado estructurado entre esos campos.
Ni el monto del Core ni la fecha de la firma acreditan transferencia.
El estado técnico `FIRMADO` y la preparación de transferencia no definen
por sí solos la consecuencia jurídica de la entrega.

## Autorización y mandato de pago

**Original exacto de las líneas que se propone sustituir (secciones I a V):**

> Ciudad y fecha: {{empresa_ciudad}}, {{fecha_firma}}
>
> Respetados señores: Yo, {{mutuario_nombre}}, mayor de edad, identificado(a) con C.C. N.° {{mutuario_documento}}, domiciliado(a) en {{ciudad}}, vinculado(a) con su entidad mediante {{tipo_vinculo}} N.° {{numero_contrato}}, me dirijo a ustedes con plena capacidad jurídica para otorgar la presente autorización irrevocable y permanente en los siguientes términos:
>
> Monto total del crédito: $ {{monto_desembolsado}}
>
> Fecha inicio descuento: {{fecha_primer_descuento}}
>
> Fecha fin descuento: {{fecha_ultimo_pago}}
>
> Cuenta de giro del beneficiario: {{cuenta_abono}}
>
> PRIMERA – AUTORIZACIÓN DE DESCUENTO MENSUAL:
>
> Autorizo de forma EXPRESA, IRREVOCABLE y PERMANENTE a su entidad para que descuente de mi salario o mis honorarios netos, en cada período de pago, la suma de $ {{valor_cuota}} a favor de la entidad operadora de libranza indicada en la Sección II. Esta autorización comprende tanto los ingresos derivados de relaciones laborales (salarios) como de relaciones civiles o comerciales (honorarios), según el tipo de vínculo marcado en la Sección I.
>
> Yo, {{mutuario_nombre}}, identificado(a) con C.C. N.° {{mutuario_documento}}, ratifico de forma expresa la autorización de descuento y el mandato de pago dirigidos a {{empresa_nombre}}, NIT {{empresa_nit}}, a favor de {{mutuante_nombre}}. La empresa pagadora se identifica como destinataria de esta autorización y no figura como firmante de este instrumento. Mi firma electrónica comprende también el Contrato de Mutuo de Dinero que antecede.

**Propuesta, no aprobada:**

> Ciudad del pagador y fecha del acto: ciudad acreditada de la empresa pagadora y fecha de firma que conste en la evidencia electrónica correlacionada. El titular se identifica con sus datos acreditados y con el número de su contrato de prestación de servicios. La obligación de crédito autorizada se identifica por separado.
>
> La Sección II discrimina el capital financiado y el total a pagar según el Anexo n.º 1. El valor neto previsto para entrega se consigna por separado. El mecanismo o cuenta de recaudo corresponde al acreedor y no se usa como cuenta de abono al titular.
>
> PRIMERA – AUTORIZACIÓN DE DESCUENTO: El titular autoriza a la empresa pagadora identificada a descontar de los honorarios de este contrato los valores previstos en el cronograma aplicable y girarlos al acreedor por el mecanismo autorizado. La instrucción de cobro solo se ejecutará después de acreditarse el desembolso y de comunicarse el cronograma definitivo que corresponda a las condiciones ratificadas. Si cambia una condición de la oferta o un vencimiento que deba ser ratificado, no se aplicará el cambio sin el trámite de confirmación aprobado. La empresa es destinataria de la instrucción; su confirmación operativa no sustituye la firma del titular ni la verificación del abono.

**Justificación y fuente:** el DOCX reutiliza el importe de desembolso para
el total del crédito y la cuenta de abono para giro al beneficiario. La
aceptación vigente y el snapshot originado soportan capital, cuota y plazo;
no soportan una cuenta nueva ni el inicio de recaudo. Los vencimientos de
honorarios no son vencimientos automáticos de cuotas. La regla de la
activación calcula fecha 1 del mes siguiente si el día base es 1–14 y
fecha 1 del segundo mes si es 15 o posterior, salvo primera cuota forzada
persistida. El ancla se usa en las cuotas posteriores. Se proyecta desde
una fecha explícita de activación. Si cambia el desembolso y con él la
activación, puede moverse todo el calendario; el Core no reescribe el
archivo firmado ni obliga a que se mueva cuando ambas fechas activan el
mismo tramo. En el ejemplo, 14/01/2027 frente a 15/01/2027 mueve el primer
pago de 01/02/2027 a 01/03/2027 sin alterar importes. Se propone revisión
y, si procede, ratificación antes de exigir el calendario recalculado.

No se aprueba mediante esta propuesta el carácter de la autorización, su
duración, los cobros tras terminar el vínculo ni el tratamiento de mora.
Jurídica debe armonizar las demás cláusulas y notas que remiten a esas
condiciones si elige el nuevo texto.

## Referencias recuperadas y autorización

| Evidencia | Conclusión |
| --- | --- |
| `templates/pagares/pagare_prestadores_v1.0.html`, incorporado en `065b90c` y seleccionado por `generar_pagare_prestador_pdf` para `prestadores-1.0` | Pagaré y carta en un solo archivo vigente en código. Reconoce que firma no es desembolso. No se acreditó su adopción como Documento n.º 1 de V2 ni su autorización actual para un envío real. |
| `pagares/pagare_v1.0.html` y `pagares/pagare_v2.0.html` | Antecedentes generales del pagaré/carta. Contienen reglas textuales de mora; no son una regla cuantitativa, versionada y vigente aprobada para Mutuo V2. |
| `identidad_acreedor_documental` y `PRESTADORES_MUTUO_ACREEDOR` | Razón social y NIT tienen origen en el código vigente. Domicilio, representante y RUNEOL no están acreditados con los valores hallados en el candidato. No se consultó el VPS ni una base de titulares para rellenarlos. |
| Certificado bancario y `fuentes_cuentas` | El certificado persiste y puede aportar un número extraído; no sustituye el cotejo de titularidad. |
| `ConfiguracionPagoBREB` (receptor, entidad y tipo de llave) y configuración Wompi | Son configuraciones existentes del circuito de pagos. No determinan qué cuenta o canal debe quedar escrito en el mandato V2, ni son fuentes del abono al titular. No se leyeron claves ni configuraciones productivas. |
| `Credito.numero_credito` y `Pagare.numero_pagare` | Identifican el crédito y el pagaré, respectivamente. No completan `numero_contrato` del convenio de servicios. No se halló campo acreditado para ese dato o para domicilio municipal del titular. |

**Configuración propuesta, no aplicada:** reutilizar
`PRESTADORES_MUTUO_ACREEDOR` solo para datos institucionales sin fuente
adecuada: domicilio, representante, referencia RUNEOL si aplica y mecanismo
o referencia de cuenta de recaudo, con versión, vigencia, decisión aprobatoria
y referencia documental verificable. No copiar credenciales ni cuentas a
Git. La mora y el anclaje del cronograma requieren versión de política
aprobada, no un valor libre de configuración. El número de crédito no
requiere una fuente nueva; domicilio y contrato de servicios provienen
del expediente individual, nunca de configuración global.

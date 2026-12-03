# Mutuo V2 | Expediente sintético de revisión contractual

**Decisión técnica:** composición directa con pypdf y ReportLab homologada
localmente. **Estado:** borrador para revisión, custodia contractual y firma
bloqueadas. Base local `f4cca1d69f668f19b718b5caabf6778bf1ea2741`;
base productiva acreditada `7327bae01e5b5382bc2c79cfaea483a91255d8b8`.

## Qué se entrega

El DOCX de revisión es una copia editable del original custodiado. El diff
exacto identifica los 27 párrafos cambiados, su página y las dos redacciones.
Se modifican únicamente los textos de `word/document.xml` y se añade la
marca al encabezado repetido de `word/header1.xml`, conservando imagen,
estilos, tablas y secciones. La paginación contractual probada es la del PDF
directo, no una nueva exportación del DOCX.

El maestro técnico se regenera desde el mismo PDF sin datos verificado por
SHA-256. Se eliminan del flujo de texto las regiones cambiadas para componerlas
con el nuevo tenor; no se oculta texto ni se rasteriza. El DOCX y el mapa PDF
usan la misma propuesta. El maestro está incompleto por diseño y no se firma.
Los 57 bloques compuestos conservan tipografía, tamaño, geometría y posición
del bloque original; los tres pasajes del mandato y los textos cambiados
ajustan líneas dentro de las regiones reservadas. No se regeneró ningún PDF
con Word o LibreOffice.

| Entrega | Composición |
| --- | --- |
| Caso base | 11 páginas A4: liquidación, siete páginas de Mutuo y mandato, Anexo 1, propuesta de pagaré y propuesta de carta. |
| Caso extenso | 12 páginas A4: las mismas siete páginas del Mutuo y mandato, más una página del Anexo 1 para fichas de continuación. |

Toda página de los dos expedientes incluye la marca de borrador, incluso si
se separa. Las dos propuestas de integración documentan el punto de partida
Prestadores 1.0, sin incorporar una promesa exigible, monto de cobro, firma o
autorización para diligenciar. La versión jurídica, su carta y la secuencia
de envío siguen pendientes. No se modificó el pagaré vigente, los contratos
firmados ni el servicio de firma.

## Fuentes y distinciones

De los **33 campos originales**, se integran **23** para el borrador: 19 con
las rutas ya inventariadas y cuatro proyecciones técnicas (día de pago,
primer y último descuento a partir del plan; monto aprobado en letras).
Las fechas siguen siendo estimadas hasta aprobación del ancla. El borrador
usa **36 marcadores distintos**: retira cinco del diseño original y agrega
ocho explícitos de importes, cuentas y referencia de crédito. No se cuenta
un marcador de la demo como una fuente acreditada.

El servicio revisa el snapshot y la misma oferta vigente que alimenta el
anexo. Los montos, cargos, cuota y plan no se vuelven a calcular en el
renderizador. Ejemplo base: 1.000.000 COP aprobados, 139.000 de costos
financiados, 1.139.000 de capital financiado, y 1.254.622,32 de total
proyectado; 8 cuotas con cuota de referencia de 156.827,79. El neto de
ensayo (1.000.000 bajo el supuesto de no aplicar deducciones adicionales)
no certifica un importe abonado. El importe efectivo no sale del snapshot
de la oferta y no se diligencia en el borrador.

Las cuentas de ensayo están rotuladas por rol y no son operativas. La
proyección vinculada a un expediente no usa el número extraído del
certificado como prueba de titularidad, ni la periodicidad del contrato de
servicios como mandato de recaudo. No se inventan datos faltantes. Tampoco se
usa el número del crédito para reemplazar el número del contrato de servicios.

## Lista exacta para PM y Jurídica

| Quién acredita | Dato o decisión pendiente |
| --- | --- |
| PM / Operación | Domicilio institucional y representante legal vigente del acreedor, con soporte; constancia RUNEOL o decisión documentada de aplicabilidad. Razón social y NIT ya tienen fuente técnica. |
| Operación / expediente | Municipio real del domicilio del titular y número auténtico del contrato de prestación de servicios, extraídos y cotejados contra su evidencia. No se solicitan los datos de identidad ya persistidos. |
| Operación / Finanzas | Cuenta de desembolso con titularidad y referencia de verificación; canal o cuenta de recaudo acreditada del acreedor, con titular, vigencia y autorización. Son dos roles distintos. |
| Finanzas | Regla y fuente del neto previsto, incluido tratamiento de retenciones si aplican, sin inferirlo del monto aprobado. Definir registro de conciliación del abono con referencia, fecha valor e importe efectivamente abonado. |
| Jurídica / Finanzas / PM | Aprobar el texto del diff: entrega, fecha/hora de firma y exigibilidad (A); mandato, duración, roles, importes y canales (B); ancla y ratificación ante cambios, mora, versión del pagaré/carta y orden del paquete (C); fuentes y uso de fichas de continuación integradas al mismo PDF (D). |
| PM / Infraestructura | Acreditar que el VPS se usa bajo el licenciatario de las fuentes, registrar versión y huellas, y confirmar que se entregarán solo documentos con fuentes incrustadas, no TTF ni imágenes distribuidas con los archivos de fuente. |

El número de crédito sale del Core. La fecha/hora del acto y el importe
abonado **no** son valores que el PM deba suministrar manualmente para llenar
el documento. Deben proceder, respectivamente, del evento electrónico
correlacionado y de la conciliación efectiva. La cláusula de mora no se
parametriza ni se define por inferencia; tampoco se ejecuta el calendario
proyectado o se modifica un calendario ya firmado.

## Campos extensos

Primero se compone el texto completo a su tamaño original. Si no cabe, el
motor remite un campo elegible al Anexo 1 mediante un código estable y
reutiliza esa referencia cuando el campo reaparece. En el anexo se imprime
el valor completo en texto seleccionable. El caso extenso valida cinco
fichas: nombre, dirección, monto aprobado en letras, municipio y número
del contrato de servicios. Los importes numéricos, números de identificación,
tasas y firmas no se reemplazan por referencias en este mecanismo.

Para uso futuro, Jurídica debe aprobar la referencia en línea y exigir que
mutuo y fichas se mantengan en el mismo PDF y la misma versión. Si falla un
campo no elegible, un glifo o se agota la región, se detiene la emisión.
Operación debe corregir un error de fuente o pedir un formato aprobado que
acomode el dato válido; no abrevia por cuenta propia ni rechaza el crédito.

## Licencia y verificación

Se verificó la EULA del ZIP de [Aptos 4.40 publicado por Microsoft](https://www.microsoft.com/en-us/download/details.aspx?id=106087)
(`6528fd120e719a9f985e94214eca6887d1653b88456916a792a630b02e95b025`):
instalación y uso en equipos propios (1.a), sin autorización para distribuir ni
sublicenciar los archivos de fuente (1.b). Aptos, Aptos Bold y Aptos Display
Bold originales tienen `OS/2.fsType=8`; todos los programas incrustados
efectivos del Mutuo conservan el valor. La
[especificación OpenType de Microsoft](https://learn.microsoft.com/en-us/typography/opentype/spec/os2#fstype)
describe ese valor como incrustación editable, sin restricciones de
subconjunto. Esto acredita el método de incrustación, no una sublicencia ni la
titularidad del VPS. Operación debe instalar desde la descarga oficial bajo
su custodia y documentar la aplicación de la EULA a ese servidor. Se verifican
las huellas en el render; no se incluyeron binarios de fuente en Git.

## Reproducir sin datos reales

1. En desarrollo: `python diagnosticos/expediente_mutuo_revision.py preparar <contextos-de-ensayo.json>`.
2. Con Python en Linux, sin red, entradas de solo lectura y las dependencias
   opcionales ya homologadas: `python diagnosticos/expediente_mutuo_revision.py generar <PDF-nativo-sin-datos> <Aptos.ttf> <Aptos-Bold.ttf> <contextos-de-ensayo.json> <salida-nueva>`.
3. Verificar estructura, fuentes, medidas y contenido con
   `python diagnosticos/verificar_expediente_mutuo_revision.py <PDF-nativo-sin-datos> <contextos-de-ensayo.json> <salida>`.

El caso base y el extenso conservaron **14/14 páginas estáticas** sin
diferencias a 144 dpi fuera de las zonas de composición y de la marca,
**114/114 regiones** verificadas y **23/23 páginas marcadas**. Las fichas
del Anexo se cotejaron con el valor completo y se verificaron las sumas del
plan, el saldo cero de su última cuota y las fuentes incrustadas efectivas.
El PDF de referencia homologado anterior conserva su huella.
En PostgreSQL aislado pasaron **26/26** pruebas focales del delta DOCX,
fuentes, Core, calendario y bloqueo de firma; no se relanzaron las suites
de módulos no afectados.

**Gate:** no activar custodia ni ZapSign hasta resolver la lista anterior.
Este candidato no incorpora rutas, migraciones, reprocesamientos de
documentos ni cambios en otros productos.

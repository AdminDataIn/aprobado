# APROBADO-03-MUTUO-V2 | Composición PDF directa

**Generador de homologación: PASS. Release contractual: BLOCKED.**
Base productiva acreditada: `7327bae01e5b5382bc2c79cfaea483a91255d8b8`.
Base local: `0486d6423372af7fb3cfea3e936e725e7da3c8f9`. LibreOffice no
es el motor de esta ruta ni queda homologado.

## Composición e integridad

- Cotejo del PDF Word original sin datos por SHA-256
  `6af9427eb2e068f5dc7a4ac7b55133ef75f3fefdcc2c6593e3ef9e623ee2aeac`
  y del DOCX jurídico por su huella vigente. El DOCX sigue como fuente
  editable. Las siete páginas del caso aprobado están en las páginas 3 a 9 de
  `APROBADO_Mutuo_V2_Revision_Fidelidad_20261124.pdf`. Se conserva también
  `APROBADO_Mutuo_V2_Comparacion_Visual_20261124.pdf` como evidencia anterior.
- Se comprueban los literales de 46 regiones y 55 ocurrencias de los 33
  campos contra el DOCX. Se quitan operadores de texto del PDF sin pintar
  rectángulos sobre valores ni rasterizar. Se descartan referencias de
  estructura lógica del PDF Word que quedan obsoletas, sin modificar los
  gráficos. El maestro técnico es incompleto por diseño: los pasajes
  variables solo reaparecen al componerlo con los datos.
- Los rótulos, textos fijos y gráficos originales se reutilizan. En la
  primera página se usa la segunda línea de mora del Word de revisión
  aprobado. Se conserva el mismo operador de rótulo de cuotas, con su
  desplazamiento de 12 pt ya observado en ese Word. Se recompone mora
  y se vuelven a componer tres párrafos del mandato dentro de sus líneas
  reservadas. No se reduce fuente ni se agrega una página para evitar
  desbordamientos. El área de firma sigue vacía.
- Se conservan formatos, colores, fondos, logotipo, encabezados, pies,
  márgenes y tablas fuera de las regiones aprobadas de composición.
  Se verificaron esas regiones por píxel a 144 dpi, no solo por número de
  páginas. Dentro de las regiones se comprueban texto exacto, tipografía,
  tamaño, bases y límites, no identidad de kerning o saltos con Word.
  No se acredita equivalencia de etiquetado accesible.
- Todos los PDFs de ensayo nuevos tienen marca visible y seleccionable
  en cada página, incluso separada. El maestro técnico no la contiene.
  Los datos del ensayo equivalente conservan el DOCX rellenado previo
  `c4755ca1f2470fe21d0437fcd3fceea4c145aad7b615bcdd20bf9ddf98c295ed`.

## Herramientas y custodia

Se eligió **pypdf** para editar el flujo y conservar recursos del Word PDF
y **ReportLab** para componer texto seleccionable con TrueType incrustada;
ambas bibliotecas usan BSD ([pypdf](https://github.com/py-pdf/pypdf/blob/main/LICENSE),
[ReportLab](https://docs.reportlab.com/developerfaqs/)). Las versiones
probadas están en `diagnosticos/requirements-mutuo-pdf-ensayo.txt`; no se
modifican las dependencias globales. PyMuPDF se usa solo para comparación
visual local, no para generar el contrato.

El paquete oficial [Aptos 4.40](https://www.microsoft.com/en-us/download/details.aspx?id=106087)
permite instalación en equipos propios y no autoriza distribuir las fuentes.
Se verificó `OS/2.fsType = 8` en el Aptos utilizado, correspondiente a
incrustación editable en la [especificación OpenType](https://learn.microsoft.com/en-us/typography/opentype/spec/os2#fstype).
Esto no reemplaza la confirmación de licencia aplicable al VPS y a la
entrega contractual. No se extrajeron las fuentes de Word, no se
versionaron binarios de fuente, y no se contactaron servicios externos
con el PDF ni los datos. Las variantes Aptos/Aptos Display estáticas
permanecen embebidas tal como estaban en el documento original.

## Reproducción local

1. Con Django y sus dependencias existentes, preparar datos exclusivamente
   sintéticos con `python diagnosticos/ensayar_mutuo_pdf_directo.py preparar <casos.json>`.
2. Usar Python 3.11 en Linux local, con `--network none`, proyecto,
   referencia y fuente en solo lectura y destino de ensayo nuevo. Instalar
   las dependencias de ensayo desde ruedas previamente obtenidas. Ejecutar
   `python diagnosticos/ensayar_mutuo_pdf_directo.py render <PDF-ref> <Aptos.ttf> <casos.json> <salida-nueva>`.
   La imagen de laboratorio anterior se utilizó únicamente por su Python
   Linux; no se ejecutó LibreOffice, Word ni ningún comando de conversión.
3. En el equipo de QA: `python diagnosticos/comparar_mutuo_pdf_directo.py <PDF-ref> <revision-aprobada-11-paginas> <casos.json> <salida> <informe-nuevo.pdf>`.
   El informe usa la revisión Word aprobada identificada por huella.
   El PDF de referencia sin datos y el maestro limpio generado quedan
   como artefactos internos fuera de Git, bajo `output/pdf`.

## Resultado y gate

- **17/17** en Linux: seis renders válidos y once bloqueos previstos.
  Se comprobaron **276/276** regiones de texto y **42/42** páginas sin
  diferencias estáticas a 144 dpi; el caso equivalente a Word tuvo **7/7**
  páginas sin diferencias fuera de las regiones de composición y la banda.
  Se inspeccionaron visualmente las siete páginas y el comparativo.
  Se obtuvo la misma huella en dos renders del caso de referencia.
- Los casos admisibles incluyen apellido compuesto y nombre de 64
  caracteres, domicilio extenso, municipio extenso, referencia de contrato
  extensa, montos pequeños y de 150.750.000 COP con sus letras, y plazos
  de 3, 8 y 24 cuotas. Casos con 36 cuotas aportaron límites; el plazo en
  sí no fue la causal de rechazo. Se bloquearon domicilio demasiado largo,
  valor en letras demasiado largo, combinaciones que no caben en el
  mandato, glifos inexistentes, un control bidi, espaciado no homologado,
  intento de firma insertada y cambios de huella de fuente o maestro.
- Regresiones PostgreSQL aisladas **52/52 PASS**: versión y custodia,
  ownership, concurrencia, barrera de firma, anexo e integración de
  Prestadores y Libranza. El chequeo de Django no reportó problemas.
- **19/33** fuentes contractuales; **14/33** pendientes. El renderizador
  recibe los mismos campos validados; no agrega un camino de escritura
  al motor financiero. Los controles de custodia, idempotencia, privacidad,
  plan del Core y prohibición de enviar V2 permanecen en el servicio
  existente. El PDF demo tiene siete páginas, no es el expediente de
  revisión de once ni pretende ser paquete de firma.
- En el ensayo equivalente el monto aprobado es 1.000.000 COP, capital
  financiado 1.139.000, total a pagar 1.254.622,32, cuota 156.827,79 y
  plazo 8. El mandato sigue usando el literal de monto total con el valor
  base porque el texto no se edita; no debe interpretarse como abono.
- Se conserva la [matriz única A–D](PRESTADORES_MUTUO_V2_PROPUESTA_2026_11_24.md#matriz-de-decisión-para-jurídica-finanzas-y-pm)
  con texto exacto, propuesta, impacto y decisión. No se resolvieron
  decisiones jurídicas por código. El gate sigue bloqueado por esas
  decisiones, evidencia de fuentes y licencia para uso contractual.

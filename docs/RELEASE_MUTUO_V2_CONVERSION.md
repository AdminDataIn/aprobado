# APROBADO-03-MUTUO-V2 | Calificación local de la conversión

**Gate de release: BLOCKED.** Conversión automática de ensayo disponible;
no se autoriza persistencia contractual, firma ni oferta real.

## Referencias y alcance

- Base productiva acreditada: `7327bae01e5b5382bc2c79cfaea483a91255d8b8`.
- Candidatos previos: `410978c1c1edf9ae15bb72e01a405c1fc791fada` y
  `d161ce2cce663d6986b3ecd5076fb82da6559d8f`. La corrección visual nativa
  posterior produjo dos PDFs y un ajuste local de generación DOCX, no otro SHA.
- DOCX jurídico idéntico al maestro y validado por SHA-256 en cada render:
  `40a13fc05b1acbb948df8725fd92d735b737e9eb25dbde148b09312ee994d00e`.
- `APROBADO_Mutuo_V2_Revision_Fidelidad_20261124.pdf` y
  `APROBADO_Mutuo_V2_Comparacion_Visual_20261124.pdf` siguen siendo la
  referencia visual aprobada. No se sobrescribieron. Las 11 páginas de
  revisión son 1 liquidación + 1 anexo técnico + 7 Mutuo/Mandato A4 +
  2 pagaré/carta Prestadores 1.0 de referencia. No definen el paquete
  de firma. El Mutuo y el mandato provienen del mismo DOCX.

## Alternativas

| Ruta | Resultado | Decisión |
| --- | --- | --- |
| DOCX a PDF local con LibreOffice Writer 7.4 y Aptos oficial 4.40 | Completa el render en Debian sin red ni sustitución en los seis documentos de comparación; formalmente no produce el diseño exacto. | Seleccionado solo para ensayo. El servicio de custodia V2 rechaza un binario local no homologado, aunque esté configurado. |
| PDF maestro y campos posicionados | Los marcadores son texto en línea en tablas y párrafos, no widgets. Identidad, domicilio y monto en letras cambian el ancho y pueden continuar en otra línea. | No superponer ni ocultar texto; resolvería el campo solo para valores de ancho fijo y no garantizaría la integridad jurídica general. |
| Otro motor DOCX local | No hay un motor alternativo ya acreditado. Word de escritorio es el instrumento de referencia, no una dependencia de servidor. | Probar un conversor local con licencia aprobada y aplicar el mismo comparador antes de seleccionarlo. No transferir expedientes a terceros. |

Aptos 4.40 provino del [Centro de descarga oficial de Microsoft](https://www.microsoft.com/en-us/download/details.aspx?id=106087).
La EULA del ZIP, secciones 1(a) y 1(b), permite instalar en equipos propios
y no otorga permiso para distribuir ni sublicenciar las fuentes. La prueba
montó la descarga directa en un contenedor local de solo lectura; no extrajo
fuentes de Office ni del PDF. No se incluyen fuentes en Git ni se publican
imágenes con las fuentes. Antes de habilitar un conversor en el VPS, Operación
debe acreditar autorización de instalación y uso allí, más los derechos de
incrustación aplicables a la entrega de PDFs contractuales.

## Evidencia reproducible

1. Generar solo entradas sintéticas nuevas con
   `python diagnosticos/calificar_conversion_mutuo_v2.py preparar <entrada>`.
   Conservar en lectura los DOCX/PDF correspondientes al maestro y al borrador
   corregido. Exportar los cuatro DOCX sintéticos con el mismo Word de escritorio
   del maestro para obtener oráculos de cada caso, nunca para producir créditos.
2. Renderizar los mismos DOCX dentro del contenedor local
   `aprobado-mutuo-libreoffice:test-20261107` (imagen
   `5228dfcfd0c20a12966507cb39c3b4f73c1a20a922521b2e00da1561cb8693c7`).
   Ejecutar `libreoffice --headless --convert-to pdf:writer_pdf_Export --outdir /salida /entrada/*.docx`
   (expandir los nombres desde el shell del contenedor o pasarlos por separado)
   con perfil temporal, red deshabilitada, montajes de entrada y fuentes en
   lectura y única salida temporal. Montar las fuentes oficiales
   bajo `/usr/local/share/fonts/aptos`.
3. Con PyMuPDF, ejecutar
   `python diagnosticos/calificar_conversion_mutuo_v2.py comparar <entrada> <oraculos> <salida>`.
   Mide contenido normalizado y ocurrencias, formato, fuentes, cajas de
   palabras, trazos y franjas; no imprime texto extraído. La igualdad de
   las franjas es una medida raster, no atribuye cada diferencia a un
   elemento concreto del membrete.
4. Para producir el expediente demostrativo con cálculo Core:
   `python diagnosticos/generar_expediente_mutuo_v2.py --fuentes-ensayo <fuentes> <ruta-pdf-nueva>`.
   Requiere Docker local, Django, WeasyPrint y PyMuPDF; conserva A4 en las
   siete páginas interiores. La portada y el índice identifican el uso de
   ensayo. Word y PyMuPDF son herramientas de calificación; no se incorporan
   como dependencias de ejecución productiva.

| Entrada | Páginas Word y Writer | Párrafos conciliados | Desplazamiento vertical máximo (pt) | Diseño exacto |
| --- | --- | --- | --- | --- |
| Maestro sin rellenar | 7 / 7 | 122/122 | 1,89 | No |
| Caso del PDF de revisión | 7 / 7 | 121/121 | 1,89 | No |
| Caso corto, 3 cuotas | 7 / 7 | 121/121 | 1,89 | No |
| Caso compuesto, 8 cuotas | 7 / 7 | 121/121 | 1,89 | No |
| Caso largo, 24 cuotas | 7 / 7 | 121/121 | 1,97 | No |
| Estrés de textos e importe, 36 cuotas | 7 / 7 | 121/121 | 2,05 | No |

En las seis conversiones, Aptos/Aptos Display quedaron incrustadas y las
cajas de texto no mostraron salidas de página ni solapes significativos.
El tamaño de página es A4, pero redondea distinto. Dos páginas difieren en
trazos; los tamaños tipográficos y las franjas rasterizadas tampoco son
idénticos. No se han reducido fuentes para resolver desbordamientos. No se
interpreta este resultado como fidelidad ni como prueba de todos los datos
posibles. Un motor a homologar debe pasar estructura, texto, colocación,
fuentes y trazos en todos los casos; no basta con contar siete páginas.

Regresiones PostgreSQL aisladas: **52/52 PASS**, incluidos render y guardas
de V2, paridad, versionado, titularidad/anónimo, generación concurrente,
anexo técnico, originación de Libranza y reglas existentes de fechas.
También se verificaron las 23 citas literales de la matriz contra el XML
original. Estas pruebas no habilitan firma.

## Gate de contenido, privacidad y envío

- [Matriz de 33 variables](PRESTADORES_MUTUO_V2_MATRIZ_2026_11_23.md):
  19 rutas técnicas, incluida el área vacía de firma, y 14 pendientes. El
  anexo usa el snapshot autorizado, los importes del plan y el ancla de
  activación; su fecha propuesta no es una fecha exigible. Los dos campos
  de entrega permanecen sin datos operativos. La liquidación es informativa.
- [Matriz única para aprobación](PRESTADORES_MUTUO_V2_PROPUESTA_2026_11_24.md):
  cláusula y fecha (A), mandato/importes/cuentas (B),
  calendario/mora/Documento 1 (C), fuentes institucionales y del titular (D).
  No cambia el DOCX ni incorpora el legado en el paquete real.
- V2 preserva la versión histórica, huella, descarga privada y vínculo de
  formalización. El nuevo rechazo de conversor se produce antes de guardar
  archivo nuevo o persistir el documento. El bloqueo de envío se mantiene
  independiente; el candidato no activa V2 ni cambia Libranza.

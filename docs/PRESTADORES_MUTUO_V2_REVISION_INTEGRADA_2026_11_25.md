# Mutuo V2 | Revisión integral del representante legal

**Borrador no autorizado para firma ni diligenciamiento.** Base
`e5180b2347163f35def8706cbc57a626cd6e76c4`; antecedente preservado
`55c4adbac4bfac686376f8483f82806ec1a4c68e`. Sustituye la propuesta del
24/11 como documento de revisión, no el DOCX original ni los documentos
históricos. El PDF A4 es la referencia visual. El DOCX permite editar el
tenor de las cláusulas, anexos y demás piezas; no es una fuente de emisión.

## Una sola propuesta

- **Paquete:** liquidación informativa, cuatro páginas de Mutuo y tres de
  autorización y mandato, Anexo 1 con el plan del Core, un pagaré a la
  orden y su carta. Las fichas extensas permanecen dentro del Anexo 1 y se
  identifican por referencias estables. La marca se estampa en toda página.
- **Pagaré:** se conservan las plantillas Prestadores 1.0 solo como
  antecedente; se propone un único pagaré para el mismo crédito. El importe
  en cifras y letras y el vencimiento son los únicos campos a diligenciar
  conforme a la carta. No se propone aceleración automática, ni diligenciar
  cuotas no vencidas o rubros ajenos al saldo exigible.
- **Mora:** incumplimiento de cuota exigible, saldo vencido conciliado y
  días de atraso; comunicación, pago directo del saldo no cubierto y
  acuerdos solo autorizados. No se añaden intereses moratorios,
  penalidades ni honorarios o gastos de cobranza contractuales.
- **Evidencia:** distinguir aceptación electrónica, cierre de formalización
  y efectivo abonado. Mantener documento íntegro con versión, huella,
  firmante, fecha y evidencia del acto. No afirmar autenticación facial por
  una firma sin evidencia suficiente ni habilitar la firma por este cambio.

## Operación comprobada y propuesta de calendario

El portal registra solicitud, documentación y simulación. La aprobación
y la confirmación vigente del pagador son datos distintos del expediente;
la preparación formal reutiliza la oferta vinculada. El Core exige controles
de firma e identidad; el cierre permite pasar de `FIRMADO` a
`PENDIENTE_TRANSFERENCIA`. La confirmación financiera exige comprobante,
valida el snapshot de origen y activa el crédito. La fecha operacional no
certifica por sí sola fecha valor ni cifra abonada. La evidencia facial
autoconsumible del flujo objetivo sigue siendo una dependencia de la
habilitación, no un procedimiento que este candidato active.

Propuesta única para ratificar: estimar el calendario con el plan del Core
y un ancla explícita antes de firma. Activarlo después de conciliar fecha,
referencia e importe del abono. Si la fecha o cualquier condición cambia,
comparar con el anexo aceptado; una diferencia requiere nueva aceptación
instrumentada antes de aplicar un plan distinto. No sustituir silenciosamente
el anexo firmado. El documento distingue cuota de referencia de los importes
exactos por fila, costos financiados, capital, intereses y neto. Ningún
renderizador recalcula amortización ni materializa pagos o cuotas.

## Fuentes, decisiones y pendientes exactos

**26/33** variables de origen disponen de ruta del Core o valor acreditado
para revisión: 23 preexistentes más domicilio, representante y RUNEOL.
Este número incluye las proyecciones de calendario, no acredita exigibilidad
ni el domicilio particular de todo titular. De las siete restantes, cinco
no se diligencian en el borrador previo a firma
(`monto_desembolsado`, `tasa_mora`, `forma_pago`, `cuenta_abono`, `fecha_firma`):
se suprimen, se desglosan por función o se reservan a su evento, según el
[mapeo original](PRESTADORES_MUTUO_V2_MATRIZ_2026_11_23.md). Los otros dos
son `ciudad` del titular y `numero_contrato` de servicios.

| Responsable | Pendiente verificable |
| --- | --- |
| Operación | Cotejar municipio del titular y número auténtico de servicios en el expediente existente. Si no constan, incorporar solo estos dos datos al expediente normal con referencia al soporte, sin repetir el formulario ni usar el ID de crédito. Verificar cuenta de desembolso contra su certificado y titular, sin tratar OCR como certificación. |
| PM / Finanzas | Confirmar por acto operativo la cuenta institucional Davivienda de ahorros como destino de recaudo. El certificado aportado acredita existencia y titularidad de Aprobado, no esa designación. Número en custodia; el PDF usa una referencia sintética. Confirmar el neto previsto y retenciones aplicables; acreditar el abono con fecha valor, referencia e importe conciliados. |
| Representante legal | Actualizar Cámara de Comercio antes de habilitar. El domicilio, representante, dirección y contactos provienen del checkpoint del PM; RUNEOL 90194913700009305 según consulta aportada, renovación 2026 y actualización 22/05/2026; no se presenta como certificado nuevo. |
| Jurídica / representante legal | Ratificar pagaré a la orden, forma de vencimiento, lugar de creación y mecanismo/control de diligenciamiento electrónico; ratificar ancla, cambio posterior, límites de descuento y pago directo, comunicación y procedencia de reporte, tratamiento biométrico, prueba de entrega y alcance del mandato. La calificación de título exigible no se certifica en el PDF. |
| Infraestructura | Acreditar la instalación apta para el VPS directamente desde Microsoft 4.40 bajo el licenciatario y su EULA o con licencia de servidor aplicable. No incluir TTF en Git, imagen, instalador o paquete entregable. Los subconjuntos incrustados del PDF y su permiso técnico se verifican en QA. |

Referencias de revisión jurídica: [Código de Comercio, arts. 621, 622, 623
y 709](https://jurinfo.jep.gov.co/normograma/compilacion/docs/codigo_comercio.htm)
para requisitos y diligenciamiento; [CGP, art. 422](https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=48425)
para claridad, expresión y exigibilidad; [Ley 1527, arts. 1, 3 y 6](https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=47213)
para descuento y [Ley 1902](https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=87101)
para el tratamiento de cargos; [Ley 527](https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=4276)
para método e integridad documental; [Ley 1581](https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=49981)
para datos sensibles; [Ley 1266, art. 12](https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=34488)
y [Ley 2157](https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=173246)
para comunicación previa y requisitos de reporte. Estas referencias apoyan
la revisión, no constituyen aprobación del contenido.

## Reproducibilidad

`diagnosticos/expediente_mutuo_revision.py preparar` toma el plan del Core
para datos sintéticos. `generar` recibe, en orden, el PDF nativo aprobado,
Aptos regular, Aptos Bold, Aptos Display Bold, el JSON de ensayo y un
directorio de salida nuevo. `verificar_expediente_mutuo_revision.py`
contrasta la geometría con el original y verifica contenido y fuentes.
Los PDF y DOCX de entrega quedan fuera del candidato. La firma, la
custodia operativa y la emisión productiva permanecen bloqueadas.

Validación local: 40/40 pruebas focales en PostgreSQL aislado, con 4/4
pruebas de texto repetidas sobre el ajuste final. Comparación a 144 dpi:
14/14 páginas del Mutuo y mandato sin diferencias fuera de regiones
renderizadas, 172/172 regiones, cinco fichas extensas y 23/23 páginas de PDF
marcadas. El caso de revisión consta de 11 páginas. La versión editable
consta de diez páginas en Word, con los mismos textos y anexos, sin
pretender fijar la paginación del PDF contractual.

Los tres archivos de fuente se cargan por SHA-256 y no se incluyen en el
release. [Distribución oficial de Aptos 4.40](https://www.microsoft.com/en-us/download/details.aspx?id=106087)
y [especificación OpenType para fsType](https://learn.microsoft.com/en-us/typography/opentype/spec/os2#fstype).
La capacidad técnica de incrustar no acredita por sí sola el derecho de
instalación en un VPS productivo.

## Ajuste final de diagramación

Word y PDF siguen el mismo orden: Mutuo, autorización y mandato,
Anexo N.º 1, pagaré y carta. Se conservan la numeración jurídica, el
cuadro de instrucciones del pagador, la nota legal y el texto aceptado
para revisión. El Anexo reúne resumen, liquidación y amortización sin
salto forzado: las tablas repiten el encabezado cuando continúan y los
planes muestran referencia y totales del Core. El pagaré y la carta
conservan el tenor aprobado para revisión y los espacios de firma en blanco.
La huella completa del Core consta en metadatos del PDF y en el
control de generación, no en el cuerpo del Anexo.

Pruebas de los límites de la configuración `prestadores-prod-v1`: 1 y 8
cuotas, incluido el máximo con cuatro fichas de continuación. El anexo
mínimo ocupa una página en cada formato. El caso de revisión ocupa
11 páginas en PDF y 10 en Word; el máximo con campos extensos, 12 y 10
respectivamente. No se fija un número de páginas en el generador.
La comprobación conserva idénticas las siete páginas del PDF contractual
previo y la sección original de Word. Se contrastaron importes, filas,
encabezados, páginas y áreas de firma, y pasaron 4/4 pruebas de texto.
Para comparar contra el expediente previo se puede pasar
`--revision-aprobada <directorio-con-base.pdf-y-revision.docx>` al verificador.

El alcance sigue siendo exclusivamente documental. Pendientes
contractuales, financieros, de autenticación y de licencia sin cambios.

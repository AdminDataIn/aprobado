# Mutuo V2 y formalizacion integrada Prestadores - 26/11/2026

Base acreditada `e5180b2347163f35def8706cbc57a626cd6e76c4`. Candidato Mutuo de partida
`888a3eb8a7a28479d3dde71be5cb9e1ca29e7e48`. Version contractual congelada
`prestadores-mutuo-2.0-revision-20261125`. El alcance de este documento es funcional y local,
no una ratificacion juridica ni una autorizacion de firma, instalacion o despliegue.

## Decisiones del PM y procedencia

1. Recaudo de pagadores: cuenta institucional Davivienda de ahorros terminada en `9317`.
   Solo se incorpora la referencia enmascarada a los nuevos borradores. No se configura
   un destino para transferencias ni se sustituye la cuenta de abono cotejada del titular.
2. Calendario y amortizacion: el `OrigenCreditoPrestador` completado aporta el snapshot
   con huella validada. El anexo proyecta exactamente las cuotas y fechas del Core.
3. Cualquier cambio pactado exige nueva aceptacion electronica. El ensayo cubre cambio de
   fechas/cuotas: huella de la propuesta, titular autenticado, registro separado e idempotente.
   No modifica el firmado. Importes, tasas y plazos no se renegocian en este flujo;
   cualquier snapshot financiero que difiera del congelado se rechaza.
4. El abono exige un comprobante, referencia bancaria, fecha valor, importe y destino
   verificado. Se vincula la evidencia al evento unico del Core y no se crea una segunda
   transferencia. La fecha valor queda separada de la fecha con que el Core activa el credito.
5. El neto previsto se toma de la liquidacion aprobada. En `prestadores_francesa_decimal_v1`
   todos los costos se financian dentro del capital, no se retienen del abono; por eso el
   neto previsto es el monto base **aprobado** del snapshot, no el solicitado ni un valor manual.
   Una formula no acreditada se rechaza. Este valor no prueba el abono efectivo.
6. Cuotas vencidas, dias de mora y saldo vencido usan los registros existentes. No se
   incorporan intereses moratorios adicionales ni se modifica la cartera o el reporte SME.
7. El paquete de revision conserva Mutuo, mandato, anexo financiero, pagare y carta de
   instrucciones, con su liquidacion. Sigue sujeto a ratificacion del representante legal.
8. La firma precede al abono y requiere evidencia facial `liveness-document-match` vinculada
   al documento y firmante. Un `doc_signed` no basta. No se impone cotejo administrativo previo.

No se modificaron clausulas, diagramacion, plantillas ni el generador. SHA-256 conservados:

| Artefacto | SHA-256 |
| --- | --- |
| PDF de revision | `c0a214b9d5b90985f9d330105672f6b1e8d0ef4efdf718991882d6ff2c47f8a6` |
| DOCX de revision | `bab49a75e98ca1fab14676d86e30749129045fd194e63d1d5421ca84f39a1b73` |
| PDF maestro | `a216856c613c1139d6a35ba49af0ec0a92ac8023631e26bb7a19e407f4895a1c` |

## APROBADO-03-FIRMA-02

El ensayo reutiliza evaluacion con fuentes sinteticas, aprobacion interna, pagador,
originacion, composicion, formalizacion y postfirma del Core. Solo se habilita desde el
fixture, en una base PostgreSQL local de pruebas con nombre explicitamente autorizado y
creditos sinteticos incluidos por ID. No hay ruta, tarea ni cliente externo para el ensayo.
El receptor de ensayo recibe DTO de transporte simulado, no payloads reales del proveedor.

El envio se vincula una sola vez al expediente y al PDF, despues de la autorizacion
explicita del titular sintetico. El callback coteja documento, firmante, firma de ese
firmante, metodo, fecha y veredicto facial; conserva solo huellas, resultado y auditoria
minima. El PDF de respuesta se custodia en privado, separado del borrador. La prueba
usa un PDF envuelto por el simulador, no una firma criptografica ni evidencia de ZapSign.
Duplicados no repiten escrituras y un resultado terminal no se sobrescribe. `FIRMADO`
no activa ni acredita un abono: el cierre usa el servicio transaccional del Core solo con
custodia, calendario aceptado y soporte; se comprueban las cuotas persistidas contra el anexo.

FIRMA-01 es evidencia historica distinta: documento Sandbox 23, referencia
`FIRMA01-86627A2D5A5D`, webhook `77391`, metodo y firma correlacionados; el historial
respondio `403` y no se dispone de veredicto facial oficial ni garantia aplicable al
documento que permita al Core deducirlo. No se repite el ensayo ni se usa esta hoja
como evidencia biometrica. El envio real del Mutuo de revision sigue bloqueado.

## Aptos: licencia productiva pendiente

Fuente primaria: [paquete independiente de Microsoft Aptos 4.40](https://www.microsoft.com/en-us/download/details.aspx?id=106087),
`Microsoft Aptos Fonts EULA.rtf`, secciones 1.a (instalacion y uso en dispositivos propios),
1.b (no distribucion ni sublicencia del software), y ficha [Aptos: licensing and redistribution](https://learn.microsoft.com/en-us/typography/font-list/aptos#licensing-and-redistribution-info).

| Operacion | Verificacion |
| --- | --- |
| Instalar TTF en Linux | Compatible tecnicamente; no se acredita que la clausula 1.a cubra ese VPS alojado y operado para un servicio comercial. |
| Generar documentos comerciales de forma automatizada | No se identifico prohibicion comercial general ni una concesion expresa para este servidor de produccion. No presumirla. |
| Incrustar en PDF | Aptos, Aptos Bold y Aptos Display Bold: `fsType=0x0008`, permite incrustacion editable tecnicamente ([OpenType OS/2](https://learn.microsoft.com/en-us/typography/opentype/spec/os2#fstype)). No prueba licenciamiento del servidor. |
| Entregar los PDF a clientes | El PDF usa subconjuntos; no se entregan archivos de fuentes. Debe acreditarse el derecho de distribuir esa salida comercial con fuentes incrustadas. |

Solicitar confirmacion escrita de Microsoft sobre el uso de la licencia independiente en
el VPS Linux y las cuatro operaciones. Alternativa: el acuerdo de licencia de servidor
de Monotype indicado por Microsoft, con concesion expresa para **Aptos, Aptos Bold y
Aptos Display Bold**, instancias Linux licenciadas, composicion comercial automatizada,
incrustacion por subconjuntos y distribucion de los PDF resultantes a clientes. No basta
una licencia Desktop, Webfont u Office. No comprar, desplegar ni versionar fuentes por inferencia.

Pendientes institucionales: Camara actualizada, ratificacion del representante legal,
licencia Aptos aplicable y evidencia facial externa verificable.

# Mutuo V2: preparación técnica de formalización

Alcance: expediente local de homologación, **no autorizado para firma**.
Este candidato no cambia el documento vigente ni incorpora una ruta web,
permisos públicos, una selección por variable de entorno en producción,
ni una llamada al proveedor.

## Diseño congelado

Versión jurídica de revisión: `prestadores-mutuo-2.0-revision-20261125`.
Diseño y tenor fijados en `d46563e6dc2db8452c5caf5b6ba32dd33c8189cf`.
Se conservan en custodia local los artefactos de
`output/pdf/mutuo-v2-diagramacion-entrega-20261125/`, fuera de Git:

| Artefacto | SHA-256 |
| --- | --- |
| `base.pdf` | `c0a214b9d5b90985f9d330105672f6b1e8d0ef4efdf718991882d6ff2c47f8a6` |
| `revision.docx` | `bab49a75e98ca1fab14676d86e30749129045fd194e63d1d5421ca84f39a1b73` |
| `maestro.pdf` | `a216856c613c1139d6a35ba49af0ec0a92ac8023631e26bb7a19e407f4895a1c` |
| Referencia nativa sin datos | `6af9427eb2e068f5dc7a4ac7b55133ef75f3fefdcc2c6593e3ef9e623ee2aeac` |

Orden: Mutuo, mandato, Anexo 1, pagaré, carta. El mismo compositor
pypdf/ReportLab genera el PDF de revisión y el expediente local vinculado.
No se recalcula amortización dentro del renderizador; el DOCX editable
sirve solo para revisión. Sin Word ni LibreOffice en el flujo automático.

## Operación local

1. Partir del origen financiero completado. La operación existente
   `preparar_formalizacion_credito_prestador` ya exige aprobación interna,
   confirmación vigente del pagador y contrato formalizable. Preservar
   su `Pagare` vigente. El punto de integración es la salida de esa
   operación, antes de identidad o firma, nunca un callback. Invocar la
   custodia después de confirmar la transacción del Core, no dentro de
   otra transacción.
2. En un *settings* de homologación separado, habilitar
   `PRESTADORES_MUTUO_V2_HOMOLOGACION` y enumerar exclusivamente los
   créditos sintéticos propios en `PRESTADORES_MUTUO_V2_CREDITOS_SINTETICOS`.
   No están conectados a variables de entorno de producción. Aplicar
   `contractors.0024_custodia_mutuo_v2` solo en la base de homologación
   durante este gate. Usar `PRIVATE_DOCUMENTS_ROOT` fuera de `MEDIA_ROOT`,
   sin alias público de Nginx ni rutas de usuario. Restringir directorio y
   respaldos al proceso y al operador autorizado.
3. Invocar `preparar_expediente_mutuo_v2` con staff activo del permiso
   existente, titular y datos cotejados contra el contrato y certificado
   guardados, fecha prevista, referencia nativa y tres fuentes custodiadas.
   La cuenta no se verifica por OCR: el cotejo humano autorizado aporta
   el banco y número del titular. El PDF muestra el destino enmascarado.
   Institucional: APROBADO SOLUCIONES DIGITALES SAS, NIT 901949137-2,
   Villavicencio, Meta, CRA 280 # 2-53, Jhonatan Alejandro Díaz Hurtado,
   RUNEOL 90194913700009305, info@aprobado.com.co y 3132477352. La cuenta
   Davivienda de ahorros terminada en 9317 figura **pendiente de designación:
   no girar**. No usa ni almacena su número completo.
4. La custodia es un registro privado por formalización y versión, con
   UUID, archivo, huella PDF, manifiesto y actor. La repetición verifica
   integridad y reutiliza el registro; un insumo distinto no sobrescribe
   la versión anterior. No se crean `Pagare`, URLs temporales ni eventos
   financieros. Los documentos históricos permanecen en sus rutas.

## Calendario y evidencia

El manifiesto fija oferta y versión de origen, huella financiera, fecha
de activación prevista, primera cuota forzada si existe y todas las
filas aceptables para revisión. `comparar_calendario_mutuo` usa la fecha
efectiva explícita y las reglas del Core; si cambian filas exige nueva
aceptación. La diferencia entre fechas por sí sola no altera saldos
ni cuotas cuando el plan sigue siendo idéntico. Si el Core no puede
proyectar un calendario válido, el servicio falla sin actualizar nada.
Para una futura aceptación real, el acto del titular deberá correlacionar
la versión, el UUID y ambas huellas con evidencia válida de firma e
identidad. No hay una operación que acepte un borrador ni se aplica
todavía esta regla al desembolso productivo.

El evento fuente sigue siendo `HistorialEstado` de Prestadores
`PENDIENTE_TRANSFERENCIA → ACTIVO`, con la clave idempotente de
`confirmar_desembolso_credito_prestador` y su comprobante original;
ni firma ni aprobación acreditan dinero entregado. El complemento
`conciliar_desembolso_mutuo` registra, solo después de cotejo bancario
por el operador habilitado, referencia, fecha valor, importe efectivo,
huella del destino verificado, actor y SHA-256 del comprobante existente.
El registro resultante significa conciliado; no inventa un estado
si falta evidencia o hay una discrepancia. No se toman la fecha
administrativa ni el monto aprobado como sustitutos, ni se duplican
comprobantes o se cambia el estado del crédito. Un cambio del importe en
un reintento se rechaza. El cotejo bancario no se automatiza ni se
interpreta el comprobante en esta fase.

## Contrato con firma electrónica

`contrato_firma_mutuo` describe, solo para ensayo local, UUID (correlación
externa), titular, huella del PDF y método `liveness-document-match`.
No emite URL ni realiza transporte. El test usa el adaptador oficial
existente con el transporte HTTP simulado, sin invitaciones ni nuevos
documentos remotos. El receptor legacy, Prestadores y su configuración
no se cambian. El guard de envío rechaza explícitamente la versión de
revisión antes de invocar al proveedor. El cierre externo de
APROBADO-03-FIRMA-01 y el vínculo con el PDF definitivo siguen siendo
condiciones independientes; no se registra identidad a partir del
nombre del evento o del método solicitado.

## Aptos en Linux: procedimiento condicionado

Obtener directamente del [Centro de descargas de Microsoft](https://www.microsoft.com/en-us/download/details.aspx?id=106087)
la distribución independiente **4.40**, y custodiar el ZIP y su EULA
sin redistribuirlos. SHA-256 del ZIP acreditado en la revisión anterior:
`6528fd120e719a9f985e94214eca6887d1653b88456916a792a630b02e95b025`.
SHA-256 de la EULA inglesa incluida:
`afe1eaf4b8a0efa142eb82c9156b4004b350e54a42c7b17a12ca8058f1f299cc`.
La EULA 1.a refiere instalación y uso en dispositivos propios del
licenciatario; 1.b no concede redistribución o sublicencia. Microsoft
lista sistemas con OpenType/TrueType, pero eso es compatibilidad técnica,
no acredita por sí solo el caso del VPS. La
[ficha Aptos](https://learn.microsoft.com/en-us/typography/font-list/aptos)
distingue licenciamiento de servidor. `OS/2.fsType=0x0008` permite
incrustación editable según la
[especificación OpenType](https://learn.microsoft.com/en-us/typography/opentype/spec/os2#fstype);
no concede licencia de instalación ni de servicio. Aprobado debe acreditar
por escrito que el VPS y el uso previsto están cubiertos por estos
términos o por una licencia de servidor aplicable. Sin ello no se instala.

Una vez acreditado y autorizado, extraer los tres TTF fuera del checkout;
verificar las huellas antes de copiarlos:

```bash
sha256sum -c <<'EOF'
01bbd2d3bd483045e1dbf4f106935cb86478b937f8d334258ad12eea60554a05  Aptos.ttf
ae318584be8737164e24842e0b27ab180ee6761c1bedd799f5a29c93a8a4e65c  Aptos-Bold.ttf
2863d62831c885e44134c72070efadd6aa7d7b487afcba46fdc6d2d5ffafaa37  Aptos-Display-Bold.ttf
EOF
```

Instalar solo en directorio protegido fuera de Git y de los assets web
(directorio `0750`, archivos `0640`, root y grupo lector dedicado);
dar acceso de lectura al usuario efectivo de composición, no al proxy.
Usar un entorno aislado con las versiones reproductibles de
`diagnosticos/requirements-mutuo-pdf-ensayo.txt`; proporcionar bytes por
`ArchivosComposicionMutuo`, sin fuentes de sustitución. Probar primero
contra el PDF sintético y comparar huellas y fuentes incrustadas. Entregar
solo el PDF, no los TTF. Verificación de producción y eventual renovación
de servicios corresponden a otra ventana autorizada.

## Verificación del candidato

PostgreSQL aislado: 28 pruebas focales distintas aprobadas, incluidos
los seis casos de custodia, anexos, descarga interna Facilidat y reglas
de Libranza. Se reejecutó el bloqueo de firma tras corregir el fixture
y el marcador del borrador: la versión larga no cabe en el campo
histórico del pagaré y se reconoce mediante su evidencia estructurada,
sin ampliar ese campo. Django reportó cero incidencias en la base
migrada; no se aplicó la migración fuera de las bases de prueba.

La regeneración reprodujo por SHA-256 el PDF, el DOCX, el maestro,
el caso de 1 cuota y el caso de 8 cuotas con fichas extensas. Los
límites provienen de `prestadores-prod-v1` y siguen sujetos a la oferta
individual del Core. No se repitió una homologación visual al no
cambiar un solo byte de los artefactos aceptados. Los 22 archivos
del release de DataCrédito coincidieron con la base productiva.

## Decisiones imprescindibles para habilitar

1. Representante legal: ratificar Mutuo, mandato, Anexo 1, pagaré y carta
   en esta versión, y aportar Cámara de Comercio actualizada.
2. Jurídica/Finanzas: ratificar fecha prevista y regla de nueva aceptación
   antes de aplicar un plan distinto; definir fuente de fecha efectiva y
   responsable del cotejo bancario de referencia, fecha valor e importe.
3. Finanzas: designar expresamente el destino de recaudo terminado en
   9317 y aprobar la fuente de neto previsto; Operación coteja municipio,
   número de contrato y cuenta de destino en el expediente existente.
4. Infraestructura: acreditar derecho de instalación y uso en el VPS.
5. Firma: cerrar evidencia facial externa de FIRMA-01 y autorizar el
   protocolo final de custodia, entrega temporal, correlación y aceptación.

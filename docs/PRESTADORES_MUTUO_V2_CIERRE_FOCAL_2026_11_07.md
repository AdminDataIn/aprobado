# Mutuo V2: cierre focal de fuentes, finanzas y conversion

## Alcance

Continuacion del paquete local sobre 3aedc290f187a627dce80b9a6adb873ad0febbd4.
No se cambia el DOCX aprobado, su hash, clausulas, selector, firmas, webhooks,
Libranza, V1/V3, originacion ni secuencia de desembolso. Sin commit ni despliegue.
Esta adenda prevalece sobre los pendientes de mapeo financiero del informe inicial.

## Fuentes: 21 de 33, pendientes: 12 de 33

Conteo de rutas utilizables en la proyeccion previa a firma, no certificacion
de que 21 valores reales ya esten completos en una solicitud. Incluye 20 datos
y el espacio firma_mutuario, reservado al mecanismo real del proveedor.
Las 21 rutas son: mutuario_nombre, mutuario_documento, tipo_vinculo,
empresa_contratante, empresa_nombre, empresa_nit, empresa_representante,
empresa_ciudad, cargo, direccion, telefono, correo, ingreso_neto,
monto_desembolsado, monto_letras, tasa_interes, numero_cuotas, valor_cuota y
firma_mutuario, mutuante_nombre y mutuante_nit. Se conservan todas las comprobaciones de identidad/contexto,
ingreso verificado vigente, gate y snapshot financiero. Un dato obligatorio
ausente en esas rutas TAMBIEN bloquea; el conteo no autoriza rellenarlo.

Completados monto_desembolsado y monto_letras desde monto_base del snapshot,
no desde capital_total_financiado ni datos del navegador. Se reutiliza el helper
de letras quitando solo su sufijo de moneda duplicado por el texto aprobado.
Este valor es monto base autorizado: NO prueba entrega efectiva del dinero;
la incompatibilidad de la declaracion de recibo sigue bloqueando el envio.

| Campo pendiente | Fuente examinada y decision minima |
| --- | --- |
| mutuante_ciudad | Se admite APROBADO_DOMICILIO explicito ya contemplado por el servicio documental; pendiente de valor/configuracion acreditados, sin placeholder |
| mutuante_representante | Se admite APROBADO_REPRESENTANTE_LEGAL explicito; no se usa el default generico Representante legal |
| runeol_registro | Sin registro acreditado en modelos/configuracion examinados; aportar evidencia institucional vigente |
| numero_contrato | Sin campo oficial validado en el DTO actual; aportar referencia documental autentica por mecanismo aprobado, no extraer automaticamente como verificado |
| ciudad | No existe domicilio municipal del deudor en este expediente; direccion libre y ciudad de la empresa no son sustitutos |
| tasa_mora | No existe una tasa moratoria contractual versionada acreditada; Finanzas/Juridica deben precisar el valor o expresion autorizada y su vigencia |
| dia_pago | La tabla CuotaAmortizacion contiene fechas oficiales pero se crea en activacion; no es calendario disponible y aprobado antes de firma |
| fecha_primer_descuento | Misma limitacion; fecha_proximo_pago es mutable y no acredita un anexo aprobado previamente |
| fecha_ultimo_pago | Misma limitacion; no se genera desde fecha actual por aproximacion |
| fecha_firma | Formalizacion.firmada_en acredita el acto solo despues del callback; no promover fecha de generacion a firma ya ocurrida |
| forma_pago | Solicitud.forma_pago acredita periodicidad; la confirmacion del pagador acredita gestion operativa, no resuelve por si sola el texto del mecanismo de recaudo a consignar |
| cuenta_abono | Un marcador reutilizado para roles distintos; no mapear automaticamente ninguna cuenta hasta decision de correspondencia |

Razon social y NIT se reutilizan mediante identidad_acreedor_documental() del
servicio existente. Se centralizaron sus mismos dos literales, sin cambiar valores,
plantillas, condiciones o circuito de Libranza. Una regresion comprueba el contexto
general y la identidad V2. No se invoca el contexto financiero legacy para el Mutuo.

PRESTADORES_MUTUO_ACREEDOR permanece una entrada de configuracion prevista, no
evidencia de valores institucionales provisionados. Las rutas alternativas de
domicilio/representante se prueban mediante override_settings solo sintetico;
no se afirma que existan valores efectivos en produccion.

## Cuentas separadas

fuentes_cuentas distingue desembolso_deudor de recaudo_acreedor sin enviar
ninguno a cuenta_abono. El primero puede tener numero extraido desde
CreditoLibranza.certificado_bancario_metadata, pero el resultado completo del
parser/OCR no equivale a verificacion de titularidad ni autorizacion bancaria.
El segundo solo procede de configuracion institucional acreditada, no de un
certificado del deudor. Prueba negativa: ambas cuentas sinteticas distintas
permanecen separadas y el marcador contractual sigue ausente.

## Conciliacion financiera tecnica

conciliar_finanzas reutiliza OrigenCreditoPrestador.componentes_financieros()
(hash e integridad), generar_plan_financiero() y validar_paridad_componentes().
Compara exactamente Credito.monto_aprobado, valor_cuota, plazo, tasa_interes,
comision, iva_comision y total_a_pagar con el snapshot. NULL o discrepancia
bloquean; no se repara un credito ni se duplican formulas.

Ejemplo exclusivamente sintetico calculado por el Core:

| Concepto | Valor sintetico COP |
| --- | --- |
| Monto base autorizado, no evidencia de transferencia | 1.000.000,00 |
| Comision | 100.000,00 |
| IVA sobre comision | 19.000,00 |
| Seguro | 10.000,00 |
| Fondo | 10.000,00 |
| Capital total financiado | 1.139.000,00 |
| Cuota Core, plazo8 / tasa2,2 mensual | 156.827,79 |
| Total a pagar | 1.254.622,32 |
| Intereses totales | 115.622,32 |

Paridad del plan: PASS. Esta conciliacion NO acredita consentimiento documental
de cargos ni resuelve la declaracion de desembolso. Su presentacion en el paquete
debe ser aprobada por Juridica/Finanzas, sin editar el texto por iniciativa tecnica.

## Decisiones pendientes, sin desarrollo adicional de productos

| Responsable | Decision / evidencia necesaria |
| --- | --- |
| Juridica + Finanzas | Resolver declaracion de desembolso recibido frente a firma previa; no cambiar secuencia ni texto silenciosamente |
| Juridica + Finanzas | Tasa moratoria: expresion o valor, fuente autorizada y vigencia; no fijar un porcentaje por inferencia |
| Juridica | Designar paquete exacto del Pagare en Blanco y Carta de Instrucciones, Documento N.1; no anexar automaticamente la plantilla anterior |
| Juridica + Finanzas | Aprobar formato/composicion del Anexo N.1 y calendario previo a firma; Core ya resuelve los importes, no existe anexo aprobado aportado |
| Finanzas + Juridica | Distinguir cuenta de entrega y de recaudo y resolver el marcador compartido, conservando el original hasta nueva decision |
| Administracion/Juridica | Acreditar identidad institucional, RUNEOL y representante; operaciones aporta domicilio y numero contractual autenticos |
| Juridica | Precisar fecha del acto a consignar antes de la firma y forma principal de pago, sin simular una firma o consentimiento |

## Pruebas focales

Primera ejecucion focal: 22/22 PostgreSQL PASS, 0 omisiones, 0 fallos, incluyendo una concurrencia real
de generacion. Solo se ejecuto contractors.tests.test_documento_mutuo: no se
repitieron las otras 22 regresiones de firma/Libranza aceptadas en el gate39.
Ejecucion final: 24/24 PASS, 0 fallos y 0 omisiones; incorpora ademas la identidad
institucional centralizada y su contexto general. Incluye concurrencia real.
Base Docker16-alpine temporal, 127.0.0.1:puerto aleatorio, TEST.NAME exclusivo,
proveedores/HTTP, SMTP y Celery interceptados. Base y contenedor propios eliminados.
check final sin incidencias, makemigrations --check --dry-run sin cambios,
compileall y git diff --check PASS. Sin migraciones ni modificaciones de historicos.

## Conversion e integridad

Se prepara imagen Debian oficial/LibreOffice para ejecutar el mismo convertir_pdf
del candidato, sin red durante conversion, sin base de datos, con filesystem
raiz de solo lectura y exclusivamente original/fixture sintetico como entradas.
No se modifica el documento para forzar un numero de paginas. El binario del
hash aprobado declara Pages=7 en docProps/app.xml, y la exportacion Word previa
dio7; ese metadato puede ser cacheado. La referencia verbal a8 no autoriza usar
otro archivo ni omitir secciones. Se compara la totalidad del texto y tablas.

Comprobacion read-only focal: command -v libreoffice/soffice no encontro un
ejecutable en PATH del VPS. No acredita inexistencia en otras rutas, pero tampoco
una instalacion operativa lista. No se instala ni configura nada productivo.
Conversion aislada: PASS. Se ejecuto el convertir_pdf real del candidato sobre
LibreOffice 7.4.7.2 40(Build:2), paquete Debian 4:7.4.7-1+deb12u14, imagen
`aprobado-mutuo-libreoffice:test-20261107` identificada por
`sha256:5228dfcfd0c20a12966507cb39c3b4f73c1a20a922521b2e00da1561cb8693c7`.
Contenedor efimero sin red, usuario10001, raiz read-only, capacidades eliminadas,
sin credenciales ni servicios productivos, eliminado automaticamente al terminar.
La instalacion local requirio HTTPS con CA confiables; no se desactivo TLS.

Comparacion integral:

| Control | Original aprobado | Sintetico |
| --- | --- | --- |
| Paginas LibreOffice | 7 | 7 |
| Parrafos de texto no vacios | 122 | 121 |
| Parrafos de fuente ausentes en el PDF | 0 | 0 |
| Caracteres alfanumericos faltantes/adicionales | 0 / 0 | 0 / 0 |
| Tablas de fuente | 2 | 2 |
| Marcadores pendientes | Presentes, como corresponde al original | Ninguno |

La diferencia de un parrafo corresponde al marcador firma_mutuario sustituido
por espacio vacio; no a una clausula eliminada. Se comprobaron todos los parrafos
del DOCX y sus frecuencias de caracteres contra el texto PDF, normalizando solo
espacios, signos y ligaduras; el test DOCX adicional exige texto exacto tras
sustituir los marcadores. Todos los demas componentes ZIP conservan sus bytes.
Se inspeccionaron visualmente las siete parejas, incluidas continuaciones de
tabla, notas finales, membrete y espacio de firma. Hay reflujo frente a Word,
pero no contenido perdido ni clausulas alteradas. No se forzaron ocho paginas.

PDF sintetico local: `.local_stash/mutuo_evidence/libreoffice/mutuo_libreoffice.pdf`.
SHA256: `c081a2a25c20a48e480be16916218ac60f455606b1caae9d43aba28baede471c`.
Comparacion y metrica completa: comparacion_integral.png e integridad.json en
la misma carpeta; contienen solo el contrato plantilla y el ejemplo sintetico.
Reproduccion local: python .local_stash/mutuo_libreoffice/ejecutar_aislado.py y
python .local_stash/mutuo_libreoffice/comparar_integridad.py, con la imagen indicada.

CONVERSOR_OPERATIVO permanece BLOCKED para puesta en servicio: esta prueba
acredita el adaptador en aislamiento, no una ruta/version/fonts provisionadas en
el VPS. Su aprovisionamiento se debe coordinar en el despliegue autorizado; si
se elige otra version/fuentes debe repetirse esta comparacion focal. No se
instalo nada productivo y no se exige una nueva auditoria de infraestructura.

## Resultado final

```text
CAMPOS_CON_FUENTE_OFICIAL = 21 / 33 (rutas; 20 datos y espacio de firma real)
CAMPOS_PENDIENTES_NEGOCIO = 12 / 33
CONCILIACION_FINANCIERA = PASS (tecnica Core, no declaracion de entrega)
PRUEBA_LIBREOFFICE_AISLADA = PASS
CONVERSOR_OPERATIVO = BLOCKED (provision VPS no acreditada)
INTEGRIDAD_DOCUMENTAL = PASS
DECISIONES_JURIDICAS = LISTADAS
RELEASE_GATE = BLOCKED
```

Envio real permanece bloqueado. No hay push, deploy, firma ni consulta a proveedores.

# Prestadores: documento autorizado y nueva version local

## Alcance y custodia

Base local 3aedc290f187a627dce80b9a6adb873ad0febbd4. Worktree independiente:
`.local_stash/worktrees/prestadores-documento-20261107`, sin commit ni despliegue.
El nombre recibido no incluye `(1)`, pero sus bytes coinciden con el SHA aprobado:
`40a13fc05b1acbb948df8725fd92d735b737e9eb25dbde148b09312ee994d00e`.
Original conservado en `templates/pagares/mutuo_prestadores_v2.0.docx`.
Version nueva: `prestadores-mutuo-2.0`; original y HTML prestadores-1.0 intactos.

Se reemplazan solo los 33 marcadores del cuerpo Word. Las demas partes del ZIP
(membrete, imagenes, estilos, cabeceras, relaciones) permanecen byte a byte.
El texto completo resultante se contrasta contra el original sustituyendo solo
esos marcadores; no se modifica ninguna clausula. No se inventan anexos.
La firma_mutuario se deja vacia: no es imagen de firma ni aceptacion simulada.
La unica firma sera la del titular por el servicio ZapSign existente.

## Seleccion, fuentes y persistencia

La seleccion Prestadores es independiente de PAGARE_TEMPLATE_VERSION:
`PRESTADORES_DOCUMENT_VERSION='prestadores-mutuo-2.0'` usa la nueva version.
No se activa esa configuracion en ningun servicio. El default sigue siendo la
version anterior para conservar compatibilidad, no para autorizar nuevos envios
de esa version. La prohibicion operativa anterior sobre envios sigue vigente.
Libranza no usa este selector y no cambia su generador ni sus plantillas.

El constructor operativo exige snapshot financiero completo/hash valido, paridad
con Credito, gate aprobado y version_datos actual. El ingreso viene exclusivamente
de obtener_ingreso_neto_vigente. No se usan valores del navegador, fuentes shadow,
honorarios como neto ni valores NULL convertidos a cero. El builder NO genera un
documento operativo mientras falten las fuentes marcadas abajo; esto es un gate
real, no un ejemplo que deba rellenarse con datos supuestos.

Se reutilizan Pagare y FormalizacionCreditoPrestador, sin nuevas tablas:
version_plantilla, hash_pdf, evidencias.original_sha256, contexto_pagare_hash,
formalizacion_id, origen_credito_prestador_id y version_origen. El OneToOne existente
vincula documento y formalizacion. Lock sobre formalizacion serializa generacion.
Una version anterior nunca se reemplaza con este generador. Relectura valida el
hash del PDF; no hace otra conversion. No se persiste el contexto completo/PII
en JSON de evidencias.

## Mapeo de los 33 campos

Disponible significa ruta tecnica identificada, no certificacion de autenticidad
de un caso. Las fuentes pendientes no se sustituyen mediante configuracion libre
del navegador ni se inventa un modelo que hoy no existe.

| Campo | Fuente autorizada / estado |
| --- | --- |
| mutuante_nombre | Configuracion institucional revisada PRESTADORES_MUTUO_ACREEDOR; pendiente de provision |
| mutuante_nit | Misma configuracion institucional; pendiente de provision |
| mutuante_ciudad | Misma configuracion institucional; pendiente de provision |
| mutuante_representante | Misma configuracion institucional; pendiente de provision |
| mutuario_nombre | CreditoLibranza.nombre_completo del origen autorizado |
| mutuario_documento | CreditoLibranza.cedula del origen autorizado |
| tipo_vinculo | CreditoLibranza.tipo_contrato |
| empresa_contratante | CreditoLibranza.empresa.nombre |
| numero_contrato | Sin campo persistido verificado en el DTO actual; pendiente de fuente documental |
| cargo | CreditoLibranza.cargo_actividad_contractual |
| ingreso_neto | IngresoNetoVerificadoPrestador vigente del expediente y contexto aprobado |
| direccion | CreditoLibranza.direccion |
| ciudad | Ciudad de domicilio del deudor no acreditada en el DTO; no usar ciudad de empresa como sustituto |
| telefono | CreditoLibranza.telefono |
| correo | CreditoLibranza.correo_electronico; tambien unico firmante del envio existente |
| monto_desembolsado | Snapshot.monto_base candidato; NO prueba transferencia ni identifica por si solo capital financiado. Pendiente de correspondencia juridico/operativa |
| monto_letras | Representacion del mismo monto por helper existente, sin duplicar sufijo M/CTE; pendiente hasta acreditar el monto anterior |
| tasa_interes | OrigenCreditoPrestador.componentes_financieros().tasa_mensual; paridad con Credito.tasa_interes |
| tasa_mora | Sin tasa contractual/version/vigencia acreditadas para este campo; pendiente, no fijar porcentaje supuesto |
| numero_cuotas | Snapshot financiero.plazo; paridad con Credito.plazo |
| valor_cuota | Snapshot financiero.cuota_aprobada; paridad con Credito.valor_cuota; no recalcular formula |
| dia_pago | Calendario contractual/crediticio autorizado pendiente de correspondencia; no usar dia actual |
| fecha_primer_descuento | Cronograma aprobado pendiente de evidencia persistida/versionada para este paquete |
| fecha_ultimo_pago | Mismo cronograma, sin inferencia arbitraria desde fecha de generacion |
| forma_pago | Mecanismo de recaudo del mandato pendiente de acreditacion; periodicidad mensual no basta |
| cuenta_abono | Configuracion institucional revisada solo para cuenta del beneficiario; existe ambiguedad con cuenta de desembolso del cuerpo, pendiente de aclaracion |
| empresa_ciudad | Empresa.ciudad |
| fecha_firma | Fecha que corresponda al acto del titular; no presentar generacion como firma ya realizada |
| empresa_nombre | Empresa.nombre |
| empresa_nit | Empresa.nit |
| empresa_representante | Empresa.representante_legal |
| runeol_registro | Configuracion institucional revisada; no existe evidencia aportada en esta tarea |
| firma_mutuario | Espacio vacio para firma real del TITULAR_PRESTADOR mediante ZapSign; ninguna imagen o texto de aceptacion |

## Discrepancias que bloquean el envio real

1. Clausula primera declara entrega y recibo satisfactorio del desembolso. El core
   actual firma antes de confirmar la transferencia. No marcar desembolsado ni
   invertir originacion/postfirma para forzar correspondencia. Requiere decision
   expresa sobre paquete y secuencia, sin reescribir clausulas aqui.
2. Clausulas segunda y decima cuarta exigen Anexo N.1 (plan) y Documento N.1
   (pagare y carta). El DOCX aportado contiene Mutuo y Documento N.2/mandato;
   no trae el Documento N.1 ni el plan. El motor ya puede calcular un plan con
   generar_plan_financiero y validar_paridad_componentes, pero ello no acredita
   su formato documental aprobado ni su inclusion en el paquete firmado.
3. cuenta_abono es el mismo marcador en la seccion de desembolso y en el mandato
   de giro al beneficiario. No acreditar una cuenta como ambas sin confirmacion.
4. Hay cargos financiados en el snapshot (comision, IVA, seguro, fondo). No se
   puede equiparar monto entregado a capital financiado o afirmar su aceptacion
   solo porque la cuota coincida; debe acreditarse su correspondencia en el
   paquete/anexo aprobado. No se modifica el calculo financiero.

validar_envio bloquea siempre esta version antes de cliente ZapSign, incremento
de intentos o transicion ENVIANDO_A_FIRMA. No existe bypass de configuracion para
declarar resueltas las discrepancias. Los webhooks y el firmante unico existentes
no se modifican. Ningun documento ni obligacion productiva creados.

## PDF sintetico y comparacion

Artefactos locales ignorados en `.local_stash/mutuo_evidence/`:
original_aprobado.pdf, mutuo_sintetico.docx, mutuo_sintetico.pdf y comparacion_visual.png.
Exportacion mediante Word local oculto, macros desactivadas; no conversion online.
Datos de ejemplo y contacto example.invalid, sin personas reales. Cuota y cargos
del ejemplo se obtienen del core calcular_componentes_financieros, no de formulas
duplicadas. No hay consulta ni escritura de BD en esa preparacion.
Ambos PDFs: 7 paginas, mismas dimensiones; pixeles superiores del membrete iguales
en 7/7 paginas. Comparacion visual de las 7 parejas realizada; se conserva orden,
secciones de firma y estructura, con reflujo esperado al sustituir marcadores.
Texto DOCX completo comprobado por regresion, sin marcadores pendientes en PDF.
Hash PDF sintetico final:
`fda4cbdfe48fbadf57953ae5dd7f04cd64846527fff84591b4fc8d0f87228b99`.

El adaptador operativo de conversion local requiere LibreOffice mediante ruta
absoluta PRESTADORES_DOCX_PDF_EXECUTABLE, con timeout y perfil temporal privado.
No se instala ni activa en produccion. La equivalencia visual con ESE conversor
queda pendiente: la prueba PDF presente usa Word, no certifica LibreOffice.
No hay nueva dependencia Python productiva. holidays faltante en el interprete
local se instalo solo en carpeta de pruebas; PyMuPDF tambien solo para comparacion.

## Validaciones

Ejecucion PostgreSQL focal inicial: 36/36 PASS, 0 omisiones, 0 fallos. Incluye
Libranza legacy, Prestadores, ownership, firmantes, replay, finalizacion simulada
y concurrencias de callbacks existentes. Ejecucion final ampliada: 39/39 PASS,
0 fallos, 0 omisiones; sustituye la inicial como gate final de regresion. Incluye
17 pruebas nuevas y 22 existentes, con tres pruebas PostgreSQL de concurrencia
real: generacion del nuevo documento, callbacks Prestadores y compatibilidad
Libranza. Tambien confirma bloqueo de envio antes del cliente remoto, con
intentos_firma sin incremento y estado anterior conservado.
HTTP externo, Celery y SMTP bloqueados por el arnes. PostgreSQL16 Docker exclusivo,
host127.0.0.1/puerto aleatorio, usuario y password temporales, datos sinteticos;
se elimina solo su contenedor propio. No se reutiliza .env ni bases operativas.
check sin errores al terminar las migraciones del test; makemigrations --check
--dry-run sin cambios. El aviso0018 del bootstrap vacio no es evidencia productiva.

Gate: integracion local de render/seleccion lista para revision; MAPEO_OPERATIVO
BLOCKED y ENVIO_REAL BLOCKED por las fuentes/paquete anteriores. No habilitar esta
version ni publicar el candidato mientras no se revisen estos limites.

Inventario local exacto: .gitignore (excepcion exclusiva del original aprobado),
contractors/services/documento_mutuo.py, contractors/services/formalizacion.py,
gestion_creditos/services/pagare_service.py,
contractors/tests/test_documento_mutuo.py,
templates/pagares/mutuo_prestadores_v2.0.docx y este documento. Sin cambios a
modelos, migraciones, HTML anteriores, reglas financieras o webhooks. No se
modifica ningun otro worktree. No hay commit, push, conexion productiva ni deploy.

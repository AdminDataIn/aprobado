# POSTFIRMA Prestadores: cierre local y mapa de integración

**27/11/2026. Alcance:** PostgreSQL desechable, titular, pagador, comprobante, firma e importes de prueba. No se consultó producción, no se hizo una transferencia ni se obtuvo una firma externa. No es un instructivo para confirmar desembolsos productivos.

## Qué constituye el desembolso

| Hecho | Registro y efecto |
|---|---|
| Firma completada | FIRMA-02 coteja expediente, PDF, firmante, método, veredicto facial y estado del transporte simulado. Pagaré y formalización firmados; crédito FIRMADO, sin fecha de desembolso, cuotas ni abono. Un HTTP 200 no es evidencia. |
| Preparación de transferencia | Expediente y PDF firmado íntegros, origen completado con hash, identidad asociada, operador con permiso. Un historial idempotente lleva el crédito a PENDIENTE_TRANSFERENCIA. No hay asiento de recaudo ni instrucción bancaria real. |
| Confirmación | Otro operador financiero autorizado, distinto del titular y sin perfil pagador. Revalidación del gate, del pagador y de la versión de oferta; importe Decimal igual al neto, destino cotejado, fecha valor, referencia bancaria y comprobante necesarios. Bloqueo por obligación, expediente, referencia y huella; unicidad PostgreSQL entre obligaciones. |
| Excepción | Una diferencia de importe no crea cuotas ni confirma abono. Queda un antecedente Django con expediente, operador y fecha, visible en el detalle administrativo autorizado. No se almacena el número de cuenta en el log. No corregir el importe ni modificar expedientes firmados para hacerlos coincidir. |
| Calendario | Proyección del Core comparada cuota a cuota con el manifiesto. Si cambian fechas o importes no se acepta por silencio: nueva evidencia del mismo titular vinculada a la huella exacta del plan; jamás se sustituye el PDF. Si se altera el snapshot financiero aprobado, se bloquea en vez de ajustar precios. El último vencimiento debe caber en el flujo contractual acreditado, incluso tras aceptar las fechas. |
| Activación | Confirmación del abono del día de operación (fecha valor local Colombia), activación, historial, cuotas y evidencia conciliada en una transacción. Una fecha valor anterior no se sustituye por hoy: queda para conciliación específica, no se retrodata el Core. No existe habilitación automática para abonos históricos. |

El identificador es el mismo `Credito.numero_credito` desde la originación; el enlace interno es solicitud → gate/version → origen → crédito/formalización → expediente → historial de desembolso. La solicitud no adquiere una segunda máquina de estados. Mi crédito proyecta firma confirmada, desembolso pendiente y crédito activo desde el crédito correspondiente. La empresa sólo ve obligaciones de su ámbito; la cola administrativa no ofrece el botón legacy para un expediente Mutuo. El adaptador sintético no tiene ruta HTTP de activación ni capacidad de envío.

**Conciliación monetaria:** el monto aprobado y el neto previsto del caso no son el capital financiado (incluye comisión, IVA sobre la comisión, seguro y fondo). Importe abonado = evidencia conciliada, nunca inferido de la firma. El Core comprueba monto, tasa, plazo, componentes y plan; cada fila persistida se coteja con capital, interés, importe, vencimiento y saldo del plan aceptado. El saldo inicial financiado no es un recaudo. El Core distingue `Credito.capital_pendiente` (base nominal en la activación) de `saldo_pendiente` (capital financiado al activar); SME reconstruye su capital pendiente desde las cuotas e imputaciones. La regresión reconcilia capital inicial, diferencia del plan y cero pagos sin inventar movimientos. Sin mora ni cargos nuevos.

**Privacidad:** un solo soporte, con nombre opaco en `PRIVATE_DOCUMENTS_ROOT/mutuo_v2_abonos/`, ligado por el historial usado por cartera y por hash a la evidencia; sin URL pública. La ruta, el backend y los archivos de otros productos no se migran. Ante rollback se retira sólo el nuevo soporte de ese intento. Si un proceso muriera entre filesystem y commit, conciliar soportes huérfanos por referencia en modo lectura antes de cualquier tratamiento; nunca eliminar históricos en lote.

## Verificación reproducible

PostgreSQL local exclusivo con base Django `test_mutuo_firma02`, maestro PDF y tres fuentes fuera del Git (`MUTUO_TEST_PDF_REFERENCIA`, `MUTUO_TEST_DIR_FUENTES`). Los tests del expediente bloquean conexiones a proveedores. Ejecutar con `python manage.py test` los siguientes labels y exigir **cero omitidas**:

- `contractors.tests.test_cierre_financiero_prestador`
- `gestion_creditos.tests.test_integridad_originacion_anulacion` (SEC-01, incluida la carrera en ambos órdenes)
- `contractors.tests.test_custodia_mutuo_v2.CustodiaMutuoV2Test.test_flujo_integrado_abono_requiere_pdf_firma_evidencia_y_calendario_aceptado`
- `contractors.tests.test_custodia_mutuo_v2.CustodiaMutuoV2Test.test_conciliacion_enlaza_evento_existente_y_destino_sin_escribir_finanzas`
- `contractors.tests.test_custodia_mutuo_v2.CustodiaMutuoV2Test.test_calendario_inmutable_compara_core_y_exige_nueva_aceptacion`
- `contractors.tests.test_custodia_mutuo_v2.CarreraAbonoMutuoTest` (dos conexiones independientes; doble abono y carrera contra anulación; cierre SME completo en transacción de lectura al corte sintético)

La comprobación de «Mi crédito» y del detalle administrativo usa el cliente Django autenticado. La del pagador usa el queryset real del dashboard con dos empresas; no es una prueba de navegador físico. El cierre SME es interno: no habilita exportación de remisión ni envío.

**Resultado local: 37/37, cero omitidas.** Las dos confirmaciones concurrentes devolvieron la misma evidencia. En la carrera Mutuo contra anulación sólo una operación prosperó. Django no identificó problemas en la base de tests migrada; el modelo final no tiene migraciones sin generar.

## Mapa de integración

Base productiva **declarada**, no releída en esta operación: `e5180b2347163f35def8706cbc57a626cd6e76c4`. Ramificaciones del mismo Git:

| Candidato / base | Dependencias, superficies compartidas y criterio |
|---|---|
| V3 `4c60ab4f` sobre `e5180b23`; RIESGO `49f71d7f` sobre V3 | Operación individual, settings, dispatcher y worker. RIESGO agrega mandato y pruebas, no cambia fórmulas. Mantener solicitud piloto, actor y cola separados; autoevaluación y recuperación globales apagadas. Ratificar R1 incluyendo expresamente capacidad del score y dimensionamiento de oferta. |
| Mutuo V2 `888a3eb8` (padre `d46563e6`, ancestro común con release `e5180b23`) | PDF, custodia, datos del origen y snapshot. Migración contractors.0024_custodia_mutuo_v2; no incorporar DOCX maestros, utilidades de ensayo o fuentes por arrastre a un release habilitado. Herramientas del candidato de homologación no son dependencias productivas aprobadas. |
| FIRMA-02 `0e21c0f2` sobre Mutuo V2 | Comparte formalización, custodia, postfirma, servicios de condiciones y modelos. Migración contractors.0025_ensayo_firma_mutuo_v2. Sin receptor/producto facial real habilitado. El candidato FIRMA-01 separado `5dbfbe09` tiene otra 0024; reconciliar el grafo y probar migración desde copia aislada, no aplicar --fake. |
| HDC-MID `ccf39438` sobre `8e9e55eb`, ya descendiente de FIRMA-02 | Aislar los dos deltas de transporte/evidencia; no volver a importar Mutuo/FIRMA. Settings, snapshots, normalizadores, tests de decisión y separación del receptor Libranza. Ninguna habilitación de proveedor. |
| POSTFIRMA sobre `0e21c0f2` (rama hermana de HDC-MID) | contractors.0026 depende de .0025 y de gestion_creditos.0053 (tipo del campo existente de comprobante, tras SME .0052). Dos restricciones únicas; antes de cualquier integración comprobar referencias normalizadas o huellas duplicadas sin imprimirlas, detener si existen. Sin migración de imágenes, balances o datos históricos. |

**Orden propuesto, no ejecutado:** (1) seleccionar deltas en un candidato de integración aislado desde el HEAD productivo vigente; (2) V3 y documentación R1, más transporte HDC-MID revisado por delta con proveedores deshabilitados; (3) sólo al autorizarse su alcance incorporar Mutuo → firma → postfirma y resolver el grafo facial; (4) verificar entornos con y sin expediente Mutuo, rutas web, SQL/migraciones, privacidad de media, replay y carreras; (5) autorización independiente del release y, separadamente, de la primera operación. No mezclar una barrera de homologación con un interruptor productivo.

**Procesos/dependencias:** web Django/Gunicorn lee estados y permisos; un futuro worker con consumidores de evaluación debe coincidir con el release autorizado de V3. POSTFIRMA no añade worker, beat, dependencia Python ni tarea de desembolso. La composición ya usa pypdf 6.14.2, ReportLab 4.5.1, Pillow 12.2.0 y charset-normalizer 3.5.3 en el entorno de ensayo; revisar licencia Aptos y custodia de activos antes del VPS. No habilitar `PRESTADORES_MUTUO_V2_HOMOLOGACION`, base sintética o lista de créditos en instancias productivas. No activar `PRESTADORES_V3_PILOTO_SOLICITUD_ID` en servicios generales, ni banderas DataCrédito, timer o recuperación.

**Prueba conjunta imprescindible:** V1 intacta y V3 individual; HDC incompleto sin aprobación; aprobación y pagador versionados; Mutuo íntegro; identidad facial del firmante acreditada, no inferida de doc_signed; abono privado único y aceptación específica si cambia el calendario; visibilidad por actor, conciliación SME y regresiones SEC-01/Libranza. El paso de transporte simulado a eventos bancarios y de firma auténticos no está autorizado ni homologado aquí. No iniciar BRE-B automáticamente.

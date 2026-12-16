# Consola V2 R13 | Revisión local

Base: 059eb46ccde66a194f95e8a156713248ba480164 (R12). Sin migraciones, cambios
de permisos, servicios externos ni cambios de configuración productiva.

## Gestión de ejecutivos

- /gestion/v2/ejecutivos/ y filtro ?asesor=<id>. La consola original conserva
  /gestion/ejecutivos/. Las dos usan build_admin_asesores_context y
  PagoComisionEjecutivoForm. No se recalculan saldos o comisiones en el navegador.
- Consola habilitada, autorización de consulta de indicadores y permisos
  gestion_creditos.view_asesorcomercial y gestion_creditos.view_pagocomisionejecutivo.
  El registro exige además operaciones V2 y gestion_creditos.add_pagocomisionejecutivo.
  El servidor verifica permisos y CSRF, asigna el actor y redirige tras el alta.
  Es registro de un pago, no una orden de transferencia. Ante un resultado incierto
  comprobar pagos y soportes antes de reintentar; el bloqueo de doble clic no es
  idempotencia bancaria. No se habilitan cuentas ni restricciones.
- Comparar consolidado y ejecutivo seleccionado: colocación, empresas, activos,
  pagados, comisiones generadas, pagadas, pendientes y saldo de cartera.
  El historial muestra los diez últimos pagos de la selección. Abrir y cerrar
  el formulario sin enviarlo durante la revisión del PM.

## Cinco observaciones

1. Resumen: crédito ACTIVO y EN_MORA se cuentan por separado en el universo
   del producto. No se atribuye el estado actual a cortes históricos.
2. Originación: anulación como acción excepcional compacta, sin banda de fondo.
3. Se conserva motivo, confirmación, revisión y CSRF; casilla alineada.
4. Tesorería: actas con resumen y total destacado, distribución y asientos
   en paralelo en escritorio; apilados en móvil. Sin cambio de escritor.
5. Gerenciales, informe geografia: mapa y directorio del municipio sincronizados
   con las filas, también al paginar. Las empresas sin ubicación se pueden
   consultar sin asignarles coordenadas. No representa la residencia del titular.

## Cartografía

Datos de [Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/),
dominio público, Admin 1 10m, v5.1.2.
[Fuente](https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/ne_10m_admin_1_states_provinces.geojson)
SHA256 22d0e3ad85eb3e27f17cabf8ba2d50e554fbc27a87796ff891d958185da62fb5.
Filtro adm0_a3=COL, simplificación de contornos (0,012 grados), x=(longitud+82)*30,
y=(14-latitud)*30. Recurso local frontend-consola/src/colombia-ne.json.
No depende del mapa del home ni transmite municipios o nombres a terceros.

## Validación

- PostgreSQL aislado: gestion_creditos.tests.test_revision_r13 cubre paridad
  con la consola clásica, denegaciones directas, flags, CSRF, registro sintético,
  separación de estados y geografía con y sin filtro.
- Compilar desde frontend-consola con npm run build; comprobar desde la raíz
  con python frontend-consola/verificar_artefacto.py --version r13.
- Revisar en escritorio y móvil, temas claro y oscuro, con datos sintéticos.
  Solo consultas en navegador, sin confirmar movimientos. El paquete de siete
  archivos r13 se conserva separado de r12. No se autoriza publicación aquí.

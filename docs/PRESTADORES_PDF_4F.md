# APROBADO-03-PDF-4F: certificado bancario

Base: `efebbe813da46817ca8f67dc3b5a0bc337b7fd5e`. Solo Prestadores. No modifica
la aceptación financiera, verifica cuentas bancarias ni acredita identidad.

## Decisión de apertura

P0-4D/4E remitió el desbloqueo a P0-4F; el roadmap dejó pendiente la política.
No se encontró autorización institucional para habilitarla en producción.
Sin configuración, incluso si se manipula el POST, no se prueba ninguna clave:
se pide una copia desbloqueada. No se conserva el archivo rechazado como documento
aceptado ni se reemplaza lo que ya estaba vinculado a la solicitud.

Solo tras aprobación independiente se podrá configurar
`PRESTADORES_PDF4F_APERTURA_AUTORIZADA=1`. Además, en cada carga el titular debe
marcar la autorización opcional. El método `APERTURA_TITULAR_V1` usa una vez el
número de documento del titular, sin variantes, contraseñas por defecto ni reintentos.
El acta técnica conserva método, autorizante, instante y versión concreta, no la clave.
Una carga correcta solo habilita procesamiento posterior.

## Datos y operación

- Originación, reemplazo y subsanación usan el mismo parser. El proceso aislado
  recibe bytes en memoria, no rutas ni contraseñas por argumentos; no abre la red,
  no ejecuta contenido del PDF y no escribe temporales. Su stderr no se publica.
  Límites: 8 MiB de entrada/salida, 64 páginas, 8 s de reloj; en Linux, 256 MiB
  de espacio virtual, CPU limitada y volcados de memoria deshabilitados.
- Original inmutable bajo `PRIVATE_DOCUMENTS_ROOT`, con nombre aleatorio,
  sin URL pública. El derivado, cuando existe, se guarda en la misma custodia con
  nombre distinto. Los permisos solicitados en POSIX son 0600/0700.
  Las descargas autorizadas devuelven **el original**, nunca el derivado.
- Una versión registra la ruta previa, hashes SHA-256, solicitud a través del
  documento, actor y método. El lector interno verifica integridad antes del uso.
  No se almacenan bytes bancarios en columnas SQL. No se mueven, abren ni migran
  archivos históricos. El servicio conserva las versiones sustituidas; la retención
  de capturas no administra estos archivos. No se habilita ninguna purga.
- Migración aditiva: `contractors.0024_version_certificado_bancario`, dependiente
  de 0023 en esta base. No requiere backfill. Antes de una futura publicación,
  comprobar el grafo de migraciones del HEAD efectivo y que el usuario de Django
  pueda escribir en la custodia privada. No activar la política con el release.

## Validación reproducible

Usar PostgreSQL aislado, almacenamiento de prueba y archivos exclusivamente sintéticos.
Ejecutar `manage.py test contractors.tests.test_pdf_bancario` y las regresiones
documentales del portal. En ningún caso se requieren proveedores ni expedientes reales.

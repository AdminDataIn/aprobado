# Integracion final de Prestadores: alcance de ensayo y limites del release

Base: NOTIF 6f5654a7. El esquema de referencia incluye contractors.0024 (PDF-4F),
contractors.0025 (NOTIF) y gestion_creditos.0059 (Tesoreria).

| Pieza | Referencia Git | Integracion |
|---|---|---|
| Mutuo V2 | 888a3eb8 | PDF directo y custodia; contenido en FIRMA-02 |
| FIRMA-02 | 0e21c0f2 | Manifest, firmante, documento y aceptacion correlacionados; transporte local de homologacion |
| HDC+ / MiDecisor | ccf39438 | Delta desde FIRMA-02; autorizacion, transporte y estados incompletos/inciertos |
| Postfirma | 2f09a749 | Delta desde FIRMA-02; plan aceptado, abono acreditado y activacion unica |
| FIRMA-01 | 5dbfbe09 | Evidencia de identidad; el ensayo SANDBOX_NO_LEGAL no habilita movimientos |
| V3 | 4c60ab4f | Piloto por solicitud; sin activacion global |
| Riesgo R1 | 49f71d7ffe6dea1dad3e447ad3d65322c050e16a | Hijo de V3. Mandato y casos, no cambia parametros. La referencia de 41 caracteres del encargo no es un SHA valido. |

## Upgrade

El ensayo de recambio detecto SQLSTATE 23502 con el escritor NOTIF: el
default Python no cubria INSERT de la version que desconoce firma_facial.
La migracion 0026, aun inedita, conserva DEFAULT '{}'::jsonb NOT NULL en
PostgreSQL; el modelo conserva tambien default=dict para nuevos objetos.
El objeto vacio no es evidencia de identidad ni autoriza un desembolso.
No se modifica ninguna migracion desplegada.

Para el preflight de la ventana posterior, migrar una copia aislada de NOTIF
y ejecutar la preparacion real de formalizacion con el escritor anterior y
el nuevo sobre ese mismo esquema. Verificar en information_schema el default
y NOT NULL, la fila creada sin evidencia y la conservacion de evidencia
preexistente al actualizar otra columna. Repetir tras integrar sobre el HEAD
que publique Tesoreria. No aplicar estas pruebas de escritura en produccion.

Construir la base de referencia con el SHA NOTIF, respaldarla con pg_dump,
restaurarla en otra base PostgreSQL aislada y revisar migrate --plan. Aplicar
solo gestion_creditos.0060_custodia_abono_postfirma (depende de 0059) y la
cadena contractors.0026_formalizacion_firma_facial, 0027_custodia_mutuo_v2,
0028_ensayo_firma_mutuo_v2 y 0029_custodia_abono_postfirma. La ultima tambien
requiere gestion_creditos.0060. No hay backfill ni migraciones aplicadas
renombradas. Comprobar migrate --check, makemigrations --check --dry-run y check.

## Homologacion

test_integracion_final_prestadores registra una cuenta local y usa la misma
solicitud desde el formulario hasta Mi credito. Reutiliza captura de ambas
caras por servicio, analisis del contrato, certificado, simulacion y fuentes
financieras sinteticas. Adopta V3 exclusivamente en el caso de prueba,
exige pagador y conserva el expediente privado, la nueva aceptacion ante
cambio de calendario, el comprobante, el plan y la idempotencia. El ensayo
del expediente exige PostgreSQL local, DB test_mutuo_firma02, lista de
creditos sinteticos y habilitacion exclusiva de homologacion. Ningun PDF del
ensayo debe enviarse a firma. Los tests de navegador y worker son controles
complementarios; no son evidencia de una operacion externa.

## Propuesta de publicacion, no autorizada

1. Mantener simulacion de retencion, PDF-4F sin apertura automatica, piloto
   V3 vacio, sin nuevos timers, perfiles de actor ni cambios de proveedores.
   No instalar fuentes ni activar el transporte sintetico en el VPS.
2. Antes de publicar: repetir el upgrade sobre una restauracion autorizada,
   verificar respaldo/recuperacion, colas y funciones de los consumidores.
   Excluir del release operativo cualquier ruta real que no pueda permanecer
   inactiva. No mezclar la publicacion de codigo con la activacion del producto.
3. Para una ventana posterior: aprobacion explicita del SHA, fast-forward,
   plan exacto de cinco migraciones, Django check, recambio compatible de web
   y workers afectados, postchecks de productos y conciliacion de trabajos.
   Ante incompatibilidad, no procesar nuevos casos de Prestadores; no
   degradar datos ni reabrir escrituras financieras inseguras.
4. Operacion real: ratificacion juridica y soportes institucionales, alcance
   Aptos en VPS, evidencia facial oficial, habilitacion de ambas centrales
   con finalidad/presupuesto y actor autorizados, mandato R1 y piloto V3
   individual. El acta de Postfirma exige acreditar banco, cuenta, fecha,
   importe, soporte y referencia antes de activar. El contexto de prueba
   nunca sustituye estas autorizaciones.

# V2-07E.4 | Candidato para autorización productiva

Base productiva observada: 5f7853f1b04f5c4f213d3e5f376201a8150be804. Padre local: 5be5491a78cbe855de61f6c8ff1fb4809ca2f275. No se publicó código ni se cambió configuración productiva. El SHA de este documento se registra fuera del candidato en el roadmap.

## Seis observaciones del PM, identificadas por contenido

No se recibió una exportación de identificadores de los marcadores. La siguiente correspondencia procede de la revisión escrita, no de identificadores reconstruidos.

| Observación | Resultado verificable |
|---|---|
| Meses técnicos | Claves ISO internas sin cambios. Mes en español y año para el operador; abreviación del eje si falta ancho, asterisco de mes parcial. |
| Seis selectores | Texto breve, icono, foco y selección. Una fila a 1868 px, redistribución sin comprimir la fuente. |
| Composición | Total central, período, importes y porcentajes a la derecha o debajo en móvil. Una sola lista; si los asientos no justifican las partes, barras y residual, sin porcentajes. |
| Reporte incompleto | El acceso principal de Reportes financieros abre la agrupación operativa. Detalle, empresa y ejecutivo consumen el servicio clásico y conservan Excel. El enlace contable previo sigue funcionando como Vencimientos por cuota. |
| Detalle y totales empresariales | Ocho KPI clásicos; vencido, pendiente y recaudo no se derivan por resta. Total antes de paginar; no se agregan personas entre empresas; retorno al filtro y página del consolidado. |
| Identidad visual | Cabecera y controles compartidos con Reportes, estados, importes, contenedor desplazable y paginación. Usuarios y restricciones conservan sus propios permisos. |

## Corte de lectura | 5 de diciembre de 2026, Bogotá

Instantánea consistente de PostgreSQL y cálculos sobre su restauración dentro del VPS. Ningún expediente o identificador personal se descargó. Universo operativo: ACTIVO y EN_MORA; no es una reconstrucción de stock histórico.

| Producto | Vigentes | Cabeceras con capital | Capital informado COP | Puente con plan |
|---|---:|---:|---:|---|
| Libranza | 100 | 100 | 445.419.484,42 | 19, por 23.638.067,85 COP |
| Prestadores, Emprendimiento y Adelanto de Nómina | 0 en cada producto | No aplica | Sin población vigente | No aplica |

En los mismos 19 créditos, la cabecera suma 22.448.067,85 COP: puente menos cabecera = **1.190.000,00 COP**. Excluidos: 78 por diferencia entre principal del plan y financiado documentado, 1 con plan reemplazado sin acreditación y 2 que no superan preliquidación. Los 81 no se interpretan como pérdidas, pagos faltantes ni saldo cero. **No hay capital global certificado.**

Otras diferencias, de universos distintos: saldo pendiente según cuotas 585.275.080,50 frente a saldo de cabecera 580.378.084,06 (diferencia 4.896.996,44 COP); residual aplicado menos cuatro componentes -8.447,83 COP. Ninguna diferencia fue ajustada.

## Recuperación, autenticación y pruebas

- Respaldo nuevo, 1.392.108 bytes, SHA-256 773d156b318d766008cdea94f984a8ec1ceb6683a04640ec69a2900d191706c3. Custodia privada /root/aprobado_backups/v207e4-preparacion/aprobado-e4.IrQPZ5Oi.dump, modo 0600. Restauración lógica a PostgreSQL 16 separado, solo socket privado; 155 migraciones originales. Copia temporal retirada tras el ensayo. No es un respaldo permanente para cualquier ventana futura.
- Plan: únicamente usuarios.0008_suspensionacceso, tabla aditiva, sin backfill. Upgrade correcto, tabla vacía, nada más pendiente. Con el esquema nuevo, el código productivo anterior y el candidato de cuentas crearon y autenticaron identidades sintéticas dentro de transacciones revertidas. No habilitar suspensiones con escritores antiguos en servicio.
- Nueve pruebas de E.3 en base de pruebas desechable del clúster aislado del VPS. No se alteraron cuentas restauradas de clientes. Verificados 14 triggers breb_fence y además el trigger distinto de inmutabilidad de actas.
- PostgreSQL sintético local: 53/53 (panel E.2, E.3, E.4, restricciones, Tesorería V2 y contención); 18/18 de activación, recuperación y obligaciones, tres repetidas: **68 casos únicos**. Las nueve repeticiones en VPS tampoco se suman. Django check y detección de migraciones sin cambios. En el ensayo remoto de estructura sin carpeta static hubo advertencia W004; no es la comprobación del paquete final.
- Edge contra el laboratorio: 12/12 renders estables en seis series, 10/10 interacciones, 7/7 comprobaciones de paridad visual, filtros y territorio. Sin escrituras ni revisión visual sobre producción. Material sintético en output/v207e4 del espacio de trabajo, no incorporado al release.
- Geometría departamental: licencia no acreditada. Fuera de git archive por atributo de exportación y excluida explícitamente de collectstatic para este paquete. No se solicita por la consola r5; se conservan el selector, las empresas y la tabla. No retirar ni sobrescribir el mapa del home. Preservar r1-r4 en destino.
- Artefacto: output/v207e4/consola-r5.zip, SHA-256 59fd06b384031213554cd75d98c3502a402d67849e196f64c53213cb65daf6c3, listado y huellas por archivo en frontend-consola/manifest-r5.json. empaquetar_r5.py solo admite los siete archivos de una recolección aislada y rechaza contenido distinto, geometría presente o sobrescritura del ZIP.

## Ventana propuesta | no ejecutar sin autorización del SHA

1. Revalidar SHA local, origen, VPS y ascendencia. Revisar **todo** el delta desde producción con git diff --name-status 5f7853f1..CANDIDATO, no solo el último commit. Confirmar único cambio de esquema, capacidad, respaldo vigente restaurable y ausencia de trabajos o confirmaciones inciertas. Detenerse si cambia cualquier condición.
2. Confirmar en el entorno efectivo de cada master y worker APROBADO_ADMIN_CONSOLA_V2=1 y APROBADO_ADMIN_CONSOLA_V2_OPERACIONES=1; CUENTAS y RESTRICCIONES deben resolver a 0 (en la lectura previa estaban ausentes). No conceder permisos ni tocar listas nominales. No activar proveedores o tareas diferidas.
3. Preparar el árbol exacto por fast-forward. Antes de dirigir tráfico nuevo, ensayar el plan y aplicar únicamente usuarios.0008, verificar tabla y ausencia de operaciones pendientes. No retroceder el esquema como contingencia. No activar los escritores de cuentas ni restricciones.
4. Publicar solo el prefijo r5 del artefacto validado en una ubicación nueva; comprobar las siete huellas antes de conmutar. No recompilar en VPS, no aplicar collectstatic --clear sobre el live, no sustituir el storage del home. Si hay que reconstruir el paquete en aislamiento: STATIC_ROOT vacío, collectstatic --noinput --ignore=maps/colombia.geo.json; ejecutar frontend-consola/empaquetar_r5.py sobre esa raíz y cotejar todos los archivos con el manifiesto.
5. Usar el recambio web homologado: master alterno, Django check, comprobación local autenticada de lectura, validar Nginx, conmutar y drenar peticiones y escritores admitidos. Sin reinicio de Celery o Beat por precaución. Ante diferencias no explicadas o nuevos 5xx, detener la conmutación.
6. Postchecks: SHA efectivo, flags por proceso, siete assets HTTPS, clásica y V2; revisar como operador autorizado Resumen, cambios de serie, filtros y exportación de obligaciones, ficha de usuarios y restricciones de solo lectura. Verificar permisos, acceso privado, 14 fences, contención y continuidad de operaciones sin crear transacciones. Comprobar que la revisión del PM se hace con el corte y el alcance visibles, sin divulgar datos.
7. Contingencia: devolver el tráfico al último master productivo seguro 5f7853f1, conservar la tabla aditiva, los prefijos anteriores y los correctivos financieros. Drenar y conciliar cualquier petición financiera ya admitida antes de reintentar. No restaurar la base ni modificar históricos. Si el problema está en el Core compartido usar contención selectiva autorizada, no una reversión financiera indiscriminada.

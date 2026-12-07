# E.5 · Composición operativa r8 y preparación productiva

Base de revisión bb4f6736c0be460defd6d4bb5dc8c1609600b020; producción E.4 926d172972addac5b1c187e0148d745750778c60. Revisión de diseño posterior a 1ce02458. El SHA de este documento se registra en el roadmap para evitar autorreferencias. No constituye autorización de publicación.

## Vistas para el PM y para diseñar en ChatGPT

Comparador local: `output/v207e5-composicion/comparacion.html`. Permite elegir vista y ancho; abre cada PNG a resolución original. Son 55 pares sintéticos (11 estados, cinco anchos). Visor navegable: http://127.0.0.1:19454/gestion/v2/ ; usuario revision-pm-r8. Copiar la contraseña sin imprimirla: `docker exec v207e5r8-v207e5r8-web-1 cat /tmp/clave-revision | Set-Clipboard`. Borrar el portapapeles tras ingresar. R7 continúa en 19453.

| Anotación | Decisión de composición | Qué contrastar |
|---|---|---|
| 1–4 · Expediente | Identidad como cabecera, acceso financiero separado, condiciones a todo el ancho, datos personales y vinculación en dos columnas. Etapa, documentos y acción excepcional mantienen su lugar y autorización. | expediente, cabecera, accion, solicitante, oscuro |
| 5 · Pago individual | Encabezado y cifras de saldo alineados al extremo derecho, sin cambiar crédito ni acciones. | individual |
| 6 · Cartera por empresa | Dona contenida a la izquierda, leyenda a la derecha con nombre, importe y porcentaje; apilado en móvil. Se conserva tabla, ranking y fallback si faltan datos. | participacion, ranking |
| 7–8 · Agrupado | Banco compacto, pagos previos plegables si existen, selección visible en cabecera y panel de revisión lateral en escritorio. El titular identifica la fila; debajo, referencia y cuota. | agrupado, seleccion |
| 9 · Obligaciones | El retorno con flecha está fuera de la navegación por perspectiva; conserva empresa, filtros y página. | retorno |

Referencias: cuatro vistas adjuntas al encargo; contrato, HTML y 04_agrupado, 08_gerencial y 10_expediente de output/revision-pm-e5-diseno. Se aplicó su composición, no sus cifras o lógica. Para una nueva propuesta en ChatGPT, usar las capturas sintéticas del comparador, nunca capturas reales de titulares.

**Criterios reutilizables de diseño.** Empezar cada expediente por «quién es, de qué producto se trata y en qué estado está». Reservar el azul sólido para el siguiente paso; volver es navegación, exportar es obtener un archivo y anular es excepcional. En Tesorería mantener cerca las filas y su resumen sin ocultar la procedencia del dinero. En Analítica, cada color debe poder seguirse hasta una etiqueta, una cifra y su universo. Probar una tabla con nombres largos y un estado sin datos antes de aprobar el diseño móvil.

## Fuente y límites de la información

- Solicitante de Libranza mostraba Titular #ID porque lib_detail leía el nombre de auth.User, no el detalle enlazado al crédito; la cuenta de prueba sin nombre reproducía el síntoma. Resumen y Solicitante usan ahora el mismo selector autorizado del objeto actual. Prestadores usa su propia solicitud. Contacto y documento no se incluyen sin el permiso correspondiente. No hay backfill. Un archivo registrado no se declara validado.
- En agrupado, la suma de entradas seleccionadas es sólo una ayuda preliminar. Nunca se envía como importe autorizado. El Core verifica transferencia, importes previos, disponible, remanente y revisión al preparar/confirmar el acta. No se infieren pagos previos de su valor nominal; sin selección se indica ausencia de vínculos. Confirmar no es lo mismo que seleccionar o revisar.
- El gráfico usa saldo informado, no capital certificado. No oculta grupos con saldo cero. El porcentaje presentado se redondea para lectura y no se usa en contabilidad.
- No se modificaron exportadores, modelos, escritores, servicios bancarios ni reglas financieras respecto al candidato de partida. El delta acumulado desde E.4 sí incluye el trabajo ya homologado de E.5 y r6/r7, no sólo la presentación r8.

## Validaciones

- 50/50 casos PostgreSQL: las 48 regresiones anteriores más paridad de identidad por objeto y no divulgación de contacto/documento sin permiso. Se preservan pruebas pantalla/Excel, filtros, selección, idempotencia, confirmación y contención. Ninguna escritura de prueba fuera de aislamiento.
- Edge en 1868, 1543, 1440, 1024 y 390 px en ambos candidatos: flujo de selección, filtro, paginación, alternancia de gráfico, retorno y ambos temas. Candidato sin desborde horizontal de página ni errores JS observados. El saldo del caso activo se diferencia de las condiciones de la solicitud. No se pulsó confirmar ni anular.
- Django check sin incidencias; makemigrations --check --dry-run sin cambios. 14 triggers breb_fence habilitados en el laboratorio. Sin migración nueva desde E.4. r1–r7 preservados. Revisión final de las siete huellas r8 por HTTP y ZIP local de siete archivos, sin recompilación de producción.
- Paquete `output/v207e5-composicion/consola-r8.zip`; SHA-256 1a5b7f365945d7847bff8f480861b58edb0d3384aeeabf05036192a7e5abb506. Contiene sólo consola_v2/r8/assets. La fuente de verificación por archivo es frontend-consola/manifest-r8.json.

## Ventana de publicación y contingencia

1. Solicitar autorización expresa **del SHA exacto**. Volver a comprobar el HEAD del VPS y la rama release/prestadores-prod-2026-08-28, ascendencia y diff acumulado completo. Ambos se observaron en E.4 durante la preparación. Si cambian, detenerse. No introducir candidatos de otras ramas.
2. Respaldo de preparación protegido: restauración lógica completa en clúster PostgreSQL 16 efímero, socket privado, sin red y sin datos descargados; 2.008.125 bytes, SHA-256 c0526d2ec5f7760e56826acaae46c3dc091b7cd6ab39021d9416caedfd80320f. Comprobadas tabla de migraciones y 14 protecciones BRE-B restauradas. No sustituye una copia vigente para la ventana si hubo actividad posterior. Conservar en custodia privada configuración web efectiva y paquete anterior.
3. Antes de conmutar: confirmar permisos por operación, contención efectiva, capacidad para dos pools, actas y escritores admitidos, ausencia de confirmaciones inciertas. Verificar plan vacío, flags 1/1/0/0 y prefijo r5 existente. Durante esta preparación fueron conformes en el VPS el plan, las siete huellas r5 y los flags en master y tres workers. No modificar cuentas, restricciones ni destino de /gestion/.
4. Con autorización, publicar por fast-forward. Instalar únicamente los estáticos r8 validados en un directorio nuevo; nunca sobrescribir r1–r7 ni el mapa del home. Validar por HTTPS el manifiesto servido. Reutilizar el procedimiento de pool web alterno y conmutación de V2-07C/E.4, con parámetros del SHA final y **sin** las migraciones ni los flags específicos de releases antiguos. Verificar entorno, Django check, sala para atender tráfico y navegación de lectura antes de conmutar. No reiniciar Celery ni Beat.
5. Validar configuración Nginx antes de la conmutación, drenar peticiones del pool anterior conservando sesiones y conciliando escrituras inciertas antes de reintentar. Postchecks autenticados sólo de lectura: consola clásica/V2, identidad del objeto, agrupado, saldo, ranking, retorno, permisos, flags, controles financieros, errores 5xx y aislamiento. No usar transacciones reales para probar. No publicar capturas productivas identificables.
6. Contingencia: por defecto, devolver tráfico al pool E.4 acreditado con sus assets r5; mantener r8 disponible para páginas ya abiertas, no revertir esquema ni restaurar el dump sobre producción. Si el defecto afecta integridad del Core, contener sólo escrituras afectadas y conciliar antes de reabrir. Nada de esta secuencia se ha ejecutado en producción salvo comprobaciones de lectura y respaldo.

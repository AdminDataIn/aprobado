# E.5 · Revisión visual y operativa del PM

Base d701a555664525d157056627e6e04f2766eaf6f6; continuidad de cde4d368. Sólo laboratorio. No es aceptación del PM ni autorización de publicación.

## Acceso y evidencia

- Candidato: http://127.0.0.1:19453/gestion/v2/ · usuario sintético `revision-pm-e5`. Copiar la clave al portapapeles sin imprimirla: `docker exec v207e5pm-v207e5pm-web-1 cat /tmp/clave-revision | Set-Clipboard`. Limpiar el portapapeles después. En la misma máquina, la base de comparación continúa en 19452.
- Material del PM: `output/revision-pm-e5-diseno/`. Se cotejaron los 36 archivos contra el ZIP. Se revisaron LEEME, contrato, instrucción, HTML, 18 PNG y las 13 observaciones WebP. No se incorporaron al bundle ni se usaron cifras del prototipo.
- Evidencia propia: `output/v207e5-pm/`. Para cada nombre de la última columna hay `antes-NOMBRE.png` y `despues-NOMBRE.png`; las capturas adicionales de interacción llevan sólo prefijo despues. Las referencias numéricas son los prefijos de PNG en diseno; las anotaciones, los mismos ID en observaciones. Todas las capturas propias usan datos sintéticos.

| ID | Diseño | Cambio comprobable en la consola | Comparación |
|---|---|---|---|
| 01 | 11, 15 móvil | Modal común de las seis series: fecha, producto, unidad, cifras, paginación y cierre. Escape devuelve el foco; tabla desplazable. | modal-1868, modal-1440, modal-1024, modal-390 |
| 02 | 01 | En Pagos por conciliación cada barra muestra casos de la categoría sobre pagos del universo del filtro, no un porcentaje de COP. | conciliacion |
| 03 | 12, 13 | Control de tema independiente del menú, iconos locales, identidad de sesión y logout POST con CSRF. | cuenta, oscuro |
| 04 | 02 | Un solo acceso Excel en cabecera de Créditos vinculados. Reutiliza selección y permisos; unidad COP separada. | cartera |
| 05 | 03 | Buscar titular, empresa o referencia, y documento sólo con permiso. Consulta privada por POST con token corto en sesión; enlace al PK exacto. | individual |
| 06 | 04, 15 móvil | Selección explícita de cuotas, visibles de esta página, parcial editable y límite del formulario central. Se conservan selecciones y valores fuera del filtro/página. Pagos previos no se reaplican. | agrupado, agrupado-390; adicional distribucion |
| 07 | 05, 15 móvil | Ficha previa identifica titular, empresa, crédito, saldo registrado y cuotas abiertas. La fecha valor, transferencia y soporte se revisan en el servicio central; el acta distingue liquidación y diferencia firmada. | cancelacion, cancelacion-390 |
| 08 | 06 | Vencimientos por cuota presenta titular, empresa y referencia sin sustituir PK, cuota, calendario ni valor. Incluidos también en Excel. | cuotas |
| 09 | 07 | Se conservan los ocho indicadores y las perspectivas; vencido con énfasis semántico, icono y acción para ver obligaciones con contexto. | obligaciones |
| 10 | 08 | Participación sólo con cobertura completa, saldos no negativos y total positivo; ocho mayores y resto exacto, nombres e importes. Ranking alternativo y detalle completo disponibles. | gerencial; adicional ranking |
| 11 | 09, 14 | Consulta de cuenta en modal nativo; estado, identidad, permisos e historial según autorización. Cerrar conserva filtros/página; devuelve foco. Escritura de cuentas y restricciones deshabilitada. | usuario |
| 12 | 10 | Anulación excepcional diferenciada. Comprueba estado, operador y ausencia de movimientos con los validadores del Core antes de ofrecer la acción; servidor sigue revalidando la confirmación. | excepcion |
| 13 | 10, 15 móvil | Ficha inicial de Originación: titular, vinculación, condiciones y contacto sólo con permiso. Las pestañas mantienen documentos privados, decisiones, firma e historial del objeto. | expediente, expediente-390; adicional ficha |
| T | 06, 03 | Atributos por clave del crédito, sin nuevas columnas personales en agregados. Detalle abajo. | cuotas, individual; comprobación de libros en PostgreSQL |

## Informes y alcance de la identidad

- `reportes_v2`: obligaciones (vencimientos por cuota), asientos, recaudo, colocación, pagos y obligación individual. Un selector sobre el universo autorizado aporta crédito comercial, titular y empresa tanto a la presentación como al libro; la revisión firmada incluye esos atributos. El libro conserva ID técnico donde existía; para recaudo conserva la referencia comercial previa. Importes siguen siendo numéricos dentro de la precisión admitida por Excel.
- Cartera: exportación de selección filtrada, no sólo de la página. Obligaciones pendientes: vista detalle y su libro incluyen titular, empresa y crédito; ejecutivo y empresa siguen agregados. Sin empresa o sin titular se señala ausencia. No se incorporan cédulas, direcciones o correos a los libros por este cambio. No se modificaron exportadores de la consola clásica.
- Cancelación: no hay cotización certificada por teclear el importe. Un saldo de cabecera no sustituye la liquidación. La diferencia es recibido menos liquidación en el acta. Insuficiencia no habilita confirmación; un rechazo del Core requiere revisión. En agrupado, el total propuesto, importe previo y remanente proceden del acta de revisión, no de una fórmula JS. Seleccionar nunca aplica dinero.
- Gerencial: la base es saldo informado de los grupos del selector, no principal certificado. La leyenda y tabla conservan el universo incluyendo el grupo sin empresa cuando existe; el ranking no se presenta como el 100 % del universo.

## Verificación reproducible

Django: suites test_panel_e5, test_panel_e4, test_tesoreria_v2, test_originacion_v2 y PanelE3Tests.test_componentes_y_residuo (39 casos anteriores). Nuevos: test_revision_visual_pm (nueve métodos; un caso contrasta seis informes y sus Excel y tres verifican diferencias de cancelación: -0,01, 0,00 y +0,01). No sumar subcasos ni repeticiones al total. Los tests de escrituras usan la base PostgreSQL de pruebas, no la base del visor o producción.

Edge local: comparación en 1868, 1440, 1024 y 390 px; Escape y retorno de foco; claro/oscuro; nueve rutas de detalle. Se ejercitaron selección, filtrado y paginación de cuotas sin enviar el formulario, los dos modos de gráfica, la ficha de usuario y las vistas móviles de agrupado, cancelación y expediente. Script reproducible y PNG en la carpeta de evidencia.

Controles de entrega: Django check, detección de migraciones, diff Git y huellas de r1 a r7, incluyendo los siete archivos r7 servidos por HTTP. Catorce triggers breb_fence habilitados en PostgreSQL aislado. Cuentas y restricciones siguen apagadas, consulta y operaciones activas en el laboratorio. No se leyó ni modificó producción; los flags productivos no se presentan como reverificados. Sin nuevas dependencias, cambios de esquema, pagos reales, altas de usuarios reales ni publicación.

Resultado: **48/48 PostgreSQL** (45 en la pasada conjunta y tres comprobaciones adicionales del acta). Django sin incidencias, sin migraciones, Git sin errores de espacios. Comparador de capturas: `output/v207e5-pm/comparacion.html`. Estado: READY_LOCAL_PARA_REVISION_PM.

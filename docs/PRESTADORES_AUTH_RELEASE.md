# APROBADO-03-AUTH: acceso de titulares

Base: `a8a90eee6693cf1341e10b181ae5720e93856259`. Sin migraciones,
proveedores, permisos o variables nuevas. Registro, login, logout y reset siguen
delegados a Allauth. No se reescriben cuentas, claves ni enlaces anteriores.

El UID Google previamente asociado sigue siendo el identificador de acceso.
Ante una coincidencia de correo sin enlace, el titular debe acceder a su cuenta
local (o recuperar su clave) y conectar Google desde la pantalla de conexiones
de Allauth. El control se aplica en el adaptador compartido: una cuenta local
es la misma en ambos hosts. No se cambian los formularios propios de Libranza.
Las vistas de titular de Prestadores no admiten PerfilPagador. El destino de
retorno en ese portal debe ser una ruta local reconocida por su URLconf.

## Ventana independiente

1. Obtener autorización para el SHA exacto registrado en el roadmap. Confirmar
   base en VPS y remoto, ascendencia directa, diff y checkout sin cambios
   inesperados. Detenerse ante divergencias o migraciones pendientes.
2. Generar y comprobar el respaldo institucional y su restauración aislada.
   Publicar solo el SHA autorizado y actualizar el VPS por fast-forward.
3. Ejecutar `manage.py check` y `manage.py migrate --check` (no aplicar
   migraciones). El JavaScript añadido es de pruebas: no requiere collectstatic.
   Recambiar gradualmente solo los workers de Gunicorn, sin detener los demás
   servicios ni invalidar sesiones.
4. Contrastar los SHA, salud HTTPS, cookies y CSRF, entradas a registro, login,
   recuperación, redirección de Mi crédito y ausencia de errores nuevos.
   Verificar los casos de escritura en PostgreSQL aislado con correo en memoria
   y Google simulado; no usar titulares reales en los postchecks.
5. Ante fallo de acceso, conservar sesiones y vínculos, delimitar el flujo
   afectado y corregir hacia adelante. No restaurar la vinculación automática
   por correo ni revertir datos de cuentas para recuperar disponibilidad.

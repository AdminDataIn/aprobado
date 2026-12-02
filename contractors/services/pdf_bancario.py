import hashlib
import os
import re
import subprocess
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.views.decorators.debug import sensitive_variables

MAX_BYTES = 8 * 1024 * 1024
MENSAJES = {
    1: 'El certificado está protegido. Carga una versión PDF desbloqueada.',
    2: 'No pudimos abrir el certificado protegido. Carga una versión PDF desbloqueada.',
    3: 'El PDF está dañado o no se puede leer. Reemplaza únicamente el certificado.',
    4: 'El certificado excede los límites de procesamiento. Carga un PDF de hasta 8 MB y 64 páginas.',
    5: 'El contenido del archivo no es PDF. Selecciona un certificado en formato PDF.',
}
LISTO = 'Certificado recibido para procesamiento. Esto no valida su contenido bancario.'
_nuevos = ContextVar('archivos_nuevos_pdf4f', default=None)


@contextmanager
def custodia_carga():
    """The filesystem does not roll back with the enclosing application transaction."""
    if _nuevos.get() is not None:
        yield
        return
    rutas = []
    token = _nuevos.set(rutas)
    try:
        yield
    finally:
        _nuevos.reset(token)
        if rutas:
            from contractors.models import VersionCertificadoBancario
            from gestion_creditos.storage import certificado_prestador_storage
            for campo, ruta in rutas:
                # If DB status cannot be established, retain rather than destroy evidence.
                if not VersionCertificadoBancario.objects.filter(**{campo: ruta}).exists():
                    certificado_prestador_storage.delete(ruta)


def registrar_archivo_nuevo(campo, ruta):
    _nuevos.get().append((campo, ruta))


class CertificadoPreparado(ContentFile):
    """Only the original goes through the ordinary document download endpoint."""


@sensitive_variables()
def preparar(archivo, *, numero='', aceptado=False, actor_id=None):
    if isinstance(archivo, CertificadoPreparado):
        archivo.seek(0)
        return archivo
    if archivo.size > MAX_BYTES:
        raise ValidationError(MENSAJES[4], code='pdf4f_4')
    archivo.seek(0)
    try:
        raw = archivo.read(MAX_BYTES + 1)
    finally:
        archivo.seek(0)
    if len(raw) > MAX_BYTES:
        raise ValidationError(MENSAJES[4], code='pdf4f_4')
    key = b''
    if (settings.PRESTADORES_PDF4F_APERTURA_AUTORIZADA and aceptado is True and actor_id
            and re.fullmatch(r'[0-9]{6,12}', str(numero))):
        key = str(numero).encode('ascii')
    try:
        result = subprocess.run(
            [sys.executable, '-I', '-B', str(Path(__file__).with_name('_pdf4f_worker.py'))],
            input=key + b'\n' + raw, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={k: os.environ[k] for k in ('SystemRoot', 'WINDIR', 'LANG') if k in os.environ},
            timeout=8, check=False,
        )
        code = result.returncode
    except (subprocess.TimeoutExpired, OSError):
        code = 4
    if code:
        code = code if code in MENSAJES else 4
        raise ValidationError(MENSAJES[code], code=f'pdf4f_{code}')
    original = CertificadoPreparado(raw, name='certificado.pdf')
    original.sha256 = hashlib.sha256(raw).hexdigest()
    original.derivado = result.stdout
    original.autorizante_id = actor_id if original.derivado else None
    return original


@sensitive_variables()
def archivo_para_procesamiento(documento, *, usuario):
    """Read the current revision only; never serve this copy as signed evidence."""
    from django.core.exceptions import PermissionDenied
    if not usuario.is_authenticated or documento.solicitud.usuario_id != usuario.pk:
        raise PermissionDenied
    version = documento.versiones_bancarias.get(ruta_original=documento.archivo.name)
    with documento.archivo.storage.open(version.ruta_original, 'rb') as origen:
        data = origen.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES or hashlib.sha256(data).hexdigest() != version.hash_original:
        raise ValidationError('No se pudo verificar la integridad del certificado.')
    if version.metodo == 'APERTURA_TITULAR_V1':
        with documento.archivo.storage.open(version.ruta_derivado, 'rb') as copia:
            data = copia.read(MAX_BYTES + 1)
        if not data or hashlib.sha256(data).hexdigest() != version.hash_derivado:
            raise ValidationError('No se pudo verificar la copia de procesamiento.')
    return ContentFile(data, name='copia-procesamiento.pdf')

"""Acceso documental por objeto; nunca por una ruta proporcionada por el cliente."""

from contextlib import ExitStack
from pathlib import Path
import re
from urllib.parse import quote

from django.apps import apps
from django.conf import settings
from django.core.exceptions import PermissionDenied, SuspiciousFileOperation
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils.http import content_disposition_header
from PIL import Image


# Solo campos expresamente clasificados como privados. No incluye imagenes/logos publicos.
DOCUMENTOS = {
    'libranza': ('gestion_creditos.CreditoLibranza', (
        'cedula_frontal', 'cedula_trasera', 'certificado_laboral',
        'contrato_prestacion_servicios', 'desprendible_nomina', 'certificado_bancario')),
    'emprendimiento': ('gestion_creditos.CreditoEmprendimiento', ('foto_negocio',)),
    'imagen-negocio': ('gestion_creditos.ImagenNegocio', ('imagen',)),
    'pago': ('gestion_creditos.HistorialPago', ('comprobante',)),
    'lote': ('gestion_creditos.LotePagoEmpresa', ('archivo', 'comprobante')),
    'historial': ('gestion_creditos.HistorialEstado', ('comprobante_pago',)),
    'pagare': ('gestion_creditos.Pagare', ('archivo_pdf', 'archivo_pdf_firmado')),
    'movimiento': ('gestion_creditos.MovimientoAhorro', ('comprobante',)),
    'comision': ('gestion_creditos.PagoComisionEjecutivo', ('comprobante',)),
    'prestador': ('contractors.ContractorApplicationDocument', ('archivo',)),
    'video-marketplace': ('gestion_creditos.MarketplaceItem', ('video',)),
}


def recurso_documental(modelo, campo):
    return next((recurso for recurso, (label, campos) in DOCUMENTOS.items()
                 if modelo._meta.label_lower == label.lower() and campo in campos), None)


def url_documento(archivo):
    if not archivo or not archivo.instance.pk:
        return ''
    recurso = recurso_documental(type(archivo.instance), archivo.field.name)
    if not recurso:
        return ''
    return reverse('documentos:descargar', kwargs={
        'recurso': recurso, 'objeto_id': archivo.instance.pk, 'tipo': archivo.field.name,
    })


def exigir_acceso(usuario, *, propietario_id=None, empresa_id=None, permisos=()):
    if not usuario.is_authenticated or not usuario.is_active:
        raise PermissionDenied
    perfil = getattr(usuario, 'perfil_pagador', None)
    # Un perfil pagador nunca obtiene acceso transversal por ownership/permisos accidentales.
    if perfil is not None:
        if perfil.es_pagador and empresa_id and perfil.empresa_id == empresa_id:
            return
        raise PermissionDenied
    if propietario_id and usuario.pk == propietario_id:
        return
    if usuario.is_staff and any(usuario.has_perm(permiso) for permiso in permisos):
        return
    raise PermissionDenied


def exigir_acceso_credito(usuario, credito, permisos=(), identidad=False):
    detalle = getattr(credito, 'detalle_libranza', None)
    adelanto = getattr(credito, 'detalle_adelanto_nomina', None) if detalle is None else None
    empresa_id = detalle.empresa_id if detalle else (
        adelanto.vinculo_laboral.empresa_id if adelanto else None)
    permisos_staff = ('gestion_creditos.view_identity_documents',) if identidad else (
        'gestion_creditos.view_credito',) + tuple(permisos)
    exigir_acceso(usuario, propietario_id=credito.usuario_id,
                  empresa_id=empresa_id,
                  permisos=permisos_staff)


def resolver_documento(usuario, recurso, objeto_id, tipo):
    especificacion = DOCUMENTOS.get(recurso)
    if especificacion is None or tipo not in especificacion[1]:
        raise Http404('Documento no encontrado.')
    objeto = get_object_or_404(apps.get_model(especificacion[0]), pk=objeto_id)
    permiso = f'{objeto._meta.app_label}.view_{objeto._meta.model_name}'
    if recurso in {'libranza', 'emprendimiento', 'pago', 'historial', 'pagare'}:
        exigir_acceso_credito(usuario, objeto.credito, (permiso,),
                              identidad=recurso == 'libranza' and tipo in {'cedula_frontal', 'cedula_trasera'})
    elif recurso == 'imagen-negocio':
        exigir_acceso_credito(usuario, objeto.credito_emprendimiento.credito, (permiso,))
    elif recurso == 'lote':
        exigir_acceso(usuario, empresa_id=objeto.empresa_id, permisos=(permiso,))
    elif recurso == 'movimiento':
        exigir_acceso(usuario, propietario_id=objeto.cuenta.usuario_id, permisos=(permiso,))
    elif recurso == 'comision':
        exigir_acceso(usuario, propietario_id=objeto.asesor.usuario_id if objeto.asesor.activo else None,
                      permisos=(permiso,))
    elif recurso == 'prestador':
        # Antes de originacion, la revision contractual sigue siendo interna.
        exigir_acceso(usuario, propietario_id=objeto.solicitud.usuario_id,
                      permisos=('contractors.can_view_contractor_review_queue',))
    elif recurso == 'video-marketplace':
        perfil = getattr(usuario, 'perfil_marketing', None)
        propietario = usuario.pk if perfil and perfil.activo and perfil.empresa_id == objeto.empresa_id else None
        exigir_acceso(usuario, propietario_id=propietario, permisos=(permiso,))
    return getattr(objeto, tipo)


def ruta_documental(archivo):
    """Valida tambien referencias historicas y enlaces simbolicos antes de abrir."""
    if not archivo:
        raise Http404('Documento no disponible.')
    try:
        ruta = Path(archivo.path).resolve(strict=True)
        roots = (Path(settings.MEDIA_ROOT).resolve(), Path(settings.PRIVATE_DOCUMENTS_ROOT).resolve())
        if not ruta.is_file() or not any(ruta.is_relative_to(root) for root in roots):
            raise Http404('Documento no disponible.')
        return ruta
    except (OSError, ValueError, SuspiciousFileOperation):
        raise Http404('Documento no disponible.') from None


def _pdf_con_indice(entrada, tamano):
    # Verificar el cierre y el destino de startxref sin expandir streams del PDF.
    entrada.seek(max(0, tamano - 1024))
    cierre = re.search(rb'startxref\s+(\d{1,10})\s+%%EOF\s*\Z', entrada.read())
    if not cierre or not 0 < int(cierre[1]) < tamano:
        return False
    entrada.seek(int(cierre[1]))
    indice = entrada.read(512)
    return bool(re.match(rb'xref\s+\d+\s+\d+\s', indice) or (
        re.match(rb'\d+\s+\d+\s+obj\s*<<', indice) and re.search(rb'/Type\s*/XRef\b', indice)
    ))


def _formato_comprobante(entrada):
    """Devuelve extensión canónica y si es seguro ofrecer vista previa."""
    tamano = entrada.seek(0, 2)
    entrada.seek(0)
    if not 0 < tamano <= 8 * 1024 * 1024:
        return '.bin', False
    if re.match(rb'%PDF-(?:1\.[0-7]|2\.0)\s', entrada.read(9)):
        return '.pdf', _pdf_con_indice(entrada, tamano)

    formatos = {'JPEG': '.jpg', 'PNG': '.png', 'WEBP': '.webp'}
    try:
        with Image.open(entrada, formats=tuple(formatos)) as imagen:
            if imagen.width * imagen.height > 20_000_000:
                return '.bin', False
            imagen.verify()
            if imagen.format == 'JPEG':
                # Algunos decodificadores toleran la pérdida del marcador EOI.
                entrada.seek(-2, 2)
                if entrada.read(2) != b'\xff\xd9':
                    return '.bin', False
        # verify() no decodifica los píxeles de un JPEG truncado.
        with Image.open(entrada, formats=tuple(formatos)) as imagen:
            imagen.load()
            return formatos[imagen.format], True
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        return '.bin', False


def respuesta_documental(archivo, nombre_base='documento', *, comprobante_pago=False):
    ruta = ruta_documental(archivo)
    extension = ruta.suffix.lower()
    tipos = {'.pdf': 'application/pdf', '.png': 'image/png', '.jpg': 'image/jpeg',
             '.jpeg': 'image/jpeg', '.webp': 'image/webp', '.mp4': 'video/mp4', '.webm': 'video/webm'}
    media = Path(settings.MEDIA_ROOT).resolve()
    delegar = getattr(settings, 'PROTECTED_LEGACY_X_ACCEL', False) and ruta.is_relative_to(media)
    inline = extension in tipos
    try:
        with ExitStack() as archivos:
            entrada = None
            if comprobante_pago:
                entrada = archivos.enter_context(ruta.open('rb'))
                extension, inline = _formato_comprobante(entrada)
                # No delegar si el proxy podría inferir otro MIME del nombre histórico.
                delegar = delegar and inline and tipos.get(ruta.suffix.lower()) == tipos[extension]
            content_type = tipos.get(extension, 'application/octet-stream')
            if delegar:
                response = HttpResponse(content_type=content_type)
                response['X-Accel-Redirect'] = '/_protected_legacy/' + quote(ruta.relative_to(media).as_posix(), safe='/')
            else:
                if entrada is None:
                    entrada = archivos.enter_context(ruta.open('rb'))
                else:
                    entrada.seek(0)
                response = FileResponse(entrada, content_type=content_type)
                archivos.pop_all()  # FileResponse cierra el mismo descriptor validado.
    except OSError:
        raise Http404('Documento no disponible.') from None
    if not re.fullmatch(r'[a-z0-9-]{1,60}', nombre_base):
        nombre_base = 'documento'
    nombre = nombre_base + (extension if extension in tipos else '.bin')
    response['Content-Disposition'] = content_disposition_header(not inline, nombre)
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    response['Referrer-Policy'] = 'no-referrer'
    response['X-Frame-Options'] = 'SAMEORIGIN'
    response['Content-Security-Policy'] = "sandbox; default-src 'none'; frame-ancestors 'self'"
    return response

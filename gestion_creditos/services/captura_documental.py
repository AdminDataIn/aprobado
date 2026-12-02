import hashlib
import logging
import re
import secrets
from datetime import timedelta
from functools import wraps
from io import BytesIO
from pathlib import Path
from uuid import UUID

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from PIL import Image, ImageOps

from gestion_creditos.models import (
    CapturaDocumentoIdentidad as Captura, SesionCapturaDocumental as Sesion,
    EventoCapturaDocumental as Evento, calcular_hash_archivo, validar_archivo_documento_empresa,
)

quality_log = logging.getLogger('gestion_creditos.captura_calidad')
QUALITY_CODES = frozenset({
    'dark', 'empty', 'bright', 'blur', 'missing', 'missing_no_contour',
    'missing_low_contrast', 'missing_texture', 'small', 'framing', 'ambiguous',
    'unavailable', 'resolution', 'camera_resolution',
})
QUALITY_VERSIONS = frozenset({'id01f-p0-1'})

def _hash(valor):
    return hashlib.sha256(valor.encode()).hexdigest()


def _actor(actor):
    if not (actor and actor.is_authenticated and actor.is_active) or hasattr(actor, 'perfil_pagador'):
        raise PermissionDenied('La captura requiere la cuenta personal del solicitante.')


def _evento(sesion, actor, evento):
    Evento.objects.create(sesion=sesion, actor=actor if getattr(actor, 'is_authenticated', False) else None, evento=evento)


def _bloquear_solicitud_asociada(sesiones):
    solicitud_id = sesiones.values_list('solicitud_id', flat=True).first()
    if solicitud_id:
        from contractors.services.archivo_solicitud import bloquear_solicitud_activa
        bloquear_solicitud_activa(solicitud_id)


def _auditada(funcion):
    @wraps(funcion)
    @sensitive_variables()
    def ejecutar(**kwargs):
        try:
            return funcion(**kwargs)
        except (ValidationError, PermissionDenied):
            actor = kwargs.get('actor')
            with transaction.atomic():
                sesion = None
                from contractors.services.archivo_solicitud import SolicitudArchivada
                try:
                    candidatas = Sesion.objects.filter(pk=kwargs.get('sesion_id'))
                    if getattr(actor, 'is_authenticated', False):
                        candidatas = candidatas.filter(usuario=actor)
                    elif kwargs.get('grant'):
                        candidatas = candidatas.filter(capture_grant_hash=_hash(kwargs['grant']))
                    else:
                        candidatas = candidatas.none()
                    _bloquear_solicitud_asociada(candidatas)
                    sesion = candidatas.select_for_update().first()
                except SolicitudArchivada:
                    raise PermissionDenied('Captura no disponible.') from None
                except (ValidationError, ValueError):
                    pass
                if sesion and _vencio_en_proceso(sesion):
                    sesion.estado = Sesion.Estado.EXPIRADA
                    _invalidar_grant(sesion)
                    sesion.save()
                    _evento(sesion, actor, 'EXPIRACION')
                elif (sesion and sesion.capture_grant_hash and sesion.capture_grant_expira_en
                      and sesion.capture_grant_expira_en <= timezone.now()):
                    _invalidar_grant(sesion)
                    sesion.save(update_fields=['capture_grant_hash', 'capture_grant_revocado_en', 'actualizado_en'])
                    _evento(sesion, None, 'GRANT_EXPIRACION')
                _evento(sesion, actor, 'RECHAZO')
            raise
    return ejecutar


def _contexto(actor, producto, solicitud_id, *, bloquear=False):
    _actor(actor)
    if producto not in Sesion.Producto.values:
        raise ValidationError('Producto documental invalido.')
    if producto == Sesion.Producto.LIBRANZA and solicitud_id:
        raise ValidationError('Contexto documental invalido.')
    if solicitud_id:
        from contractors.models import ContractorApplication
        solicitud = ContractorApplication.objects.activas().filter(pk=solicitud_id, usuario=actor).first()
        if not solicitud:
            raise PermissionDenied('Solicitud no disponible.')
        if bloquear:
            from contractors.services.archivo_solicitud import bloquear_solicitud_activa
            solicitud = bloquear_solicitud_activa(solicitud.pk)
        if solicitud.estado in {'PENDIENTE_FIRMA', 'FIRMADO', 'APROBADO_POR_PAGADOR', 'NO_APROBADO'}:
            raise ValidationError('La solicitud no admite nuevas capturas.')
        return solicitud
    return None


def _obtener(sesion_id, actor, producto, solicitud_id=None, *, lock=True):
    _contexto(actor, producto, solicitud_id, bloquear=lock)
    qs = Sesion.objects.select_for_update(of=('self',)) if lock else Sesion.objects
    try:
        sesion = qs.get(pk=sesion_id, usuario=actor, producto=producto, solicitud_id=solicitud_id, proposito='CEDULA')
    except (Sesion.DoesNotExist, ValidationError, ValueError, TypeError) as exc:
        raise PermissionDenied('Sesion documental no disponible.') from exc
    return sesion


def _vencio_en_proceso(sesion):
    return (sesion.estado in {Sesion.Estado.ABIERTA, Sesion.Estado.CANJEADA}
            and sesion.expira_en <= timezone.now())


def _vigente(sesion):
    if _vencio_en_proceso(sesion) or sesion.estado in {Sesion.Estado.EXPIRADA, Sesion.Estado.REVOCADA}:
        raise ValidationError('La sesion documental expiro o fue revocada.')


def _vinculo(sesion, vinculo):
    if not vinculo or not secrets.compare_digest(sesion.vinculo_hash, _hash(vinculo)):
        raise PermissionDenied('Esta sesion del navegador no puede cargar documentos.')


def _invalidar_grant(sesion):
    if sesion.capture_grant_hash:
        sesion.capture_grant_hash = ''
        sesion.capture_grant_revocado_en = timezone.now()


def _sesion_delegada(sesion_id, producto, solicitud_id):
    try:
        if producto == Sesion.Producto.PRESTADORES and solicitud_id:
            from contractors.services.archivo_solicitud import bloquear_solicitud_activa
            from contractors.models import ContractorApplication
            try:
                bloquear_solicitud_activa(solicitud_id)
            except ContractorApplication.DoesNotExist as exc:
                raise PermissionDenied('Captura no disponible.') from exc
        sesion = Sesion.objects.select_for_update(of=('self',)).select_related('usuario').get(
            pk=sesion_id, producto=producto, solicitud_id=solicitud_id, proposito='CEDULA')
    except (Sesion.DoesNotExist, ValidationError, ValueError, TypeError) as exc:
        raise PermissionDenied('Captura no disponible.') from exc
    return sesion


def _contexto_delegado(sesion):
    try:
        _vigente(sesion)
        _contexto(sesion.usuario, sesion.producto, sesion.solicitud_id)
    except (PermissionDenied, ValidationError) as exc:
        raise PermissionDenied('Captura no disponible.') from exc


@sensitive_variables('token', 'secreto')
@_auditada
@transaction.atomic
def canjear_capture_grant(*, sesion_id, producto, token, solicitud_id=None):
    sesion = _sesion_delegada(sesion_id, producto, solicitud_id)
    if (sesion.estado != Sesion.Estado.ABIERTA or not token
            or not secrets.compare_digest(sesion.token_hash, _hash(token))):
        raise PermissionDenied('Captura no disponible.')
    _contexto_delegado(sesion)
    secreto = secrets.token_urlsafe(32)
    sesion.estado = Sesion.Estado.CANJEADA
    sesion.canjeado_en = timezone.now()
    sesion.token_hash = _hash(secrets.token_urlsafe(32))
    sesion.vinculo_hash = ''
    sesion.capture_grant_hash = _hash(secreto)
    sesion.capture_grant_expira_en = sesion.expira_en
    sesion.capture_grant_revocado_en = None
    sesion.save()
    _evento(sesion, None, 'CANJE_DELEGADO')
    return sesion, secreto


@sensitive_variables('grant')
def _autorizar_grant(*, sesion_id, producto, grant, solicitud_id=None):
    sesion = _sesion_delegada(sesion_id, producto, solicitud_id)
    if (not grant or not sesion.capture_grant_hash
            or not secrets.compare_digest(sesion.capture_grant_hash, _hash(grant))
            or sesion.capture_grant_revocado_en is not None
            or sesion.capture_grant_expira_en is None
            or sesion.capture_grant_expira_en <= timezone.now()
            or sesion.estado != Sesion.Estado.CANJEADA):
        raise PermissionDenied('Captura no disponible.')
    _contexto_delegado(sesion)
    return sesion


@_auditada
@transaction.atomic
def crear_sesion(*, actor, producto, solicitud_id=None):
    solicitud = _contexto(actor, producto, solicitud_id, bloquear=True)
    token = secrets.token_urlsafe(32)
    sesion = Sesion.objects.create(
        usuario=actor, producto=producto, solicitud=solicitud, token_hash=_hash(token),
        expira_en=timezone.now() + timedelta(seconds=int(getattr(settings, 'CAPTURA_DOCUMENTAL_TTL_SECONDS', 600))),
    )
    _evento(sesion, actor, 'SESION_CREADA')
    return sesion, token


@_auditada
@transaction.atomic
def canjear_sesion(*, sesion_id, actor, producto, token, vinculo, solicitud_id=None):
    sesion = _obtener(sesion_id, actor, producto, solicitud_id)
    _vigente(sesion)
    if sesion.estado != Sesion.Estado.ABIERTA or not secrets.compare_digest(sesion.token_hash, _hash(token)):
        raise ValidationError('Enlace invalido o ya utilizado.')
    if not vinculo:
        raise PermissionDenied('Se requiere una sesion autenticada.')
    sesion.estado = Sesion.Estado.CANJEADA
    sesion.canjeado_en = timezone.now()
    sesion.vinculo_hash = _hash(vinculo)
    sesion.token_hash = _hash(secrets.token_urlsafe(32))
    sesion.save()
    _evento(sesion, actor, 'CANJE')
    return sesion


@_auditada
@transaction.atomic
def regenerar_enlace(*, sesion_id, actor, producto, solicitud_id=None):
    sesion = _obtener(sesion_id, actor, producto, solicitud_id)
    _vigente(sesion)
    if sesion.estado not in {Sesion.Estado.ABIERTA, Sesion.Estado.CANJEADA}:
        raise ValidationError('Esta sesion no permite regeneracion.')
    token = secrets.token_urlsafe(32)
    sesion.token_hash = _hash(token)
    sesion.vinculo_hash = ''
    _invalidar_grant(sesion)
    sesion.estado = Sesion.Estado.ABIERTA
    sesion.canjeado_en = None
    sesion.save()
    sesion.capturas.filter(activo=True).update(activo=False)
    _evento(sesion, actor, 'ENLACE_REGENERADO')
    return sesion, token


@_auditada
@transaction.atomic
def revocar_sesion(*, sesion_id, actor, producto, solicitud_id=None):
    sesion = _obtener(sesion_id, actor, producto, solicitud_id)
    if sesion.estado == Sesion.Estado.UTILIZADA:
        raise ValidationError('Los documentos ya estan vinculados a la solicitud.')
    if sesion.estado != Sesion.Estado.REVOCADA:
        sesion.estado = Sesion.Estado.REVOCADA
        sesion.revocado_en = timezone.now()
        sesion.vinculo_hash = ''
        sesion.token_hash = _hash(secrets.token_urlsafe(32))
        _invalidar_grant(sesion)
        sesion.save()
        _evento(sesion, actor, 'REVOCACION')
    return sesion


def _imagen_tecnica(archivo):
    if not archivo or not archivo.size or archivo.size > 8 * 1024 * 1024:
        raise ValidationError('La imagen debe tener contenido y no superar 8 MiB.')
    validar_archivo_documento_empresa(archivo)
    try:
        archivo.seek(0)
        with Image.open(archivo) as imagen:
            formato = imagen.format
            if formato not in {'JPEG', 'PNG', 'WEBP'} or imagen.width * imagen.height > 20000000:
                raise ValidationError('Formato o dimensiones no admitidos.')
            imagen.load()
            metadata = {'formato': formato, 'ancho': imagen.width, 'alto': imagen.height}
            salida = BytesIO()
            ImageOps.exif_transpose(imagen).convert('RGB').save(salida, format='JPEG', quality=95)
        limpio = ContentFile(salida.getvalue(), name='captura.jpg')
        if limpio.size > 8 * 1024 * 1024:
            raise ValidationError('La imagen procesada supera 8 MiB.')
        return limpio, metadata
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ValidationError('La imagen no es valida.') from exc
    finally:
        archivo.seek(0)


@_auditada
def recibir_captura(*, sesion_id, actor, producto, vinculo, lado, archivo, solicitud_id=None):
    def autorizar():
        sesion = _obtener(sesion_id, actor, producto, solicitud_id)
        _vigente(sesion)
        _vinculo(sesion, vinculo)
        return sesion
    return _recibir_captura(autorizar, lado, archivo)


def _recibir_captura(autorizar, lado, archivo, *, delegado=False):
    guardado = None
    try:
        with transaction.atomic():
            sesion = autorizar()
            if sesion.estado != Sesion.Estado.CANJEADA or lado not in Captura.Lado.values:
                raise ValidationError('La sesion o el lado no admiten carga.')
            limpio, metadata = _imagen_tecnica(archivo)
            digest = calcular_hash_archivo(limpio)
            anteriores = sesion.capturas.filter(activo=True, lado=lado)
            actual = anteriores.first()
            if actual and actual.hash_archivo == digest:
                return actual
            anteriores.update(activo=False)
            if delegado:
                # actor retains the responsible account; the event identifies delegation, not a login.
                metadata['canal'] = 'CAPTURE_GRANT'
            captura = Captura(sesion=sesion, actor_id=sesion.usuario_id, lado=lado, hash_archivo=digest, metadata=metadata)
            captura.archivo.save('captura.jpg', limpio, save=False)
            guardado = captura.archivo
            captura.save()
            evento = 'REEMPLAZO' if actual else f'{lado}_RECIBIDO'
            _evento(sesion, None if delegado else sesion.usuario, f'{evento}_DELEGADO' if delegado else evento)
            return captura
    except Exception:
        if guardado:
            guardado.delete(save=False)
        raise


@_auditada
@transaction.atomic
def finalizar_sesion(*, sesion_id, actor, producto, vinculo, solicitud_id=None):
    sesion = _obtener(sesion_id, actor, producto, solicitud_id)
    _vigente(sesion)
    _vinculo(sesion, vinculo)
    return _finalizar_sesion(sesion, actor)


def _finalizar_sesion(sesion, actor, *, delegado=False):
    if sesion.estado in {Sesion.Estado.FINALIZADA, Sesion.Estado.UTILIZADA}:
        return sesion
    if sesion.estado != Sesion.Estado.CANJEADA:
        raise ValidationError('La sesion no admite finalizacion.')
    lados = set(sesion.capturas.filter(activo=True, estado_tecnico='VALIDO_TECNICAMENTE',
                                      purgado_en__isnull=True).values_list('lado', flat=True))
    if lados != set(Captura.Lado.values):
        raise ValidationError('Se requieren frontal y trasera validos de esta sesion.')
    sesion.estado = Sesion.Estado.FINALIZADA
    sesion.finalizado_en = timezone.now()
    _invalidar_grant(sesion)
    sesion.save()
    _evento(sesion, actor, 'FINALIZACION_DELEGADA' if delegado else 'FINALIZACION')
    from .ocr_documental import asegurar_procesamiento
    asegurar_procesamiento(sesion.pk)
    return sesion


@sensitive_variables('grant')
@_auditada
def operar_capture_grant(*, sesion_id, producto, grant, accion, solicitud_id=None, archivo=None):
    def autorizar():
        return _autorizar_grant(sesion_id=sesion_id, producto=producto, grant=grant, solicitud_id=solicitud_id)
    if accion in {'frontal', 'trasera'}:
        captura = _recibir_captura(autorizar, accion.upper(), archivo, delegado=True)
        return _datos_estado(captura.sesion)
    with transaction.atomic():
        sesion = autorizar()
        if accion == 'finalizar':
            _finalizar_sesion(sesion, None, delegado=True)
        elif accion != 'estado':
            raise PermissionDenied('Operacion no permitida.')
        return _datos_estado(sesion)


@sensitive_variables()
@transaction.atomic
def registrar_diagnostico(*, sesion_id, producto, datos, solicitud_id=None, actor=None, vinculo=None, grant=None):
    if actor is None:
        sesion = _autorizar_grant(sesion_id=sesion_id, producto=producto, grant=grant, solicitud_id=solicitud_id)
    else:
        sesion = _obtener(sesion_id, actor, producto, solicitud_id)
        _vigente(sesion)
        _vinculo(sesion, vinculo)
    if sesion.estado != Sesion.Estado.CANJEADA:
        raise ValidationError('Diagnostico no disponible.')
    lado, codigo, version = (datos.get(k) for k in ('lado', 'codigo', 'version'))
    if lado not in Captura.Lado.values or codigo not in QUALITY_CODES or version not in QUALITY_VERSIONS:
        raise ValidationError('Diagnostico invalido.')
    valores = [datos.get(k, '') for k in ('intento', 'fotograma_ancho', 'fotograma_alto', 'region_ancho', 'region_alto')]
    if any(not v.isascii() or not v.isdecimal() or len(v) > 5 for v in valores):
        raise ValidationError('Diagnostico invalido.')
    intento, ancho, alto, region_ancho, region_alto = map(int, valores)
    if (intento != 2 or not (0 < ancho * alto <= 20000000) or region_ancho > ancho
            or region_alto > alto or bool(region_ancho) != bool(region_alto)):
        raise ValidationError('Diagnostico invalido.')
    evento = f'CALIDAD_{lado}'
    # Authorization locks the session, so simultaneous clients cannot duplicate its sample.
    aceptadas = set(sesion.capturas.filter(activo=True, purgado_en__isnull=True).values_list('lado', flat=True))
    pendiente = Captura.Lado.TRASERA if Captura.Lado.FRONTAL in aceptadas else Captura.Lado.FRONTAL
    if lado != pendiente or lado in aceptadas or sesion.eventos.filter(evento=evento).exists():
        return
    registro = Evento.objects.create(sesion=sesion, actor=actor, evento=evento)
    orientacion = 'horizontal' if ancho >= alto else 'vertical'
    transaction.on_commit(lambda: quality_log.info(
        'CAPTURA_CALIDAD evento=%s producto=%s lado=%s codigo=%s fotograma=%sx%s region=%sx%s '
        'orientacion=%s metodo=video version=%s intento=%s',
        registro.pk, producto, lado, codigo, ancho, alto, region_ancho, region_alto, orientacion, version, intento,
    ))


def obtener_documentos_finalizados(*, sesion_id, actor, producto, solicitud_id=None):
    """El llamador conserva el lock hasta crear/asociar la solicitud real."""
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError('La integracion documental requiere transaction.atomic.')
    sesion = _obtener(sesion_id, actor, producto, solicitud_id)
    _vigente(sesion)
    if sesion.estado != Sesion.Estado.FINALIZADA:
        raise ValidationError('Completa la captura documental antes de continuar.')
    capturas = {c.lado: c for c in sesion.capturas.filter(activo=True, purgado_en__isnull=True,
                                                       estado_tecnico='VALIDO_TECNICAMENTE')}
    if set(capturas) != set(Captura.Lado.values):
        raise ValidationError('Faltan documentos aceptados.')
    return sesion, capturas


def consumir_documentos(*, sesion, actor, credito=None, solicitud=None):
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError('Se requiere una transaccion de originacion.')
    if sesion.producto == Sesion.Producto.PRESTADORES and solicitud and solicitud.usuario_id == actor.pk:
        from contractors.services.archivo_solicitud import bloquear_solicitud_activa
        bloquear_solicitud_activa(solicitud.pk)
    sesion = _obtener(sesion.pk, actor, sesion.producto, sesion.solicitud_id)
    _vigente(sesion)
    if sesion.estado != Sesion.Estado.FINALIZADA:
        raise ValidationError('Sesion ya consumida o no finalizada.')
    if sesion.producto == Sesion.Producto.LIBRANZA:
        if not credito or credito.usuario_id != actor.pk or credito.linea != 'LIBRANZA' or solicitud:
            raise PermissionDenied('Credito incompatible con la captura.')
        sesion.credito = credito
    else:
        if not solicitud or solicitud.usuario_id != actor.pk or credito:
            raise PermissionDenied('Solicitud incompatible con la captura.')
        if sesion.solicitud_id and sesion.solicitud_id != solicitud.pk:
            raise PermissionDenied('No se pueden mezclar solicitudes.')
        sesion.solicitud = solicitud
    sesion.estado = Sesion.Estado.UTILIZADA
    sesion.utilizado_en = timezone.now()
    sesion.save()
    _evento(sesion, actor, 'VINCULACION')
    from .ocr_documental import sincronizar_comparacion_ocr
    sincronizar_comparacion_ocr(sesion.pk)


def archivos_para_formulario(capturas, campos):
    archivos = {}
    for lado, campo in campos.items():
        with capturas[lado].archivo.open('rb') as archivo:
            contenido = ContentFile(archivo.read(), name=f'{lado.lower()}.jpg')
        contenido.content_type = 'image/jpeg'
        archivos[campo] = contenido
    return archivos


def preparar_identidad_formulario(request, *, producto, solicitud=None):
    campos = ({'FRONTAL': 'cedula_frontal', 'TRASERA': 'cedula_trasera'} if producto == 'LIBRANZA'
              else {'FRONTAL': 'documento_identidad_frontal', 'TRASERA': 'documento_identidad_reverso'})
    if any(request.FILES.get(campo) for campo in campos.values()):
        raise ValidationError('La cedula debe proceder de una sesion documental finalizada.')
    sesion_id = request.POST.get('sesion_documental_id')
    if not sesion_id and solicitud and set(solicitud.documentos.values_list('tipo_documento', flat=True)).issuperset(
            {'CEDULA_FRONTAL', 'CEDULA_TRASERA'}):
        return None, request.FILES
    sesion, capturas = obtener_documentos_finalizados(
        sesion_id=sesion_id, actor=request.user, producto=producto, solicitud_id=solicitud.pk if solicitud else None)
    archivos = request.FILES.copy()
    archivos.update(archivos_para_formulario(capturas, campos))
    return sesion, archivos


def estado_publico(*, sesion_id, actor, producto, solicitud_id=None):
    sesion = _obtener(sesion_id, actor, producto, solicitud_id, lock=False)
    return _datos_estado(sesion)


def _datos_estado(sesion):
    estado = sesion.estado
    if _vencio_en_proceso(sesion):
        estado = Sesion.Estado.EXPIRADA
    return {'id': str(sesion.pk), 'estado': estado, 'identidad': 'IDENTIDAD_NO_VERIFICADA',
            'lados': list(sesion.capturas.filter(activo=True, purgado_en__isnull=True).values_list('lado', flat=True))}


def _evidencia_vinculada(sesion):
    # solicitud_id may be the initial capture context, not a definitive association.
    if sesion.utilizado_en or sesion.credito_id or sesion.eventos.filter(evento='VINCULACION').exists():
        return True
    if sesion.procesamientos_ocr.filter(comparaciones__isnull=False).exists():
        return True  # Every comparison references a credit or an application.
    from contractors.models import ArchivoSolicitudPrestador, ContractorApplicationDocument
    if sesion.solicitud_id and ArchivoSolicitudPrestador.objects.filter(solicitud_id=sesion.solicitud_id).exists():
        return True
    return ContractorApplicationDocument.objects.filter(metadata_captura__sesion_id=str(sesion.pk)).exists()


def _plan_temporal(pk, ahora, limite, conservadas):
    from contractors.services.archivo_solicitud import SolicitudArchivada
    from django.apps import apps
    from gestion_creditos.storage import PrivateDocumentStorage, DocumentosSolicitudStorage

    if pk in conservadas:
        return None, None
    try:
        _bloquear_solicitud_asociada(Sesion.objects.filter(pk=pk))
    except SolicitudArchivada:
        return None, None
    sesion = Sesion.objects.select_for_update().get(pk=pk)
    if sesion.estado not in (Sesion.Estado.ABIERTA, Sesion.Estado.CANJEADA, Sesion.Estado.EXPIRADA,
                             Sesion.Estado.REVOCADA, Sesion.Estado.FINALIZADA) or _evidencia_vinculada(sesion):
        return None, None
    if sesion.estado == Sesion.Estado.FINALIZADA:
        if not sesion.finalizado_en or sesion.finalizado_en >= limite:
            return None, None
    elif sesion.expira_en > ahora and not (sesion.estado == Sesion.Estado.EXPIRADA and
                                           sesion.eventos.filter(evento='RETENCION_FINALIZADA_VENCIDA').exists()):
        return None, None

    archivos = tuple(sesion.capturas.filter(purgado_en__isnull=True).order_by('pk').values_list('pk', 'archivo'))
    nombres = {nombre for _, nombre in archivos}
    if nombres:
        root = Path(settings.PRIVATE_DOCUMENTS_ROOT).resolve()
        if any((root / 'identidad').is_relative_to(Path(p).resolve())
               for p in (settings.MEDIA_ROOT, settings.STATIC_ROOT) if p):
            raise ImproperlyConfigured('Raiz documental no privada.')
        if any(not re.fullmatch(r'identidad/[0-9a-f]{32}\.jpg', nombre) or
               (root / nombre).resolve() != root / nombre for nombre in nombres):
            raise ValueError('Nombre de temporal fuera de alcance.')
        # Captures and contractual ID copies share a storage namespace. A path
        # alone does not prove ownership; exclude aliases before touching bytes.
        if len(nombres) != len(archivos) or Captura.objects.exclude(sesion=sesion).filter(archivo__in=nombres).exists():
            return None, None
        for model in apps.get_models():
            if model is Captura or model._meta.proxy:
                continue
            for field in model._meta.local_fields:
                if isinstance(getattr(field, 'storage', None), (PrivateDocumentStorage, DocumentosSolicitudStorage)):
                    if model._base_manager.filter(**{field.name + '__in': nombres}).exists():
                        return None, None
    ocr = tuple(sesion.procesamientos_ocr.filter(purgado_en__isnull=True).order_by('pk').values_list('pk', flat=True))
    return sesion, (archivos, ocr)


def _purgar_sesion_expirada(pk, ahora, limite, conservadas, previsto):
    # Commit revocation first: storage deletion cannot be rolled back by SQL.
    with transaction.atomic(durable=True):
        sesion, plan = _plan_temporal(pk, ahora, limite, conservadas)
        if plan != previsto or sesion is None:
            return 0, False
        if sesion.estado == Sesion.Estado.FINALIZADA:
            _evento(sesion, None, 'RETENCION_FINALIZADA_VENCIDA')
        if sesion.estado not in {Sesion.Estado.EXPIRADA, Sesion.Estado.REVOCADA}:
            sesion.estado = Sesion.Estado.EXPIRADA
            _invalidar_grant(sesion)
            sesion.save()
            _evento(sesion, None, 'EXPIRACION')
    with transaction.atomic(durable=True):
        sesion, plan = _plan_temporal(pk, ahora, limite, conservadas)
        if plan != previsto or sesion is None:
            return 0, False
        purgadas = 0
        from .ocr_documental import purgar_resultados
        ocr_purgado = sesion.procesamientos_ocr.filter(purgado_en__isnull=True).exists()
        if ocr_purgado:
            purgar_resultados(sesion.pk)
        for captura in sesion.capturas.filter(purgado_en__isnull=True):
            captura.archivo.delete(save=False)
            captura.activo = False
            captura.purgado_en = ahora
            captura.save(update_fields=['activo', 'purgado_en'])
            purgadas += 1
        if purgadas or ocr_purgado:
            _evento(sesion, None, 'PURGA_TEMPORALES')
        return purgadas, bool(purgadas or ocr_purgado)


def purgar_sesiones_expiradas(*, con_resumen=False, simular=False):
    """Purge abandoned captures and completed evidence past retention, never linked evidence."""
    if not simular and not settings.CAPTURA_DOCUMENTAL_PURGA_AUTORIZADA:
        raise ImproperlyConfigured('La aplicacion de la purga no esta autorizada.')
    try:
        raw = settings.CAPTURA_DOCUMENTAL_SESIONES_EN_CONSERVACION.strip()
        conservadas = {UUID(v.strip()) for v in raw.split(',')} if raw else set()
    except (ValueError, AttributeError):
        raise ImproperlyConfigured('Lista de conservacion invalida; no se aplica la purga.') from None
    horas = int(settings.CAPTURA_DOCUMENTAL_FINALIZADA_RETENTION_HOURS)
    if horas <= 0:
        raise ImproperlyConfigured('CAPTURA_DOCUMENTAL_FINALIZADA_RETENTION_HOURS debe ser positivo.')
    ahora = timezone.now()
    limite_finalizadas = ahora - timedelta(hours=horas)
    resumen = dict(candidatos=0, purgados=0, omitidos=0, archivos_purgados=0, errores=0)
    abandonadas = Q(expira_en__lte=ahora) & ~Q(estado__in=[Sesion.Estado.FINALIZADA, Sesion.Estado.UTILIZADA])
    finalizadas = Q(estado=Sesion.Estado.FINALIZADA, finalizado_en__lt=limite_finalizadas,
                   utilizado_en__isnull=True, credito__isnull=True)
    reintentos = Q(estado=Sesion.Estado.EXPIRADA, eventos__evento='RETENCION_FINALIZADA_VENCIDA')
    ids = Sesion.objects.filter(abandonadas | finalizadas | reintentos).order_by('pk').values_list('pk', flat=True).distinct()
    planes = {}
    for pk in ids.iterator():
        resumen['candidatos'] += 1
        try:
            with transaction.atomic():
                sesion, plan = _plan_temporal(pk, ahora, limite_finalizadas, conservadas)
            if plan is None or (not any(plan) and sesion.estado in (Sesion.Estado.EXPIRADA, Sesion.Estado.REVOCADA)):
                resumen['omitidos'] += 1
            else:
                planes[pk] = plan
        except Exception:
            resumen['errores'] += 1
    simulacion = dict(candidatos=resumen['candidatos'], sesiones_previstas=len(planes),
                      archivos_previstos=sum(len(p[0]) for p in planes.values()),
                      ocr_previstos=sum(len(p[1]) for p in planes.values()),
                      omitidos=resumen['omitidos'], errores=resumen['errores'])
    if simular:
        return simulacion
    logging.getLogger(__name__).info('PLAN_PREVIO_PURGA_DOCUMENTAL %s', simulacion)
    for pk, plan in planes.items():
        try:
            archivos, purgada = _purgar_sesion_expirada(pk, ahora, limite_finalizadas, conservadas, plan)
        except Exception:
            # The per-session transaction has rolled back; continue without exposing its exception.
            resumen['errores'] += 1
            continue
        resumen['archivos_purgados'] += archivos
        resumen['purgados' if purgada else 'omitidos'] += 1
    if con_resumen:
        return resumen
    if resumen['errores']:
        raise RuntimeError('Purga documental incompleta: errores=%s.' % resumen['errores'])
    return resumen['archivos_purgados']

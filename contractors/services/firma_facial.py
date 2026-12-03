"""Scope, consent and evidence for the isolated Prestadores facial signing flow."""
from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import hmac
import json
from pathlib import Path
import re

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction
from django.http import Http404
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from contractors.models import AprobacionInternaPrestador, FormalizacionCreditoPrestador
from contractors.services.aprobacion_pagador import validar_aprobacion_pagador_vigente
from contractors.services.solicitud import solicitud_tiene_documentos_obligatorios
from gestion_creditos.models import SesionCapturaDocumental
from gestion_creditos.services.documentos_privados import ruta_documental


METODO = 'liveness-document-match'
PLANTILLA = 'SANDBOX_NO_LEGAL'
PERFIL_HISTORIAL = 'signer-log-success-only-v1'
VERSION = 'facial-sandbox-v1'
TEXTO_AUTORIZACION = (
    'Autorizo a Aprobado a enviar a ZapSign Sandbox este documento de ensayo y mis datos '
    'de firmante. Realizare personalmente la validacion facial y la firma de prueba, '
    'sin credito, obligacion ni desembolso.'
)
HASH = re.compile(r'[0-9a-f]{64}\Z')
TOKEN = re.compile(r'[A-Za-z0-9_-]{1,100}\Z')


def sello(proposito, valor):
    raw = json.dumps([VERSION, proposito, valor], ensure_ascii=True, sort_keys=True, separators=(',', ':'))
    return hmac.digest(settings.SECRET_KEY.encode(), raw.encode(), 'sha256').hex()


def modalidad(formalizacion):
    return bool(formalizacion.firma_facial or (
        formalizacion.pagare_id and formalizacion.pagare.version_plantilla == PLANTILLA
    ))


def entorno():
    cfg = connection.settings_dict
    if not (settings.ZAPSIGN_PRESTADORES_FACIAL_SANDBOX and settings.ZAPSIGN_ENVIRONMENT == 'sandbox'
            and connection.vendor == 'postgresql' and cfg['HOST'] in {'127.0.0.1', '::1'}
            and cfg['NAME'] == 'prestadores_homologacion_firma' and cfg['USER'] == 'homologacion_firma'):
        return False
    with connection.cursor() as cursor:
        cursor.execute('SELECT current_database(), current_user')
        return cursor.fetchone() == ('prestadores_homologacion_firma', 'homologacion_firma')


def preparar_instrumento(f, *, actor):
    from django.core.files.base import ContentFile
    from gestion_creditos.services.pagare_service import _crear_pagare_base

    gate = AprobacionInternaPrestador.objects.get(pk=f.origen_credito_prestador.gate_id)
    if (not entorno() or str(gate.solicitud_id) != settings.ZAPSIGN_PRESTADORES_FACIAL_SOLICITUD
            or hasattr(f.credito, 'pagare')):
        raise ValidationError('Solo se admite un instrumento nuevo del ensayo autorizado.')
    validar_aprobacion_pagador_vigente(gate)
    pin = settings.ZAPSIGN_PRESTADORES_FACIAL_PDF_SHA256
    if not settings.ZAPSIGN_PRESTADORES_FACIAL_PDF or not HASH.fullmatch(pin):
        raise ValidationError('Falta el PDF de ensayo o su huella autorizada.')
    try:
        ruta = Path(settings.ZAPSIGN_PRESTADORES_FACIAL_PDF).resolve(strict=True)
        if not ruta.is_relative_to(Path(settings.PRIVATE_DOCUMENTS_ROOT).resolve()):
            raise ValidationError('El PDF de ensayo debe estar en almacenamiento privado.')
        with ruta.open('rb') as archivo:
            pdf = archivo.read(1024 * 1024 + 1)
    except OSError:
        raise ValidationError('No se encontro el PDF privado de ensayo.') from None
    if (len(pdf) > 1024 * 1024 or not pdf.startswith(b'%PDF-')
            or not hmac.compare_digest(hashlib.sha256(pdf).hexdigest(), pin)):
        raise ValidationError('El PDF no coincide con el instrumento de ensayo fijado.')
    pagare = _crear_pagare_base(f.credito, actor)
    pagare.archivo_pdf.save('sandbox-no-legal.pdf', ContentFile(pdf), save=False)
    pagare.hash_pdf = pin
    pagare.version_plantilla = PLANTILLA
    pagare.evidencias = {'solo_homologacion': True}
    pagare.save(update_fields=['archivo_pdf', 'hash_pdf', 'version_plantilla', 'evidencias'])
    return pagare


def contexto(f, *, pdf=False):
    if not entorno() or not f.pagare_id or f.pagare.version_plantilla != PLANTILLA:
        raise ValidationError('La firma facial solo admite el entorno y documento de ensayo autorizados.')
    origen = f.origen_credito_prestador
    gate = AprobacionInternaPrestador.objects.select_related('solicitud', 'aprobacion_pagador').get(pk=origen.gate_id)
    s = gate.solicitud
    detalle = f.credito_libranza
    correo = s.correo.strip().casefold()
    nombre = ' '.join(f'{s.nombres} {s.apellidos}'.split())
    pin = settings.ZAPSIGN_PRESTADORES_FACIAL_PDF_SHA256
    if (str(s.pk) != settings.ZAPSIGN_PRESTADORES_FACIAL_SOLICITUD
            or not type(s).objects.activas().filter(pk=s.pk).exists()
            or not s.usuario_id or s.usuario_id != f.credito.usuario_id or not correo or not nombre
            or detalle.credito_id != f.credito_id or origen.credito_id != f.credito_id
            or origen.credito_libranza_id != detalle.pk or f.pagare.credito_id != f.credito_id
            or f.version_origen != origen.gate_version or gate.version_datos != origen.gate_version
            or origen.estado != origen.Estado.COMPLETADO or gate.estado != gate.Estado.APROBADA_PARA_ORIGINAR
            or detalle.cedula != s.numero_documento or detalle.tipo_documento != s.tipo_documento
            or correo != detalle.correo_electronico.strip().casefold()
            or nombre.casefold() != ' '.join(detalle.nombre_completo.split()).casefold()
            or not s.acepta_terminos or not s.acepta_politica_privacidad
            or not solicitud_tiene_documentos_obligatorios(s)
            or not HASH.fullmatch(pin) or not hmac.compare_digest(pin, f.pagare.hash_pdf or '')
            or f.credito.fecha_desembolso):
        raise ValidationError('El titular, el instrumento o la solicitud no corresponden al ensayo autorizado.')
    pagador = validar_aprobacion_pagador_vigente(gate)
    sesion = SesionCapturaDocumental.objects.filter(
        solicitud=s, usuario_id=s.usuario_id, producto='PRESTADORES', proposito='CEDULA',
        estado='UTILIZADA', revocado_en__isnull=True,
    ).order_by('-utilizado_en', '-pk').first()
    capturas = list(sesion.capturas.filter(
        actor_id=s.usuario_id, activo=True, purgado_en__isnull=True, estado_tecnico='VALIDO_TECNICAMENTE',
    ).order_by('lado').values_list('lado', 'pk', 'hash_archivo')) if sesion else []
    if [row[0] for row in capturas] != ['FRONTAL', 'TRASERA'] or not all(HASH.fullmatch(row[2]) for row in capturas):
        raise ValidationError('Se requieren las dos capturas vigentes del titular.')
    documento = None
    if pdf:
        try:
            with ruta_documental(f.pagare.archivo_pdf).open('rb') as contenido:
                documento = contenido.read(1024 * 1024 + 1)
        except (Http404, OSError):
            raise ValidationError('Instrumento privado no disponible.') from None
        if (len(documento) > 1024 * 1024 or not documento.startswith(b'%PDF-')
                or hashlib.sha256(documento).hexdigest() != pin):
            raise ValidationError('El PDF no coincide con el instrumento de ensayo fijado.')
    vinculo = sello('vinculo', [
        s.pk, s.usuario_id, f.pk, f.credito_id, f.pagare_id, f.clave_idempotencia,
        s.tipo_documento, s.numero_documento, nombre, correo, pin, pagador.pk, pagador.version_datos,
        str(sesion.pk), [(lado, str(pk), huella) for lado, pk, huella in capturas],
    ])
    return s, vinculo, documento


@transaction.atomic
def autorizar(f, *, titular, solicitud_id):
    f = FormalizacionCreditoPrestador.objects.select_for_update().get(pk=f.pk)
    if not titular.is_authenticated or titular.pk != f.credito.usuario_id:
        raise PermissionDenied
    if (f.estado != f.Estado.PENDIENTE_VALIDACION_IDENTIDAD or f.intentos_firma or f.proveedor_document_id_hash):
        raise ValidationError('La formalizacion no admite una nueva autorizacion.')
    s, vinculo, _ = contexto(f)
    if s.pk != solicitud_id or s.usuario_id != titular.pk:
        raise PermissionDenied
    if not f.firma_facial or f.firma_facial.get('vinculo') != vinculo:
        f.firma_facial = dict(version=VERSION, metodo=METODO, vinculo=vinculo,
            estado='AUTORIZADA', titular=titular.pk, autorizada_en=timezone.now().isoformat(),
            consentimiento=sello('consentimiento', TEXTO_AUTORIZACION))
        f.save(update_fields=['firma_facial', 'updated_at'])


def preparar_envio(f):
    s, vinculo, pdf = contexto(f, pdf=True)
    data = f.firma_facial
    if (f.estado != f.Estado.PENDIENTE_VALIDACION_IDENTIDAD or f.intentos_firma
            or data.get('version') != VERSION or data.get('metodo') != METODO
            or data.get('estado') != 'AUTORIZADA' or data.get('vinculo') != vinculo
            or data.get('titular') != s.usuario_id
            or data.get('consentimiento') != sello('consentimiento', TEXTO_AUTORIZACION)):
        raise ValidationError('Falta autorizacion especifica y vigente para este firmante e instrumento.')
    profile = settings.ZAPSIGN_PRESTADORES_FACIAL_PERFIL
    if profile not in {'', PERFIL_HISTORIAL}:
        raise ValidationError('Perfil de evidencia facial desconocido.')
    if f.estado_identidad != f.EstadoIdentidad.PENDIENTE or f.identidad_evidencia_hash:
        raise ValidationError('El ensayo facial no reutiliza evidencia previa.')
    autorizada_en = fecha_proveedor(data.get('autorizada_en'))
    if not autorizada_en or timezone.now() - autorizada_en > timedelta(hours=48):
        raise ValidationError('La autorizacion del ensayo ha vencido.')
    f.firma_facial = {**data, 'estado': 'RESERVADA', 'perfil': profile,
                     'firmante_ref': sello('firmante', vinculo), 'reservada_en': timezone.now().isoformat()}
    return pdf


def fecha_proveedor(valor):
    try:
        dt = parse_datetime(valor) if isinstance(valor, str) else None
    except ValueError:
        return None
    return dt if dt and timezone.is_aware(dt) and dt <= timezone.now() else None


def cotejar_firmante(data, *, correo, nombre, ref, token_hmac=None):
    firmantes = data.get('signers')
    if not isinstance(firmantes, list) or len(firmantes) != 1 or not isinstance(firmantes[0], dict):
        raise ValidationError('Firmantes remotos no coinciden.')
    item = firmantes[0]
    token = item.get('token')
    if (not isinstance(token, str) or not TOKEN.fullmatch(token)
            or item.get('external_id') != ref or item.get('selfie_validation_type') != METODO
            or item.get('lock_email') is not True or item.get('lock_name') is not True
            or not isinstance(item.get('email'), str) or not isinstance(item.get('name'), str)
            or item['email'].strip().casefold() != correo.strip().casefold()
            or ' '.join(item['name'].split()).casefold() != ' '.join(nombre.split()).casefold()
            or (token_hmac is not None and sello('token-firmante', token) != token_hmac)):
        raise ValidationError('La identidad tecnica o el metodo del firmante remoto no coinciden.')
    return item


@dataclass(frozen=True)
class EvidenciaFacial:
    verificada_en: datetime
    huella: str
    documento: str
    vinculo: str
    firmante_ref: str
    perfil: str


def verificar_historial(filas, *, perfil, firmado_en, enviada_en, correo, documento, vinculo, firmante_ref):
    # The public sample is not a verdict. Enable only after the provider's
    # success-only semantics and unique signer attribution are accredited for the account.
    if perfil != PERFIL_HISTORIAL or settings.ZAPSIGN_PRESTADORES_FACIAL_PERFIL != perfil:
        return None
    if not isinstance(filas, list):
        return None
    candidatos = []
    for fila in filas:
        if not isinstance(fila, dict) or fila.get('event') != 'Valida\u00e7\u00e3o reconhecimento facial':
            continue
        dt = fecha_proveedor(fila.get('time'))
        usuario = fila.get('user')
        if (dt is None or not enviada_en <= dt <= firmado_en or firmado_en - dt > timedelta(minutes=30)
                or not isinstance(usuario, str) or usuario.strip().casefold() != correo.strip().casefold()):
            continue
        candidatos.append((dt, sello('historial-zapsign', [documento, firmante_ref, fila])))
    if not candidatos:
        return None
    dt, huella = max(candidatos)
    return EvidenciaFacial(dt, huella, documento, vinculo, firmante_ref, perfil)

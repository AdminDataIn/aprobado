import json
from datetime import date
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError
from django.utils import timezone

from gestion_creditos.models import Credito
from gestion_creditos.services import sme_mensual as archivo
from .models import DecisionReporte


FINALIDAD = 'REPORTE_A_CENTRALES_DE_INFORMACION'
SALT = 'sme.libranza.presentacion.v1'


class DecisionInvalida(ValidationError):
    pass


def libranzas():
    return Credito.objects.filter(linea='LIBRANZA', detalle_libranza__es_prestador_servicios=False)


def politica():
    if not settings.SME_AUTORIZACION_HABILITADA:
        return None
    try:
        p = json.loads(archivo._leer(Path(settings.SME_POLITICA_ARCHIVO), settings.SME_POLITICA_SHA256, 65536))
        if (p['finalidad'] == FINALIDAD and p['producto'] == 'LIBRANZA'
                and p['aprobacion'] and 0 < len(p['version']) <= 60 and p['texto'].strip()
                and date.fromisoformat(p['hasta']) >= timezone.localdate()
                and ('datos_desde' not in p or date.fromisoformat(p['datos_desde']) <= date.fromisoformat(p['hasta']))):
            return p
    except (KeyError, ValueError, TypeError, archivo.CustodiaNoDisponible):
        pass
    return None


def presentacion(usuario, credito_id=None):
    p = politica()
    if not p:
        return None
    token = signing.dumps([usuario.pk, credito_id, settings.SME_POLITICA_SHA256, str(uuid4())], salt=SALT)
    return dict(texto=p['texto'], version=p['version'], hasta=p['hasta'], token=token,
                datos_desde=p.get('datos_desde'))


def registrar(usuario, credito, post, *, originacion=False):
    decision = post.get('decision_sme')
    if not decision and originacion:
        return None  # Silence does not confer authority and does not stop origination.
    p = politica()
    try:
        uid, destino, huella, nonce = signing.loads(post.get('presentacion_sme', ''), salt=SALT, max_age=1800)
    except (ValueError, signing.BadSignature):
        raise DecisionInvalida('La presentación venció o no es válida.')
    if (not p or decision not in ('acepto', 'no_acepto') or uid != usuario.pk
            or credito.usuario_id != usuario.pk or destino != (None if originacion else credito.pk)
            or huella != settings.SME_POLITICA_SHA256 or hasattr(usuario, 'perfil_pagador')
            or not libranzas().filter(pk=credito.pk).exists()):
        raise DecisionInvalida('La decisión no corresponde al titular, obligación o versión vigente.')
    recibo, _ = DecisionReporte.objects.get_or_create(comprobante=nonce, defaults=dict(
        credito=credito, titular=usuario, version=p['version'], texto=p['texto'], finalidad=FINALIDAD,
        politica_sha256=huella, aceptada=decision == 'acepto', hasta=p['hasta'], datos_desde=p.get('datos_desde'),
        canal='ORIGINACION' if originacion else 'MI_CREDITO'))
    if recibo.credito_id != credito.pk or recibo.aceptada != (decision == 'acepto'):
        raise DecisionInvalida('Presentación ya utilizada con otra decisión.')
    return recibo


def autorizada(credito, corte, *, decision=None):
    recibo = decision or DecisionReporte.objects.filter(credito=credito, titular_id=credito.usuario_id,
                                                       finalidad=FINALIDAD).order_by('-fecha', '-pk').first()
    return bool(recibo and recibo.finalidad == FINALIDAD and recibo.titular_id == credito.usuario_id
                and recibo.credito_id == credito.pk and recibo.aceptada
                and (recibo.datos_desde or timezone.localtime(recibo.fecha).date()) <= corte
                and max(corte, timezone.localdate()) <= recibo.hasta)

import logging
from functools import partial

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.core.validators import validate_email
from django.db import transaction
from django.template.loader import render_to_string

from contractors.models import AprobacionInternaPrestador, ReciboAvisoEstadoPrestador as Recibo
from contractors.services.transporte_aviso import resultado_canal
from gestion_creditos.models import Credito, OrigenCreditoPrestador

logger = logging.getLogger(__name__)
Estados = Credito.EstadoCredito

# Solo estados que ya tenian correo en el servicio compartido.
ASUNTOS = {
    Estados.EN_REVISION: 'Solicitud recibida',
    Estados.RECHAZADO: 'Actualizacion de tu solicitud',
    Estados.ACTIVO: 'Desembolso confirmado',
    Estados.EN_MORA: 'Actualizacion de mora',
    Estados.PAGADO: 'Credito pagado',
}


def programar_aviso_estado(historial):
    if historial.estado_nuevo not in ASUNTOS:
        return
    if historial.estado_nuevo == Estados.EN_MORA and historial.estado_anterior != Estados.ACTIVO:
        return
    if historial.estado_nuevo == Estados.PAGADO and historial.estado_anterior not in {Estados.ACTIVO, Estados.EN_MORA}:
        return
    if historial.estado_nuevo == Estados.ACTIVO and not (
        historial.estado_anterior == Estados.PENDIENTE_TRANSFERENCIA
        and historial.comprobante_pago
        and historial.clave_idempotencia == f'prestador:{historial.credito_id}:desembolso-confirmado:v1'
    ):
        # ACTIVO tambien puede significar recuperacion de mora, no un desembolso.
        return
    _, creado = Recibo.objects.get_or_create(
        historial=historial, defaults={'titular_id': historial.credito.usuario_id})
    if creado:
        transaction.on_commit(partial(_encolar, historial.pk, historial.credito_id, historial.estado_nuevo))


def _encolar(historial_id, credito_id, estado):
    from gestion_creditos.tasks import enviar_notificacion_cambio_estado_async
    try:
        enviar_notificacion_cambio_estado_async.delay(credito_id, estado, historial_id=historial_id)
        # Un worker rapido puede haber reservado o terminado antes del acuse del broker.
        Recibo.objects.filter(historial_id=historial_id, estado=Recibo.Estado.PENDIENTE).update(
            estado=Recibo.Estado.ENCOLADO)
    except Exception:
        # Una publicacion incierta no invalida la transicion ya confirmada.
        logger.warning('Aviso Prestadores sin acuse del broker: historial=%s', historial_id)


def procesar_aviso_estado(historial_id, credito_id, estado):
    with transaction.atomic(durable=True):
        recibo = (Recibo.objects.select_for_update(of=('self',))
                  .select_related('historial__credito__origen_prestador', 'titular')
                  .filter(historial_id=historial_id, historial__credito_id=credito_id,
                          historial__estado_nuevo=estado).first())
        if not recibo:
            return 'SIN_EVENTO'
        if recibo.estado not in (Recibo.Estado.PENDIENTE, Recibo.Estado.ENCOLADO, Recibo.Estado.NO_ACEPTADO):
            return recibo.estado
        credito = recibo.historial.credito
        origen = getattr(credito, 'origen_prestador', None)
        usuario = recibo.titular
        email = usuario.email.strip()
        try:
            validate_email(email)
        except ValidationError:
            email = ''
        if not (
            email and usuario.is_active and not hasattr(usuario, 'perfil_pagador')
            and not get_user_model().objects.filter(is_active=True, email__iexact=email).exclude(pk=usuario.pk).exists()
            and usuario.pk == credito.usuario_id and estado in ASUNTOS and credito.estado == estado
            and not credito.historial_estados.filter(pk__gt=historial_id).exists()
            and origen and origen.estado == OrigenCreditoPrestador.Estado.COMPLETADO
            and credito.detalle and credito.detalle.es_prestador_servicios
            and origen.credito_libranza_id == credito.detalle.pk
            and AprobacionInternaPrestador.objects.filter(
                pk=origen.gate_id, solicitud__usuario_id=usuario.pk,
                solicitud__empresa_id=credito.detalle.empresa_id).exists()
        ):
            recibo.estado = Recibo.Estado.BLOQUEADO
            recibo.save(update_fields=['estado', 'actualizado_en'])
            return recibo.estado
        recibo.estado = Recibo.Estado.RESERVADO
        recibo.intentos += 1
        recibo.save(update_fields=['estado', 'intentos', 'actualizado_en'])
    resultado = resultado_canal(_enviar, credito=credito, estado=estado, email=email)
    recibo.estado = resultado
    recibo.save(update_fields=['estado', 'actualizado_en'])
    logger.info('Aviso Prestadores historial=%s intento=%s resultado=%s', historial_id, recibo.intentos, resultado)
    return resultado


def _enviar(*, credito, estado, email):
    asunto = ASUNTOS[estado]
    url = f'https://{settings.CONTRACTORS_PORTAL_HOST}/mi-credito/'
    mensaje = EmailMultiAlternatives(
        subject=f'Prestadores: {asunto}', body=f'{asunto}. Consulta Mi credito: {url}',
        from_email=settings.DEFAULT_FROM_EMAIL, to=[email])
    mensaje.attach_alternative(render_to_string('emails/usuarios/estado_prestador.html',
                                               {'asunto': asunto, 'url': url}), 'text/html')
    if estado == Estados.ACTIVO:
        from gestion_creditos.email_service import generar_pdf_plan_pagos
        plan = generar_pdf_plan_pagos(credito, prestador=True) if credito.detalle.cedula else None
        if plan:
            mensaje.attach(f'plan_de_pagos_{credito.numero_credito}.pdf', plan, 'application/pdf')
    return mensaje.send(fail_silently=False) == 1

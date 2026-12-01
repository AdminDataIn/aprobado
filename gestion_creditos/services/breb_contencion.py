"""Transactional admission, shared by HTTP, workers and management processes."""
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction
from django.db.backends.signals import connection_created
from django.dispatch import receiver

from gestion_creditos.models import TransicionContencionBREB
from .breb_operador import es_operador_universal


class EscrituraContenida(ValidationError):
    pass


@receiver(connection_created, dispatch_uid='gestion_creditos.breb_writer_v1')
def identificar_runtime(sender, connection, **kwargs):
    # A generation marker, NOT an authorization credential. Old binaries lack it.
    if connection.vendor == 'postgresql' and connection.alias == 'default':
        with connection.cursor() as cur:
            cur.execute("SET aprobado.breb_writer = 'guard-v1'")


def estado():
    return TransicionContencionBREB.objects.order_by('-pk').values_list('contenida', flat=True).first() or False


def admitir():
    if not connection.in_atomic_block:
        raise RuntimeError('La admision debe permanecer en la transaccion financiera.')
    if connection.vendor == 'postgresql':
        with connection.cursor() as cur:
            cur.execute('SELECT breb_admitir_v1()')
            permitido = cur.fetchone()[0]
    else:
        permitido = not estado()  # Development only; transitions require PostgreSQL.
    if not permitido:
        raise EscrituraContenida('Escritura Libranza contenida. No se aplico la operacion.')


def admitir_creditos(ids):
    from gestion_creditos.models import Credito
    if Credito.objects.filter(pk__in=ids, linea=Credito.LineaCredito.LIBRANZA,
                              detalle_libranza__empresa__isnull=False,
                              detalle_libranza__es_prestador_servicios=False).exists():
        admitir()


def autorizado(actor, contener):
    permiso = 'contain_libranza_writes' if contener else 'resume_libranza_writes'
    return (actor.is_active and actor.is_staff and (not actor.is_superuser or es_operador_universal(actor))
            and not hasattr(actor, 'perfil_pagador') and actor.has_perm('gestion_creditos.' + permiso))


@transaction.atomic
def transicionar(*, actor, contener, ticket, motivo, revision):
    if type(contener) is not bool or not autorizado(actor, contener):
        raise PermissionDenied
    motivo, ticket = motivo.strip(), ticket.strip()
    if not 1 <= len(motivo) <= 300 or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}', ticket):
        raise ValidationError('Se requieren motivo y referencia de operacion validos.')
    if connection.vendor != 'postgresql':
        raise ValidationError('El drenaje requiere PostgreSQL.')
    with connection.cursor() as cur:
        cur.execute("SELECT current_setting('lock_timeout'), current_setting('transaction_isolation')")
        anterior, aislamiento = cur.fetchone()
        if aislamiento != 'read committed':
            raise ValidationError('El control requiere READ COMMITTED.')
        cur.execute("SELECT set_config('lock_timeout', '15s', true)")
        cur.execute('SELECT pg_advisory_xact_lock(46117, 1)')
        cur.execute("SELECT set_config('lock_timeout', %s, true)", [anterior])
    ultimo = TransicionContencionBREB.objects.order_by('-pk').first()
    if revision != (ultimo.pk if ultimo else 0):
        raise ValidationError('La revision cambio. Vuelva a consultar el control.')
    if bool(ultimo and ultimo.contenida) == contener:
        raise ValidationError('El estado solicitado ya estaba vigente.')
    return TransicionContencionBREB.objects.create(actor=actor, contenida=contener, ticket=ticket, motivo=motivo)

"""Guard existing Libranza payment entry points under the Core's credit lock."""

import hashlib
import json
import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import UploadedFile
from django.db import connection, transaction
from django.db.models import Q
from django.db.models.functions import Coalesce, Trim, Upper
from django.utils import timezone

from gestion_creditos.models import (
    Credito, DetalleContablePago, HistorialPago, IdentidadAplicacionLibranza,
    OperacionTesoreriaLibranza, PagoBREB, ResolucionConflictoBREB, calcular_hash_archivo,
)
from gestion_creditos.services.breb_payments import usuario_puede_revisar_pago_breb
from .breb_operador import es_operador_universal


BREB = HistorialPago.OrigenRegistro.REPORTE_BREB
ADMIN = HistorialPago.OrigenRegistro.REGISTRO_MANUAL_ADMIN
PAGADOR = HistorialPago.OrigenRegistro.REGISTRO_MANUAL_PAGADOR
EXCEPCION_MISMO_OPERADOR = 'MISMO_OPERADOR_V1'


def libranza_guardada(credito):
    if credito.linea != Credito.LineaCredito.LIBRANZA:
        return False
    detalle = getattr(credito, 'detalle_libranza', None)
    return bool(detalle and not detalle.es_prestador_servicios and detalle.empresa_id)


def normalizar_ref(valor):
    return (valor or '').strip().upper()


def obtener_huella_pago(comprobante):
    # Only hash the in-memory/spooled incoming file, never open stored media within payment locks.
    if not isinstance(comprobante, (ContentFile, UploadedFile)):
        return ''
    return calcular_hash_archivo(comprobante)


def puede_resolver_conflicto(usuario):
    return usuario_puede_revisar_pago_breb(usuario=usuario, pago_breb=None) and usuario.has_perm(
        'gestion_creditos.resolve_pagobreb_conflict'
    )


def mismo_operador_habilitado(usuario):
    return bool(
        settings.BREB_PERMITIR_MISMO_OPERADOR and es_operador_universal(usuario)
        and puede_resolver_conflicto(usuario)
    )


def operacion_pago(*, credito, plan, monto, referencia, huella, origen, metodo, usuario, fecha,
                   reporte=None, grupo='', clase='CUOTAS'):
    return {
        'credito': credito.pk,
        'empresa': credito.detalle_libranza.empresa_id,
        'estado_credito': credito.estado,
        'saldo': format(credito.saldo_pendiente or 0, '.2f'),
        'capital': format(credito.capital_pendiente or 0, '.2f'),
        'cuotas': [
            [c.pk, format(c.valor_cuota, '.2f'), format(c.monto_pagado or 0, '.2f'),
             format(abono, '.2f'), cerrar, format(diferencia, '.2f'), c.fecha_vencimiento.isoformat()]
            for c, abono, cerrar, diferencia in plan
        ],
        'monto': format(Decimal(monto).quantize(Decimal('0.01')), 'f'),
        'referencia': normalizar_ref(referencia),
        'huella': huella,
        'origen': origen,
        'metodo': metodo,
        'ejecutor': getattr(usuario, 'pk', None),
        'fecha': timezone.localdate(fecha).isoformat(),
        'reporte_pago': getattr(reporte, 'pk', None),
        'clase': clase,
        'grupo': grupo,
    }


def _clave(operacion):
    alcance = {k: v for k, v in operacion.items() if k != 'grupo'}
    return hashlib.sha256(json.dumps(alcance, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _ids_cuotas(operacion):
    return {r[0] for r in operacion['cuotas']}


def _seleccion_identidades(operacion):
    condiciones = Q(pk__in=[])
    if operacion['referencia']:
        condiciones |= Q(referencia=operacion['referencia'])
    if operacion['huella']:
        condiciones |= Q(huella=operacion['huella'])
    return condiciones


def bloquear_transferencias(referencias, huellas):
    if connection.vendor == 'postgresql':
        grupos = (
            ('breb:ref:', {normalizar_ref(ref) for ref in referencias}),
            ('breb:soporte:', set(huellas)),
        )
        with connection.cursor() as cursor:
            for prefijo, valores in grupos:
                for valor in sorted(v for v in valores if v):
                    cursor.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', [prefijo + valor])


def _duplicado(operacion):
    ref, huella, grupo = (operacion[k] for k in ('referencia', 'huella', 'grupo'))
    bloquear_transferencias([ref], [huella])

    ya_resueltos = PagoBREB.objects.filter(estado__in=[PagoBREB.Estado.APROBADO, PagoBREB.Estado.CERRADO_SIN_APLICACION])
    ya_resueltos = ya_resueltos.annotate(ref=Upper(Trim(Coalesce('referencia_conciliada', 'referencia_reportada'))))
    criterio = Q(pk__in=[])
    if ref:
        criterio |= Q(ref=ref)
    if huella:
        criterio |= Q(hash_comprobante=huella)
    if ya_resueltos.filter(criterio).exists():
        return True

    coincidencias = IdentidadAplicacionLibranza.objects.filter(_seleccion_identidades(operacion))
    ids = _ids_cuotas(operacion)
    permitidos = set()
    acta = None
    if (operacion['origen'] == HistorialPago.OrigenRegistro.RECAUDO_ADMIN_AGRUPADO
            and huella and grupo and re.fullmatch(r'tesoreria:[1-9][0-9]*', grupo)):
        acta = OperacionTesoreriaLibranza.objects.filter(pk=grupo.split(':')[1],tipo='AGRUPADO',
            aplicado_en__isnull=True,actor_id=operacion['ejecutor'],empresa_id=operacion['empresa'],
            referencia=ref,huella=huella).first()
        if acta and not any(c == operacion['credito'] and q in ids and Decimal(v)==Decimal(operacion['monto'])
                            for c,q,v in acta.seleccion['cuotas']):
            acta = None
    for registro in coincidencias.select_related('pago'):
        if acta and acta.pago_previo_id and registro.pago.credito_id != operacion['credito']:
            principal = registro.pago_id == acta.pago_previo_id and registro.huella == huella
            adicional = (registro.pago_id in acta.seleccion.get('adicionales',[]) and registro.referencia == ref
                         and acta.seleccion.get('referencia_cotejada') == ref and any(
                             p['pago'] == registro.pago_id and p['huella'] == registro.huella
                             for p in acta.resumen.get('previos',[])))
            if principal or adicional:
                permitidos.add(registro.pago_id)
                continue
        if (grupo and registro.grupo == grupo and
                (registro.pago.credito_id != operacion['credito'] or
                 (ids and registro.cuotas and ids.isdisjoint(registro.cuotas)))):
            permitidos.add(registro.pago_id)
        else:
            return True
    # The migration never guesses historical hashes. Unique bank references already in the Core still count.
    return bool(ref and HistorialPago.objects.filter(
        estado=HistorialPago.EstadoPago.EXITOSO, credito__linea=Credito.LineaCredito.LIBRANZA,
        credito__detalle_libranza__es_prestador_servicios=False,
    ).exclude(pk__in=permitidos).annotate(ref=Upper(Trim('referencia_pago'))).filter(ref=ref).exists())


def _conflictos(operacion):
    credito, empresa, reporte = (operacion[k] for k in ('credito', 'empresa', 'reporte_pago'))
    ref, huella = operacion['referencia'], operacion['huella']
    cuotas = _ids_cuotas(operacion)
    posibles = PagoBREB.objects.filter(estado=PagoBREB.Estado.PENDIENTE_VERIFICACION)
    alcance = (
        Q(empresa_id=empresa, detalles__credito_id=credito, detalles__cuota_id__in=cuotas)
        | Q(empresa_id=empresa, detalles__credito_id=credito, detalles__cuota_id=None)
        | Q(empresa_id=empresa, credito_id=credito, detalles__isnull=True)
    )
    misma = Q(pk__in=[])
    if ref:
        misma |= Q(ref=ref)
    if huella:
        misma |= Q(hash_comprobante=huella)
    otros = posibles.exclude(pk=reporte).annotate(ref=Upper(Trim('referencia_reportada')))
    if not reporte and otros.filter(misma).exists():
        raise ValidationError('Hay un reporte BRE-B pendiente con la misma referencia o soporte. Requiere conciliación; no se puede autorizar otro pago.')
    # Approval can choose one authoritative report for an identical bank identity.
    # The shared transfer lock and resolved-report guard prevent approving its copies later.
    competidores = otros.exclude(misma) if reporte else otros
    conflictos = {p.pk: p for p in competidores.filter(alcance).distinct().order_by('pk')}

    anteriores = []
    if reporte:
        origen = posibles.get(pk=reporte)
        anteriores = [
            [pk, pago, format(aplicado, '.2f'), format(total, '.2f'), fecha.isoformat()]
            for pk, pago, aplicado, total, fecha in DetalleContablePago.objects.filter(
            credito_id=credito, cuota_id__in=cuotas, pago__estado=HistorialPago.EstadoPago.EXITOSO,
            fecha_aplicacion__date__gte=origen.fecha_pago_reportada,
            ).exclude(pago__origen_registro=BREB).order_by('pk').values_list(
                'pk', 'pago_id', 'monto_total_aplicado', 'pago__monto', 'fecha_aplicacion')
        ]
        if anteriores:
            conflictos[reporte] = origen
    return conflictos, anteriores


def _preflight(operacion):
    if _duplicado(operacion):
        raise ValidationError('La referencia o comprobante ya está asociado a un pago aplicado. No se admite excepción.')
    conflictos, anteriores = _conflictos(operacion)
    alcance = {**operacion, 'movimientos_previos': anteriores}
    return conflictos, alcance


def validar_guarda(operacion):
    conflictos, alcance = _preflight(operacion)
    if not conflictos:
        return []
    disponibles = ResolucionConflictoBREB.objects.select_for_update().filter(
        reporte_id__in=conflictos, clave=_clave(alcance), pago__isnull=True,
        creada_en__gte=timezone.now() - timedelta(hours=24),
    ).order_by('reporte_id')
    autorizaciones = []
    for a in disponibles.select_related('revisor'):
        if a.revisor_id == operacion['ejecutor']:
            if (a.alcance.get('excepcion_segregacion') != EXCEPCION_MISMO_OPERADOR
                    or not mismo_operador_habilitado(a.revisor)):
                continue
        elif not puede_resolver_conflicto(a.revisor):
            continue
        autorizaciones.append(a)
    faltantes = set(conflictos) - {a.reporte_id for a in autorizaciones}
    if faltantes:
        info = ', '.join(f'#{pk} (${conflictos[pk].valor_reportado:,.2f})' for pk in sorted(faltantes))
        raise ValidationError(f'Conflicto con reporte BRE-B pendiente {info} en la obligación. Conciliar en la bandeja BRE-B antes de aplicar.')
    _exigir_importe_asignable(alcance)
    return autorizaciones


def _exigir_importe_asignable(alcance):
    monto = Decimal(alcance['monto'])
    es_capital = alcance['clase'] in ('CAPITAL', 'CAPITAL_REDUCIR_PLAZO')
    if (monto > Decimal(alcance['saldo']) or es_capital and monto > Decimal(alcance['capital'])
            or not es_capital and sum(Decimal(fila[3]) for fila in alcance['cuotas']) != monto):
        raise ValidationError('La resolución no puede exceder el importe asignable a estas obligaciones.')


def registrar_uso(pago, operacion, autorizaciones):
    if operacion['referencia'] or operacion['huella']:
        IdentidadAplicacionLibranza.objects.create(
            pago=pago, referencia=operacion['referencia'], huella=operacion['huella'],
            grupo=operacion['grupo'], cuotas=sorted(_ids_cuotas(operacion)),
        )
    if autorizaciones:
        ResolucionConflictoBREB.objects.filter(pk__in=[a.pk for a in autorizaciones]).update(
            pago=pago, aplicada_en=timezone.now(),
        )


@transaction.atomic
def resolver_conflicto(*, reporte, credito, revisor, ejecutor, monto, referencia, referencia_reporte,
                       motivo, evidencia, metodo, origen=ADMIN, huella='', reporte_pago=None,
                       referencia_previa='', clase='CUOTAS', confirmar_mismo_operador=False):
    from gestion_creditos.credit_services import plan_pago_guardado
    from .breb_contencion import admitir

    mismo_operador = revisor.pk == ejecutor.pk
    if (not puede_resolver_conflicto(revisor) or revisor.pk == reporte.usuario_id
            or mismo_operador and not mismo_operador_habilitado(revisor)):
        raise PermissionDenied('Se requiere un revisor interno distinto del aplicador y del titular del reporte.')
    if mismo_operador and confirmar_mismo_operador is not True:
        raise ValidationError('Confirma expresamente la resolución sin revisión independiente.')
    admitir()
    if not ejecutor.is_active or not ejecutor.is_staff or hasattr(ejecutor, 'perfil_pagador'):
        raise ValidationError('Designa un aplicador interno habilitado.')
    if origen not in (ADMIN, BREB) or (
        (origen == BREB) != bool(reporte_pago) or origen == BREB and
        (not usuario_puede_revisar_pago_breb(usuario=ejecutor, pago_breb=reporte_pago)
         or reporte_pago.usuario_id == ejecutor.pk)
    ):
        raise ValidationError('El canal y la autorización del aplicador no corresponden.')
    if (clase not in ('CUOTAS', 'NORMAL', 'MAYOR', 'CAPITAL', 'CAPITAL_REDUCIR_PLAZO') or origen == BREB and clase != 'CUOTAS'
            or clase == 'CUOTAS' and metodo not in (
                HistorialPago.MetodoPago.BREB if origen == BREB else HistorialPago.MetodoPago.OFFLINE_MANUAL,
                HistorialPago.MetodoPago.TRANSFERENCIA_DIRECTA if origen == ADMIN else HistorialPago.MetodoPago.BREB,
            )
            or clase != 'CUOTAS' and metodo != HistorialPago.MetodoPago.NO_DEFINIDO):
        raise ValidationError('Selecciona el método y tipo exactos de la operación.')
    referencia, anterior, ref_previa = (normalizar_ref(x) for x in (referencia, referencia_reporte, referencia_previa))
    if (not referencia or not anterior or max(map(len, (referencia, anterior, ref_previa))) > 120
            or not motivo.strip() or len(motivo) > 1000
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,119}', evidencia)
            or huella and not re.fullmatch(r'[0-9a-f]{64}', huella)):
        raise ValidationError('Registra referencia bancaria, motivo y folio verificable de conciliación.')
    try:
        monto = Decimal(monto)
        if not monto.is_finite() or monto <= 0 or monto != monto.quantize(Decimal('0.01')):
            raise ValueError
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError('El importe de la operación no es válido.') from None

    seleccion = [reporte.pk] + ([reporte_pago.pk] if reporte_pago else [])
    list(PagoBREB.objects.select_for_update(no_key=True).filter(pk__in=seleccion).order_by('pk'))
    credito = Credito.objects.select_for_update().get(pk=credito.pk)
    if not libranza_guardada(credito) or credito.detalle_libranza.empresa_id != reporte.empresa_id:
        raise ValidationError('El crédito no pertenece a la empresa del reporte.')
    if credito.estado not in (Credito.EstadoCredito.ACTIVO, Credito.EstadoCredito.EN_MORA):
        raise ValidationError('El crédito no admite la operación.')
    if reporte_pago:
        reporte_pago.refresh_from_db()
        if (reporte_pago.estado != PagoBREB.Estado.PENDIENTE_VERIFICACION
                or reporte_pago.empresa_id != reporte.empresa_id
                or not reporte_pago.detalles.filter(credito=credito, valor_reportado=monto).exists()
                or reporte_pago.referencia_reportada and normalizar_ref(reporte_pago.referencia_reportada) != referencia):
            raise ValidationError('El reporte a aplicar no acredita esta obligación y referencia.')
        huella = reporte_pago.hash_comprobante
    plan = plan_pago_guardado(credito, monto, origen=origen, metodo=metodo, clase=clase)
    op = operacion_pago(credito=credito, plan=plan, monto=monto, referencia=referencia, huella=huella,
                        origen=origen, metodo=metodo, usuario=ejecutor, fecha=timezone.now(), reporte=reporte_pago,
                        clase=clase)
    conflictos, alcance = _preflight(op)
    if reporte.pk not in conflictos:
        raise ValidationError('No queda un conflicto pendiente para esta operación y obligación.')
    _exigir_importe_asignable(alcance)
    origen_reporte = conflictos[reporte.pk]
    if origen_reporte.referencia_reportada.strip() and normalizar_ref(origen_reporte.referencia_reportada) != anterior:
        raise ValidationError('La referencia cotejada no coincide con la del reporte.')
    if reporte.pk == op['reporte_pago']:
        if anterior != referencia or not ref_previa or ref_previa == referencia:
            raise ValidationError('Acredita la referencia bancaria distinta de los movimientos previos.')
        anteriores = HistorialPago.objects.filter(pk__in={m[1] for m in alcance['movimientos_previos']}).annotate(
            ref_guard=Upper(Trim(Coalesce('identidad_breb_guard__referencia', 'referencia_pago'))))
        if anteriores.exclude(ref_guard=ref_previa).exists():
            raise ValidationError('La referencia previa no concilia todos los movimientos originales.')
        alcance['referencia_cotejada_previa'] = ref_previa
    elif anterior == referencia:
        raise ValidationError('No se autoriza aplicar la misma transferencia por otro canal.')
    # Do not include a reviewer-supplied bank value in the key used by the financial caller.
    datos_operacion = {k: v for k, v in alcance.items() if k != 'referencia_cotejada_previa'}
    if mismo_operador:
        alcance['excepcion_segregacion'] = EXCEPCION_MISMO_OPERADOR
    return ResolucionConflictoBREB.objects.get_or_create(
        reporte_id=reporte.pk, clave=_clave(datos_operacion),
        defaults=dict(revisor=revisor, alcance=alcance, motivo=motivo.strip(),
                      evidencia=evidencia, referencia_cotejada_reporte=anterior),
    )

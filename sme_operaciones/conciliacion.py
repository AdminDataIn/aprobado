import csv
from datetime import date
from decimal import Decimal
from hashlib import sha256
from io import StringIO
import re

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from gestion_creditos.models import HistorialPago
from .models import ConciliacionGiro, GiroBancario


ID = r'[A-Za-z0-9][A-Za-z0-9._-]*'
COLUMNAS = ['origen', 'referencia', 'obligacion', 'fecha_valor', 'neto', 'estado']


def exigir(ok, mensaje):
    if not ok:
        raise ValidationError(mensaje)


def importe(valor):
    exigir(re.fullmatch(r'(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,2})?', valor or ''), 'Importe COP no válido.')
    return Decimal(valor)


@transaction.atomic
def importar(archivo, operador):
    raw = archivo.read(1024 * 1024 + 1)
    exigir(0 < len(raw) <= 1024 * 1024, 'El lote debe tener entre 1 byte y 1 MiB.')
    digest = sha256(raw).hexdigest()
    try:
        reader = csv.DictReader(StringIO(raw.decode('utf-8-sig')), strict=True)
        exigir(reader.fieldnames == COLUMNAS, 'Cabecera esperada: ' + ','.join(COLUMNAS))
        cantidad = 0
        for cantidad, r in enumerate(reader, 1):
            exigir(cantidad <= 2500 and None not in r and all(r.values()), 'Fila incompleta o límite excedido.')
            for campo, longitud in [('origen', 48), ('referencia', 80), ('obligacion', 20)]:
                exigir(len(r[campo]) <= longitud and re.fullmatch(ID, r[campo]), 'Identificador bancario inválido.')
            fecha = date.fromisoformat(r['fecha_valor'])
            neto = importe(r['neto'])
            exigir(neto > 0 and fecha <= timezone.localdate() and r['estado'] == 'EJECUTADO',
                   'Solo se incorporan giros ejecutados de fecha y valor conocidos.')
            giro, nuevo = GiroBancario.objects.get_or_create(origen=r['origen'], referencia=r['referencia'],
                defaults=dict(obligacion=r['obligacion'], neto=neto, fecha_valor=fecha,
                              lote_sha256=digest, importado_por=operador))
            exigir(nuevo or (giro.obligacion, giro.neto, giro.fecha_valor) == (r['obligacion'], neto, fecha),
                   'Referencia bancaria contradictoria. Lote no incorporado.')
        exigir(cantidad, 'Lote vacío.')
    except (ValueError, UnicodeError, csv.Error) as exc:
        raise ValidationError('Formato bancario inválido. Lote no incorporado.') from exc
    return cantidad


@transaction.atomic
def vincular(credito, giro_id, operador, referencia, digest, neto, cotejado):
    giro = GiroBancario.objects.select_for_update().filter(pk=giro_id, obligacion=credito.numero_credito).first()
    exigir(giro and credito.fecha_desembolso and giro.fecha_valor == timezone.localdate(credito.fecha_desembolso)
           and cotejado and giro.neto == neto, 'No coinciden giro, fecha, beneficiario cotejado y liquidación.')
    registro, _ = ConciliacionGiro.objects.get_or_create(credito=credito, defaults=dict(giro=giro,
        operador=operador, referencia_liquidacion=referencia, sha256_liquidacion=digest, neto_aceptado=neto))
    exigir((registro.giro_id, registro.sha256_liquidacion) == (giro.pk, digest), 'La conciliación existente difiere.')


def capital(credito, fila, corte):
    vinculo = ConciliacionGiro.objects.select_related('giro').filter(credito=credito, giro__fecha_valor__lte=corte).first()
    if not vinculo or not fila.get('desembolso_acreditado') or fila.get('incidencia_financiera'):
        return {}, 'Cotejar giro ejecutado y liquidación aceptada.'
    s = vinculo.giro.neto
    resultado = {'S': format(s, 'f')}
    # Core allocates principal against monto_aprobado. A different net needs a separate allocation basis.
    if fila.get('monto_aprobado') is None or Decimal(str(fila['monto_aprobado'])) != s:
        return resultado, 'La base del desglose contable no coincide con el giro neto.'
    principal = Decimal(0)
    pagado = Decimal(0)
    movimientos = HistorialPago.objects.filter(credito=credito, fecha_aplicacion__date__lte=corte)
    if movimientos.exclude(estado__in=[HistorialPago.EstadoPago.EXITOSO, HistorialPago.EstadoPago.FALLIDO]).exists():
        return resultado, 'Pago pendiente de conciliación al corte.'
    pagos = movimientos.filter(estado=HistorialPago.EstadoPago.EXITOSO).prefetch_related('detalles_contables__cuota')
    for pago in pagos:
        ds = list(pago.detalles_contables.all())
        if (not ds or sum(d.monto_total_aplicado for d in ds) != pago.monto or any(
                d.credito_id != credito.pk or not d.cuota_id or d.cuota.credito_id != credito.pk
                or d.fecha_aplicacion != pago.fecha_aplicacion or min(d.capital_principal_aplicado,
                    d.comision_aplicada, d.iva_aplicado, d.capital_aplicado, d.interes_aplicado) < 0
                or d.capital_principal_aplicado + d.comision_aplicada + d.iva_aplicado != d.capital_aplicado
                or d.capital_aplicado + d.interes_aplicado != d.monto_total_aplicado for d in ds)):
            return resultado, 'Pago sin desglose íntegro de principal al corte.'
        principal += sum(d.capital_principal_aplicado for d in ds)
        pagado += sum(d.capital_aplicado for d in ds)
    if (principal > s or any(fila.get(k) is None for k in ('capital_financiado', 'capital_pendiente'))
            or Decimal(str(fila['capital_financiado'])) - Decimal(str(fila['capital_pendiente'])) != pagado):
        return resultado, 'El principal aplicado no concilia con el cierre.'
    return dict(resultado, T=format(s - principal, 'f')), ''

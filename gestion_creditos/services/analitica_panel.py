"""Proyecciones de lectura de la consola. Los saldos nunca se reconstruyen al pasado."""
from collections import Counter
from datetime import date, timedelta

from django.db.models import Count, Exists, OuterRef, Sum
from django.db.models.functions import TruncMonth

from .dashboard_metrics import ESTADOS_CARTERA
from gestion_creditos.models import ReestructuracionCredito
from .indicadores_v1 import saldo_plan_conciliable, financiado_documentado, periodo
from .reporte_sme import ZONA, fin_exclusivo
from .reportes_v2 import project, Refinar

SERIES = {
    'flujos': ('Recaudo mensual', 'wallet'), 'colocacion': ('Aprobado con fecha de desembolso', 'bank'),
    'solicitudes': ('Solicitudes recibidas', 'files'), 'empresas': ('Cartera por empresa', 'building'),
    'estados': ('Créditos por estado', 'layers'), 'vencimientos': ('Vencimiento de cuotas', 'chart'),
}


def calendario(datos, desde, corte):
    """Completa el eje temporal, no los valores. Sin límite inferior, empieza en la primera observación."""
    if not datos:
        return []
    primero = desde.replace(day=1) if desde else date.fromisoformat(min(datos) + '-01')
    if (corte.year-primero.year)*12 + corte.month-primero.month > 600:
        raise Refinar('Acota el intervalo mensual a un máximo de 50 años.')
    filas = []
    while primero <= corte:
        mes = primero.strftime('%Y-%m')
        filas.append((mes, *datos.get(mes, (None, None))))
        if primero.year == corte.year and primero.month == corte.month:
            break
        primero = (primero.replace(day=28) + timedelta(days=4)).replace(day=1)
    return filas


def capital_con_plan(qs, fecha):
    abiertos = qs.filter(estado__in=ESTADOS_CARTERA)
    total = abiertos.count()
    capital = None
    incluidos = 0
    candidatos = abiertos.filter(linea='LIBRANZA',detalle_libranza__es_prestador_servicios=False).exclude(
        Exists(ReestructuracionCredito.objects.filter(credito_id=OuterRef('pk')))
    ).select_related('detalle_libranza').annotate(n_plan=Count('tabla_amortizacion'),
                                                  capital_plan=Sum('tabla_amortizacion__capital_a_pagar'))
    for c in candidatos.iterator():
        saldo = saldo_plan_conciliable(c,fecha,financiado=financiado_documentado(c),
                                      capital_plan=c.capital_plan,cuotas=c.n_plan,cambios=False)
        if saldo is not None:
            capital = saldo if capital is None else capital + saldo
            incluidos += 1
    return dict(valor=capital, incluidos=incluidos, universo=total, excluidos=total-incluidos)


def seleccion(key, qs, since, cut, observed, user, product, flows):
    from gestion_creditos.views.originacion_v2 import permitted, qs_for, L

    end = min(fin_exclusivo(cut), observed)
    unit = 'COP'
    secondary = False
    if key in ('flujos', 'colocacion', 'solicitudes'):
        if key == 'flujos':
            data = {m: (valor, n) for m, n, valor in flows.rows}
            note = 'Recaudo aplicado por mes contable. Un espacio sin datos no equivale a cero.'
        elif key == 'colocacion':
            months = periodo(qs, 'fecha_desembolso', since, end).annotate(
                mes=TruncMonth('fecha_desembolso', tzinfo=ZONA)).values('mes').annotate(
                n=Count('pk'), con=Count('monto_aprobado'), importe=Sum('monto_aprobado')).order_by('mes')
            data = {r['mes'].strftime('%Y-%m'): (r['importe'] if r['con']==r['n'] else None, r['n']) for r in months}
            note = 'Aprobado por mes de la fecha de desembolso registrada. No acredita el neto girado.'
            secondary = True
        else:
            counts = Counter()
            for prod in permitted(user):
                if product and product != prod.upper():
                    continue
                field = 'fecha_solicitud' if prod == L else 'created_at'
                months = periodo(qs_for(prod), field, since, end).annotate(
                    mes=TruncMonth(field, tzinfo=ZONA)).values('mes').annotate(n=Count('pk')).order_by('mes')
                for r in months:
                    counts[r['mes'].strftime('%Y-%m')] += r['n']
            data = {m: (n, None) for m, n in counts.items()}
            unit = 'solicitudes'
            note = 'Solicitudes por fecha de registro. Solo Libranza y Prestadores visibles para este operador.'
        rows = calendario(data, since, cut)
    elif cut != observed.astimezone(ZONA).date():
        rows, note = [], 'No hay una instantánea de esta distribución al corte histórico.'
    elif key == 'estados':
        states = dict(qs.model.EstadoCredito.choices)
        rows = [(states.get(code, code), n, None) for code, n in qs.order_by().values_list('estado').annotate(n=Count('pk')).order_by('-n','estado')]
        unit, note = 'créditos', 'Estado actual de cada crédito del producto seleccionado.'
    else:
        report = project(key, qs, since, cut, observed, user)
        series = report.chart or {}
        rows = [(k, v, None) for k,v in zip(series.get('labels', []), series.get('values', []))]
        unit = series.get('unit', 'COP')
        note = report.note
    return dict(labels=[r[0] for r in rows], values=[r[1] for r in rows], secondary=[r[2] for r in rows] if secondary else [],
                unit=unit, rows=rows, note=note, name=SERIES[key][0], key=key)

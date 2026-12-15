"""Selectores de lectura. Los flujos nunca se filtran por el estado actual del credito."""
from datetime import date, datetime, time
from decimal import InvalidOperation, Decimal

from django.core.exceptions import ValidationError
from django.db.models import Case, Count, F, IntegerField, Min, OuterRef, Q, Subquery, Sum, When
from django.db.models.functions import Coalesce, Greatest
from django.utils import timezone

from gestion_creditos.models import (
    Credito, CuotaAmortizacion, DetalleContablePago, HistorialPago, HistorialEstado,
    ReestructuracionCredito,
)
from gestion_creditos.services.dashboard_metrics import CERO, DINERO, ESTADOS_CARTERA, calcular_total_en_mora
from gestion_creditos.services.reporte_sme import ZONA, fin_exclusivo
from gestion_creditos.services.preconciliacion_libranza import preliquidar
from .indicadores_catalogo import CATALOGO

ZERO = Decimal('0.00')
RESIDUO = Greatest(F('valor_cuota') - Coalesce('monto_pagado', CERO), CERO)
COMPONENTES = {'principal_aplicado': 'capital_principal_aplicado', 'interes_aplicado': 'interes_aplicado',
               'comision_aplicada': 'comision_aplicada', 'iva_aplicado': 'iva_aplicado'}


def apunte_sin_cuadre():
    return (~Q(monto_total_aplicado=F('capital_aplicado') + F('interes_aplicado')) |
            ~Q(capital_aplicado=F('capital_principal_aplicado') + F('comision_aplicada') + F('iva_aplicado')))


def grupo_empresa(prefijo=''):
    return Case(
        When(**{prefijo+'linea':'LIBRANZA'}, then=F(prefijo+'detalle_libranza__empresa_id')),
        When(**{prefijo+'linea':'ADELANTO_NOMINA'}, then=F(prefijo+'detalle_adelanto_nomina__vinculo_laboral__empresa_id')),
        output_field=IntegerField(),
    )


def universo(producto=None):
    qs = Credito.objects.annotate(grupo=grupo_empresa())
    if producto == 'PRESTADORES':
        return qs.filter(linea='LIBRANZA', detalle_libranza__es_prestador_servicios=True)
    if producto == 'LIBRANZA':
        return qs.filter(linea=producto).exclude(detalle_libranza__es_prestador_servicios=True)
    return qs.filter(linea=producto) if producto else qs


def periodo(qs, campo, desde, fin):
    if desde:
        qs = qs.filter(**{campo+'__gte': datetime.combine(desde, time.min, tzinfo=ZONA)})
    return qs.filter(**{campo+'__lt': fin})


def cuotas_abiertas(creditos):
    return CuotaAmortizacion.objects.filter(credito__in=creditos.filter(estado__in=ESTADOS_CARTERA))


def creditos_con_plan(cuotas):
    return cuotas.order_by().values('credito_id').distinct().count()


def cuotas_con_saldo(cuotas):
    return cuotas.filter(pagada=False).annotate(resto=RESIDUO).filter(resto__gt=0)


def vencimiento_contractual(hoy):
    return Q(fecha_vencimiento__lt=hoy)


def resumen(creditos, corte, desde, observado, *, fin_flujos=None):
    hoy = observado.astimezone(ZONA).date()
    fin = min(fin_exclusivo(corte), observado, fin_flujos or observado)
    metrics = {}

    def dato(k, valor, n, total, motivo=None):
        estado = CATALOGO[k].estado
        if motivo:
            estado = 'NO_DISPONIBLE'
        elif n is not None and total is not None and n < total:
            estado = 'PARCIAL'
        metrics[k] = dict(valor=valor, con_fuente=n, universo=total, estado=estado, motivo=motivo,
                          fuente=CATALOGO[k].fuente, fecha=CATALOGO[k].fecha)

    abiertos = creditos.filter(estado__in=ESTADOS_CARTERA)
    if corte == hoy:
        a = abiertos.aggregate(n=Count('id'), h=Sum('saldo_pendiente'), nh=Count('saldo_pendiente'),
                               c=Sum('capital_pendiente'), nc=Count('capital_pendiente'))
        for k,v,n in [('cartera_cabecera','h','nh'),('capital_cabecera','c','nc')]:
            dato(k, a[v] if a[n] == a['n'] and a['n'] else (ZERO if not a['n'] else None), a[n], a['n'])
        cuotas = cuotas_abiertas(creditos)
        cubiertos = creditos_con_plan(cuotas)
        impagas = cuotas_con_saldo(cuotas)
        vencida = vencimiento_contractual(hoy)
        q = impagas.aggregate(plan=Sum('resto'), vencido=Sum('resto',filter=vencida),
                              primera=Min('fecha_vencimiento',filter=vencida))
        completo = cubiertos == a['n']
        for k, valor in [('cartera_plan', q['plan'] or ZERO), ('mora_contractual', q['vencido'] or ZERO),
                         ('mora_operativa', calcular_total_en_mora(abiertos)),
                         ('antiguedad', (hoy-q['primera']).days if q['primera'] else None)]:
            dato(k, valor if completo else None, cubiertos, a['n'])
    else:
        for k in ('cartera_cabecera','capital_cabecera','cartera_plan','mora_contractual','mora_operativa','antiguedad'):
            dato(k, None, None, None, 'SIN_SNAPSHOT_DE_STOCK_AL_CORTE')
    for k in ('capital_insoluto','principal_a_riesgo','neto_girado'):
        dato(k, None, None, None)
        metrics[k]['motivo'] = CATALOGO[k].control

    asientos = DetalleContablePago.objects.filter(credito__in=creditos)
    series = periodo(asientos,'fecha_aplicacion',desde,fin).aggregate(
        n=Count('pk'), aplicado=Sum('monto_total_aplicado'), capital=Sum('capital_aplicado'),
        sin_cuadre=Count('pk', filter=apunte_sin_cuadre()),
        **{k: Sum(f) for k,f in COMPONENTES.items()})
    n = series['n']
    aplicado, capital = series['aplicado'] or ZERO, series['capital'] or ZERO
    for k in COMPONENTES:
        dato(k, series[k] or ZERO, n, n)
    dato('recaudo_aplicado', aplicado, n, n)
    r_total = aplicado - capital - (series['interes_aplicado'] or ZERO)
    r_capital = capital - sum((series[k] or ZERO) for k in COMPONENTES if k != 'interes_aplicado')
    dato('descuadre_componentes', r_total + r_capital, n, n)
    metrics['descuadre_componentes']['estado'] = ('NO_CONCILIADO' if series['sin_cuadre'] else
                                                 ('CONCILIADO' if n else 'REPRODUCIDO'))
    metrics['descuadre_componentes']['apuntes_sin_cuadre'] = series['sin_cuadre']

    # La cohorte es de registros. Sus aplicaciones hasta corte no son la serie de aplicaciones del periodo.
    pagos = periodo(HistorialPago.objects.filter(credito__in=creditos, estado='EXITOSO'),'fecha_pago',desde,fin)
    por_pago = DetalleContablePago.objects.filter(pago_id=OuterRef('pk'), credito_id=OuterRef('credito_id'),
        fecha_aplicacion__lt=fin).order_by().values('pago_id').annotate(total=Sum('monto_total_aplicado'))
    pagos = pagos.annotate(imputado=Subquery(por_pago.values('total'),output_field=DINERO))
    clas = Case(When(imputado__isnull=True,then=0), When(imputado=F('monto'),then=1), default=2,
                output_field=IntegerField())
    grupos = {}
    for r in pagos.order_by().values(clase=clas).annotate(n=Count('pk'), nominal=Sum('monto'), aplicado=Sum('imputado')):
        grupos[('sin_detalle','igual','distinto')[r['clase']]] = dict(
            pagos=r['n'], nominal=r['nominal'], aplicado=r['aplicado'],
            brecha=r['nominal']-(r['aplicado'] or ZERO))
    cantidad = sum(g['pagos'] for g in grupos.values())
    dato('recaudo_nominal',sum((g['nominal'] for g in grupos.values()),ZERO),cantidad,cantidad)
    giros = periodo(creditos,'fecha_desembolso',desde,fin).aggregate(
        n=Count('pk'),con=Count('monto_aprobado'),total=Sum('monto_aprobado'))
    dato('aprobado_fechado', (giros['total'] or ZERO) if giros['con']==giros['n'] else None,giros['con'],giros['n'])
    return dict(indicadores=metrics, puente_registros=grupos,
                puente_componentes=dict(total_menos_capital_e_interes=r_total,capital_menos_desglose=r_capital))


def _saldo_plan_reemplazado(c, fecha):
    """Caso acreditable: un único abono a capital desde originación y su plan vigente intacto."""
    from gestion_creditos.credit_services import obtener_resumen_pagos_credito
    from gestion_creditos.models import DetalleContablePago, HistorialPago
    cambios=list(c.reestructuraciones.select_related('pago_relacionado').order_by('pk')[:2])
    if len(cambios)!=1:
        return None
    event=cambios[0]
    p=event.pago_relacionado
    if (event.tipo_abono not in ('CAPITAL','CAPITAL_REDUCIR_PLAZO') or not p or p.credito_id!=c.pk or
        p.estado!='EXITOSO' or not p.fecha_aplicacion or p.fecha_aplicacion.astimezone(ZONA).date()>fecha or event.fecha_reestructuracion.astimezone(ZONA).date()>fecha or
        HistorialPago.objects.filter(credito=c,estado='EXITOSO').exclude(pk=p.pk).exists()):
        return None
    rows=list(DetalleContablePago.objects.filter(pago=p).values('credito_id','cuota_id','monto_total_aplicado',
        'capital_aplicado','capital_principal_aplicado','interes_aplicado','comision_aplicada','iva_aplicado'))
    if (not rows or any(r['credito_id']!=c.pk or r['cuota_id'] is not None or r['interes_aplicado']!=0 or
         r['monto_total_aplicado']!=r['capital_aplicado'] or r['capital_aplicado']!=
         r['capital_principal_aplicado']+r['comision_aplicada']+r['iva_aplicado'] for r in rows)
         or DetalleContablePago.objects.filter(credito=c).exclude(pago=p).exists()):
        return None
    aplicado=sum(r['capital_aplicado'] for r in rows)
    if (aplicado<=0 or not aplicado==event.monto_abonado==p.monto or
        financiado_documentado(c)!=event.capital_pendiente_anterior or
        event.capital_pendiente_anterior-aplicado!=event.capital_pendiente_nuevo):
        return None
    cuotas=list(c.tabla_amortizacion.order_by('numero_cuota'))
    if not cuotas or any(q.pagada or q.monto_pagado or q.extincion_anticipada_id for q in cuotas):
        return None
    try:
        snapshot=[(r['numero'],date.fromisoformat(r['fecha_vencimiento']),Decimal(str(r['capital'])),
                   Decimal(str(r['interes'])),Decimal(str(r['cuota'])),Decimal(str(r['saldo_pendiente'])))
                  for r in event.plan_nuevo['cuotas']]
    except (ValueError,InvalidOperation,KeyError,TypeError):
        return None
    persisted=[(q.numero_cuota,q.fecha_vencimiento,q.capital_a_pagar,q.interes_a_pagar,q.valor_cuota,q.saldo_capital_pendiente) for q in cuotas]
    if snapshot!=persisted or len(cuotas)!=event.plazo_restante_nuevo:
        return None
    restante=event.capital_pendiente_nuevo
    for q in cuotas:
        restante-=q.capital_a_pagar
        if (q.capital_a_pagar<0 or q.interes_a_pagar<0 or restante<0 or q.saldo_capital_pendiente!=restante or
                q.capital_a_pagar+q.interes_a_pagar!=q.valor_cuota):
            return None
    if restante or sum(q.valor_cuota for q in cuotas)!=event.saldo_pendiente_nuevo:
        return None
    actual=obtener_resumen_pagos_credito(c,exigir_traza_parcial=True)['capital_pendiente']
    return actual if actual==event.capital_pendiente_nuevo==c.capital_pendiente else None


def saldo_plan_conciliable(c, hoy, *, financiado, capital_plan, cuotas, cambios):
    if cambios and c.linea=='LIBRANZA' and c.estado in ESTADOS_CARTERA and getattr(c,'detalle_libranza',None) and not c.detalle_libranza.es_prestador_servicios:
        return _saldo_plan_reemplazado(c,hoy)
    if (not cambios and c.linea == 'LIBRANZA' and c.estado in ESTADOS_CARTERA
            and financiado is not None and financiado == capital_plan and c.plazo == cuotas):
        try:
            return preliquidar(c, hoy)['capital_insoluto']
        except ValidationError:
            pass
    return None


def financiado_documentado(c):
    return c.capital_financiado if all(v is not None for v in (c.monto_aprobado,c.comision,c.iva_comision)) else None


def puente(c, hoy):
    cuotas = c.tabla_amortizacion.all()
    plan = cuotas.aggregate(n=Count('pk'), nominal=Sum('valor_cuota'),capital=Sum('capital_a_pagar'),
        interes=Sum('interes_a_pagar'), restante=Sum(RESIDUO,filter=Q(pagada=False)),
        extinguidas=Count('pk',filter=Q(extincion_anticipada__isnull=False)),
        nominal_extinguido=Sum('valor_cuota',filter=Q(extincion_anticipada__isnull=False)))
    detalles = c.detalles_contables_pago.aggregate(n=Count('pk'), capital=Sum('capital_aplicado'),
        principal=Sum('capital_principal_aplicado'),interes=Sum('interes_aplicado'),aplicado=Sum('monto_total_aplicado'))
    rest = (plan['restante'] or ZERO) if plan['n'] else None
    diferencia = rest-c.saldo_pendiente if rest is not None and c.saldo_pendiente is not None else None
    reest = ReestructuracionCredito.objects.filter(credito=c)
    redondeos = HistorialEstado.objects.filter(credito=c,clave_idempotencia__startswith='reconciliacion-redondeo:cuota:')
    financiado = financiado_documentado(c)
    cambios = reest.count()
    nominal, pactado, imputado = plan['nominal'], c.total_a_pagar, detalles['aplicado'] or ZERO
    tramos = None
    if diferencia is not None and pactado is not None:
        tramos = dict(plan_menos_pactado=nominal-pactado,
                      reduccion_cabecera_menos_apuntes=pactado-c.saldo_pendiente-imputado,
                      apuntes_menos_reduccion_plan=imputado-(nominal-rest))
    saldo_financiado = saldo_plan_conciliable(c,hoy,financiado=financiado,capital_plan=plan['capital'],
                                             cuotas=plan['n'],cambios=cambios)
    return dict(estado=c.estado, aprobado=c.monto_aprobado, financiado_segun_cabecera=financiado,
        saldo_financiado_conciliado_con_plan=saldo_financiado, puente_aritmetico=tramos,
        fecha_desembolso_registrada=c.fecha_desembolso, neto_girado=None, fecha_valor_bancaria=None,
        capital_insoluto_certificado=None, capital_cabecera=c.capital_pendiente,
        saldo_cabecera=c.saldo_pendiente, saldo_cuotas=rest, plan_menos_cabecera=diferencia,
        plan=plan, aplicaciones=detalles, reestructuraciones=cambios, cierres_redondeo_auditados=redondeos.count(),
        estado_comparacion='NO_DISPONIBLE' if diferencia is None else ('NO_CONCILIADO' if diferencia else 'CONCILIADO'),
        alcance='Comparacion de saldos operativos. Eventos presentes no demuestran causalidad. Extincion nominal no es recaudo.')

"""Tabular, read-only projections. Each preview and its workbook use the same rows."""
from dataclasses import dataclass, field
from decimal import Decimal
from django.conf import settings
from django.db.models import Q, Count, F, OuterRef, Subquery, Sum
from django.db.models.functions import TruncMonth
from gestion_creditos.models import (Credito, DetalleContablePago, Empresa,
                                     HistorialEstado, HistorialPago, OperacionTesoreriaLibranza)
from . import cartera_v2
from .admin_excel_report import recaudo_por_credito
from .dashboard_metrics import (ESTADOS_CARTERA, _clasificar_obligacion, _obligaciones_distribucion,
                                calcular_total_en_mora)
from .empresa_geografia import obtener_presencia_empresas
from .indicadores_catalogo import CATALOGO
from .indicadores_v1 import (COMPONENTES, ZERO, apunte_sin_cuadre, creditos_con_plan, cuotas_abiertas, cuotas_con_saldo, periodo,
                             puente, resumen, vencimiento_contractual)
from .reporte_sme import ZONA, fin_exclusivo

SECTIONS = {'financieros':'Reportes financieros','gerenciales':'Analítica gerencial',
            'control':'Control y conciliación','centrales':'Centrales de riesgo'}
MENU = {
    'financieros': {'indicadores':'Indicadores financieros','obligaciones':'Vencimientos por cuota','asientos':'Aplicaciones contables','recaudo':'Recaudo por crédito','colocacion':'Montos aprobados por fecha de desembolso'},
    'gerenciales': {'empresas':'Cartera por empresa','flujos':'Evolución del recaudo','vencimientos':'Vencimientos','decisiones':'Decisiones del Core','geografia':'Presencia geográfica'},
    'control': {'conciliacion':'Puentes de conciliación','pagos':'Pagos y aplicaciones','obligacion':'Detalle por obligación','actas':'Excedentes por acta'},
}
MAX_ROWS=2500

# Informe y columna que reproducen cada indicador disponible, antes de paginar.
DETAILS = {
    'cartera_cabecera': ('obligacion', 'Saldo registrado · COP'),
    'capital_cabecera': ('obligacion', 'Capital informado · COP'),
    'cartera_plan': ('obligaciones', 'Residuo · COP'),
    'mora_contractual': ('obligaciones', 'Residuo · COP'),
    'mora_operativa': ('obligaciones', 'Residuo · COP'),
    'antiguedad': ('obligaciones', 'Días vencidos'),
    'recaudo_nominal': ('pagos', 'Registrado · COP'),
    'aprobado_fechado': ('colocacion', 'Aprobado · COP'),
    'recaudo_aplicado': ('asientos', 'Aplicado'),
    'principal_aplicado': ('asientos', 'Principal'),
    'interes_aplicado': ('asientos', 'Interés'),
    'comision_aplicada': ('asientos', 'Comisión'),
    'iva_aplicado': ('asientos', 'IVA'),
    'descuadre_componentes': ('asientos', 'Diferencia · COP'),
}


class Refinar(ValueError):
    pass


def bounded(qs):
    rows=list(qs[:MAX_ROWS+1])
    if len(rows)>MAX_ROWS:
        raise Refinar('La selección supera 2.500 registros. Acota el producto, la empresa, el crédito o el período.')
    return rows


@dataclass
class Table:
    columns: tuple
    rows: list
    note: str
    links: dict = field(default_factory=dict)
    chart: dict | None = None
    locations: list = field(default_factory=list)
    chart_notice: str = ''


def indicator_total(table, indicator):
    col = table.columns.index(DETAILS[indicator][1])
    values = [row[col] for row in table.rows]
    if indicator == 'antiguedad':
        return max(values, default=None)
    return None if None in values else sum(values, ZERO)


def project(key, qs, since, cut, observed, user, *, company=None, product=None, credit=None, cohort='', indicator=''):
    if indicator and (indicator not in DETAILS or DETAILS[indicator][0] != key or cohort):
        raise ValueError('Indicador incompatible con el informe')
    today=observed.astimezone(ZONA).date()
    end=min(fin_exclusivo(cut),observed)
    if key in ('empresas','obligaciones','obligacion','geografia','vencimientos') and cut!=today:
        raise Refinar('Sin instantánea acreditada a ese corte. Selecciona el corte actual para este informe.')
    if key in ('indicadores','conciliacion'):
        d=resumen(qs,cut,since,observed)
        m=d['indicadores']
        if key=='indicadores':
            keys=('principal_aplicado','interes_aplicado','comision_aplicada','iva_aplicado')
            chart=dict(labels=[CATALOGO[k].nombre for k in keys],values=[m[k]['valor'] for k in keys])
            return Table(('Indicador','Valor','Unidad','Con fuente','Universo','Estado','Fecha / criterio'),
                [(CATALOGO[k].nombre,m[k]['valor'],CATALOGO[k].unidad,m[k]['con_fuente'],m[k]['universo'],
                  {'REPRODUCIDO':'Reproducido','NO_DISPONIBLE':'Sin información disponible','PENDIENTE_RATIFICACION':'Por ratificar','NO_CONCILIADO':'Pendiente de conciliación','PARCIAL':'Parcial','CONCILIADO':'Conciliado'}.get(m[k]['estado'],m[k]['estado']),m[k]['motivo'] or m[k]['fecha']) for k in CATALOGO],
                ('Saldos observados hoy.' if cut == today else 'Sin instantánea histórica de saldos.') +
                ' Los flujos corresponden al período elegido. El monto aprobado no indica cuánto recibió el titular.',
                {i:('indicador',k) for i,k in enumerate(CATALOGO) if k in DETAILS and m[k]['valor'] is not None},chart=chart)
        rows=[]
        links={}
        def compare(label,a,b,coverage):
            rows.append((label,a,b,None if a is None or b is None else a-b,coverage))
        compare('Cuotas menos cabecera',m['cartera_plan']['valor'],m['cartera_cabecera']['valor'],'Créditos abiertos al corte actual')
        compare('Vencimiento menos mora operativa',m['mora_contractual']['valor'],m['mora_operativa']['valor'],'Dos definiciones de mora; no es principal a riesgo')
        compare('Capital informado / principal certificado',m['capital_cabecera']['valor'],None,'Sin certificación global; consultar el puente por obligación')
        for code,g in sorted(d['puente_registros'].items()):
            links[len(rows)]=('cohorte',code)
            rows.append(({'igual':'Pagos coincidentes','distinto':'Pagos con diferencia','sin_detalle':'Pagos sin detalle'}[code],
                         g['nominal'],g['aplicado'],g['brecha'],f"{g['pagos']} pagos registrados; aplicaciones hasta el corte"))
        for name,val in d['puente_componentes'].items():
            rows.append((name.replace('_',' ').capitalize(),None,None,val,'Componentes de los asientos del período'))
        return Table(('Control','Primera fuente · COP','Segunda fuente · COP','Diferencia · COP','Cobertura'),rows,
                     'Una diferencia no es dinero disponible. Las cifras corresponden a la lectura, no al corte histórico documentado en V2-02.',
                     {i:links.get(i,('informe','empresas' if i==0 else 'obligaciones' if i==1 else 'obligacion' if i==2 else 'asientos'))
                      for i in range(len(rows)) if cut==today or i>=3})
    if key=='empresas':
        rows=bounded(cartera_v2.directory(qs,'','','id'))
        cartera_v2.enrich(rows,qs,group=True,today=today,since=since,cutoff=end)
        top=sorted((r for r in rows if r['saldo'] is not None),key=lambda r:-r['saldo'])[:8]
        chart=dict(labels=[r['empresa'] for r in top], values=[r['saldo'] for r in top])
        if rows and all(r['saldo'] is not None and r['saldo'] >= 0 for r in rows):
            total=sum(r['saldo'] for r in rows)
            if total > 0:
                labels,values=list(chart['labels']),list(chart['values'])
                if len(rows)>len(top):
                    labels.append(f'Otras empresas ({len(rows)-len(top)} grupos)')
                    values.append(total-sum(values))
                chart['participacion']=dict(labels=labels,values=values,total=total,partes=True)
        return Table(('Empresa','Créditos','Abiertos','Saldo informado · COP','Saldo cuotas · COP','Vencido · COP','Aplicado · COP'),
                     [(r['empresa'],r['creditos'],r['abiertos'],r['saldo'],r['plan'],r['vencido'],r['aplicado']) for r in rows],
                     'Gráfica: hasta ocho mayores saldos informados conocidos. Tabla: todos los grupos, incluido Sin empresa. Aplicaciones por período.',
                     {i:('empresa',r['grupo'] or 0) for i,r in enumerate(rows)},chart,
                     chart_notice=('No hay empresas con saldo informado.' if not top else
                                   'Todos los saldos representados son cero.' if all(r['saldo']==0 for r in top) else ''))
    if key=='geografia':
        firms=Empresa.objects.all()
        if company:
            firms=firms.filter(pk=company)
        if product or credit:
            firms=firms.filter(pk__in=qs.values('grupo'))
        geo=obtener_presencia_empresas(firms,incluir_nombres_empresas=True)
        locations = [dict(r, nombres_empresas=sorted(r['nombres_empresas'])) for r in geo['ubicaciones']]
        locations.append(dict(municipio='Sin ubicación registrada', departamento='', empresas=geo['sin_ubicacion_registrada'],
                              ubicacion_representable=False, nombres_empresas=geo['nombres_sin_ubicacion']))
        return Table(('Departamento','Municipio','Empresas','Representable'),
                     [(r['departamento'],r['municipio'],r['empresas'],'Sí' if r['ubicacion_representable'] else 'No') for r in geo['ubicaciones']]
                     +[(None,'Sin ubicación registrada',geo['sin_ubicacion_registrada'],'No')],
                     f"Directorio actual: {geo['total_empresas']} empresas; {geo['con_ubicacion_representable']} representables. No es la ubicación del titular. Sin filtro, incluye empresas sin crédito. Fuente: coordenadas registradas o centroides DANE MGN 2024.", locations=locations)
    if key in ('obligaciones','vencimientos'):
        plan = cuotas_abiertas(qs)
        inst = cuotas_con_saldo(plan)
        if key=='vencimientos':
            counts=_obligaciones_distribucion(inst.annotate(cuota_fecha_vencimiento=F('fecha_vencimiento')))
            names={'VENCIDA':'Vencidas','VENCE_HOY':'Vencen hoy','VENCE_PRONTO':'Próximos 15 días','AL_DIA':'Posteriores'}
            return Table(('Vencimiento contractual','Cuotas'),[(label,counts[k]) for k,label in names.items()],
                         'Cuotas impagas con residuo positivo. El informe Vencimientos por cuota detalla los días por cuota.',
                         {i:('informe','obligaciones') for i in range(len(names))},dict(labels=list(names.values()),values=[counts[k] for k in names],unit='cuotas'))
        opened = qs.filter(estado__in=ESTADOS_CARTERA)
        coverage = ''
        if indicator:
            covered, total = creditos_con_plan(plan), opened.count()
            coverage = f'Créditos abiertos con plan: {covered}/{total}. '
            if covered != total:
                raise Refinar(coverage + 'Cobertura parcial: indicador no disponible.')
        criterion = 'Todos los vencimientos, incluidos hoy y futuros.'
        if indicator in ('mora_contractual', 'mora_operativa', 'antiguedad'):
            inst = inst.filter(vencimiento_contractual(today))
            criterion = f'Solo vencimientos anteriores al {today}.'
            if indicator == 'antiguedad':
                criterion += ' Se toma el máximo de días vencidos.'
            if indicator == 'mora_operativa' and not getattr(settings, 'LIBRANZA_AUTO_MARK_MORA_ENABLED', True):
                inst = inst.exclude(credito__linea=Credito.LineaCredito.LIBRANZA)
                criterion += ' Excluye Libranza por política operativa.'
        rows=bounded(inst.order_by('fecha_vencimiento','pk').values_list(
            'credito_id','numero_cuota','fecha_vencimiento','resto','pk','credito__estado'))
        if indicator == 'mora_operativa' and sum((r[3] for r in rows), ZERO) != calcular_total_en_mora(opened):
            raise Refinar('El detalle no reproduce la mora operativa vigente.')
        return Table(('Crédito','Cuota','Vencimiento','Residuo · COP','ID cuota','Estado crédito','Clasificación','Días vencidos'),
                     [(*r,_clasificar_obligacion(r[2],today)[1],max(0,(today-r[2]).days)) for r in rows],
                     coverage+'Créditos activos o en mora. Cuotas impagas con residuo positivo. '+criterion,
                     {i:('credito',r[0]) for i,r in enumerate(rows)})
    if key=='colocacion':
        rows=bounded(periodo(qs,'fecha_desembolso',since,end).order_by('fecha_desembolso','pk').values_list('pk','fecha_desembolso','monto_aprobado','grupo'))
        return Table(('Crédito','Fecha de desembolso registrada','Aprobado · COP'),[(c,dt.astimezone(ZONA).isoformat(),v) for c,dt,v,_ in rows],
                     'Incluye los créditos cuya fecha de desembolso registrada cae en el período. Muestra el monto aprobado, no el dinero que recibió el titular. La fecha por sí sola no confirma la transferencia.',
                     {i:('credito',r[0]) for i,r in enumerate(rows)})
    if key in ('flujos','asientos','recaudo'):
        apps=periodo(DetalleContablePago.objects.filter(credito__in=qs),'fecha_aplicacion',since,end)
        if key=='recaudo':
            amounts=('total','capital','interes','comision','iva')
            rows=bounded(recaudo_por_credito(apps.filter(pago__estado='EXITOSO')))
            ids=dict(qs.filter(numero_credito__in=[r['credito__numero_credito'] for r in rows]).values_list('numero_credito','pk'))
            return Table(('Crédito','Total · COP','Principal · COP','Interés · COP','Comisión · COP','IVA · COP'),
                         [(r['credito__numero_credito'],*[r[k] for k in amounts]) for r in rows],
                         'Hoja Recaudo contable de APROBADO-02: asientos de pagos exitosos por fecha de aplicación.',
                         {i:('asientos',ids[r['credito__numero_credito']]) for i,r in enumerate(rows)})
        if key=='flujos':
            rows=bounded(apps.annotate(mes=TruncMonth('fecha_aplicacion',tzinfo=ZONA)).values('mes').annotate(n=Count('pk'),importe=Sum('monto_total_aplicado'),
                fallos=Count('pk', filter=apunte_sin_cuadre()),
                **{k:Sum(v) for k,v in COMPONENTES.items()}).order_by('mes'))
            return Table(('Mes de aplicación','Asientos','Aplicado · COP'),[(r['mes'].strftime('%Y-%m'),r['n'],r['importe']) for r in rows],
                         'Pagos aplicados al crédito por mes. Los meses sin registros no se cuentan como cero.',
                         {i:('mes',r['mes'].date()) for i,r in enumerate(rows)},
                         chart=dict(labels=[r['mes'].strftime('%Y-%m') for r in rows],values=[r['importe'] for r in rows],
                                    meses={r['mes'].strftime('%Y-%m'):dict(total=r['importe'],values=[r[k] for k in COMPONENTES],fallos=r['fallos']) for r in rows}))
        if cohort == 'sin_cuadre':
            apps = apps.filter(apunte_sin_cuadre())
        rows=bounded(apps.order_by('fecha_aplicacion','pk').values_list('pk','credito_id','pago_id','fecha_aplicacion','monto_total_aplicado',*COMPONENTES.values()))
        columns=('Asiento','Crédito','Pago','Fecha aplicación','Aplicado','Principal','Interés','Comisión','IVA')
        values=[(a,c,p,dt.astimezone(ZONA).isoformat(),*vals) for a,c,p,dt,*vals in rows]
        if indicator == 'descuadre_componentes':
            columns += ('Diferencia · COP',)
            values = [(*r, r[4] - sum(r[5:], ZERO)) for r in values]
        note = 'Un asiento es el registro contable que indica cuánto del pago se aplicó a capital, intereses, comisión e IVA. Se usa la fecha de aplicación, no la de transferencia.'
        if cohort == 'sin_cuadre':
            note = 'Solo apuntes con descuadre de total o capital. ' + note
        return Table(columns,values,note,
                     {i:('credito',r[1]) for i,r in enumerate(rows)})
    if key=='decisiones':
        events=periodo(HistorialEstado.objects.filter(credito__in=qs),'fecha',since,end)
        groups=events.values('estado_nuevo').annotate(n=Count('pk'),creditos=Count('credito_id',distinct=True)).order_by('estado_nuevo')
        groups=list(groups)
        labels=dict(Credito.EstadoCredito.choices)
        solicitadas=periodo(qs,'fecha_solicitud',since,end).count()
        return Table(('Fuente / transición','Eventos','Créditos distintos'),[('Solicitudes del Core por fecha de registro',None,solicitadas),
                     *((labels.get(r['estado_nuevo'],r['estado_nuevo']),r['n'],r['creditos']) for r in groups)],
                     'Transiciones registradas, no tasa de conversión. Excluye solicitudes Prestadores aún sin crédito del Core.',chart=dict(labels=[labels.get(r['estado_nuevo'],r['estado_nuevo']) for r in groups],values=[r['n'] for r in groups],unit='eventos'))
    if key=='pagos':
        apps=DetalleContablePago.objects.filter(pago_id=OuterRef('pk'),credito_id=OuterRef('credito_id'),fecha_aplicacion__lt=end).order_by().values('pago_id').annotate(s=Sum('monto_total_aplicado'))
        pays=periodo(HistorialPago.objects.filter(credito__in=qs,estado='EXITOSO'),'fecha_pago',since,end).annotate(posted=Subquery(apps.values('s')))
        if cohort=='sin_detalle':
            pays=pays.filter(posted__isnull=True)
        elif cohort=='igual':
            pays=pays.filter(posted=F('monto'))
        elif cohort=='distinto':
            pays=pays.filter(posted__isnull=False).exclude(posted=F('monto'))
        rows=bounded(pays.order_by('pk').values_list('pk','credito_id','fecha_pago','monto','posted'))
        return Table(('Pago','Crédito','Fecha registro','Registrado · COP','Aplicado al corte · COP','Control'),
                     [(p,c,d.astimezone(ZONA).isoformat(),v,a,'Sin detalle' if a is None else 'Coincidente' if a==v else 'Diferencia') for p,c,d,v,a in rows],
                     'Pagos registrados en el período y su aplicación al crédito hasta la fecha de corte.',{i:('credito',r[1]) for i,r in enumerate(rows)})
    if key=='obligacion':
        if indicator:
            field = 'saldo_pendiente' if indicator == 'cartera_cabecera' else 'capital_pendiente'
            rows = bounded(qs.filter(estado__in=ESTADOS_CARTERA).order_by('pk').values_list('pk', 'estado', field))
            return Table(('Crédito', 'Estado crédito', DETAILS[indicator][1]), rows,
                         'Créditos activos o en mora. El capital informado no es principal certificado.',
                         {i:('credito',r[0]) for i,r in enumerate(rows)})
        cols=('Crédito','Saldo registrado','Saldo cuotas','Capital informado','Saldo financiado conciliado con plan','Principal certificado','Estado')
        if not credit:
            return Table(cols,[],'Selecciona un crédito para consultar su puente de conciliación.')
        c=qs.get(pk=credit)
        d=puente(c,today)
        return Table(cols,[(c.pk,*[d[k] for k in ('saldo_cabecera','saldo_cuotas','capital_cabecera','saldo_financiado_conciliado_con_plan','capital_insoluto_certificado','estado_comparacion')])],
                     d['alcance'],{0:('expediente',c.pk,c.grupo or 0)})
    if key=='actas':
        from .tesoreria_libranza import exigir_operador
        exigir_operador(user)
        acts=OperacionTesoreriaLibranza.objects.filter(actor=user,aplicado_en__lt=end,fecha_valor__lte=cut)
        if since: acts=acts.filter(fecha_valor__gte=since)
        if company: acts=acts.filter(empresa_id=company)
        if credit or product not in ('','LIBRANZA'):
            raise Refinar('Actas por transferencia de Libranza: filtra por empresa y fecha valor, no por crédito u otro producto.')
        rows=[]
        for act in bounded(acts.order_by('fecha_valor','pk')):
            k={'AGRUPADO':'libre','CANCELACION':'diferencia'}.get(act.tipo)
            if k and act.resumen.get(k) is not None and Decimal(str(act.resumen[k]))>0:
                rows.append((act.pk,act.tipo,act.fecha_valor,act.recibido,Decimal(str(act.resumen[k]))))
        return Table(('Acta','Operación','Fecha valor','Transferencia · COP','Excedente · COP'),rows,'Actas aplicadas del operador. No sumar a los ingresos.',
                     {i:('acta',r[0]) for i,r in enumerate(rows)})
    raise ValueError('Informe no reconocido')

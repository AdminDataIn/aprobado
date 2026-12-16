from decimal import Decimal, InvalidOperation
from django import template

register = template.Library()


@register.filter
def estado_indicador(value):
    return {'NO_CONCILIADO':'No conciliado','CONCILIADO':'Conciliado','PARCIAL':'Parcial',
            'NO_DISPONIBLE':'No disponible','REPRODUCIDO':'Reproducido',
            'PENDIENTE_RATIFICACION':'Por ratificar'}.get(value, 'Por revisar')

@register.filter
def report_icon(key):
    return {'asientos':'layers','recaudo':'wallet','indicadores':'chart','obligaciones':'files',
            'colocacion':'bank','empresas':'building','pagos':'wallet','actas':'files'}.get(key,'panels')


@register.filter
def methodology(key):
    return {'REPRODUCIDO':'El valor se reproduce desde la fuente indicada. No acredita conciliación.',
            'NO_CONCILIADO':'Hay diferencias pendientes de conciliación entre fuentes.',
            'PARCIAL':'La evidencia no permite acreditar el indicador completo.',
            'NO_DISPONIBLE':'Sin fuente suficiente; no equivale a cero.',
            'CONCILIADO':'Cuadre acreditado para las fuentes y el alcance indicados.',
            'PENDIENTE_RATIFICACION':'La definición requiere ratificación.'}.get(key,'Clasificación pendiente.')


@register.filter
def cop(value):
    if value is None or value == '':
        return 'No disponible'
    try:
        amount = format(Decimal(value), ',.2f')
    except (InvalidOperation, ValueError):
        return 'No disponible'
    return '$ ' + amount.translate(str.maketrans(',.','.,'))


@register.filter
def mes_serie(valor):
    meses = ('Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio',
             'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre')
    etiqueta = str(valor)
    clave = etiqueta.removesuffix(' *')
    if len(clave) == 7 and clave[:4].isdigit() and clave[4] == '-' and clave[5:] in {f'{i:02}' for i in range(1, 13)}:
        return f'{meses[int(clave[5:])-1]} {clave[:4]}{etiqueta[7:]}'
    return valor


@register.filter
def fecha_local_reporte(valor):
    """La proyección ya convirtió el instante a la zona local. Conservar el ISO en Excel."""
    from datetime import datetime
    return datetime.fromisoformat(valor).strftime('%d/%m/%Y %H:%M:%S') if valor else 'Sin dato'

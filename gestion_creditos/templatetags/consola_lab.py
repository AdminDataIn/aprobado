from decimal import Decimal, InvalidOperation
from django import template

register = template.Library()


@register.filter
def estado_indicador(value):
    return {'NO_CONCILIADO':'No conciliado','CONCILIADO':'Conciliado','PARCIAL':'Parcial',
            'NO_DISPONIBLE':'No disponible','REPRODUCIDO':'Reproducido',
            'PENDIENTE_RATIFICACION':'Por ratificar'}.get(value, 'Por revisar')

@register.filter
def cop(value):
    if value is None or value == '':
        return 'No disponible'
    try:
        amount = format(Decimal(value), ',.2f')
    except (InvalidOperation, ValueError):
        return 'No disponible'
    return '$ ' + amount.translate(str.maketrans(',.','.,'))

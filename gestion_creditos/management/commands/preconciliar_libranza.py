"""Vista de tesoreria en consola privada: no recibe credenciales ni emite pagos."""
import json
from datetime import date
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, transaction

from gestion_creditos.models import Credito, CuotaAmortizacion, HistorialPago
from gestion_creditos.services.preconciliacion_libranza import preconciliar, preliquidar


class Command(BaseCommand):
    help = 'Preliquidacion o cuadre indicativo. PostgreSQL de solo lectura; no autoriza ni aplica.'

    def add_arguments(self, parser):
        tipo = parser.add_subparsers(dest='tipo', required=True)
        k = tipo.add_parser('cancelacion')
        k.add_argument('--credito', type=int, required=True)
        k.add_argument('--fecha', type=date.fromisoformat, required=True)
        g = tipo.add_parser('agrupado')
        g.add_argument('--empresa', type=int, required=True)
        g.add_argument('--pago-previo', type=int, required=True)
        g.add_argument('--comprobante', required=True)
        g.add_argument('--total', required=True)
        g.add_argument('--cuota', action='append', required=True, help='ID_CUOTA:IMPORTE')

    def handle(self, *args, **o):
        if connection.vendor != 'postgresql':
            raise CommandError('Requiere PostgreSQL con instantanea de solo lectura.')
        try:
            with transaction.atomic(durable=True):
                with connection.cursor() as c:
                    c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                if o['tipo'] == 'cancelacion':
                    credito = Credito.objects.get(pk=o['credito'])
                    resultado = preliquidar(credito, o['fecha'])
                else:
                    pago = HistorialPago.objects.get(pk=o['pago_previo'])
                    cuotas = []
                    for item in o['cuota']:
                        pk, valor = item.split(':')
                        cuotas.append((CuotaAmortizacion.objects.get(pk=int(pk)), Decimal(valor)))
                    with open(o['comprobante'], 'rb') as f:
                        resultado = preconciliar(empresa_id=o['empresa'], pago=pago, comprobante=f,
                                                 total=Decimal(o['total']), cuotas=cuotas)
        except ValidationError as exc:
            raise CommandError('; '.join(exc.messages)) from None
        except (ObjectDoesNotExist, ValueError, InvalidOperation, OSError):
            raise CommandError('Identificador, importe, fecha o soporte no valido.') from None
        self.stdout.write(json.dumps({'aplicado': False, 'preconciliacion': resultado}, cls=DjangoJSONEncoder))

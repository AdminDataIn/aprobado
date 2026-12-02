import json
from django.core.management.base import BaseCommand, CommandError
from gestion_creditos.services.captura_documental import purgar_sesiones_expiradas


class Command(BaseCommand):
    help = 'Simula la limpieza de capturas temporales. Aplicar requiere autorizacion del entorno.'

    def add_arguments(self, parser):
        modo = parser.add_mutually_exclusive_group()
        modo.add_argument('--simular', action='store_true')
        modo.add_argument('--aplicar', action='store_true')

    def handle(self, *args, **options):
        if options['aplicar']:
            self.stdout.write(str(purgar_sesiones_expiradas()))
        else:
            resumen = purgar_sesiones_expiradas(simular=True)
            self.stdout.write(json.dumps(resumen, sort_keys=True))
            if resumen['errores']:
                raise CommandError('Simulacion documental incompleta.')

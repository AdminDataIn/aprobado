"""Install the cutover fence and its dependencies as one PostgreSQL commit."""
from django.core.management import BaseCommand, CommandError, call_command
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor


TARGET = ('gestion_creditos', '0056_contencion_financiera_breb')
EXPECTED = ('0054_cierre_administrativo_breb', '0055_guarda_breb_entre_canales', TARGET[1])


class Command(BaseCommand):
    help = 'Verifica el corte 0053 -> 0056. Sin --aplicar no ejecuta DDL.'

    def add_arguments(self, parser):
        parser.add_argument('--aplicar', action='store_true')

    def handle(self, *args, **options):
        if connection.vendor != 'postgresql':
            raise CommandError('Requiere PostgreSQL.')
        with transaction.atomic(durable=True):
            with connection.cursor() as cur:
                cur.execute("SET LOCAL lock_timeout = '3s'")
                cur.execute('SELECT pg_try_advisory_xact_lock(46117, 1)')
                if not cur.fetchone()[0]:
                    raise CommandError('Otra ventana o escritura activa.')
                plan = MigrationExecutor(connection).migration_plan([TARGET])
                if [(m.app_label, m.name, reverse) for m, reverse in plan] != [
                    ('gestion_creditos', name, False) for name in EXPECTED
                ]:
                    raise CommandError('La base no esta en 0053 o hay dependencias inesperadas.')
                if options['aplicar']:
                    call_command('migrate', *TARGET, interactive=False, verbosity=0)
                    cur.execute("SELECT count(*) FROM pg_trigger WHERE tgfoid = "
                                "'breb_barrera_fila_v1()'::regprocedure AND tgenabled = 'O'")
                    if cur.fetchone()[0] != 14:
                        raise CommandError('Instalacion incompleta. Se revierte toda la transaccion.')
        self.stdout.write('0054/0055/0056: ' + ('instaladas' if options['aplicar'] else 'plan verificado'))

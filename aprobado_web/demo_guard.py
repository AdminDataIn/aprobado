"""Admission for legacy fixture writers. No CLI switch can opt a live database in."""
from django.conf import settings
from django.core.management.base import CommandError
from django.db import connection


def require_fixture_storage():
    from django.test.utils import _TestState
    name = str(connection.settings_dict['NAME'])
    testing = hasattr(_TestState, 'saved_data')
    if testing and connection.vendor == 'sqlite' and (
        name == ':memory:' or (name.startswith('file:memorydb_') and 'mode=memory' in name)
    ):
        return
    if connection.vendor == 'postgresql' and (
        (testing and name.startswith('test_')) or
        (getattr(settings, 'COMMERCIAL_DEMO', False) is True and name == 'aprobado_demo')
    ):
        with connection.cursor() as cursor:
            cursor.execute('SELECT current_database()')
            if cursor.fetchone()[0] == name:
                return
    raise CommandError('Operación exclusiva de ensayo; no se realizaron cambios.')

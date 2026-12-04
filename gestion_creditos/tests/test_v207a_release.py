from unittest import skipUnless
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import SimpleTestCase, TransactionTestCase
from django.urls import Resolver404, resolve
from django.core.management import get_commands
from pathlib import Path

class ReleaseTopology(SimpleTestCase):
    def test_classic_remains(self):
        self.assertEqual(resolve('/gestion/').namespace, 'gestion')

    def test_nolabs(self):
        self.assertFalse((Path(settings.BASE_DIR)/'deploy/staging').exists())
        for path in ('/gestion/v2-lab/', '/gestion/v2/recorridos/prestadores/'):
            with self.assertRaises(Resolver404):
                resolve(path)
        for path in ('/gestion/v2/originacion/libranza/1/accion/desembolsar/',
                     '/gestion/v2/originacion/prestadores/1/decision/', '/gestion/v2/tesoreria/breb/1/decidir/'):
            if settings.ADMIN_CONSOLA_V2 and settings.ADMIN_CONSOLA_V2_OPERACIONES:
                self.assertEqual(resolve(path).namespace,'gestion')
                continue
            with self.assertRaises(Resolver404):
                resolve(path)
        self.assertFalse({'commercial_seed','commercial_access'} & get_commands().keys())

    def test_opt_in_and_api_together(self):
        for path in ('/gestion/v2/', '/gestion/api/v1/indicadores/'):
            if settings.ADMIN_CONSOLA_V2:
                self.assertEqual(resolve(path).namespace,'gestion')
            else:
                with self.assertRaises(Resolver404):
                    resolve(path)

    def test_assets(self):
        for name in ('console.js','skin.css','design.css','icons.svg','jakarta.woff2','LICENCIAS.txt'):
            self.assertTrue(finders.find('consola_v2/r1/assets/'+name), name)

@skipUnless(settings.ADMIN_CONSOLA_V2, 'Run with opt-in')
class ReadOnlyConsole(TransactionTestCase):
    def setUp(self):
        self.staff=get_user_model().objects.create_superuser('v207a-revisor')
        self.client.force_login(self.staff)

    def test_sections(self):
        for suffix in ('','catalogo/','cartera/','empresas/','originacion/','tesoreria/',
                       'tesoreria/breb/','reportes/gerenciales/','reportes/centrales/'):
            with self.subTest(path=suffix):
                r=self.client.get('/gestion/v2/'+suffix,secure=True)
                self.assertEqual(r.status_code,200)
                self.assertNotContains(r,'/gestion/v2-lab/')
                self.assertNotContains(r,'Recorridos comerciales')

    def test_no_writers(self):
        suffixes = ['','originacion/','reportes/financieros/']
        if not settings.ADMIN_CONSOLA_V2_OPERACIONES:
            suffixes += ['tesoreria/individual/1/','tesoreria/actas/1/']
        for suffix in suffixes:
            self.assertEqual(self.client.post('/gestion/v2/'+suffix,secure=True).status_code,405)

    def test_access(self):
        self.client.logout()
        self.assertEqual(self.client.get('/gestion/v2/',secure=True).status_code,302)
        user=get_user_model().objects.create_user('sin-permiso', is_staff=True)
        self.client.force_login(user)
        self.assertEqual(self.client.get('/gestion/v2/',secure=True).status_code,403)

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from gestion_creditos.models import InvestorAccount


class PortalesFinancierosTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="inversor-sintetico")
        self.client.force_login(self.user)

    def pagina(self):
        r = self.client.get(reverse('inversionista:dashboard'))
        self.assertEqual(r.status_code, 200)
        return r.content.decode()

    def test_sin_cuenta(self):
        html = self.pagina()
        self.assertFalse("INV-000241" in html)
        self.assertIn("Sin cuenta de inversión", html)

    def test_sin_posiciones(self):
        InvestorAccount.objects.create(usuario=self.user)
        html = self.pagina()
        self.assertFalse("INV-000241" in html)
        self.assertIn("Sin posiciones registradas", html)
        self.assertNotIn('id="investChartValue"', html)

    @override_settings(COMMERCIAL_DEMO=True)
    def test_demo_explicita(self):
        html = self.pagina()
        self.assertIn("INV-000241", html)
        self.assertIn("datos demostrativos", html)

    def test_billetera_ventana_reciente(self):
        from django.template.loader import get_template
        for nombre in ('admin/billetera_dashboard.html', 'Billetera/admin_billetera_dashboard.html'):
            fuente = get_template(nombre).template.source
            self.assertNotIn('Movimientos Hoy', fuente)
            self.assertIn('Movimientos recientes (máx. 20)', fuente)

    def test_portafolio_marcado_no_se_considera_real(self):
        from django.core.management import call_command
        from io import StringIO
        self.user.email = 'ejemplo@example.invalid'
        self.user.save(update_fields=['email'])
        call_command('seed_investor_demo_portfolio', email=self.user.email, stdout=StringIO())
        html = self.pagina()
        self.assertIn('no disponible para consulta', html)
        self.assertNotIn('Cartera libranza corporativa norte', html)
        self.assertNotIn('id="investChartValue"', html)

    def test_comandos_denegados_antes_de_procesar_entradas(self):
        from importlib import import_module
        from unittest.mock import patch
        from django.core.management import CommandError
        with patch('django.test.utils._TestState', object()), self.settings(COMMERCIAL_DEMO=False):
            for modulo in ('gestion_creditos.management.commands.seed_investor_demo_portfolio',
                           'gestion_creditos.management.commands.preparar_prueba_adelanto_nomina',
                           'contractors.management.commands.configurar_politica_prestadores_demo',
                           'contractors.management.commands.configurar_politica_prestadores_demo_v2'):
                with self.subTest(command=modulo), self.assertRaisesMessage(CommandError, 'exclusiva de ensayo'):
                    import_module(modulo).Command().handle()

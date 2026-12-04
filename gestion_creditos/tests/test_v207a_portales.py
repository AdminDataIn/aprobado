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

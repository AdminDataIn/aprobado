import json
import os
from pathlib import Path
import subprocess
from unittest import skipUnless
from unittest.mock import patch

from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.urls import reverse

from gestion_creditos.models import CreditoLibranza, Empresa
from gestion_creditos.tests.test_reporte_sme import CierreSMEFixture, fecha
from gestion_creditos.views.reporte_sme import guardar


@skipUnless(os.environ.get('SME_PLAYWRIGHT_NODE'), 'Navegador local opcional')
class BandejaNavegador(CierreSMEFixture, StaticLiveServerTestCase):
    @patch('sme_operaciones.preparacion.fuentes', return_value=({}, {}))
    def test_recorrido_operador(self, _):
        self.preparar_usuarios()
        c = self.credito(fecha(10))
        CreditoLibranza.objects.create(credito=c,empresa=Empresa.objects.create(nombre='Empresa de ensayo'))
        fila = dict(credito_id_interno=c.pk,numero_obligacion_interno=c.numero_credito,producto='LIBRANZA',
                    categoria='AL_DIA',desembolso_acreditado=True,saldo_pendiente=750,dias_mora=0)
        cierre = guardar(dict(producto='LIBRANZA', corte='2026-10-31', filas=[fila], total={}),self.operador)
        self.client.force_login(self.operador)
        datos = dict(url=self.live_server_url+reverse('gestion:cartera_sme_detalle',args=[cierre.pk]),
                     sesion=settings.SESSION_COOKIE_NAME,cookie=self.client.cookies[settings.SESSION_COOKIE_NAME].value,
                     numero=c.numero_credito)
        r = subprocess.run([os.environ['SME_PLAYWRIGHT_NODE'],str(Path(__file__).with_name('bandeja.cjs'))],
                           input=json.dumps(datos),text=True,capture_output=True,timeout=75)
        self.assertEqual(r.returncode,0,r.stderr)

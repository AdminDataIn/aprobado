import json
import os
import subprocess
from pathlib import Path
from unittest import skipUnless

from django.conf import settings
from django.test import LiveServerTestCase, override_settings
from django.urls import reverse

from .test_tesoreria_cancelacion import TesoreriaFixture


@skipUnless(os.getenv('TESORERIA_BROWSER') == '1', 'Requiere Chromium local')
@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, ALLOWED_HOSTS=['localhost','testserver'])
class NavegacionTesoreria(TesoreriaFixture, LiveServerTestCase):
    reset_sequences = True

    def test_dashboard_empresa_detalle_cartera(self):
        self.client.force_login(self.actor)
        cookie = settings.SESSION_COOKIE_NAME
        datos = dict(origin=self.live_server_url, name=cookie, value=self.client.cookies[cookie].value,
                     dashboard=reverse('gestion:dashboard'), cartera=reverse('gestion:cartera_mora'),
                     detalle=reverse('gestion:credito_detalle',args=[self.credito.pk]),
                     empresa=reverse('gestion:tesoreria_agrupado',args=[self.empresa.pk]))
        subprocess.run(['node',str(Path(__file__).with_name('browser')/'test_agrupado.cjs')],
                       input=json.dumps(datos),text=True,check=True,timeout=90)

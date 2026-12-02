import os
import re
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from allauth.socialaccount.models import SocialAccount, SocialApp
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sites.models import Site
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core import mail
from django.test import Client, TestCase, override_settings
from unittest import skipUnless

from gestion_creditos.models import Empresa
from usuarios.models import PerfilPagador


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                   ACCOUNT_DEFAULT_HTTP_PROTOCOL='https')
class CicloAccesoTest(TestCase):
    host = 'contratistas.localhost'
    key = 'Clave-acceso-pruebas-28'
    request_options = {'secure': True, 'HTTP_HOST': host}

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('titular-prueba', 'persona@example.test', cls.key)
        app = SocialApp.objects.create(provider='google', name='QA local', client_id='qa-local', secret='qa-local')
        app.sites.add(Site.objects.get(pk=settings.SITE_ID))

    def setUp(self):
        from django.core.cache import cache
        cache.clear()

    def login(self, next_path='/mi-credito/'):
        return self.client.post('/accounts/login/', {'login':self.user.email,'password':self.key,
                                                     'next':next_path}, **self.request_options)

    def reset_url(self):
        response = self.client.post('/accounts/password/reset/', {'email':self.user.email}, **self.request_options)
        self.assertEqual(response.status_code, 302)
        links = re.findall(r'https?://[^\s<>]+', mail.outbox[-1].body)
        link, = [urlsplit(s) for s in links if '/password/reset/key/' in s]
        self.assertEqual((link.scheme,link.netloc), ('https',self.host))
        return link.path

    def test_reset_invalida_enlace_y_clave_anterior(self):
        link = self.reset_url()
        masked = self.client.get(link, **self.request_options)
        self.assertEqual(masked.status_code, 302)
        self.assertIn('set-password', masked.url)
        new = 'Clave-distinta-de-prueba-32'
        r = self.client.post(masked.url, {'password1':new,'password2':new}, **self.request_options)
        self.assertEqual(r.status_code, 302)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new))
        self.assertFalse(self.user.check_password(self.key))
        self.assertContains(Client().get(link, **self.request_options), 'El enlace ya no es valido')

    @override_settings(PASSWORD_RESET_TIMEOUT=60)
    def test_enlace_caducado_no_muestra_formulario(self):
        with patch('django.contrib.auth.tokens.PasswordResetTokenGenerator._now',
                   return_value=datetime.now()-timedelta(minutes=2)):
            link = self.reset_url()
        r = self.client.get(link, **self.request_options)
        self.assertContains(r, 'El enlace ya no es valido')
        self.assertNotContains(r, 'name="password1"')

    def test_restablecimiento_no_revela_si_existe_correo(self):
        urls = [self.client.post('/accounts/password/reset/', {'email':email}, **self.request_options).url
                for email in (self.user.email, 'desconocido@example.test')]
        self.assertEqual(urls[0], urls[1])

    def test_sesion_continua_en_destino_local_y_logout_la_invalida(self):
        self.assertEqual(self.login().url, '/mi-credito/')
        self.assertEqual(self.client.get('/mi-credito/', **self.request_options).status_code, 200)
        session = self.client.session.session_key
        self.client.post('/accounts/logout/', **self.request_options)
        from django.contrib.sessions.models import Session
        self.assertFalse(Session.objects.filter(session_key=session).exists())
        self.assertEqual(self.client.get('/mi-credito/', **self.request_options).status_code, 302)

    def test_login_descarta_destino_fuera_del_host(self):
        r = self.login('https://otro.invalid/salida/')
        self.assertEqual(r.status_code,302)
        self.assertFalse(urlsplit(r.url).netloc)
        self.assertNotIn('otro.invalid',r.url)

    def test_despacho_prestadores_no_envia_a_ruta_de_otro_producto(self):
        r = self.client.get('/auth/login/', {'next':'/libranza/solicitar/'}, **self.request_options)
        self.assertEqual(urlsplit(r.url).path, '/accounts/login/')
        self.assertEqual(parse_qs(urlsplit(r.url).query)['next'], ['/solicitar/'])
        r = self.login('https://aprobado.com.co/libranza/')
        self.assertFalse(urlsplit(r.url).netloc)

    def test_confirmacion_logout_no_cierra_por_get(self):
        self.login()
        r = self.client.get('/accounts/logout/', **self.request_options)
        self.assertContains(r,'Si, cerrar sesion')
        self.assertIn('_auth_user_id', self.client.session)

    def test_pagador_no_actua_como_titular(self):
        PerfilPagador.objects.create(usuario=self.user,empresa=Empresa.objects.create(nombre='Empresa QA AUTH'))
        self.client.force_login(self.user)
        for path in ('/solicitar/', '/mi-credito/', '/simular/'):
            with self.subTest(path=path):
                self.assertContains(self.client.get(path, **self.request_options), 'cuenta personal', status_code=403)

    @override_settings(SESSION_COOKIE_SECURE=True,CSRF_COOKIE_SECURE=True)
    def test_cookie_de_sesion_y_csrf_en_https(self):
        c=Client(enforce_csrf_checks=True)
        form=c.get('/accounts/login/', **self.request_options)
        csrf=form.cookies[settings.CSRF_COOKIE_NAME]
        self.assertTrue(csrf['secure'])
        self.assertFalse(csrf['domain'])
        d={'login':self.user.email,'password':self.key, 'next':'/mi-credito/'}
        self.assertEqual(c.post('/accounts/login/',d, **self.request_options).status_code,403)
        r=c.post('/accounts/login/',dict(d,csrfmiddlewaretoken=csrf.value),
                 HTTP_ORIGIN='https://'+self.host, **self.request_options)
        self.assertEqual(r.url,'/mi-credito/')
        session=r.cookies[settings.SESSION_COOKIE_NAME]
        self.assertTrue(session['secure'] and session['httponly'])
        self.assertEqual(session['samesite'],'Lax')
        self.assertFalse(session['domain'])

    def google(self, process, email, uid='uid-sintetico', verified=True):
        start = self.client.post('/accounts/google/login/',{'process':process,'next':'/mi-credito/'},
                                 **self.request_options)
        state=parse_qs(urlsplit(start.url).query)['state'][0]
        provider='allauth.socialaccount.providers.'
        with patch(provider+'oauth2.client.OAuth2Client.get_access_token', return_value={'access_token':'qa-local'}), \
             patch(provider+'google.views.GoogleOAuth2Adapter._fetch_user_info',
                   return_value={'sub':uid,'email':email,'email_verified':verified}):
            return self.client.get('/accounts/google/login/callback/',{'state':state,'code':'qa-local'},
                                   **self.request_options)

    def test_coincidencia_no_concede_sesion_ni_crea_vinculo(self):
        for verified in (False,True):
            with self.subTest(verified=verified):
                r=self.google('login',self.user.email,verified=verified)
                self.assertEqual(urlsplit(r.url).path,'/accounts/login/')
                self.assertNotIn('_auth_user_id',self.client.session)
                self.assertFalse(SocialAccount.objects.exists())
                self.assertContains(self.client.get(r.url,**self.request_options),'antes de vincular Google')

    def test_conexion_explicita_y_login_posterior_por_uid(self):
        redirect_login = self.google('login', self.user.email)
        connections = parse_qs(urlsplit(redirect_login.url).query)['next'][0]
        self.assertEqual(self.login(connections).url, connections)
        self.assertContains(self.client.get(connections, **self.request_options), 'process=connect')
        r=self.google('connect',self.user.email)
        self.assertEqual(r.status_code,302)
        self.assertEqual(SocialAccount.objects.get(uid='uid-sintetico').user_id,self.user.pk)
        self.client.post('/accounts/logout/',**self.request_options)
        self.google('login','actualizado@example.test')
        self.assertEqual(self.client.session.get('_auth_user_id'),str(self.user.pk))
        self.assertEqual(SocialAccount.objects.count(),1)

    def test_nuevo_titular_google_no_duplica_cuenta(self):
        self.google('login','nuevo@example.test')
        account=SocialAccount.objects.get(uid='uid-sintetico')
        self.assertNotEqual(account.user_id,self.user.pk)
        self.assertEqual(self.client.session.get('_auth_user_id'),str(account.user_id))

    def test_conexion_no_asigna_el_correo_de_otro_titular(self):
        self.login()
        other = get_user_model().objects.create_user('otro-auth', 'otro@example.test')
        self.google('connect', other.email)
        self.assertFalse(SocialAccount.objects.exists())
        self.assertEqual(self.client.session.get('_auth_user_id'), str(self.user.pk))


@skipUnless(os.environ.get('AUTH_BROWSER')=='1','Requiere navegador local')
@override_settings(CONTRACTORS_PORTAL_HOSTS=['localhost'],EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class NavegadorAccesoTest(StaticLiveServerTestCase):
    host='localhost'

    def test_recorrido_titular(self):
        user=get_user_model().objects.create_user('navegador','navegador@example.test','Clave-sintetica-browser-82')
        script=Path(__file__).parent/'browser'/'test_acceso_prestadores.cjs'
        subprocess.run(['node',str(script),self.live_server_url],check=True,timeout=80)
        user.refresh_from_db()
        self.assertIsNotNone(user.last_login)

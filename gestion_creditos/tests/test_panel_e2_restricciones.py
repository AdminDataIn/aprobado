from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from gestion_creditos.models import Empresa, RestriccionEmpresa


@override_settings(ADMIN_CONSOLA_V2=True, ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False)
class RestriccionesV2Tests(TestCase):
    def setUp(self):
        self.actor=get_user_model().objects.create_superuser('gestor-ensayo',password=None)
        self.client.force_login(self.actor)
        self.url=reverse('gestion:v2-restriccion-nueva')
        self.fields=dict(empresa=Empresa.objects.create(nombre='Laboratorio').pk,
                         producto='LIBRANZA',motivo_interno='Ensayo',mensaje_publico='Revisión',umbral_mora_dias=90)

    @override_settings(ADMIN_CONSOLA_V2_RESTRICCIONES=False,ADMIN_CONSOLA_V2_OPERACIONES=True)
    def test_finance_flag_is_not_authorization(self):
        self.assertEqual(self.client.post(self.url,self.fields).status_code,404)
        self.assertFalse(RestriccionEmpresa.objects.exists())

    @override_settings(ADMIN_CONSOLA_V2_RESTRICCIONES=True)
    def test_manual_lifecycle_and_audit(self):
        self.assertEqual(self.client.post(self.url,self.fields).status_code,302)
        obj=RestriccionEmpresa.objects.get()
        self.assertEqual(obj.creada_por,self.actor)
        lift=reverse('gestion:v2-restriccion-levantar',args=[obj.pk])
        self.assertEqual(self.client.post(lift,{'motivo':'Ensayo finalizado'}).status_code,302)
        obj.refresh_from_db()
        self.assertEqual(obj.levantada_por,self.actor)
        self.assertEqual(LogEntry.objects.filter(user=self.actor,content_type__model='restriccionempresa').count(),2)

    @override_settings(ADMIN_CONSOLA_V2_RESTRICCIONES=True)
    def test_permissions_and_csrf(self):
        client=Client(enforce_csrf_checks=True)
        client.force_login(self.actor)
        self.assertEqual(client.post(self.url,self.fields).status_code,403)
        self.client.force_login(get_user_model().objects.create_user('sin-permiso',is_staff=True))
        self.assertEqual(self.client.get(self.url).status_code,403)
        self.assertFalse(RestriccionEmpresa.objects.exists())

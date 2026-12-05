from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse
from gestion_creditos.models import AsesorComercial, Empresa, HistorialPago, DetalleContablePago
from usuarios.models import PerfilPagador
from .test_pagos_breb import PagoBREBBaseMixin


@override_settings(ADMIN_CONSOLA_V2=True,SECURE_SSL_REDIRECT=False,ALLOWED_HOSTS=['testserver'])
class PanelE3Tests(PagoBREBBaseMixin,TransactionTestCase):
    def setUp(self):
        self.actor=get_user_model().objects.create_superuser('revisor-e3',password=None)
        self.client.force_login(self.actor)
        self.empresa=Empresa.objects.create(nombre='Empresa sintética E3')

    def test_directorio_completo_antes_de_paginar(self):
        for i in range(12):
            self.empresa=Empresa.objects.create(nombre=f'Grupo de ensayo {i}')
            c,q=self._crear_credito(f'E3-{i}')
            p=HistorialPago.objects.create(credito=c,monto=i+1,referencia_pago=f'E3-{i}',estado='EXITOSO')
            DetalleContablePago.objects.create(credito=c,cuota=q,pago=p,monto_total_aplicado=i+1,capital_aplicado=i+1,capital_principal_aplicado=i+1)
        url='/gestion/v2/empresas/'
        first=self.client.get(url,{'filas':10})
        last=self.client.get(url,{'pe':2,'filas':10})
        sums=first.context['sumas']
        self.assertEqual(sums,last.context['sumas'])
        self.assertEqual((sums['empresas'],sums['creditos'],sums['abiertos'],sums['aplicado']),(12,12,12,78))
        self.assertEqual(self.client.get(url,{'q':'ensayo 11'}).context['sumas']['aplicado'],12)
        report=self.client.get('/gestion/v2/reportes/financieros/',{'informe':'recaudo'})
        self.assertEqual(report.context['totals'][0],sums['aplicado'])

    def test_componentes_y_residuo(self):
        c,q=self._crear_credito('E3-FLUJO')
        p=HistorialPago.objects.create(credito=c,monto=80,referencia_pago='E3-A',estado='EXITOSO')
        a=DetalleContablePago.objects.create(credito=c,cuota=q,pago=p,monto_total_aplicado=80,capital_aplicado=70,
            capital_principal_aplicado=60,interes_aplicado=10,comision_aplicada=8,iva_aplicado=2)
        def mes():
            r=self.client.get('/gestion/v2/')
            return next(iter(r.context['meses_recaudo'].values()))
        row=mes()
        self.assertEqual((row['values'],row['total'],row['residual'],row['partes']),([60,10,8,2],80,0,True))
        a.capital_principal_aplicado=55
        a.save(update_fields=['capital_principal_aplicado'])
        self.assertEqual((mes()['residual'],mes()['partes']),(5,False))

    def usuario(self, ejecutivo=False):
        u=get_user_model().objects.create_user('nominal-qa',password='clave-de-ensayo-anterior')
        if ejecutivo:
            AsesorComercial.objects.create(usuario=u,nombre='Ejecutivo QA',cedula='QA-E3')
        else:
            PerfilPagador.objects.create(usuario=u,empresa=self.empresa)
        return u,reverse('gestion:v2-cuenta-clave',args=[u.pk])

    def test_restablecer_pagador_revoca_sesion_y_audita(self):
        u,url=self.usuario()
        other=Client()
        other.force_login(u)
        new='a8Yj!ns76HJxQ3s75'
        with override_settings(ADMIN_CONSOLA_V2_CUENTAS=True,ADMIN_CONSOLA_V2_CUENTAS_NOMINALES={u.pk}):
            self.assertContains(self.client.get(url),'Restablecer')
            r=self.client.post(url,{'new_password1':new,'new_password2':new})
        self.assertEqual(r.status_code,302)
        u.refresh_from_db()
        self.assertTrue(u.check_password(new))
        self.assertFalse(other.get('/gestion/v2/').wsgi_request.user.is_authenticated)
        self.assertEqual(LogEntry.objects.filter(user=self.actor,object_id=str(u.pk)).count(),1)
        self.assertNotIn(new,LogEntry.objects.get().change_message)

    def test_ejecutivo_nominal_sin_elevacion(self):
        u,url=self.usuario(True)
        self.assertEqual(self.client.post(url).status_code,404)
        with override_settings(ADMIN_CONSOLA_V2_CUENTAS=True,ADMIN_CONSOLA_V2_CUENTAS_NOMINALES={u.pk}):
            self.assertEqual(self.client.get(url).status_code,200)
            self.assertEqual(self.client.post(url,{'new_password1':'x','new_password2':'y'}).status_code,200)
            self.assertFalse(LogEntry.objects.exists())
            u.is_staff=True
            u.save(update_fields=['is_staff'])
            self.assertEqual(self.client.post(url).status_code,403)
        with override_settings(ADMIN_CONSOLA_V2_CUENTAS=True,ADMIN_CONSOLA_V2_CUENTAS_NOMINALES=set()):
            self.assertEqual(self.client.post(url).status_code,403)

    def test_directorio_perfil_y_privacidad(self):
        u,url=self.usuario()
        path=reverse('gestion:v2-usuarios')
        self.assertContains(self.client.get(path,{'perfil':'pagador','cuenta':u.pk}),self.empresa.nombre)
        self.client.force_login(u)
        self.assertEqual(self.client.get(path).status_code,403)

    def test_suspension_y_reactivacion_nominal(self):
        from usuarios.models import SuspensionAcceso
        u,_=self.usuario()
        with override_settings(ADMIN_CONSOLA_V2_CUENTAS=True,ADMIN_CONSOLA_V2_CUENTAS_NOMINALES={u.pk}):
            url=lambda verb:reverse('gestion:v2-cuenta-'+verb,args=[u.pk])
            self.assertEqual(self.client.post(url('activar')).status_code,403)
            self.assertEqual(self.client.post(url('suspender')).status_code,302)
            u.refresh_from_db()
            self.assertFalse(u.is_active or u.has_usable_password())
            self.assertTrue(SuspensionAcceso.objects.filter(usuario=u).exists())
            from usuarios.pagador_activation_service import crear_token_pagador
            from usuarios.models import PagadorAccessToken
            _,token=crear_token_pagador(u.perfil_pagador,tipo=PagadorAccessToken.TipoToken.RESET_PASSWORD)
            pw={'new_password1':'Cu78;FaEDnn&42','new_password2':'Cu78;FaEDnn&42'}
            self.assertEqual(self.client.post(reverse('pagador:reset_password_confirm',args=[token]),pw).status_code,403)
            self.assertEqual(self.client.post(url('activar'),pw).status_code,302)
            u.refresh_from_db()
            self.assertTrue(u.is_active and u.check_password(pw['new_password1']))
            self.assertFalse(SuspensionAcceso.objects.filter(usuario=u).exists())
            self.assertEqual(LogEntry.objects.filter(user=self.actor,object_id=str(u.pk)).count(),2)

    def test_plan_reemplazado_exige_pago_y_version_persistida(self):
        from django.utils import timezone
        from gestion_creditos.models import ReestructuracionCredito
        from gestion_creditos.services.analitica_panel import capital_con_plan
        from gestion_creditos.services.indicadores_v1 import universo
        c,q=self._crear_credito('E3-REEST')
        q.saldo_capital_pendiente=0
        q.save(update_fields=['saldo_capital_pendiente'])
        c.capital_pendiente=100000
        c.save(update_fields=['capital_pendiente'])
        p=HistorialPago.objects.create(credito=c,monto=100000,estado='EXITOSO',referencia_pago='E3-EXT',
                                      fecha_aplicacion=timezone.now())
        DetalleContablePago.objects.create(credito=c,pago=p,monto_total_aplicado=100000,capital_aplicado=100000,capital_principal_aplicado=100000)
        plan={'cuotas':[dict(numero=q.numero_cuota,fecha_vencimiento=q.fecha_vencimiento.isoformat(),
                            capital=str(q.capital_a_pagar),interes=str(q.interes_a_pagar),cuota=str(q.valor_cuota),
                            saldo_pendiente=str(q.saldo_capital_pendiente))]}
        e=ReestructuracionCredito.objects.create(credito=c,pago_relacionado=p,tipo_abono='CAPITAL',
            monto_abonado=100000,plan_anterior={},plan_nuevo=plan,saldo_pendiente_anterior=220000,
            capital_pendiente_anterior=200000,plazo_restante_anterior=2,saldo_pendiente_nuevo=110000,
            capital_pendiente_nuevo=100000,plazo_restante_nuevo=1,ahorro_intereses=0)
        self.assertEqual(capital_con_plan(universo(),timezone.localdate())['valor'],100000)
        e.plan_nuevo={}
        e.save(update_fields=['plan_nuevo'])
        self.assertIsNone(capital_con_plan(universo(),timezone.localdate())['valor'])

    @override_settings(ADMIN_CONSOLA_V2_CUENTAS=True)
    def test_alta_no_concede_credenciales_ni_permisos(self):
        resp=self.client.post(reverse('gestion:v2-cuenta-alta'),{'username':'alta-qa','first_name':'Prueba',
            'email':'alta@example.invalid','is_staff':'1','is_superuser':'1','password':'ignorado'})
        self.assertEqual(resp.status_code,302)
        u=get_user_model().objects.get(username='alta-qa')
        self.assertFalse(u.is_active or u.is_staff or u.is_superuser or u.has_usable_password() or u.get_all_permissions())
        self.assertTrue(LogEntry.objects.filter(object_id=str(u.pk),action_flag=1,user=self.actor).exists())

    def test_permiso_solo_nominal_y_revocable(self):
        u,_=self.usuario()
        url=reverse('gestion:v2-cuenta-permisos',args=[u.pk])
        code='usuarios.view_perfilpagador'
        with override_settings(ADMIN_CONSOLA_V2_CUENTAS=True,ADMIN_CONSOLA_V2_CUENTAS_NOMINALES={u.pk},
                               ADMIN_CONSOLA_V2_DELEGACIONES={f'{u.pk}:{code}'}):
            self.assertEqual(self.client.post(url,{'permiso':'auth.change_user','decision':'otorgar'}).status_code,403)
            for action,n in [('otorgar',1),('otorgar',1),('retirar',0)]:
                self.assertEqual(self.client.post(url,{'permiso':code,'decision':action}).status_code,302)
                self.assertEqual(u.user_permissions.count(),n)
            self.assertEqual(LogEntry.objects.filter(user=self.actor,object_id=str(u.pk)).count(),2)

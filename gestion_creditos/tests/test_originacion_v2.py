"""Regression of the staging adapter against native PostgreSQL states and Core services."""
from django.contrib.auth.models import Permission
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse
from unittest import skipUnless
from django.conf import settings

from contractors.models import ContractorApplication as App
from gestion_creditos.models import Credito, HistorialEstado, OrigenCreditoPrestador
from gestion_creditos.views.originacion_v2 import STAGES, TABS
from .test_tesoreria_cancelacion import TesoreriaFixture


@skipUnless(settings.ADMIN_CONSOLA_V2 and settings.ADMIN_CONSOLA_V2_OPERACIONES,'Requiere rutas operativas V2')
@override_settings(ALLOWED_HOSTS=['testserver'],SECURE_SSL_REDIRECT=False)
class OriginacionTest(TesoreriaFixture,TransactionTestCase):
    reset_sequences=True

    def setUp(self):
        super().setUp()
        self.client.force_login(self.actor)
        self.app=App.objects.create(empresa=self.empresa,usuario=self.credito.usuario,
                                    estado='DOCUMENTOS_PENDIENTES',nombres='Dato reservado')
        self.home=reverse('gestion:v2o-list')
        self.lib=reverse('gestion:v2o-file',args=['libranza',self.credito.pk])
        self.pre=reverse('gestion:v2o-file',args=['prestadores',self.app.pk])
        self.disburse=reverse('gestion:v2o-decide',args=[self.credito.pk,'desembolsar'])

    def test_persona_del_expediente_en_resumen_y_solicitante(self):
        otra,_=self._crear_credito('OTRO-EXPEDIENTE')
        for tab in ('resumen','solicitante'):
            response=self.client.get(self.lib,{'tab':tab})
            self.assertContains(response,self.credito.nombre_cliente)
            self.assertContains(response,self.credito.detalle_libranza.correo_electronico)
            self.assertNotContains(response,otra.detalle_libranza.correo_electronico)
            self.assertNotContains(response,'Titular #')
        self.assertContains(self.client.get(self.pre,{'tab':'solicitante'}),self.app.nombre_completo)

    def test_persona_no_expone_contacto_sin_permiso_documental(self):
        from gestion_creditos.views.indicadores_v1 import PERMISOS
        u=self.credito.usuario
        u.is_staff=True
        u.save(update_fields=['is_staff'])
        for perm in PERMISOS:
            app,name=perm.split('.')
            u.user_permissions.add(Permission.objects.get(content_type__app_label=app,codename=name))
        self.client.force_login(u)
        for tab in ('resumen','solicitante'):
            response=self.client.get(self.lib,{'tab':tab})
            self.assertContains(response,self.credito.nombre_cliente)
            for secret in (self.credito.detalle_libranza.cedula,self.credito.detalle_libranza.correo_electronico):
                self.assertNotContains(response,secret)

    def test_stage_partition_and_drilldowns(self):
        r=self.client.get(self.home)
        self.assertEqual(r.status_code,200)
        self.assertEqual(sum(x[2] for x in r.context['stages']),r.context['page'].paginator.count)
        for key,label,n,path in r.context['stages']:
            with self.subTest(key=key):
                self.assertEqual(self.client.get(path).context['page'].paginator.count,n)
        self.assertContains(r,'Dato reservado')
        self.assertNotContains(r,self.credito.detalle_libranza.correo_electronico)
        for prod,enum,index in [('libranza',Credito.EstadoCredito,1),('prestadores',App.Estado,2)]:
            states=[s for stage in STAGES.values() for s in stage[index]]
            self.assertEqual(len(states),len(set(states)))
            self.assertFalse(set(enum.values)-set(states))

    def test_filter_product_company_ref_date_and_reset(self):
        r=self.client.get(self.home,{'producto':'prestadores','empresa':self.empresa.pk,'q':f'PS-{self.app.pk}',
            'estado':'DOCUMENTOS_PENDIENTES','desde':'2001-01-01','orden':'numero'})
        self.assertEqual(r.context['page'].paginator.count,1)
        detail=self.client.get(r.context['items'][0][-1])
        self.assertIn('estado=DOCUMENTOS_PENDIENTES',detail.context['back'])
        self.assertEqual(self.client.get(self.home,{'q':'otro-identificador'}).context['page'].paginator.count,0)

    def test_orden_universo_mixto(self):
        for i in range(12):
            App.objects.create(empresa=self.empresa,usuario=self._crear_credito(f'BAND-{i}')[0].usuario,
                               nombres=f'Muestra {i}',estado='BORRADOR')
        for key,index in [('estado',3),('-estado',3),('antigua',4),('reciente',4)]:
            rows=[]
            for number in (1,2,3):
                response=self.client.get(self.home,dict(orden=key,filas=10,pagina=number))
                self.assertContains(response,'aria-sort=')
                rows.extend(response.context['items'])
            self.assertEqual(len({row[-1] for row in rows}),26)
            values=[row[index] for row in rows]
            self.assertEqual(values,sorted(values,reverse=key in ('-estado','reciente')))

    def test_invalid_query_and_pagination(self):
        for q in ('?orden=sql','?pagina=1000000','?empresa=0','?desde=novalido','?q=a&q=b'):
            self.assertEqual(self.client.get(self.home+q).status_code,400)

    def test_no_double_count_of_originated_credit(self):
        OrigenCreditoPrestador.objects.create(gate_id=999,gate_version='fixture',clave_idempotencia='qa',credito=self.credito)
        self.assertEqual(self.client.get(self.lib).status_code,404)
        self.assertEqual(self.client.get(self.home,{'producto':'libranza'}).context['page'].paginator.count,0)

    def test_eight_sections_both_products_no_transitions(self):
        n=HistorialEstado.objects.count()
        for dest in (self.lib,self.pre):
            for tab in TABS:
                with self.subTest(tab=tab,dest=dest):
                    self.assertContains(self.client.get(dest,{'tab':tab}),TABS[tab])
        self.assertEqual(HistorialEstado.objects.count(),n)
        self.assertEqual(self.client.get(self.pre,{'tab':'aprobaciones'}).context.get('gate_form'),None)

    def test_documents_link_does_not_reveal_storage(self):
        d=self.credito.detalle_libranza
        d.certificado_bancario.save('sintetico.pdf',self._pdf())
        r=self.client.get(self.lib,{'tab':'documentos'})
        self.assertNotContains(r,d.certificado_bancario.name)
        path=next(x[2] for x in r.context['documents'] if x[0]=='Certificado bancario')
        self.assertTrue(path)
        self.assertEqual(self.client.get(path).status_code,200)
        self.client.logout()
        self.assertEqual(self.client.get(path).status_code,404)

    def test_holder_payer_non_staff_and_anonymous(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.lib).status_code,302)
        for u in (self.credito.usuario,self.pagador):
            self.client.force_login(u)
            self.assertEqual(self.client.get(self.pre).status_code,403)
            self.assertEqual(self.client.post(self.disburse).status_code,403)

    def test_gate_permissions_and_unavailable_evaluation(self):
        u=self.credito.usuario
        u.is_staff=True
        u.save(update_fields=['is_staff'])
        from gestion_creditos.views.indicadores_v1 import PERMISOS
        for perm in PERMISOS:
            u.user_permissions.add(Permission.objects.get(content_type__app_label=perm.split('.')[0],codename=perm.split('.')[1]))
        self.client.force_login(u)
        self.assertEqual(self.client.get(self.lib).status_code,200)
        self.assertEqual(self.client.get(self.pre).status_code,403)
        self.assertEqual(self.client.get(self.home,{'producto':'prestadores'}).status_code,400)

    def test_read_only_lab_and_csrf(self):
        strict=Client(enforce_csrf_checks=True)
        strict.force_login(self.actor)
        self.assertEqual(strict.post(self.disburse,{'confirmar':'si'}).status_code,403)
        with override_settings(ADMIN_CONSOLA_V2_OPERACIONES=False):
            self.assertEqual(self.client.post(self.disburse,{'confirmar':'si'}).status_code,404)
        self.assertEqual(self.client.get(self.disburse).status_code,405)

    def test_changed_offer_and_missing_evidence_do_not_disburse(self):
        Credito.objects.filter(pk=self.credito.pk).update(estado='PENDIENTE_TRANSFERENCIA')
        review=self.client.get(self.lib,{'tab':'desembolso'}).context['revision']
        self.assertEqual(self.client.post(self.disburse,{'confirmar':'si','revision':review}).status_code,409)
        Credito.objects.filter(pk=self.credito.pk).update(monto_aprobado=1)
        r=self.client.post(self.disburse,{'confirmar':'si','revision':review})
        self.assertContains(r,'Revisa nuevamente',status_code=409)
        self.credito.refresh_from_db()
        self.assertEqual(self.credito.estado,'PENDIENTE_TRANSFERENCIA')

    def test_self_and_incomplete_gate_blocked(self):
        Credito.objects.filter(pk=self.credito.pk).update(usuario=self.actor)
        self.assertEqual(self.client.post(self.disburse,{'confirmar':'si'}).status_code,403)
        path=reverse('gestion:v2o-internal',args=[self.app.pk])
        self.assertEqual(self.client.post(path,{'confirmar':'si','accion':'APROBAR'}).status_code,409)
        self.assertEqual(self.client.post(path,{'confirmar':'si','accion':'CERRAR'}).status_code,400)


@skipUnless(settings.ADMIN_CONSOLA_V2 and settings.ADMIN_CONSOLA_V2_OPERACIONES,'Requiere rutas operativas V2')
@override_settings(ALLOWED_HOSTS=['testserver'],SECURE_SSL_REDIRECT=False)
class OfertaSinteticaTest(TransactionTestCase):
    def test_decision_replay_and_originated_credit_single_row(self):
        from contractors.tests import test_aprobacion_interna_prestador as core
        from gestion_creditos.views.indicadores_v1 import PERMISOS
        with override_settings(DATACREDITO_AUTHORIZATION_TEXT_VERSION=core.VERSION_CONSENTIMIENTO_CENTRALES,
                DATACREDITO_AUTHORIZATION_TEXT=core.TEXTO_CONSENTIMIENTO_CENTRALES):
            fx=core.AprobacionInternaPrestadorTest('test_originacion_es_idempotente_y_crea_un_solo_par')
            self.addCleanup(fx.doCleanups)
            fx.setUp()
            gate=fx._crear_gate()
            for perm in PERMISOS:
                fx.analista.user_permissions.add(Permission.objects.get(content_type__app_label=perm.split('.')[0],codename=perm.split('.')[1]))
            self.client.force_login(fx.analista)
            file=reverse('gestion:v2o-file',args=['prestadores',fx.solicitud.pk])
            post=reverse('gestion:v2o-internal',args=[fx.solicitud.pk])
            r=self.client.get(file,{'tab':'aprobaciones'})
            self.assertIsNotNone(r.context['gate_form'])
            data={'accion':'APROBAR','confirmar':'si','revision':r.context['revision']}
            self.assertEqual(self.client.post(post,data).status_code,302)
            self.assertEqual(self.client.post(post,data).status_code,409)
            gate.refresh_from_db()
            self.assertEqual(gate.estado,'APROBADA_PARA_ORIGINAR')
            self.assertFalse(Credito.objects.exists())
            fx._aprobar_pagador(gate)
            orig=core.originar_credito_prestador_desde_gate(gate,actor=fx.analista)
            r=self.client.get(file,{'tab':'evaluacion'})
            self.assertContains(r,'Flujos futuros')
            r=self.client.get(reverse('gestion:v2o-list'))
            self.assertEqual(r.context['page'].paginator.count,1)
            self.assertIn(f'/creditos/{orig.credito.pk}/',self.client.get(file).context['financial'])

from decimal import Decimal as D
from unittest import skipUnless
from unittest.mock import patch

from django.conf import settings
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse
from gestion_creditos.models import DetalleContablePago, HistorialPago, PagoBREB
from gestion_creditos.services import breb_contencion, tesoreria_libranza as t
from gestion_creditos.credit_services import registrar_pago_credito
from gestion_creditos.views.tesoreria_v2 import route
from .test_tesoreria_cancelacion import TesoreriaFixture

@skipUnless(settings.ADMIN_CONSOLA_V2 and settings.ADMIN_CONSOLA_V2_OPERACIONES,'Requiere rutas operativas V2')
@override_settings(SECURE_SSL_REDIRECT=False,ALLOWED_HOSTS=['testserver','localhost'],
                   MANUAL_PAYMENT_AUTH_KEY='synthetic-only', BREB_OPERADOR_UNIVERSAL_ID='1')
class TreasuryV2Test(TesoreriaFixture,TransactionTestCase):
    reset_sequences=True

    def setUp(self):
        super().setUp()
        self.client.force_login(self.actor)
        self.url=route('pago',self.credito.pk)

    def review(self):
        r=self.client.post(self.url,{'monto':'15000','referencia_pago':'TEST-V205B','metodo_pago':'OFFLINE_MANUAL','paso':'revisar'})
        self.assertContains(r,'Confirmar abono ordinario')
        return r.context['token']

    def pay(self,token,**extra):
        return self.client.post(self.url,dict(paso='confirmar',revision=token,auth_key='synthetic-only',**extra))

    def test_summary_and_seven_sections_read_only(self):
        for view in ('resumen','individual','agrupado','breb','actas','cancelaciones','excedentes'):
            self.assertEqual(self.client.get(route(view)).status_code,200)
        self.assertFalse(HistorialPago.objects.exists())
        self.assertFalse(t.Acta.objects.exists())

    def test_seed_fence(self):
        token=self.review()
        with override_settings(ADMIN_CONSOLA_V2_OPERACIONES=False):
            self.assertEqual(self.pay(token).status_code,405)
            self.assertEqual(self.client.post(route('grupo',self.empresa.pk),{}).status_code,405)
        self.assertFalse(HistorialPago.objects.exists())

    def test_individual_signed_fields_and_classic_replay(self):
        token=self.review()
        self.assertFalse(HistorialPago.objects.exists())
        self.assertEqual(self.pay(token,monto='99000').status_code,302)
        p=HistorialPago.objects.get()
        self.assertEqual(p.monto,D('15000'))
        self.assertEqual(sum(p.detalles_contables.values_list('monto_total_aplicado',flat=True)),p.monto)
        self.assertEqual(self.pay(token).status_code,409)
        self.client.post(reverse('gestion:credito_agregar_pago',args=[self.credito.pk]),{
             'auth_key':'synthetic-only','monto':'15000','referencia_pago':'TEST-V205B','metodo_pago':'OFFLINE_MANUAL'})
        self.assertEqual(HistorialPago.objects.count(),1)

    def test_concurrent_classic_and_v2_one_posting(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import connections
        token = self.review()
        classic, modern = Client(), Client()
        for client in (classic,modern):
            client.force_login(self.actor)
        entries = [
            (classic,reverse('gestion:credito_agregar_pago',args=[self.credito.pk]),{
                'auth_key':'synthetic-only','monto':'15000','referencia_pago':'TEST-V205B','metodo_pago':'OFFLINE_MANUAL'}),
            (modern,self.url,{'paso':'confirmar','auth_key':'synthetic-only','revision':token})]
        barrier = Barrier(2,timeout=10)
        def submit(entry):
            try:
                barrier.wait()
                return entry[0].post(entry[1],entry[2]).status_code
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            classic_status, modern_status = list(pool.map(submit,entries))
        self.assertEqual(classic_status,302)
        self.assertIn(modern_status,(302,409))
        p=HistorialPago.objects.get()
        self.assertEqual((p.monto,sum(p.detalles_contables.values_list('monto_total_aplicado',flat=True))),(D('15000'),D('15000')))

    def test_extraordinary_capital_is_not_an_admin_operation(self):
        self.assertNotContains(self.client.get(self.url), 'proyectar_capital')
        for step in ('proyectar_capital', 'CAPITAL_REDUCIR_PLAZO'):
            self.assertEqual(self.client.post(self.url,{'paso':step,'capital':'15000'}).status_code,400)
        self.assertFalse(HistorialPago.objects.exists())

    def test_changed_future_installment_requires_new_review(self):
        token = self.review()
        self.futura.fecha_vencimiento = self.cuota.fecha_vencimiento
        self.futura.save(update_fields=['fecha_vencimiento'])
        self.assertEqual(self.pay(token).status_code,409)
        self.assertFalse(HistorialPago.objects.exists())
        self.assertFalse(DetalleContablePago.objects.exists())

    def test_review_and_errors(self):
        self.assertEqual(self.pay('incorrect').status_code,409)
        self.assertContains(self.client.post(self.url,{'paso':'revisar','monto':'-1'}),'errorlist')
        self.assertEqual(self.client.post(self.url,{'paso':'saldar'}).status_code,400)
        self.assertFalse(HistorialPago.objects.exists())

    def test_containment(self):
        token=self.review()
        breb_contencion.transicionar(actor=self.actor,contener=True,ticket='V205B-QA',motivo='Control simulado',revision=0)
        self.assertEqual(self.pay(token).status_code,409)
        self.assertFalse(HistorialPago.objects.exists())

    def test_payer_and_csrf(self):
        csrf=Client(enforce_csrf_checks=True);csrf.force_login(self.actor)
        self.assertEqual(csrf.post(self.url,{'paso':'confirmar'}).status_code,403)
        self.pagador.is_staff=True;self.pagador.save(update_fields=['is_staff'])
        self.client.force_login(self.pagador)
        for name in ('resumen','individual','agrupado','actas','breb'):
            self.assertEqual(self.client.get(route(name)).status_code,403)
        self.assertEqual(self.client.post(reverse('gestion:credito_agregar_pago',args=[self.credito.pk]),{}).status_code,403)
        self.client.force_login(self.revisor)
        self.assertEqual(self.client.get(route('cancelar',self.credito.pk)).status_code,403)

    def test_cancellation_stale_then_confirm_and_private_support(self):
        resp=self.client.post(route('cancelar',self.credito.pk),{'referencia':'B-CANC','fecha_valor':self.fecha,
                        'recibido':'220000','comprobante':self._pdf()})
        a=t.Acta.objects.get();self.assertEqual(resp.url,route('acta',a.pk))
        self.assertFalse(HistorialPago.objects.exists())
        self.assertContains(self.client.get(resp.url),'Intereses futuros excluidos')
        self.assertEqual(self.client.post(resp.url,{'revision':'otro'}).status_code,409)
        self.assertEqual(self.client.post(resp.url,{'revision':t.revision(a)}).status_code,302)
        self.client.post(reverse('gestion:tesoreria_acta',args=[a.pk]),{'revision':t.revision(a)})
        p=HistorialPago.objects.get()
        self.assertEqual((p.capital_abonado,p.intereses_pagados,p.monto),(200000,10000,210000))
        self.assertContains(self.client.get(resp.url),'asiento #')
        self.assertContains(self.client.get(route('excedentes')),'10.000,00')
        url=reverse('gestion:tesoreria_soporte',args=[a.pk]);self.assertEqual(self.client.get(url).status_code,200)
        self.client.force_login(self.revisor);self.assertEqual(self.client.get(url).status_code,403)

    def test_two_existing_one_distribution(self):
        c2,_=self._crear_credito('TEST-PREV-B')
        target,q=self._crear_credito('TEST-PARCIAL')
        def record(c,amt,ref,doc):
            return registrar_pago_credito(credito=c,monto=D(amt),referencia_pago=ref,metodo_pago='OFFLINE_MANUAL',
                origen_registro='REGISTRO_MANUAL_ADMIN',usuario=self.actor,empresa=self.empresa,comprobante=doc)[0]
        p1=record(self.credito,'45000','LAB-A',self._pdf())
        p2=record(c2,'40000','LAB-B',self._pdf(contenido=b'%PDF-test-other'))
        url=route('grupo',self.empresa.pk)
        data={'previo':p1.pk,'adicionales':[p2.pk],'referencia':'LAB-B','referencia_cotejada':'LAB-B',
              'fecha_valor':self.fecha,'recibido':'105000',f'cuota_{q.pk}':'20001'}
        self.assertContains(self.client.post(url,data),'supera')
        self.assertFalse(t.Acta.objects.exists())
        data[f'cuota_{q.pk}']='20000'
        r=self.client.post(url,data);a=t.Acta.objects.get()
        self.assertEqual(r.url,route('acta',a.pk));self.assertEqual(HistorialPago.objects.count(),2)
        review=self.client.get(r.url)
        self.assertEqual(review.context['distribution'],[(target.numero_credito,q.numero_cuota,a.seleccion['cuotas'][0][2])])
        self.assertEqual(self.client.post(r.url,{'revision':t.revision(a)}).status_code,302)
        a.refresh_from_db();self.assertEqual((len(a.pagos_generados),D(a.resumen['libre'])),(1,D(0)))
        self.assertEqual(HistorialPago.objects.count(),3)
        q.refresh_from_db();self.assertEqual(q.monto_pagado,D('20000'))

    def test_pending_report_read_only_retains_classic_handoff(self):
        report = self._reportar()
        with override_settings(ADMIN_CONSOLA_V2_OPERACIONES=False):
            response = self.client.get(route('reporte',report.pk))
            self.assertContains(response,reverse('gestion:pagos_breb'))
            self.assertNotContains(response,route('decidir',report.pk))

    def test_breb_report_approved_by_same_controller(self):
        p=self._reportar()
        pending = self.client.get(route('reporte',p.pk))
        self.assertContains(pending,'Referencia reportada')
        self.assertContains(pending,'Sin aplicación acreditada')
        values={'accion':'aprobar','importe_conciliado':str(p.valor_reportado),'referencia_conciliada':p.referencia_reportada,
                f'valor_detalle_{p.detalles.get().pk}':str(p.valor_reportado)}
        with patch('gestion_creditos.views.breb._notificar_breb_despues_commit'):
            self.assertEqual(self.client.post(route('decidir',p.pk),values).status_code,302)
            self.client.post(reverse('gestion:pago_breb_decidir',args=[p.pk]),values)
        p.refresh_from_db();self.assertEqual(p.estado,PagoBREB.Estado.APROBADO)
        self.assertEqual(HistorialPago.objects.count(),1)
        self.assertEqual(DetalleContablePago.objects.get().monto_total_aplicado,p.valor_reportado)
        detail = self.client.get(route('reporte',p.pk))
        self.assertContains(detail, f'Pago #{HistorialPago.objects.get().pk}')
        self.assertNotContains(detail, 'Sin aplicación acreditada')

    def test_repeated_evidence_recovers_existing_payment_without_write(self):
        original=registrar_pago_credito(credito=self.credito,monto=D('20000'),referencia_pago='PREVIO',
            metodo_pago='OFFLINE_MANUAL',origen_registro='REGISTRO_MANUAL_ADMIN',usuario=self.actor,
            empresa=self.empresa,comprobante=self._pdf())[0]
        c,q=self._crear_credito('TEST-RECUPERAR')
        r=self.client.post(route('grupo',self.empresa.pk),{'referencia':'Banco-otra','fecha_valor':self.fecha,
            'recibido':'30000','comprobante':self._pdf(),f'cuota_{q.pk}':'10000'})
        self.assertContains(r,route('grupo',self.empresa.pk)+f'?previo={original.pk}')
        self.assertFalse(t.Acta.objects.exists())
        self.assertEqual(HistorialPago.objects.count(),1)

    def test_conflict_resolution_does_not_apply(self):
        p=self._reportar()
        data=dict(credito=p.detalles.get().pk,ejecutor=self.revisor.pk,canal='ADMIN',metodo='TRANSFERENCIA_DIRECTA',
                  monto='50000',referencia_reporte=p.referencia_reportada,referencia='OTRA-SINTETICA',
                  evidencia='ACTA-QA',motivo='Dos movimientos acreditados en el laboratorio')
        self.assertEqual(self.client.post(route('resolver',p.pk),data).status_code,302)
        self.assertEqual(p.resoluciones_conflicto.count(),1)
        self.assertFalse(HistorialPago.objects.exists())

    def test_close_preexisting_entry(self):
        p=registrar_pago_credito(credito=self.credito,monto=D('50000'),referencia_pago='CIERRE-QA',
            metodo_pago='TRANSFERENCIA_DIRECTA',origen_registro='REGISTRO_MANUAL_ADMIN',usuario=self.actor,
            empresa=self.empresa)[0]
        report=self._reportar([{'credito_id':self.credito.pk,'valor_reportado':'50000'}],referencia_reportada='CIERRE-QA')
        detail=report.detalles.get();entry=p.detalles_contables.get()
        data={'accion':'cerrar_sin_aplicacion','referencia':'CIERRE-QA','importe':'50000','confirmado':'on',
              'evidencia':'EXTRACTO-QA','motivo':'Movimiento ya aplicado en la isla',f'asiento_{detail.pk}':entry.pk}
        self.client.post(route('decidir',report.pk),data)
        report.refresh_from_db()
        self.assertEqual(report.estado,'CERRADO_SIN_APLICACION')
        self.assertEqual(HistorialPago.objects.count(),1)
        self.assertEqual(detail.vinculo_cierre.asiento_id,entry.pk)
    def test_simultaneous_classic_and_v2_confirmations(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import connections
        a=self.preparar('220000.00')
        clients=[Client(),Client()]
        for client in clients:client.force_login(self.actor)
        barrier=Barrier(2,timeout=10)
        def confirm(args):
            client,url=args
            try:
                barrier.wait()
                return client.post(url,{'revision':t.revision(a)}).status_code
            finally:
                connections.close_all()
        urls=[route('acta',a.pk),reverse('gestion:tesoreria_acta',args=[a.pk])]
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(confirm,zip(clients,urls))),[302,302])
        self.assertEqual(HistorialPago.objects.count(),1)
        self.assertEqual(sum(DetalleContablePago.objects.values_list('monto_total_aplicado',flat=True)),210000)

    def test_intervening_payment_requires_fresh_review(self):
        token=self.review()
        registrar_pago_credito(credito=self.credito,monto=D('5000'),referencia_pago='INTERMEDIO-QA',
            metodo_pago='OFFLINE_MANUAL',origen_registro='REGISTRO_MANUAL_ADMIN',usuario=self.actor,empresa=self.empresa)
        self.assertContains(self.pay(token),'Cambió la obligación',status_code=409)
        self.assertEqual(list(HistorialPago.objects.values_list('monto',flat=True)),[D('5000')])

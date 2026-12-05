from decimal import Decimal
from io import BytesIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection
from django.test import Client, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from openpyxl import load_workbook

from gestion_creditos.models import Empresa, HistorialPago, DetalleContablePago
from gestion_creditos.views.indicadores_v1 import PERMISOS
from .test_pagos_breb import PagoBREBBaseMixin


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=['testserver'],
                   PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ConsoleRefinementTests(PagoBREBBaseMixin,TransactionTestCase):
    ledger='/gestion/v2/cartera/'
    report='/gestion/v2/reportes/financieros/'

    def setUp(self):
        self.actor=get_user_model().objects.create_superuser('review',password=None)
        self.client.force_login(self.actor)
        self.empresa=Empresa.objects.create(nombre='Empresa de ensayo')
        for n in range(12):
            c,q=self._crear_credito(f'LAB-{n:04d}')
            p=HistorialPago.objects.create(credito=c,referencia_pago=f'QA-{n}',monto=n+1,estado='EXITOSO')
            DetalleContablePago.objects.create(pago=p,credito=c,cuota=q,monto_total_aplicado=n+1,
                                               capital_principal_aplicado=n+1,capital_aplicado=n+1)
        self.doc=c.cliente_documento
        self.number=c.numero_credito

    def test_totals_and_export_not_page_or_mixed_units(self):
        for key,i in [('recaudo',1),('asientos',4)]:
            res=self.client.get(self.report,{'informe':key,'orden':f'-{i}'})
            self.assertEqual(res.context['totals'][0],Decimal(78))
            self.assertEqual(len(res.context['rows']),10)
            self.assertEqual(res.context['rows'][0][0][i],12)
            wb=load_workbook(BytesIO(self.client.get(res.context['export']).content),read_only=True)
            self.assertEqual(sum(r[i] for r in list(wb.active.values)[1:]),78)
        self.assertNotContains(self.client.get(self.report),'Total del informe filtrado')

    def test_private_search_is_session_bound(self):
        url=self.client.post(self.ledger+'buscar/',{'termino':self.doc}).url
        self.assertNotIn(self.doc,url)
        res=self.client.get(url)
        self.assertEqual(res.context['total'],1)
        self.assertEqual(res.context['rows'][0]['numero_credito'],self.number)
        other=Client()
        other.force_login(self.actor)
        self.assertEqual(other.get(url).status_code,400)

    def test_restricted_reader_cannot_search_identification(self):
        actor=get_user_model().objects.create_user('lector',is_staff=True)
        for perm in PERMISOS:
            app,code=perm.split('.')
            actor.user_permissions.add(Permission.objects.get(content_type__app_label=app,codename=code))
        self.client.force_login(actor)
        res=self.client.get(self.ledger)
        self.assertFalse(any(r['doc_number'] for r in res.context['rows']))
        url=self.client.post(self.ledger+'buscar/',{'termino':self.doc}).url
        self.assertEqual(self.client.get(url).context['total'],0)

    def test_sort_range_and_query_growth(self):
        counts=[]
        for size in (10,100):
            with CaptureQueriesContext(connection) as queries:
                res=self.client.get(self.ledger,{'orden_c':'-numero','filas':size})
            counts.append(len(queries))
            self.assertEqual(res.context['rows'][0]['numero_credito'],self.number)
            self.assertEqual(res.context['total'],12)
        self.assertLessEqual(counts[1],counts[0]+1)
        res=self.client.get(self.ledger,{'filas':10,'pc':2})
        self.assertEqual(res.context['pager']['start'],11)
        self.assertEqual(self.client.get(self.ledger,{'filas':101}).status_code,400)

    def test_credit_filter_total_matches_only_that_loan(self):
        last=HistorialPago.objects.get(referencia_pago='QA-11')
        res=self.client.get(self.report,{'informe':'recaudo','credito':last.credito_id})
        self.assertEqual(res.context['totals'][0],12)
        wb=load_workbook(BytesIO(self.client.get(res.context['export']).content),read_only=True)
        self.assertEqual(list(wb.active.values)[1][1],12)

    def test_name_company_and_credit_search(self):
        for term,count in [('CLIENTE 0011',1),('Empresa de ensayo',12),(self.number,1)]:
            r=self.client.post(self.ledger+'buscar/',{'termino':term},follow=True)
            self.assertEqual(r.context['total'],count)
        self.assertEqual(Client(enforce_csrf_checks=True).post(self.ledger+'buscar/',{'termino':'LAB'}).status_code,403)

    def test_dossier_uses_real_schedule_and_event_universe(self):
        r=self.client.get(self.client.get(self.ledger).context['rows'][0]['url'])
        self.assertEqual(r.context['schedule']['pending'],1)
        self.assertEqual(r.context['schedule']['total'],1)
        self.assertContains(r,r.context['holder'])

    def test_catalog_counts_and_unknowns(self):
        res=self.client.get('/gestion/v2/catalogo/')
        self.assertEqual(sum(n for _,n in res.context['distribution']),17)
        self.assertContains(res,'No acredita conciliación')

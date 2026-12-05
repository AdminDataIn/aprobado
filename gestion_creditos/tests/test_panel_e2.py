from datetime import date
from decimal import Decimal
from io import BytesIO

from django.contrib.auth import get_user_model
from django.test import TransactionTestCase, override_settings
from openpyxl import load_workbook

from gestion_creditos.models import AsesorComercial, Empresa, HistorialPago
from gestion_creditos.services.analitica_panel import calendario, capital_con_plan
from gestion_creditos.services.indicadores_v1 import universo
from django.utils import timezone
from .test_pagos_breb import PagoBREBBaseMixin


@override_settings(ADMIN_CONSOLA_V2=True, ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False,
                   PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class PanelE2Tests(PagoBREBBaseMixin, TransactionTestCase):
    home='/gestion/v2/'

    def setUp(self):
        self.empresa=Empresa.objects.create(nombre='Ensayo de cartera',departamento='Meta',municipio='Villavicencio')
        self.actor=get_user_model().objects.create_superuser('auditor-local',password=None)
        self.client.force_login(self.actor)

    def test_missing_month_is_not_zero(self):
        rows=calendario({'2026-10':(Decimal('0'),2),'2026-12':(Decimal('6'),1)},None,date(2026,12,4))
        self.assertEqual(rows[0][1],0)
        self.assertEqual(rows[1],('2026-11',None,None))

    def test_capital_excludes_unreconciled_and_preserves_plan(self):
        c,q=self._crear_credito('E2-ORIGINAL')
        self._crear_credito('E2-INCOMPLETO')
        q.pk=None
        q.numero_cuota=2
        q.saldo_capital_pendiente=0
        q.save(force_insert=True)
        self.assertEqual(capital_con_plan(universo(),timezone.localdate()),dict(valor=Decimal('200000'),incluidos=1,excluidos=1,universo=2))
        self.assertFalse(HistorialPago.objects.filter(credito=c).exists())

    def test_historical_stock_is_not_current_stock(self):
        response=self.client.get(self.home,{'grafica':'estados','corte':'2025-01-01','capital':'1'})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.context['analysis_series']['rows'],[])
        self.assertNotIn('capital_plan',response.context)

    def test_export_matches_classic(self):
        self._crear_credito('E2-DETALLE')
        path=self.home+'cartera/obligaciones/'
        res=self.client.get(path)
        self.assertEqual(res.status_code,200)
        from django.urls import reverse
        old=self.client.get(reverse('gestion:obligaciones_pendientes'))
        self.assertEqual(res.context['obligaciones'],old.context['obligaciones'])
        wb=load_workbook(BytesIO(self.client.get(path,{'exportar':'xlsx'}).content),read_only=True)
        self.assertEqual(list(wb.active.values)[1][0],res.context['obligaciones'][0]['numero_credito'])

    def test_ejecutivo_company_and_export_are_same_universe(self):
        asesor=AsesorComercial.objects.create(nombre='Ejecutivo de ensayo',cedula='QA-E2')
        self.empresa.asesor_comercial=asesor
        self.empresa.save(update_fields=['asesor_comercial'])
        self._crear_credito('E2-A')
        self._crear_credito('E2-B')
        path=self.home+'cartera/obligaciones/'
        params={'vista':'ejecutivo','asesor':asesor.pk}
        r=self.client.get(path,params)
        row=r.context['ejecutivos_obligaciones'][0]
        self.assertEqual((row['grupos'],row['creditos']),(1,2))
        company=self.client.get(path,{**params,'vista':'empresa'}).context['empresas_obligaciones'][0]
        self.assertEqual(row['total_pendiente'],company['total_pendiente'])
        wb=load_workbook(BytesIO(self.client.get(path,{**params,'exportar':'xlsx'}).content),read_only=True)
        self.assertEqual(list(wb.active.values)[1][-1],row['total_pendiente'])

    def test_chart_does_not_reserve_canvas_for_zero_or_missing_balances(self):
        url=self.home+'reportes/gerenciales/'
        r=self.client.get(url,{'informe':'empresas'})
        self.assertNotContains(r,'id="composition"')
        c,q=self._crear_credito('E2-SALDO-CERO')
        c.saldo_pendiente=0
        c.save(update_fields=['saldo_pendiente'])
        r=self.client.get(url,{'informe':'empresas'})
        self.assertContains(r,'Todos los saldos representados son cero.')
        self.assertNotContains(r,'id="composition"')
        self.assertEqual(r.context['table'].rows[0][3],0)

    def test_territory_and_file(self):
        self._crear_credito('E2-MAPA')
        r=self.client.get(self.home+'reportes/gerenciales/',{'informe':'geografia'})
        self.assertEqual(r.context['table'].locations[0]['municipio'],'Villavicencio')
        self.assertContains(r,'geo-points')
        c=universo().get()
        r=self.client.get(f'{self.home}empresas/{self.empresa.pk}/creditos/{c.pk}/')
        self.assertContains(r,f'originacion/libranza/{c.pk}/')

    def test_user_management_is_read_only(self):
        path=self.home+'administracion/usuarios/'
        before=get_user_model().objects.count()
        self.assertEqual(self.client.post(path,{'username':'inexistente'}).status_code,405)
        self.assertEqual(get_user_model().objects.count(),before)
        self.client.logout()
        self.assertEqual(self.client.get(path).status_code,302)

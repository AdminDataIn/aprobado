from datetime import datetime, timezone
from io import BytesIO
from urllib.parse import urlsplit, parse_qs
from django.contrib.auth import get_user_model
from django.test import TransactionTestCase, override_settings
from openpyxl import load_workbook
from gestion_creditos.models import Empresa, Credito, HistorialPago, DetalleContablePago
from .test_pagos_breb import PagoBREBBaseMixin


@override_settings(ADMIN_CONSOLA_V2=True, ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False)
class FiltrosE5(PagoBREBBaseMixin, TransactionTestCase):
    path='/gestion/v2/cartera/'

    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser('operador-e5'))
        self.empresa=Empresa.objects.create(nombre='Grupo sintético')
        self.a,_=self._crear_credito('E5-A')
        self.b,_=self._crear_credito('E5-B')
        for credit,state,minute in [(self.a,'PAGADO',59),(self.b,'ACTIVO',0)]:
            # 04:59 UTC still belongs to August in Bogota.
            hour=4 if minute else 5
            Credito.objects.filter(pk=credit.pk).update(estado=state,fecha_desembolso=datetime(2025,9,1,hour,minute,tzinfo=timezone.utc))

    def test_vigentes_todos_pagados(self):
        for args,expected in [({},['E5-B']),({'estado':'PAGADO'},['E5-A']),({'estado':'TODOS'},['E5-A','E5-B'])]:
            self.assertEqual([r['numero_credito'] for r in self.client.get(self.path,args).context['rows']],expected)

    def test_mes_grafica_modal_cartera_exportacion(self):
        resp=self.client.get('/gestion/v2/',{'grafica':'colocacion','desde':'2025-08-15','corte':'2025-09-01'})
        rows=resp.context['serie_detalle']
        self.assertEqual([r[2] for r in rows],[1,1])
        for row,ref in zip(rows,['E5-A','E5-B']):
            response=self.client.get(row[3])
            self.assertEqual([r['numero_credito'] for r in response.context['rows']],[ref])
            self.assertEqual(parse_qs(urlsplit(response.context['rows'][0]['url']).query)['col_desde'],parse_qs(urlsplit(row[3]).query)['col_desde'])
            book=load_workbook(BytesIO(self.client.get(response.context['export_url']).content),read_only=True)
            detail=list(book.active.values)[1:]
            self.assertEqual(len(detail),1)
            self.assertEqual((detail[0][0],detail[0][-1]),(ref,row[1]))

    def test_intervalos_invalidos_y_recaudo_sin_aplicaciones(self):
        for p in [{'col_hasta':'2025-02-30'},{'col_desde':'2025-10-01','col_hasta':'2025-09-30'},{'observado':'2025-08-01'}]:
            self.assertEqual(self.client.get(self.path,p).status_code,400)
        r=self.client.get(self.path,{'estado':'TODOS','recaudo_hasta':'2025-12-31'})
        self.assertEqual(r.context['total'],0)

    def test_aplicaciones_conteo_sin_duplicar_y_stock_actual(self):
        for index,(hour,amount) in enumerate([(4,20),(4,30),(5,80)]):
            p=HistorialPago.objects.create(credito=self.b,monto=amount,estado='EXITOSO',referencia_pago=f'E5-{index}')
            DetalleContablePago.objects.create(credito=self.b,pago=p,monto_total_aplicado=amount,capital_aplicado=amount,
                capital_principal_aplicado=amount,fecha_aplicacion=datetime(2025,9,1,hour,30,tzinfo=timezone.utc))
        r=self.client.get(self.path,{'desde':'2025-08-31','recaudo_hasta':'2025-08-31','estado':'TODOS'})
        self.assertEqual(r.context['total'],1)
        self.assertEqual(r.context['rows'][0]['aplicado'],50)
        self.assertEqual(r.context['metrics']['recaudo_aplicado']['valor'],50)
        self.assertEqual(r.context['metrics']['cartera_cabecera']['valor'],self.b.saldo_pendiente)

    def test_exportacion_sin_permiso(self):
        self.client.force_login(self.a.usuario)
        self.assertEqual(self.client.get(self.path,{'exportar':'xlsx'}).status_code,403)

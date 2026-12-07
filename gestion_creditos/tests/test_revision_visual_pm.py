from datetime import timedelta
from io import BytesIO

from django.contrib.auth import get_user_model
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from openpyxl import load_workbook

from gestion_creditos.models import Credito, DetalleContablePago, Empresa, HistorialPago
from .test_pagos_breb import PagoBREBBaseMixin
from .test_tesoreria_cancelacion import TesoreriaFixture


@override_settings(ADMIN_CONSOLA_V2=True, ADMIN_CONSOLA_V2_OPERACIONES=True,
                   ADMIN_CONSOLA_V2_CUENTAS=False, ADMIN_CONSOLA_V2_RESTRICCIONES=False,
                   ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False)
class RevisionPM(PagoBREBBaseMixin, TransactionTestCase):
    def setUp(self):
        self.operator=get_user_model().objects.create_superuser('revision-pm')
        self.client.force_login(self.operator)
        self.empresa=Empresa.objects.create(nombre='Grupo de ensayo')
        self.c,self.q=self._crear_credito('VIS-PM-1001')
        self.report='/gestion/v2/reportes/'

    def test_seis_reportes_y_excel_mismo_credito(self):
        Credito.objects.filter(pk=self.c.pk).update(fecha_desembolso=timezone.now()-timedelta(days=1))
        payment=HistorialPago.objects.create(credito=self.c,monto=42,estado='EXITOSO',referencia_pago='VIS-TEST')
        DetalleContablePago.objects.create(credito=self.c,pago=payment,monto_total_aplicado=42,
            capital_aplicado=42,capital_principal_aplicado=42,fecha_aplicacion=timezone.now())
        for key in ('obligaciones','asientos','recaudo','colocacion','pagos','obligacion'):
            with self.subTest(informe=key):
                section='control' if key in ('pagos','obligacion') else 'financieros'
                response=self.client.get(self.report+section+'/',{'informe':key,'credito':self.c.pk})
                self.assertEqual(response.status_code,200)
                rows=response.context['display_rows']
                self.assertEqual(len(rows),1)
                original,_,party=rows[0]
                self.assertEqual(party,(self.c.numero_credito,self.c.nombre_cliente,self.empresa.nombre))
                self.assertContains(response,self.c.nombre_cliente)
                export=self.client.get(response.context['export'])
                self.assertEqual(export.status_code,200)
                data=list(load_workbook(BytesIO(export.content),read_only=True).active.values)
                self.assertEqual(len(data),2)
                record=dict(zip(*data))
                for label,value in zip(('Crédito','Titular','Empresa'),party):
                    self.assertEqual(record[label],value)
                if key!='recaudo':
                    self.assertEqual(record['ID crédito'],self.c.pk)
                for idx,value in enumerate(original):
                    if isinstance(value,int) or hasattr(value,'as_tuple'):
                        self.assertEqual(data[1][idx],value)
                self.assertNotIn(self.c.usuario.email,data[1])

    def test_sin_datos_no_usa_cuenta_como_nombre(self):
        from gestion_creditos.services.contexto_credito_v2 import identificados,contexto
        self.c.detalle_libranza.delete()
        self.assertEqual(contexto(identificados(Credito.objects.all()).get(pk=self.c.pk)),
                         (self.c.numero_credito,'Sin registro','Sin empresa'))

    def test_participacion_integra_y_fallback(self):
        url=self.report+'gerenciales/'
        for i in range(9):
            self._crear_credito(f'GRP-{i}',empresa=Empresa.objects.create(nombre=f'Grupo {i}'))
        chart=self.client.get(url,{'informe':'empresas'}).context['table'].chart
        share=chart['participacion']
        self.assertEqual(len(chart['labels']),8)
        self.assertEqual(len(share['labels']),9)
        self.assertEqual(sum(share['values']),share['total'])
        self.assertIn('2 grupos',share['labels'][-1])
        Credito.objects.filter(pk=self.c.pk).update(saldo_pendiente=-1)
        r=self.client.get(url,{'informe':'empresas'})
        self.assertNotIn('participacion',r.context['table'].chart)
        self.assertContains(r,'Sin composición porcentual')

    def test_reporte_agregado_sin_titular_ni_correo(self):
        r=self.client.get(self.report+'gerenciales/',{'informe':'empresas'})
        self.assertTrue(all(row[2] is None for row in r.context['display_rows']))
        data=list(load_workbook(BytesIO(self.client.get(r.context['export']).content),read_only=True).active.values)
        self.assertNotIn('Titular',data[0])
        self.assertNotIn(self.c.usuario.email,str(data))

    def test_busqueda_individual_privada(self):
        from django.urls import reverse
        r=self.client.post(reverse('gestion:v2c-buscar'),{'destino':'individual','termino':self.c.detalle_libranza.cedula})
        self.assertEqual(r.status_code,302)
        self.assertNotIn(self.c.detalle_libranza.cedula,r.url)
        found=self.client.get(r.url)
        self.assertContains(found,self.c.numero_credito)
        self.client.force_login(self.c.usuario)
        self.assertEqual(self.client.get(r.url).status_code,302)

    def test_distribucion_explicita_sin_aplicar(self):
        from django.http import QueryDict
        from gestion_creditos.views.tesoreria import AgrupadoForm
        other=Empresa.objects.create(nombre='Otra empresa')
        _,q2=self._crear_credito('OTRA-2002',empresa=other)
        for ids,amounts,valid in [([self.q.pk],{self.q.pk:'10.25'},True),
                                  ([q2.pk],{q2.pk:'10'},False),
                                  ([],{self.q.pk:'10'},False),
                                  ([self.q.pk],{},False)]:
            q=QueryDict(mutable=True)
            q.update({'seleccion_explicita':'1','fecha_valor':'2026-09-01','recibido':'50','referencia':'TEST-LOCAL'})
            q.setlist('incluir_cuota',list(map(str,ids)))
            for pk,amount in amounts.items():
                q['cuota_'+str(pk)]=amount
            form=AgrupadoForm(q,empresa=self.empresa)
            self.assertEqual(not bool(form.non_field_errors()),valid)
        self.assertFalse(HistorialPago.objects.exists())


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=['testserver'])
class RevisionCancelacion(TesoreriaFixture, TransactionTestCase):
    reset_sequences=True

    def review(self,received,state,confirm):
        from gestion_creditos.views.tesoreria_v2 import route
        self.client.force_login(self.actor)
        prepared=self.preparar(received)
        page=self.client.get(route('acta',prepared.pk))
        self.assertContains(page,state+' · recibido menos liquidación')
        self.assertEqual('Confirmar aplicación' in page.content.decode(),confirm)
        self.assertFalse(HistorialPago.objects.exists())

    def test_transferencia_insuficiente(self):
        self.review('209999.99','Insuficiente',False)

    def test_coincidencia_exacta(self):
        self.review('210000.00','Coincide',True)

    def test_excedente_no_se_imputa(self):
        self.review('210000.01','Excedente',True)

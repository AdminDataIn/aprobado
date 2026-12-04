from datetime import timedelta
from decimal import Decimal as D
from statistics import median
from time import perf_counter
from unittest import skipUnless
from unittest.mock import patch
from django.conf import settings

from django.db import connection
from django.test import TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from gestion_creditos.models import Credito, DetalleContablePago, Empresa, HistorialPago, ReestructuracionCredito
from gestion_creditos.services import tesoreria_libranza as treasury
from gestion_creditos.credit_services import registrar_pago_credito
from usuarios.models import PerfilPagador
from .test_tesoreria_cancelacion import TesoreriaFixture


@skipUnless(settings.ADMIN_CONSOLA_V2, 'Ejecutar con APROBADO_ADMIN_CONSOLA_V2=1')
@override_settings(ALLOWED_HOSTS=['localhost','testserver'], SECURE_SSL_REDIRECT=False,
                   LIBRANZA_AUTO_MARK_MORA_ENABLED=False)
class IndicadoresTest(TesoreriaFixture,TransactionTestCase):
    reset_sequences=True

    def setUp(self):
        super().setUp()
        self.client.force_login(self.actor)
        self.base=reverse('gestion:indicadores_resumen')
        self.cuota.fecha_vencimiento=self.fecha-timedelta(days=3)
        self.cuota.save(update_fields=['fecha_vencimiento'])

    def get(self, url=None, **params):
        r=self.client.get(url or self.base,params,secure=True, HTTP_HOST='localhost')
        self.assertEqual(r.status_code,200, r.content[:800])
        return r.json()

    def pago(self, monto='15000'):
        return registrar_pago_credito(credito=self.credito,monto=D(monto),referencia_pago='TEST-V202',
            metodo_pago='OFFLINE_MANUAL',origen_registro='REGISTRO_MANUAL_ADMIN',usuario=self.actor,
            comprobante=self._pdf(),empresa=self.empresa)[0]

    def detalle(self):
        return self.get(reverse('gestion:indicadores_credito',args=[self.empresa.pk,self.credito.pk]))['puente']

    def test_mora_no_equivale_a_exposicion(self):
        m=self.get()['indicadores']
        self.assertEqual(D(m['mora_contractual']['valor']),110000)
        self.assertEqual(D(m['mora_operativa']['valor']),0)
        self.assertEqual(m['antiguedad']['valor'],3)
        self.assertIsNone(m['principal_a_riesgo']['valor'])

    def test_recorrido_vertical_y_pago_parcial(self):
        p=self.pago()
        d=self.get()
        empresas=self.get(d['empresas'])['filas']
        creditos=self.get(empresas[0]['detalle'])['filas']
        detalle=self.get(creditos[0]['detalle'])
        cuotas=self.get(detalle['cuotas'])['filas']
        self.assertEqual(self.get(cuotas[0]['aplicaciones'])['filas'][0]['pago_id'],p.pk)
        self.assertEqual(D(detalle['puente']['saldo_cuotas']),205000)
        self.assertEqual(D(detalle['puente']['saldo_financiado_conciliado_con_plan']),195000)
        self.assertEqual(d['puente_registros']['igual']['pagos'],1)

    def test_sin_detalle_y_diferencia_componentes(self):
        p=self.pago()
        HistorialPago.objects.create(credito=self.credito,monto='17.21',estado='EXITOSO',referencia_pago='TEST-SD')
        DetalleContablePago.objects.filter(pago=p).update(iva_aplicado=D('0.11'))
        d=self.get()
        self.assertIsNone(d['puente_registros']['sin_detalle']['aplicado'])
        self.assertEqual(D(d['puente_registros']['sin_detalle']['brecha']),D('17.21'))
        self.assertEqual(D(d['indicadores']['descuadre_componentes']['valor']),D('-0.11'))

    def test_cabecera_difiere_plan(self):
        Credito.objects.filter(pk=self.credito.pk).update(saldo_pendiente=D('219999.75'))
        self.assertEqual(D(self.detalle()['plan_menos_cabecera']),D('0.25'))
        self.assertIsNone(self.detalle()['capital_insoluto_certificado'])

    def test_componentes_opuestos_no_certifican(self):
        # Dos asientos descompensados de signo contrario tampoco certifican el total.
        p=self.pago()
        primero=p.detalles_contables.get()
        primero.capital_principal_aplicado += D('.10')
        primero.save(update_fields=['capital_principal_aplicado'])
        DetalleContablePago.objects.create(pago=p,credito=self.credito,cuota=self.cuota,
            monto_total_aplicado=D('1.10'),capital_aplicado=D('1.10'),capital_principal_aplicado=D('1.00'))
        m=self.get()['indicadores']['descuadre_componentes']
        self.assertEqual((D(m['valor']),m['apuntes_sin_cuadre'],m['estado']),(0,2,'NO_CONCILIADO'))

    def test_periodos_separados(self):
        p=self.pago()
        ayer=self.fecha-timedelta(days=1)
        HistorialPago.objects.filter(pk=p.pk).update(fecha_pago=timezone.now()-timedelta(days=1))
        d=self.get(corte=str(ayer))
        self.assertIsNone(d['indicadores']['cartera_plan']['valor'])
        self.assertEqual(d['puente_registros']['sin_detalle']['pagos'],1)
        self.assertEqual(D(d['indicadores']['recaudo_aplicado']['valor']),0)
        actual=self.get(desde=str(self.fecha))['indicadores']
        self.assertEqual(D(actual['recaudo_aplicado']['valor']),15000)
        self.assertEqual(D(actual['recaudo_nominal']['valor']),0)

    def test_cancelacion_excluye_interes_futuro_y_excedente(self):
        self.cuota.fecha_vencimiento=self.fecha
        self.cuota.save(update_fields=['fecha_vencimiento'])
        a=self.aplicar(self.preparar('220000'))
        self.assertEqual(D(a.resumen['diferencia']),10000)
        self.assertEqual(D(self.get()['indicadores']['recaudo_aplicado']['valor']),210000)
        d=self.detalle()
        self.assertEqual(d['estado'],'PAGADO')
        self.assertEqual(d['plan']['extinguidas'],2)
        self.assertEqual(D(d['aplicaciones']['interes']),10000)

    def test_agrupado_no_suma_previo_dos_veces(self):
        p=self.pago()
        otro,q=self._crear_credito('AGRUPADO')
        a=treasury.preparar(actor=self.actor,tipo='AGRUPADO',empresa_id=self.empresa.pk,
            seleccion={'previo':p.pk,'cuotas':[[otro.pk,q.pk,'21000.00']]},referencia='TEST-GRP',fecha_valor=self.fecha,
            recibido=D('36003'),comprobante=self._pdf())
        self.aplicar(a)
        d=self.get()['indicadores']
        self.assertEqual(D(d['recaudo_aplicado']['valor']),36000)
        self.assertEqual(D(d['recaudo_nominal']['valor']),36000)

    def test_reestructuracion_no_acredita_origen(self):
        self.assertEqual(D(self.detalle()['saldo_financiado_conciliado_con_plan']),200000)
        ReestructuracionCredito.objects.create(credito=self.credito,monto_abonado=1,plan_anterior=[],plan_nuevo=[],
            saldo_pendiente_anterior=2,capital_pendiente_anterior=2,plazo_restante_anterior=1,
            saldo_pendiente_nuevo=1,capital_pendiente_nuevo=1,plazo_restante_nuevo=1,ahorro_intereses=0)
        self.assertEqual(self.detalle()['reestructuraciones'],1)
        self.assertIsNone(self.detalle()['saldo_financiado_conciliado_con_plan'])
        self.assertIsNone(self.detalle()['neto_girado'])

    def test_anulacion_no_forma_parte_de_cartera(self):
        # Pago ordinario anticipado sobre una cuota futura; nunca mora.
        self.cuota.fecha_vencimiento=self.fecha+timedelta(days=5)
        self.cuota.save(update_fields=['fecha_vencimiento'])
        self.pago()
        self.assertEqual(D(self.get()['indicadores']['mora_contractual']['valor']),0)
        Credito.objects.filter(pk=self.credito.pk).update(estado='ANULADO')
        self.assertEqual(self.get()['indicadores']['cartera_plan']['universo'],0)
        self.assertEqual(self.detalle()['estado'],'ANULADO')

    def test_propiedad_relacional(self):
        e=Empresa.objects.create(nombre='SINTETICA DOS')
        r=self.client.get(reverse('gestion:indicadores_credito',args=[e.pk,self.credito.pk]),secure=True)
        self.assertEqual(r.status_code,404)

    def test_permisos_pagador_incluso_superusuario(self):
        PerfilPagador.objects.create(usuario=self.actor,empresa=self.empresa)
        self.assertEqual(self.client.get(self.base,secure=True).status_code,403)

    def test_anonimo_y_staff_sin_permisos(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.base,secure=True).status_code,403)
        self.revisor.is_staff=True
        self.client.force_login(self.revisor)
        self.assertEqual(self.client.get(self.base,secure=True).status_code,403)

    def test_metodos_y_parametros(self):
        self.assertEqual(self.client.post(self.base,secure=True).status_code,405)
        for qs in ('?despues=-1','?corte=9999-01-01','?producto=INVALIDO','?producto=LIBRANZA&producto=LIBRANZA'):
            self.assertEqual(self.client.get(self.base+qs,secure=True).status_code,400)

    def test_plan_ausente_no_es_cero(self):
        self.credito.tabla_amortizacion.all().delete()
        m=self.get()['indicadores']['cartera_plan']
        self.assertEqual((m['valor'],m['estado'],m['con_fuente'],m['universo']),(None,'PARCIAL',0,1))

    def test_empresa_resumen_no_mezcla_productos(self):
        e=Empresa.objects.create(nombre='SIN MOVIMIENTOS SINTETICA')
        otro,q=self._crear_credito('OTRA',empresa=e)
        d=self.get(reverse('gestion:indicadores_resumen_empresa',args=[e.pk]))
        self.assertEqual(d['indicadores']['cartera_cabecera']['universo'],1)
        self.assertEqual(D(d['indicadores']['cartera_plan']['valor']),q.valor_cuota)

    def test_catalogo_y_lectura_sin_escrituras(self):
        with CaptureQueriesContext(connection) as cap:
            d=self.get()
        self.assertFalse(any(x['sql'].lstrip().upper().startswith(('INSERT','UPDATE','DELETE')) for x in cap))
        self.assertTrue(any('REPEATABLE READ READ ONLY' in x['sql'] for x in cap))
        self.assertEqual(set(self.get(d['catalogo'])['definiciones']),set(d['indicadores']))

    def test_paginacion_y_producto(self):
        e=Empresa.objects.create(nombre='EMPRESA DOS')
        self._crear_credito('DOS',empresa=e)
        with patch('gestion_creditos.views.indicadores_v1.TAM',1):
            primera=self.get(self.base+'empresas/',producto='LIBRANZA')
            segunda=self.get(primera['siguiente'])
            self.assertNotEqual(primera['filas'][0]['clave'],segunda['filas'][0]['clave'])
            self.assertIsNone(segunda['siguiente'])
        self.assertEqual(self.get(producto='PRESTADORES')['indicadores']['cartera_plan']['universo'],0)

    def test_carga_comparable(self):
        # Mismo conjunto y cliente en ambas rutas; no incluye red, TLS ni paint.
        from gestion_creditos.models import CuotaAmortizacion
        for i in range(4):
            e=Empresa.objects.create(nombre=f'EMPRESA CARGA {i}')
            for j in range(8):
                c,q=self._crear_credito(f'CARGA-{i}-{j}',empresa=e)
                for k in range(2,7):
                    CuotaAmortizacion.objects.create(credito=c,numero_cuota=k,fecha_vencimiento=self.fecha,
                        capital_a_pagar=100,interes_a_pagar=1,valor_cuota=101,saldo_capital_pendiente=0)
                p=HistorialPago.objects.create(credito=c,monto=10,estado='EXITOSO',referencia_pago=f'CARGA-{i}-{j}')
                DetalleContablePago.objects.create(credito=c,cuota=q,pago=p,monto_total_aplicado=10,capital_aplicado=10,
                    capital_principal_aplicado=10)
        for url in ('/gestion/',self.base):
            samples=[]
            for _ in range(4):
                timings=[]
                render=[]
                from django.http import JsonResponse
                from contextlib import ExitStack
                def timed(fn):
                    def call(*args,**kwargs):
                        t=perf_counter()
                        try:
                            return fn(*args,**kwargs)
                        finally:
                            render.append((perf_counter()-t)*1000)
                    return call
                def measure(execute,sql,params,many,context):
                    t=perf_counter()
                    try:
                        return execute(sql,params,many,context)
                    finally:
                        timings.append((perf_counter()-t)*1000)
                with ExitStack() as stack:
                    from django.template.backends.django import Template
                    stack.enter_context(connection.execute_wrapper(measure))
                    stack.enter_context(patch.object(Template,'render',timed(Template.render)))
                    stack.enter_context(patch.object(JsonResponse,'__init__',timed(JsonResponse.__init__)))
                    t=perf_counter()
                    r=self.client.get(url,secure=True,HTTP_HOST='localhost')
                    elapsed=(perf_counter()-t)*1000
                self.assertEqual(r.status_code,200)
                samples.append((elapsed,len(timings),sum(timings),len(r.content),sum(render)))
            print('BENCH',url,'median(total_ms,sql_count,sql_ms,bytes,render_ms)',[round(median(v),2) for v in zip(*samples[1:])])
            if url==self.base:
                self.assertLess(samples[-1][1],24)

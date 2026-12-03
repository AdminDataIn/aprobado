from decimal import Decimal as D
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.test import TransactionTestCase
from django.urls import reverse

from gestion_creditos import credit_services as core
from gestion_creditos.models import DetalleContablePago, Empresa, HistorialPago
from gestion_creditos.services import breb_contencion, tesoreria_libranza as t
from .test_tesoreria_cancelacion import TesoreriaFixture


class AgrupadoTest(TesoreriaFixture, TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        super().setUp()
        self.previo,_ = core.registrar_pago_credito(credito=self.credito,monto=D('45000'),
            referencia_pago='INTERNA-NOMINA',metodo_pago='OFFLINE_MANUAL',origen_registro='REGISTRO_MANUAL_ADMIN',
            usuario=self.actor,empresa=self.empresa,comprobante=self._pdf())
        self.items = [self._crear_credito(f'AGR-{i}') for i in range(4)]
        self.seleccion = {'previo':self.previo.pk,'cuotas':[[c.pk,q.pk,'110000.00'] for c,q in self.items]}

    def agrupar(self,**kwargs):
        params = dict(actor=self.actor,tipo='AGRUPADO',empresa_id=self.empresa.pk,seleccion=self.seleccion,
            referencia='FOLIO-BANCO',fecha_valor=self.fecha,recibido=D('485003.27'),comprobante=self._pdf())
        return t.preparar(**dict(params,**kwargs))

    def test_previo_y_cuatro_pendientes_sin_modificar_original(self):
        HistorialPago.objects.filter(pk=self.previo.pk).update(monto=D('45000.83'))
        p = HistorialPago.objects.filter(pk=self.previo.pk)
        antes = p.values().get()
        detalles = DetalleContablePago.objects.filter(pago=self.previo)
        original = list(detalles.values())
        a = self.aplicar(self.agrupar())
        self.assertEqual(a.pago_previo_id,self.previo.pk)
        self.assertEqual(len(a.pagos_generados),4)
        self.assertEqual(p.values().get(),antes)
        self.assertEqual(list(detalles.values()),original)
        self.assertEqual((a.resumen['diferencia'],a.resumen['libre'],a.resumen['residuo_previo']),
                         ('3.27','2.44','0.83'))
        self.aplicar(a)
        self.assertEqual(HistorialPago.objects.count(),5)
        for pago in HistorialPago.objects.filter(pk__in=a.pagos_generados):
            self.assertIsNone(pago.referencia_pago)
            self.assertEqual(pago.acta_tesoreria_id,a.pk)
            self.assertEqual(pago.identidad_breb_guard.referencia,'FOLIO-BANCO')
            self.assertEqual(pago.registrado_por_id,1)

    def test_concurrencia(self):
        self.carrera(self.agrupar())
        self.assertEqual(HistorialPago.objects.count(),5)

    def test_corregir_reparto_invalida_confirmacion_anterior(self):
        a = self.agrupar()
        anterior = t.revision(a)
        seleccion = dict(self.seleccion,cuotas=self.seleccion['cuotas'][:-1])
        revisada = self.agrupar(seleccion=seleccion)
        self.assertEqual(a.pk,revisada.pk)
        with self.assertRaises(ValidationError):
            t.aplicar(actor=self.actor,acta_id=a.pk,revision_confirmada=anterior)
        self.assertEqual(len(self.aplicar(revisada).pagos_generados),3)

    def test_fallo_tercera_distribucion_revierte_todo(self):
        a = self.agrupar()
        registrar = core.registrar_pago_credito
        def interrumpir(**kw):
            if kw['credito'].pk == self.items[2][0].pk:
                raise ValidationError('Fallo controlado de laboratorio.')
            return registrar(**kw)
        with patch.object(core,'registrar_pago_credito',side_effect=interrumpir), self.assertRaises(ValidationError):
            self.aplicar(a)
        a.refresh_from_db()
        self.assertIsNone(a.pago_previo_id)
        self.assertIsNone(a.aplicado_en)
        self.assertEqual(HistorialPago.objects.count(),1)
        self.assertEqual(DetalleContablePago.objects.count(),1)

    def test_misma_transferencia_por_canal_manual_sigue_bloqueada(self):
        self.aplicar(self.agrupar())
        c,q = self._crear_credito('OTRO-POSTERIOR')
        with self.assertRaises(ValidationError):
            core.registrar_pago_credito(credito=c,monto=D('20'),referencia_pago='FOLIO-BANCO',
                metodo_pago='OFFLINE_MANUAL',origen_registro='REGISTRO_MANUAL_ADMIN',usuario=self.actor,
                empresa=self.empresa)
        self.assertEqual(HistorialPago.objects.count(),5)

    def test_agrupado_sin_previo(self):
        seleccion = dict(self.seleccion,previo=None)
        a = self.aplicar(self.agrupar(seleccion=seleccion,comprobante=self._pdf(contenido=b'%PDF-nuevo')))
        self.assertIsNone(a.pago_previo_id)
        self.assertEqual(a.aplicaciones.count(),4)

    def test_importe_empresa_soporte_duplicados(self):
        otro,q = self._crear_credito('AJENO',empresa=Empresa.objects.create(nombre='Otra'))
        for extra in (dict(recibido=D('460000')),dict(comprobante=self._pdf(contenido=b'%PDF-distinto')),
                dict(seleccion={'previo':self.previo.pk,'cuotas':[[otro.pk,q.pk,'1.00']]})):
            with self.subTest(extra=list(extra)), self.assertRaises((ValidationError,PermissionDenied)):
                self.agrupar(**extra)
        self.agrupar()
        with self.assertRaises(ValidationError):
            self.agrupar(referencia='OTRA')
        self.assertEqual(HistorialPago.objects.count(),1)

    def test_ui_resumen_confirmacion_y_permiso(self):
        self.client.force_login(self.actor)
        url = reverse('gestion:tesoreria_agrupado',args=[self.empresa.pk])
        self.assertContains(self.client.get(url),'Registrar pago agrupado')
        data = {f'cuota_{q.pk}':'110000.00' for c,q in self.items}
        data.update(previo=self.previo.pk,referencia='BANCO-UI',fecha_valor=self.fecha.isoformat(),
                    recibido='485003.27',comprobante=self._pdf())
        respuesta = self.client.post(url,data,follow=True)
        self.assertContains(respuesta,'Confirmar aplicación')
        a = t.Acta.objects.get()
        self.assertEqual(HistorialPago.objects.count(),1)
        self.assertEqual(self.client.post(reverse('gestion:tesoreria_acta',args=[a.pk]),
                                          {'revision':t.revision(a)}).status_code,302)
        self.client.force_login(self.pagador)
        self.assertEqual(self.client.get(url).status_code,302)

    def test_contencion_y_triggers(self):
        a = self.agrupar()
        with self.settings(BREB_OPERADOR_UNIVERSAL_ID='1'):
            breb_contencion.transicionar(actor=self.actor,contener=True,ticket='TEST-20261202',
                                         motivo='Prueba sintetica de contencion',revision=0)
        with self.assertRaises(ValidationError):
            self.aplicar(a)
        self.assertEqual(HistorialPago.objects.count(),1)
        with connection.cursor() as c:
            c.execute("select count(*) from pg_trigger where tgname ~ '^breb_fence_[0-9]+$' and tgenabled='O'")
            self.assertEqual(c.fetchone()[0],14)

    def test_dos_previos_abono_parcial_y_recuperacion(self):
        from gestion_creditos.views.tesoreria import recuperacion_manual
        from django.test import override_settings
        segundo,_ = core.registrar_pago_credito(credito=self.items[0][0],monto=D('40000'),
            referencia_pago='BANCO-AGRUPADO',metodo_pago='OFFLINE_MANUAL',origen_registro='REGISTRO_MANUAL_ADMIN',
            usuario=self.actor,empresa=self.empresa,comprobante=self._pdf(contenido=b'%PDF-copia-recomprimida'))
        c,q = self.items[1]
        self.client.force_login(self.actor)
        with override_settings(MANUAL_PAYMENT_AUTH_KEY='solo-prueba'):
            resp = self.client.post(reverse('gestion:credito_agregar_pago',args=[c.pk]),
                    dict(auth_key='solo-prueba',monto='20000',comprobante=self._pdf()))
        url = reverse('gestion:tesoreria_agrupado',args=[self.empresa.pk])
        self.assertEqual(resp.url,f'{url}?previo={self.previo.pk}')
        self.assertIsNone(recuperacion_manual(self.pagador,c,'BANCO-AGRUPADO',None))
        data = dict(previo=self.previo.pk,adicionales=[segundo.pk],referencia='BANCO-AGRUPADO',
            fecha_valor=self.fecha.isoformat(),recibido='105000',**{f'cuota_{q.pk}':'20000'})
        self.assertContains(self.client.post(url,data),'Coteja la referencia')
        self.assertFalse(t.Acta.objects.exists())
        data['referencia_cotejada']='BANCO-AGRUPADO'
        self.assertContains(self.client.post(url,data,follow=True),'Confirmar aplicación')
        a=t.Acta.objects.get()
        self.assertEqual(HistorialPago.objects.count(),2)
        self.assertEqual(D(a.resumen['nominal']),85000)
        self.assertEqual(D(a.resumen['libre']),0)
        pagos=HistorialPago.objects.filter(pk__in=[self.previo.pk,segundo.pk]).order_by('pk')
        antes=list(pagos.values())
        self.carrera(a)
        self.assertEqual(antes,list(pagos.values()))
        self.assertEqual(HistorialPago.objects.count(),3)
        q.refresh_from_db()
        self.assertFalse(q.pagada)
        self.assertEqual(q.monto_pagado,20000)
        self.assertEqual(recuperacion_manual(self.actor,c,'BANCO-AGRUPADO',None),
                         reverse('gestion:tesoreria_acta',args=[a.pk]))
        a.refresh_from_db()
        with self.assertRaises(ValidationError):
            self.agrupar(seleccion={'previo':segundo.pk,'cuotas':[[c.pk,q.pk,'1.00']]},
                comprobante=self._pdf(contenido=b'%PDF-copia-recomprimida'),referencia='OTRO-INTENTO')

from datetime import date, datetime
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import skipUnless
from unittest.mock import patch
from zipfile import ZipFile

from django.test import TransactionTestCase
from django.urls import reverse
from openpyxl import load_workbook

from gestion_creditos.models import CierreCarteraSME
from gestion_creditos.services import sme_mensual as m
from gestion_creditos.services.facilidat_xlsx import REFERENCIA_FACILIDAT_SHA256
from gestion_creditos.tests.test_reporte_sme import CierreSMEFixture, fecha
from gestion_creditos.views.reporte_sme import guardar, serializar


class MensualTest(CierreSMEFixture, TransactionTestCase):
    def setUp(self):
        self.preparar_usuarios()
        self.client.force_login(self.operador)

    def test_intervalo_bogota(self):
        hoy=date(2027,1,4)
        self.assertEqual(m.periodo('2026-06',hoy),(date(2026,6,30),False))
        self.assertEqual(m.periodo('2027-01',hoy),(hoy,True))
        for invalido in ('2026-05','2027-02','2026-1','2026-13','../'):
            with self.assertRaises(ValueError):m.periodo(invalido,hoy)

    def test_descarga_y_permisos(self):
        url=reverse('gestion:sme_archivo',args=['2026-06'])
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code,302)
        self.client.force_login(self.otro_staff)
        self.assertEqual(self.client.get(url).status_code,403)
        self.client.force_login(self.operador)
        with self.settings(SME_ARCHIVO_PRIVADO=''):
            self.assertEqual(self.client.get(url).status_code,409)
        self.assertEqual(self.client.post(url).status_code,405)
        self.assertEqual(self.client.get(reverse('gestion:sme_archivo',args=['no-definido'])).status_code,404)

    def test_huella_falla_cerrada(self):
        with TemporaryDirectory() as d, self.settings(SME_ARCHIVO_PRIVADO=d):
            Path(d,'Recibo_archivos.json').write_text('{}')
            with self.assertRaises(m.CustodiaNoDisponible):m.archivado('2026-07')
        with self.settings(SME_PLANTILLA_PRIVADA=''):
            self.assertEqual(self.client.get(reverse('gestion:sme_archivo',args=['kit-nativo'])).status_code,409)

    def test_generar_con_core_y_descargar_mes_nuevo(self):
        c=self.credito(fecha(7))
        class Reloj(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026,12,2,12,tzinfo=tz)
        with patch('gestion_creditos.services.reporte_sme.datetime',Reloj), patch.object(m,'periodo',return_value=(date(2026,11,30),False)):
            res=self.client.post(reverse('gestion:sme_mes'),{'periodo':'2026-11'})
        self.assertEqual(res.status_code,302)
        cr=CierreCarteraSME.objects.get()
        self.assertEqual(cr.contenido['filas'][0]['credito_id_interno'],c.pk)
        file=self.client.get(reverse('gestion:cartera_sme_descarga',args=[cr.pk,'mensual']))
        self.assertEqual(file.status_code,200)
        wb=load_workbook(BytesIO(file.content),read_only=True)
        self.assertEqual(wb['Matriz SME'].max_column,36)
        self.assertIsNone(wb['Matriz SME']['S2'].value)
        self.assertIn('Pendientes',wb.sheetnames)
        wb.close()
        self.assertEqual(self.client.get(reverse('gestion:cartera_sme_descarga',args=[cr.pk,'facilidat-real'])).status_code,409)

    def test_mes_en_curso_no_se_certifica_como_final(self):
        self.credito(fecha(6))
        hoy=datetime.now(m.core.ZONA).date()
        datos=m.core.construir_cierre(hoy,'LIBRANZA',preliminar=True)
        self.assertTrue(datos['preliminar'])
        self.assertTrue(datos['instantanea'])
        with self.assertRaises(ValueError):
            m.core.construir_cierre(hoy,'LIBRANZA')

    def test_revision_aislada_hereda_y_no_reescribe(self):
        c=self.credito(fecha(7));otro=self.credito(fecha(8))
        base=m.enriquecer(m.core.construir_cierre(date(2026,10,31),'LIBRANZA'))
        base['periodo']='2026-10'
        base['filas'][0].update(categoria='NO_CONCILIADA',incidencia_financiera='ENSAYO_HISTORICO')
        cr=guardar(m.resumir(base),self.operador)
        before=cr.sha256
        url=reverse('gestion:sme_revision',args=[cr.pk])
        self.assertEqual(self.client.post(url,{'obligacion':otro.pk}).status_code,400)
        with patch('gestion_creditos.views.reporte_sme.construir_cierre',wraps=m.core.construir_cierre) as construir:
            self.assertEqual(self.client.post(url,{'obligacion':c.pk}).status_code,302)
            construir.assert_called_once_with(date(2026,10,31),'LIBRANZA',ids_revision=[c.pk])
        self.assertEqual(self.client.post(url,{'obligacion':c.pk}).status_code,302)
        self.assertEqual(CierreCarteraSME.objects.count(),2)
        rev=CierreCarteraSME.objects.exclude(pk=cr.pk).get()
        self.assertEqual(rev.contenido['revision_sme']['huella'],before)
        self.assertEqual(rev.contenido['filas'][1],cr.contenido['filas'][1])
        cr.refresh_from_db()
        self.assertEqual(sha256(serializar(cr.contenido)).hexdigest(),before)

    @skipUnless(os.getenv('SME_QA_ENTREGA'),'Solo con custodia privada y base QA aislada')
    def test_ocho_descargas_desde_dashboard_y_copia_nativa(self):
        out=Path(os.environ['SME_QA_ENTREGA'])
        assert out.parent==m.raiz() and not out.exists()
        out.mkdir()
        recibo=json.loads((m.raiz()/'Recibo_archivos.json').read_bytes())
        ref={f['name']:f['sha'] for f in recibo['archivos']}
        for mes,nombre in m.ARCHIVOS.items():
            if mes.startswith('2026'):
                response=self.client.post(reverse('gestion:sme_mes'),{'periodo':mes,'edicion':'archivada'})
                self.assertEqual(response.status_code,302)
                cr=CierreCarteraSME.objects.get(contenido__periodo=mes)
                url=reverse('gestion:cartera_sme_descarga',args=[cr.pk,'mensual'])
            else:url=reverse('gestion:sme_archivo',args=[mes])
            resp=self.client.get(url)
            self.assertEqual(resp.status_code,200)
            self.assertEqual(sha256(resp.content).hexdigest(),ref[nombre])
            with (out/nombre).open('xb') as f:f.write(resp.content)
        resp=self.client.get(reverse('gestion:sme_archivo',args=['kit-nativo']))
        self.assertEqual(resp.status_code,200)
        with ZipFile(BytesIO(resp.content)) as z:
            self.assertEqual(sha256(z.read('Ensayo_SME_NO_REMITIR.xls')).hexdigest(),REFERENCIA_FACILIDAT_SHA256)
            self.assertIn(sha256(z.read('fixture.json')).hexdigest().encode(),z.read('sme_ensayo_nativo.ps1'))
        (out/'FACILIDAT_ENSAYO_NATIVO_NO_REMITIR.zip').write_bytes(resp.content)

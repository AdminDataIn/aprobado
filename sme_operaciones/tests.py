from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from gestion_creditos.models import CreditoLibranza, Empresa
from gestion_creditos.tests.test_reporte_sme import CierreSMEFixture, fecha
from gestion_creditos.views.reporte_sme import guardar
from . import consentimiento as cons, preparacion as prep
from .conciliacion import capital, importar, vincular
from .models import DecisionReporte, GiroBancario, SoporteCampo


class BrechasTest(CierreSMEFixture, TestCase):
    def setUp(self):
        self.preparar_usuarios()
        self.c = self.credito(fecha(10))
        self.ficha = CreditoLibranza.objects.create(credito=self.c, empresa=Empresa.objects.create(nombre='Sintetica'),
            cedula='123', nombres='PRUEBA', apellidos='SINTETICA', tipo_documento='CC')
        self.corte = date(2026, 10, 31)
        self.fila = dict(credito_id_interno=self.c.pk, numero_obligacion_interno=self.c.numero_credito,
            producto='LIBRANZA', categoria='AL_DIA', desembolso_acreditado=True, saldo_pendiente='900',
            dias_mora=0, monto_aprobado='750', capital_financiado='800', capital_pendiente='800',
            fecha_desembolso_registrada='2026-10-10', campos_mensuales={'B':'123'})
        self.cierre = guardar(dict(corte=str(self.corte), producto='LIBRANZA', filas=[self.fila]), self.operador)
        self.cierre.refresh_from_db()
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def habilitar(self, **campos):
        p = Path(self.tmp.name, 'politica.json')
        p.write_text(json.dumps(dict(producto='LIBRANZA', texto='Texto de ensayo: reporte a centrales.',
            version='V-sintetica', finalidad=cons.FINALIDAD, aprobacion='acta-sintetica',
            hasta=str(timezone.localdate() + timedelta(days=60)), **campos)), encoding='utf-8')
        ctx = self.settings(SME_AUTORIZACION_HABILITADA=True, SME_POLITICA_ARCHIVO=str(p),
                            SME_POLITICA_SHA256=sha256(p.read_bytes()).hexdigest())
        ctx.enable()
        self.addCleanup(ctx.disable)

    def url(self, accion):
        return reverse('gestion:sme_trabajo', args=[self.cierre.pk, accion])

    def lote(self, *filas):
        return BytesIO(('origen,referencia,obligacion,fecha_valor,neto,estado\n' + '\n'.join(
            f'BANCO,{ref},{self.c.numero_credito},2026-10-10,{importe},EJECUTADO' for ref, importe in filas)).encode())

    def giro(self):
        importar(self.lote(('MOV-1','750.00')), self.operador)
        g = GiroBancario.objects.get()
        vincular(self.c, g.pk, self.operador, 'ACTA', '0'*64, Decimal(750), True)
        return g

    def proyectar(self, **kw):
        return prep.proyectar(self.cierre, {**self.fila, **kw}, {}, {}, {})

    def test_reglas_no_default(self):
        r = self.proyectar()
        self.assertEqual([r['celdas'][k] for k in ['A','I','J','M','R']], ['1','0','01','1','000'])
        for k in ['H','K','L','N','S','T','AA','AE','AF']:
            self.assertIn(k, r['faltantes'])

    def test_vencida_no_positiva_no_inventar_novedad(self):
        r = self.proyectar(categoria='VENCIDA', dias_mora=12)
        self.assertFalse(r['positiva'])
        self.assertNotIn('J', r['celdas'])
        self.assertEqual(r['celdas']['M'], '2')

    def test_origen_y_cuatro_registros_completos_no_solo_tipo_normal(self):
        registro = dict(id_core=self.c.pk,origen='PROPIA',suscriptor='287922',soporte_originacion='ACTA',
                        apertura='2026-10-10',registros={k: dict(desde='2026-10-10',hasta='2026-10-31',
                            referencia='REG-'+k,completo=True,eventos=[]) for k in prep.REGISTROS})
        def proyectar():
            return prep.proyectar(self.cierre,self.fila,{},{},{
                'origen_por_obligacion':{self.c.numero_credito:registro}})['celdas']
        self.assertEqual(proyectar()['L'],'20261010')
        registro['registros']['compras']['eventos'] = ['compra']
        self.assertNotIn('K',proyectar())
        del registro['registros']['compras']
        self.assertNotIn('K',proyectar())

    def test_rechaza_matriz_distinta(self):
        self.client.force_login(self.operador)
        with self.settings(SME_REGLAS_PRIVADAS=self.tmp.name):
            Path(self.tmp.name, 'Matriz_36_reglas_SME.md').write_text('otra')
            self.assertEqual(self.client.get(self.url('preparar')).status_code, 409)

    def test_fuentes_contradictorias(self):
        r = self.proyectar(campos_mensuales={'B':'123','J':'05'})
        self.assertFalse(r['elegible'])
        self.assertTrue(any('J: fuentes' in x for x in r['motivos']))

    def test_consentimiento_apagado_ajeno_y_prestador(self):
        url = reverse('libranza:sme_decision', args=[self.c.pk])
        self.client.force_login(self.titular)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.habilitar()
        self.client.force_login(self.otro_staff)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.titular)
        self.ficha.es_prestador_servicios = True
        self.ficha.save()
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_decision_real_sin_retroactividad_replay_y_revocacion(self):
        self.habilitar()
        url = reverse('libranza:sme_decision', args=[self.c.pk])
        self.client.force_login(self.titular)
        r = self.client.get(url)
        self.assertNotContains(r, ' checked')
        d = dict(presentacion_sme=r.context['presentacion_sme']['token'], decision_sme='acepto')
        for _ in range(2):
            self.assertEqual(self.client.post(url, d).status_code, 302)
        self.assertEqual(DecisionReporte.objects.count(), 1)
        self.assertFalse(cons.autorizada(self.c, timezone.localdate()-timedelta(days=1)))
        self.assertTrue(cons.autorizada(self.c, timezone.localdate()))
        d['decision_sme'] = 'no_acepto'
        self.assertEqual(self.client.post(url, d).status_code, 400)
        d['presentacion_sme'] = cons.presentacion(self.titular, self.c.pk)['token']
        self.assertEqual(self.client.post(url, d).status_code, 302)
        self.assertFalse(cons.autorizada(self.c, timezone.localdate()))

    def test_origen_no_obligatorio_y_alcance_expreso(self):
        self.assertIsNone(cons.registrar(self.titular, self.c, {}, originacion=True))
        self.habilitar(datos_desde='2026-06-01')
        d = dict(presentacion_sme=cons.presentacion(self.titular)['token'], decision_sme='acepto')
        with self.assertRaises(ValidationError):
            cons.registrar(self.titular, self.c, d)
        r = cons.registrar(self.titular, self.c, d, originacion=True)
        self.assertEqual(timezone.localdate(r.fecha), timezone.localdate())
        self.assertTrue(cons.autorizada(self.c, self.corte))
        self.assertFalse(cons.autorizada(self.c, date(2026,5,31)))

    def test_banco_reimportacion_y_conflicto_atomico(self):
        for _ in range(2):
            importar(self.lote(('MOV-1','750')), self.operador)
        with self.assertRaises(ValidationError):
            importar(self.lote(('MOV-2','51'),('MOV-1','12')), self.operador)
        self.assertEqual(GiroBancario.objects.count(), 1)
        self.assertEqual(capital(self.c, self.fila, self.corte)[0], {})

    def test_giro_no_es_capital_financiado(self):
        self.giro()
        v, _ = capital(self.c, self.fila, self.corte)
        self.assertEqual(v, {'S':'750.00','T':'750.00'})
        v, _ = capital(self.c, dict(self.fila,monto_aprobado='800'), self.corte)
        self.assertNotIn('T',v)
        self.c.refresh_from_db()
        self.assertEqual(self.c.saldo_pendiente, 1)

    def test_detalle_incompleto_no_es_cero(self):
        self.giro()
        p = self.pagar(self.c, fecha(10,20), 400, 50)
        self.fila['capital_pendiente'] = '400'
        self.assertNotIn('T', capital(self.c, self.fila, self.corte)[0])
        p.detalles_contables.update(capital_principal_aplicado=375, comision_aplicada=25)
        self.assertEqual(capital(self.c, self.fila, self.corte)[0]['T'], '375.00')

    @patch('sme_operaciones.preparacion.fuentes', return_value=({}, {}))
    def test_bandeja_permisos_preparacion_y_validacion(self, _):
        self.client.force_login(self.otro_staff)
        self.assertEqual(self.client.get(self.url('preparar')).status_code, 403)
        self.client.force_login(self.operador)
        self.assertContains(self.client.get(self.url('validar')), 'Autorización:')
        self.assertContains(self.client.get(self.url('autorizado')), 'NO REMITIR', status_code=409)
        wb = load_workbook(BytesIO(self.client.get(self.url('preparar')).content))
        self.assertEqual(wb.active['J2'].value, '01')
        self.assertIsNone(wb.active['S2'].value)
        wb.close()

    @patch('sme_operaciones.preparacion.fuentes', return_value=({}, {}))
    def test_cotejo_grupal_y_control_de_cartera(self, _):
        self.client.force_login(self.operador)
        url = reverse('gestion:sme_caso', args=[self.cierre.pk,self.c.pk])
        d = dict(grupo='Cartera',referencia='REG-1',cotejado='on',origen='on',K='0', registros=['Compras'])
        def enviar():
            return self.client.post(url, dict(d,soporte=SimpleUploadedFile('registro.txt', b'ensayo')))
        self.assertEqual(enviar().status_code, 403)
        self.operador.user_permissions.add(Permission.objects.get(codename='conciliar_sme'))
        self.assertContains(enviar(),'cuatro registros')
        self.assertFalse(SoporteCampo.objects.exists())
        d['registros'] += ['Refinanciaciones','Transferencias','Reestructuraciones']
        self.assertEqual(enviar().status_code,302)
        r = self.proyectar()
        self.assertEqual(r['celdas']['L'], r['celdas']['F'])
        self.assertEqual(SoporteCampo.objects.get().operador,self.operador)

    def test_divipola_conserva_cero_sin_ciudad_por_defecto(self):
        from .formularios import Correspondencia
        d = dict(AE='Medellín',AG='Antioquia',AH='Calle de ensayo',cotejado=True,referencia='DIR-1')
        def validar():
            return Correspondencia(d, {'soporte':SimpleUploadedFile('demo', b'ensayo')})
        form = validar()
        self.assertTrue(form.is_valid(),form.errors)
        self.assertEqual(form.cleaned_data['AF'],'05001')
        d['AG'] = 'Meta'
        self.assertFalse(validar().is_valid())

    def test_catalogo_dane_git_windows_y_alterado(self):
        from . import formularios as f
        original = f.DATASET_CENTROIDES_DEFAULT_PATH.read_bytes().replace(b'\r\n', b'\n')
        ruta = Path(self.tmp.name, 'catalogo.json')
        self.addCleanup(f.catalogo_dane.cache_clear)
        with patch.object(f, 'DATASET_CENTROIDES_DEFAULT_PATH', ruta):
            for sep in (b'\n', b'\r\n'):
                ruta.write_bytes(original.replace(b'\n', sep))
                f.catalogo_dane.cache_clear()
                self.assertEqual(len(f.catalogo_dane()),1121)
            ruta.write_bytes(original + b' ')
            f.catalogo_dane.cache_clear()
            with self.assertRaises(ValidationError):
                f.catalogo_dane()

    @patch('sme_operaciones.preparacion.fuentes', return_value=({}, {}))
    def test_descarga_exige_plano_acta_misma_preparacion_y_permiso(self, _):
        # Isolate the hand-off from field reconciliation, independently exercised above.
        candidata = dict(self.proyectar(), motivos=[], faltantes=[], elegible=True)
        plano = Path(self.tmp.name, 'prueba.txt')
        plano.write_bytes(b'PLANO-SINTETICO')
        ruta = Path(self.tmp.name, 'acta.json')
        a = dict(suscriptor='287922', fin_periodo=str(self.corte), referencia_habilitacion='ENSAYO',
                 plantilla_sha256=prep.REFERENCIA_FACILIDAT_SHA256, aprobacion_manual='ACTA-2',
                 acta_validacion_nativa='ACTA-1', cobertura_y_reclamos_verificados=True,
                 plano_archivo=plano.name, plano_sha256=sha256(plano.read_bytes()).hexdigest())
        with patch.object(prep, 'proyectar', return_value=candidata):
            a['preparacion_sha256'] = prep.evaluar(self.cierre)[2]
            ruta.write_text(json.dumps(a))
            self.client.force_login(self.operador)
            with self.settings(SME_ACTA_ARCHIVO=str(ruta), SME_ACTA_SHA256=sha256(ruta.read_bytes()).hexdigest()):
                self.assertEqual(self.client.get(self.url('autorizado')).status_code,403)
                self.operador.user_permissions.add(Permission.objects.get(codename='descargar_oficial_sme'))
                self.assertEqual(self.client.get(self.url('autorizado')).content,b'PLANO-SINTETICO')
                plano.write_bytes(b'CAMBIADO')
                self.assertEqual(self.client.get(self.url('validar')).status_code,409)
                candidata['celdas']['C'] = 'OTRA'
                self.assertContains(self.client.get(self.url('autorizado')), 'NO REMITIR',status_code=409)

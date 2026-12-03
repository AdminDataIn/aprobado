from datetime import date
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase, override_settings

from contractors.services.documento_mutuo import (
    CAMPOS, PATRON, original_verificado, texto_documento,
)
from contractors.services.formalizacion import preparar_formalizacion_credito_prestador
from contractors.services.mutuo_pdf_directo import MARCA
from contractors.services.mutuo_revision_borrador import (
    FUENTES_REUSADAS, preparar_docx_borrador, proyectar_borrador_formalizacion,
    proyectar_campos_borrador,
)
from contractors.services.mutuo_revision_texto import CAMBIOS, CARTA, PAGARE
from contractors.tests import test_anexo_mutuo
from contractors.tests.test_documento_mutuo import FixtureMutuo, campos_sinteticos
from gestion_creditos.services.pagare_utils import formatear_cop
from integrations.tests.test_datacredito_snapshot_v2 import CONFIGURACION_DATACREDITO_PRUEBA


class RevisionMutuoTextoTest(SimpleTestCase):
    def test_edicion_limitada_y_encabezado_repetido(self):
        original, revision = original_verificado(), preparar_docx_borrador()
        self.assertEqual(revision, preparar_docx_borrador())
        a, b = (texto_documento(d).splitlines() for d in (original, revision))
        cambios = {i: posterior for i, (anterior, posterior) in enumerate(zip(a, b, strict=True), 1)
                   if anterior != posterior}
        self.assertEqual(cambios, {c.parrafo: c.texto for c in CAMBIOS})
        with ZipFile(BytesIO(original)) as o, ZipFile(BytesIO(revision)) as r:
            self.assertEqual(o.namelist(), r.namelist())
            self.assertEqual({n for n in o.namelist() if r.read(n) != o.read(n)},
                             {'word/document.xml', 'word/header1.xml'})
            self.assertIn(MARCA.encode(), r.read('word/header1.xml'))
            self.assertIn(b'<wp:positionV relativeFrom="page">', r.read('word/header1.xml'))

    def test_datos_reutilizados_no_son_todos_los_datos_contractuales(self):
        self.assertTrue(FUENTES_REUSADAS <= CAMPOS)
        self.assertEqual(len(FUENTES_REUSADAS), 26)
        campos = set(PATRON.findall(texto_documento(preparar_docx_borrador())))
        self.assertTrue(FUENTES_REUSADAS <= campos)
        self.assertEqual(len(campos), 36)
        self.assertFalse({'fecha_firma', 'monto_desembolsado', 'cuenta_abono', 'forma_pago', 'tasa_mora'} & campos)

    def test_propuesta_pagaré_carta_y_mora_no_crean_cobros(self):
        texto = texto_documento(preparar_docx_borrador())
        self.assertIn('No se pactan intereses moratorios adicionales', texto)
        self.assertNotIn('serán de cargo del MUTUARIO', texto)
        self.assertNotIn('constituirá causal de aceleración', texto)
        self.assertIn('a la orden de APROBADO SOLUCIONES DIGITALES SAS', ' '.join(PAGARE))
        carta = ' '.join(CARTA)
        for control in ('entrega efectiva conciliada', 'saldo conciliado del Core',
                        'Se excluyen cuotas no vencidas', 'nunca anterior a la comunicación',
                        'descontar todo pago posterior'):
            self.assertIn(control, carta)

    def test_importes_proyectados_cuentas_y_referencias_no_se_intercambian(self):
        fuente = test_anexo_mutuo.AnexoMutuoTecnicoTest()
        fuente.setUp()
        anexo = fuente.proyectar(date(2027, 1, 14))
        origen = campos_sinteticos()
        campos = proyectar_campos_borrador(
            origen, anexo, referencia_credito='CREDITO-ENSAYO-01',
            neto_previsto=Decimal('975000'), cuenta_desembolso='ENSAYO-TITULAR', cuenta_recaudo='ENSAYO-ACREEDOR',
        )
        c = anexo.componentes
        self.assertEqual(campos['monto_aprobado'], formatear_cop(c.monto_base))
        self.assertEqual(campos['capital_financiado'], formatear_cop(c.capital_total_financiado))
        self.assertEqual(campos['costos_financiados'], formatear_cop(c.capital_total_financiado - c.monto_base))
        self.assertEqual(campos['total_proyectado'], formatear_cop(c.total_a_pagar))
        self.assertEqual(campos['neto_previsto'], 'COP 975.000,00')
        self.assertEqual(campos['cuenta_desembolso'], 'ENSAYO-TITULAR')
        self.assertEqual(campos['cuenta_recaudo'], 'ENSAYO-ACREEDOR')
        self.assertEqual(campos['numero_contrato'], origen['numero_contrato'])
        self.assertNotEqual(campos['numero_contrato'], campos['referencia_credito'])
        self.assertEqual(campos['fecha_primer_descuento'], '01/02/2027')
        with self.assertRaisesMessage(ValidationError, 'MUTUO_REVISION_NETO_PREVISTO_INVALIDO'):
            proyectar_campos_borrador(origen, anexo, referencia_credito='ENSAYO', neto_previsto=Decimal('NaN'))
        with self.assertRaisesMessage(ValidationError, 'MUTUO_REVISION_NETO_PREVISTO_INVALIDO'):
            proyectar_campos_borrador(origen, anexo, referencia_credito='ENSAYO', neto_previsto=c.monto_base + 1)


@override_settings(**CONFIGURACION_DATACREDITO_PRUEBA)
class RevisionMutuoVinculadaTest(FixtureMutuo, TestCase):
    def test_desde_core_no_inventa_fuentes_ni_persiste(self):
        formal = preparar_formalizacion_credito_prestador(self.origen, actor=self.staff).formalizacion
        pagare, estado = formal.pagare_id, formal.estado
        campos = proyectar_borrador_formalizacion(formal, fecha_activacion_prevista=date(2027, 1, 14))
        self.assertEqual(campos['referencia_credito'], formal.credito.numero_credito)
        self.assertEqual(campos['neto_previsto'], 'pendiente de definición')
        self.assertEqual(campos['cuenta_desembolso'], 'Pendiente de cotejo de titularidad')
        self.assertEqual(campos['cuenta_recaudo'], 'Pendiente de habilitación institucional')
        self.assertIsNone(campos['numero_contrato'])
        self.assertIsNone(campos['ciudad'])
        self.assertFalse(formal.credito.tabla_amortizacion.exists())
        formal.refresh_from_db()
        self.assertEqual((formal.pagare_id, formal.estado), (pagare, estado))

from dataclasses import replace
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase, override_settings

from contractors.models import AprobacionInternaPrestador
from contractors.services.anexo_mutuo import construir_anexo_tecnico, proyectar_anexo_tecnico
from contractors.services.formalizacion import preparar_formalizacion_credito_prestador
from contractors.tests.test_documento_mutuo import FixtureMutuo
from gestion_creditos.services.condiciones_financieras import (
    calcular_componentes_financieros, generar_plan_financiero,
)
from integrations.tests.test_datacredito_snapshot_v2 import CONFIGURACION_DATACREDITO_PRUEBA


class AnexoMutuoTecnicoTest(SimpleTestCase):
    def setUp(self):
        self.componentes = calcular_componentes_financieros(
            monto_base=Decimal('1000000'), porcentaje_comision=Decimal('10'),
            porcentaje_iva=Decimal('19'), porcentaje_seguro=Decimal('1'), porcentaje_fondo=Decimal('1'),
            tasa_mensual=Decimal('2.2'), plazo=8, version_configuracion='TEST',
            version_score='TEST', version_politica='TEST',
        )
        self.plan = generar_plan_financiero(self.componentes)

    def proyectar(self, fecha, **extra):
        return proyectar_anexo_tecnico(
            self.componentes, extra.pop('plan', self.plan), fecha_activacion_prevista=fecha,
            monto_solicitado=Decimal('1200000'), **extra,
        )

    def test_proyeccion_reutiliza_el_plan_y_no_suma_cargos_dos_veces(self):
        anexo = self.proyectar(date(2027, 1, 14))
        self.assertEqual(anexo.monto_solicitado, Decimal('1200000'))
        self.assertEqual(anexo.huella_financiera, self.componentes.calcular_hash())
        self.assertEqual(tuple(f.cuota_core for f in anexo.filas), tuple(self.plan))
        self.assertEqual(sum(f.cuota_core.capital for f in anexo.filas), self.componentes.capital_total_financiado)
        self.assertEqual(sum(f.cuota_core.valor for f in anexo.filas), self.componentes.total_a_pagar)
        self.assertEqual(anexo.filas[-1].cuota_core.saldo, 0)

    def test_un_dia_de_retraso_cruza_corte_sin_cambiar_montos(self):
        vigente = self.proyectar(date(2027, 1, 14))
        retrasada = self.proyectar(date(2027, 1, 15))
        self.assertEqual(vigente.filas[0].fecha_prevista, date(2027, 2, 1))
        self.assertEqual(retrasada.filas[0].fecha_prevista, date(2027, 3, 1))
        self.assertEqual(vigente.huella_financiera, retrasada.huella_financiera)
        self.assertEqual([f.cuota_core for f in vigente.filas], [f.cuota_core for f in retrasada.filas])

    def test_primer_pago_forzado_usa_el_ancla_del_core_sin_deriva(self):
        anexo = self.proyectar(date(2027, 1, 12), primera_cuota_forzada=date(2027, 1, 31))
        self.assertEqual([f.fecha_prevista for f in anexo.filas[:3]],
                         [date(2027, 1, 31), date(2027, 2, 28), date(2027, 3, 31)])
        with self.assertRaisesMessage(ValidationError, 'MUTUO_ANEXO_CUOTA_ANTERIOR_A_ACTIVACION'):
            self.proyectar(date(2027, 2, 1), primera_cuota_forzada=date(2027, 1, 31))

    def test_no_completa_fecha_ni_proyecta_plan_incompleto_o_manipulado(self):
        with self.assertRaisesMessage(ValidationError, 'MUTUO_ANEXO_FECHA_PREVISTA_REQUERIDA'):
            self.proyectar(None)
        for plan in (self.plan[:-1], [replace(self.plan[0], interes=Decimal('0.00')), *self.plan[1:]]):
            with self.subTest(plan=len(plan)), self.assertRaises(ValidationError):
                self.proyectar(date(2027, 1, 14), plan=plan)


@override_settings(**CONFIGURACION_DATACREDITO_PRUEBA)
class AnexoMutuoVinculadoTest(FixtureMutuo, TestCase):
    def test_desde_oferta_versionada_sin_escrituras(self):
        formal = preparar_formalizacion_credito_prestador(self.origen, actor=self.staff).formalizacion
        documento_previo = formal.pagare_id
        with self.assertNumQueries(0):
            # Projection of a plan from the Core performs no IO on its own.
            calculado = generar_plan_financiero(self.origen.componentes_financieros())
        resultado = construir_anexo_tecnico(formal, fecha_activacion_prevista=date(2027, 1, 14))
        self.assertEqual(resultado.huella_financiera, self.origen.snapshot_hash)
        self.assertEqual(resultado.monto_solicitado, formal.credito.monto_solicitado)
        self.assertEqual([f.cuota_core for f in resultado.filas], calculado)
        self.assertFalse(formal.credito.tabla_amortizacion.exists())
        formal.refresh_from_db()
        self.assertEqual(formal.pagare_id, documento_previo)

    def test_oferta_desalineada_no_produce_anexo(self):
        formal = preparar_formalizacion_credito_prestador(self.origen, actor=self.staff).formalizacion
        AprobacionInternaPrestador.objects.filter(pk=self.origen.gate_id).update(
            monto_autorizado=self.origen.monto_base + 1)
        with self.assertRaisesMessage(ValidationError, 'MUTUO_EXPEDIENTE_FINANCIERO_NO_COINCIDE'):
            construir_anexo_tecnico(formal, fecha_activacion_prevista=date(2027, 1, 14))

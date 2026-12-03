"""Casos de lectura institucional: solo fixtures bloqueando red y sin originacion."""
from datetime import timedelta
import json
import os

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings

from contractors.services.horizonte_simulacion import validar_plazo_contractual
from contractors.tests.test_decision_definitiva import FixtureDecisionV3
from integrations.tests.test_datacredito_snapshot_v2 import CONFIGURACION_DATACREDITO_PRUEBA


@override_settings(**CONFIGURACION_DATACREDITO_PRUEBA, ALLOWED_HOSTS=['testserver', 'localhost', 'contratistas.localhost'],
                   SECURE_SSL_REDIRECT=False, CONTRACTORS_CONTRACT_AI_ENABLED=False, OPENAI_API_KEY='',
                   EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class MandatoRiesgoTest(FixtureDecisionV3, TestCase):
    ingreso_automatico = False

    def crear_por_portal(self):
        monto = '9500000' if self._testMethodName == 'test_tope_banda' else '3000000'
        return super().crear_por_portal(monto=monto)

    def caso(self, *, ingreso=10000000, deuda=100000, score=950, **opciones):
        if ingreso != 10000000:
            self.verificar_ingreso(str(ingreso))
        audit = self.evaluar(deuda=deuda, score=score, **opciones)
        oferta = self.oferta(audit)
        decision = self.decision(audit)
        self.assert_sin_originacion()
        if os.environ.get('MANDATO_MOSTRAR_CASOS') == '1':
            print('CASO', self._testMethodName, json.dumps([
                ingreso, audit.cuota_mensual_hdc, audit.capacidad_disponible,
                audit.score, (audit.snapshot_salida.get('score_resultado') or {}).get('banda'), self.solicitud.monto_solicitado,
                self.solicitud.plazo_meses, oferta.estado, oferta.monto, oferta.plazo,
                oferta.cuota, oferta.cuota_maxima, decision.resultado, decision.causas,
            ], default=str))
        return audit, oferta, decision

    def test_premium(self):
        a, o, _ = self.caso(score=1000, deuda=0)
        self.assertEqual(o.banda, 'PREMIUM')
        self.assertGreater(o.cuota, 0)

    def test_score_alto_sin_capacidad(self):
        _, _, d = self.caso(score=999, ingreso=1100000)
        self.assertFalse(d.gate_id)

    def test_fin_contrato(self):
        corte = self.solicitud.fecha_fin_contrato - timedelta(days=1)
        with self.assertRaises(ValidationError):
            validar_plazo_contractual(self.solicitud, self.financiera, 6, corte=corte)
        self.assertFalse(self.solicitud.auditorias_predecision.exists())
        self.assert_sin_originacion()

    def test_endeudamiento(self):
        _, _, d = self.caso(deuda=4000000)
        self.assertFalse(d.gate_id)

    def test_hdc_ausente(self):
        a, _, d = self.caso(hdc_sin_informacion=True, deuda=None)
        self.assertIsNone(a.cuota_mensual_hdc)
        self.assertFalse(d.gate_id)

    def test_midecisor_indeterminado(self):
        _, _, d = self.caso(hc='14', tx='05')
        self.assertFalse(d.gate_id)

    def test_tope_banda(self):
        _, o, _ = self.caso(score=675)
        self.assertTrue(0 < o.monto < self.solicitud.monto_solicitado)
        self.assertEqual(o.monto, o.monto_maximo_banda)

    def test_sin_oferta(self):
        from django.utils import timezone
        from contractors.score.motor import evaluar_score_prestador
        from contractors.services.centrales_riesgo import obtener_evaluacion_centrales_prestador
        from contractors.services.horizonte_simulacion import horizonte_para_solicitud
        from contractors.services.ingreso_neto import obtener_ingreso_neto_vigente
        from contractors.services.politica_financiera_prestador import preparar_oferta

        a, o, d = self.caso(score=0)
        self.assertFalse(d.gate_id)
        self.assertEqual((o.estado, o.monto), ('NO_EVALUABLE', 0))
        fuentes = obtener_evaluacion_centrales_prestador(
            self.solicitud, politica=self.politica, solicitado_por=self.staff, modo='SOLO_CACHE')
        directa = preparar_oferta(score=evaluar_score_prestador(self.solicitud, self.politica, fuentes),
            politica=self.politica, ingreso_neto=obtener_ingreso_neto_vigente(self.solicitud),
            obligaciones_mensuales=a.cuota_mensual_hdc, monto_solicitado=self.solicitud.monto_solicitado,
            plazo_solicitado=self.solicitud.plazo_meses, horizonte=horizonte_para_solicitud(self.solicitud, self.financiera),
            configuracion=self.financiera, corte=timezone.localdate(), solicitud_id=self.solicitud.pk)
        self.assertEqual((directa.estado, directa.banda), ('SIN_OFERTA', 'REVISION'))

    def test_pagador_pendiente(self):
        _, _, d = self.caso(score=900)
        self.assertTrue(d.gate_id)
        self.assertTrue(self.solicitud.aprobaciones_pagador.filter(estado='PENDIENTE').exists())

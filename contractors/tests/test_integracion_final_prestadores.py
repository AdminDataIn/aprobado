"""One registered borrower, individual V3 adoption and an isolated signed dossier."""
import os
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings

from contractors.models import AprobacionInternaPrestador
from contractors.services.decision_definitiva import APROBADO
from contractors.tests import test_custodia_mutuo_v2 as mutuo
from contractors.tests.test_decision_definitiva import FixtureDecisionV3
from integrations.tests.test_datacredito_snapshot_v2 import CONFIGURACION_DATACREDITO_PRUEBA


@skipUnless(os.getenv('MUTUO_TEST_PDF_REFERENCIA') and os.getenv('MUTUO_TEST_DIR_FUENTES'),
            'Requiere los activos de homologacion custodiados')
@override_settings(**CONFIGURACION_DATACREDITO_PRUEBA)
class IntegracionFinalTest(mutuo.FixtureCustodiaMutuo, FixtureDecisionV3, TestCase):
    def autenticar_titular(self):
        correo = 'sintetico@example.invalid'
        clave = 'Alta-local-para-ensayo-689!'
        respuesta = self.client.post('/accounts/signup/?next=/solicitar/', {
            'email': correo, 'password1': clave, 'password2': clave, 'next': '/solicitar/',
        }, HTTP_HOST=self.host)
        self.assertRedirects(respuesta, '/solicitar/', fetch_redirect_response=False)
        usuario = get_user_model().objects.get(email=correo)
        self.assertEqual(self.client.session['_auth_user_id'], str(usuario.pk))
        # Signup mail belongs to authentication, before the financial outbox baseline.
        for message in mail.outbox:
            self.assertEqual(message.to, [correo])
        mail.outbox.clear()
        return usuario

    def aprobacion_para_mutuo(self):
        decision = self.decision(self.evaluar())
        self.assertEqual(decision.resultado, APROBADO)
        self.assertFalse(self.politica.activa)
        return AprobacionInternaPrestador.objects.get(pk=decision.gate_id, solicitud=self.solicitud)

    def test_registro_a_credito_activo_con_abono_conciliado(self):
        mutuo.CustodiaMutuoV2Test.test_flujo_integrado_abono_requiere_pdf_firma_evidencia_y_calendario_aceptado(self)

    def test_mutuo_rechaza_original_sin_huella_pdf4f_coincidente(self):
        cert = self.solicitud.documentos.get(tipo_documento='CERTIFICADO_BANCARIO')
        cert.versiones_bancarias.filter(ruta_original=cert.archivo.name).update(hash_original='0' * 64)
        with self.assertRaisesMessage(ValidationError, 'MUTUO_V2_CERTIFICADO_NO_ACREDITADO'):
            self.preparar()
        self.assertFalse(self.formal.expedientes_mutuo_v2.exists())

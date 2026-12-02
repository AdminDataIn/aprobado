import hashlib
import io
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from pypdf import PdfReader

from contractors.forms import DocumentoPrestadorForm
from contractors.models import ContractorApplication, VersionCertificadoBancario
from contractors.services.pdf_bancario import MAX_BYTES, archivo_para_procesamiento, custodia_carga
from contractors.services.solicitud import guardar_documento_prestador
from contractors.tests.pdf_bancario_fixture import pdf_sintetico
from gestion_creditos.models import Empresa


@override_settings(PRESTADORES_PDF4F_APERTURA_AUTORIZADA=True, CAPTURA_DOCUMENTAL_PURGA_AUTORIZADA=False,
                   ALLOWED_HOSTS=['contratistas.localhost'])
class PdfBancarioTests(TestCase):
    tipo = 'CERTIFICADO_BANCARIO'
    clave = '987654321'

    @classmethod
    def setUpTestData(cls):
        cls.actor = get_user_model().objects.create_user(username='pdf4f-test')
        cls.otro = get_user_model().objects.create_user(username='pdf4f-other')
        cls.solicitud = ContractorApplication.objects.create(usuario=cls.actor, numero_documento=cls.clave,
            empresa=Empresa.objects.create(nombre='Sintetica'), fecha_inicio_contrato='2026-01-01')

    def setUp(self):
        self.dir = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(override_settings(PRIVATE_DOCUMENTS_ROOT=self.dir + '/priv', MEDIA_ROOT=self.dir + '/media'))
        self.normal = pdf_sintetico()
        self.cifrado = pdf_sintetico(self.clave)

    def form(self, raw, aceptar=True, nombre='certificado.pdf'):
        return DocumentoPrestadorForm({'tipo_documento': self.tipo, 'autoriza_apertura_pdf': aceptar},
            {'archivo': SimpleUploadedFile(nombre, raw)}, solicitud=self.solicitud, usuario=self.actor)

    def guardar(self, raw, aceptar=True):
        f = self.form(raw, aceptar)
        self.assertTrue(f.is_valid(), f.errors.as_data())
        return guardar_documento_prestador(solicitud=self.solicitud, tipo_documento=self.tipo,
            archivo=f.cleaned_data['archivo'], usuario=self.actor)

    def test_pdf_normal_sin_derivado(self):
        doc = self.guardar(self.normal, False)
        v = doc.versiones_bancarias.get()
        self.assertEqual(v.metodo, 'PDF_SIN_CIFRAR')
        self.assertEqual(v.ruta_derivado, '')
        self.assertEqual(archivo_para_procesamiento(doc, usuario=self.actor).read(), self.normal)

    def test_original_y_derivado_vinculados_y_privados(self):
        doc = self.guardar(self.cifrado)
        v = doc.versiones_bancarias.get()
        self.assertEqual((v.autorizante_id, v.documento.solicitud_id), (self.actor.pk, self.solicitud.pk))
        self.assertEqual(v.hash_original, hashlib.sha256(self.cifrado).hexdigest())
        self.assertEqual(v.hash_derivado, hashlib.sha256(Path(doc.archivo.storage.path(v.ruta_derivado)).read_bytes()).hexdigest())
        self.assertNotEqual(v.hash_derivado, v.hash_original)
        self.assertEqual(Path(doc.archivo.path).read_bytes(), self.cifrado)
        self.assertTrue(Path(doc.archivo.path).is_relative_to(Path(self.dir, 'priv')))
        with self.assertRaises(ValueError):
            _ = doc.archivo.url
        with archivo_para_procesamiento(doc, usuario=self.actor) as copia:
            reader = PdfReader(copia)
            self.assertFalse(reader.is_encrypted)
            self.assertEqual(len(reader.pages), 1)
            self.assertIn('CERTIFICADO FICTICIO PDF4F', reader.pages[0].extract_text())

    @override_settings(PRESTADORES_PDF4F_APERTURA_AUTORIZADA=False)
    def test_sin_politica_ignora_casilla_post(self):
        f = self.form(self.cifrado)
        self.assertNotIn('autoriza_apertura_pdf', f.fields)
        self.assertEqual(f.errors.as_data()['archivo'][0].code, 'pdf4f_1')

    def test_sin_aceptacion_no_intenta_ni_clave_vacia(self):
        f = self.form(pdf_sintetico(''), False)
        self.assertEqual(f.errors.as_data()['archivo'][0].code, 'pdf4f_1')

    def test_clave_incorrecta_sin_filtraciones(self):
        with self.assertNoLogs(level='WARNING'):
            f = self.form(pdf_sintetico('clave-sintetica-distinta'))
            self.assertEqual(f.errors.as_data()['archivo'][0].code, 'pdf4f_2')
        self.assertNotIn(self.clave, str(f.errors))
        self.assertNotIn('clave-sintetica-distinta', str(f.errors))
        self.assertFalse(VersionCertificadoBancario.objects.exists())

    def test_cifrado_detectado_sin_extension_pdf(self):
        self.assertEqual(self.form(self.cifrado, False, 'archivo.bin').errors.as_data()['archivo'][0].code, 'pdf4f_1')

    def test_corrupto(self):
        self.assertEqual(self.form(self.normal[:48]).errors.as_data()['archivo'][0].code, 'pdf4f_3')

    def test_contenido_no_pdf(self):
        self.assertEqual(self.form(b'contenido sintetico').errors.as_data()['archivo'][0].code, 'pdf4f_5')

    def test_limite_bytes_antes_del_parser(self):
        with patch('contractors.services.pdf_bancario.subprocess.run') as run:
            self.assertEqual(self.form(b'x' * (MAX_BYTES + 1)).errors.as_data()['archivo'][0].code, 'pdf4f_4')
            run.assert_not_called()

    def test_limite_paginas(self):
        self.assertEqual(self.form(pdf_sintetico(paginas=65)).errors.as_data()['archivo'][0].code, 'pdf4f_4')

    def test_timeout_sin_reintento_ni_archivo_temporal(self):
        with patch('contractors.services.pdf_bancario.subprocess.run',
                   side_effect=subprocess.TimeoutExpired('worker', 8)) as run:
            self.assertEqual(self.form(self.cifrado).errors.as_data()['archivo'][0].code, 'pdf4f_4')
            self.assertEqual(run.call_count, 1)
            self.assertNotIn(self.clave, repr(run.call_args.args))
        self.assertFalse(list(Path(self.dir).iterdir()))

    def test_reemplazo_conserva_original_y_no_reinicia(self):
        doc = self.guardar(self.cifrado)
        anterior = Path(doc.archivo.path)
        self.assertFalse(self.form(b'no-pdf').is_valid())
        self.assertEqual(doc.versiones_bancarias.count(), 1)
        nuevo = self.guardar(self.normal)
        self.assertEqual(nuevo.pk, doc.pk)
        self.assertEqual(nuevo.versiones_bancarias.count(), 2)
        self.assertEqual(nuevo.versiones_bancarias.latest('pk').ruta_previa, doc.archivo.name)
        self.assertEqual(anterior.read_bytes(), self.cifrado)

    def test_ownership_servicio_y_descarga(self):
        doc = self.guardar(self.cifrado)
        with self.assertRaises(PermissionDenied):
            archivo_para_procesamiento(doc, usuario=self.otro)
        with self.assertRaises(PermissionDenied):
            guardar_documento_prestador(solicitud=self.solicitud, tipo_documento=self.tipo,
                archivo=SimpleUploadedFile('cert.pdf', self.normal), usuario=self.otro)
        self.client.force_login(self.otro)
        response = self.client.get(f'/solicitud/{self.solicitud.pk}/documentos/', HTTP_HOST='contratistas.localhost')
        self.assertIn(response.status_code, (403, 404))
        url = f'/solicitud/{self.solicitud.pk}/documentos/{doc.pk}/descargar/'
        self.assertIn(self.client.get(url, HTTP_HOST='contratistas.localhost').status_code, (403, 404))
        self.client.force_login(self.actor)
        response = self.client.get(url, HTTP_HOST='contratistas.localhost')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b''.join(response.streaming_content), self.cifrado)

    def test_subsanacion_aplica_misma_politica(self):
        from contractors.forms import AtenderSubsanacionPrestadorForm
        from contractors.models import RequerimientoSubsanacionPrestador
        req = RequerimientoSubsanacionPrestador(solicitud=self.solicitud, tipo='CERTIFICACION_BANCARIA')
        form = AtenderSubsanacionPrestadorForm({}, {'archivo': SimpleUploadedFile('test.pdf', self.cifrado)},
                                               requerimiento=req)
        self.assertEqual(form.errors.as_data()['archivo'][0].code, 'pdf4f_1')

    def test_derivado_alterado_no_se_procesa(self):
        doc = self.guardar(self.cifrado)
        Path(doc.archivo.storage.path(doc.versiones_bancarias.get().ruta_derivado)).write_bytes(b'sintetico')
        with self.assertRaises(ValidationError):
            archivo_para_procesamiento(doc, usuario=self.actor)

    def test_retencion_no_considera_original_ni_derivado(self):
        doc = self.guardar(self.cifrado)
        call_command('purgar_capturas_expiradas', stdout=io.StringIO())
        self.assertEqual(Path(doc.archivo.path).read_bytes(), self.cifrado)
        self.assertTrue(doc.archivo.storage.exists(doc.versiones_bancarias.get().ruta_derivado))

    def test_rollback_descarta_solo_los_blobs_nuevos(self):
        from django.db import transaction
        actual = self.guardar(self.normal)
        with self.assertRaises(RuntimeError), custodia_carga(), transaction.atomic():
            self.guardar(self.cifrado)
            raise RuntimeError('rollback de prueba')
        self.assertEqual([p for p in Path(self.dir).rglob('*') if p.is_file()], [Path(actual.archivo.path)])
        self.assertEqual(actual.versiones_bancarias.count(), 1)

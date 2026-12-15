"""Comprobantes sintéticos del visor privado del expediente financiero."""

from contextlib import closing
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.http import Http404
from django.template.loader import render_to_string
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from PIL import Image
from pypdf import PdfWriter

from gestion_creditos.models import Credito, CreditoLibranza, Empresa, HistorialPago
from gestion_creditos.services.documentos_privados import respuesta_documental
from gestion_creditos.tests.response_helpers import finalizar_respuesta_cliente
from usuarios.models import PerfilPagador


def _imagen(formato):
    salida = BytesIO()
    Image.new('RGB', (24, 20), 'green').save(salida, formato)
    return salida.getvalue()


def _pdf():
    salida = BytesIO()
    escritor = PdfWriter()
    escritor.add_blank_page(width=100, height=100)
    escritor.write(salida)
    return salida.getvalue()


class _StorageTemporal:
    def setUp(self):
        super().setUp()
        self.raiz = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(override_settings(
            MEDIA_ROOT=str(self.raiz), PRIVATE_DOCUMENTS_ROOT=str(self.raiz / 'privado'),
            PROTECTED_LEGACY_X_ACCEL=False,
        ))


class FormatoComprobanteTest(_StorageTemporal, SimpleTestCase):
    def comprobar(self, nombre, datos, mime, archivo, modo='inline'):
        ruta = self.raiz / nombre
        ruta.write_bytes(datos)
        with closing(respuesta_documental(SimpleNamespace(path=ruta), comprobante_pago=True)) as respuesta:
            self.assertEqual(respuesta['Content-Type'], mime)
            self.assertEqual(respuesta['Content-Disposition'], f'{modo}; filename="documento.{archivo}"')
            self.assertEqual(respuesta['Cache-Control'], 'private, no-store')
            self.assertEqual(respuesta['X-Content-Type-Options'], 'nosniff')
            self.assertEqual(respuesta['Referrer-Policy'], 'no-referrer')
            self.assertEqual(respuesta['X-Frame-Options'], 'SAMEORIGIN')
            self.assertIn("sandbox; default-src 'none'", respuesta['Content-Security-Policy'])
            self.assertNotIn('X-Accel-Redirect', respuesta)
            self.assertEqual(b''.join(respuesta.streaming_content), datos)

    def test_raster_segun_contenido_sin_depender_del_nombre(self):
        for formato, nombre, sufijo in (
            ('JPEG', 'recibo', 'jpg'), ('PNG', 'recibo.pdf', 'png'), ('WEBP', 'recibo.jpg', 'webp'),
        ):
            with self.subTest(formato=formato):
                self.comprobar(nombre, _imagen(formato), 'image/' + formato.lower(), sufijo)

    def test_pdf_real_con_nombre_de_imagen(self):
        self.comprobar('recibo.png', _pdf(), 'application/pdf', 'pdf')

    def test_pdf_incompleto_o_indice_invalido_solo_adjunto(self):
        pdf = _pdf()
        for datos in (b'%PDF-1.4 comprobante de prueba', pdf[:-20],
                      pdf.split(b'startxref')[0] + b'startxref\n1\n%%EOF'):
            self.comprobar('recibo.pdf', datos, 'application/pdf', 'pdf', 'attachment')

    def test_incompatible_activo_vacio_o_truncado_solo_binario(self):
        for nombre, datos in (
            ('recibo.pdf', b'<html>login</html>'), ('recibo.png', b'<svg onload="alert(1)"/>'),
            ('recibo.dat', b'abc'), ('vacio.jpg', b''), ('roto.jpeg', _imagen('JPEG')[:-12]),
            ('roto.png', _imagen('PNG')[:40]), ('roto.webp', _imagen('WEBP')[:24]),
        ):
            with self.subTest(nombre=nombre):
                self.comprobar(nombre, datos, 'application/octet-stream', 'bin', 'attachment')

    @override_settings(PROTECTED_LEGACY_X_ACCEL=True)
    def test_no_delegar_tipo_enganoso_ni_adjunto_al_proxy(self):
        self.comprobar('legado.pdf', _imagen('JPEG'), 'image/jpeg', 'jpg')
        self.comprobar('legado.svg', b'<svg/>', 'application/octet-stream', 'bin', 'attachment')
        ruta = self.raiz / 'legado.png'
        ruta.write_bytes(_imagen('PNG'))
        with closing(respuesta_documental(SimpleNamespace(path=ruta), comprobante_pago=True)) as respuesta:
            self.assertEqual(respuesta['X-Accel-Redirect'], '/_protected_legacy/legado.png')

    def test_no_abrir_archivo_ausente(self):
        with self.assertRaises(Http404):
            respuesta_documental(SimpleNamespace(path=self.raiz / 'ausente.pdf'), comprobante_pago=True)


class AccesoVisorTest(_StorageTemporal, TestCase):
    def setUp(self):
        super().setUp()
        usuarios = get_user_model().objects
        titular = usuarios.create_user('titular-visor')
        self.staff = usuarios.create_user('staff-visor', is_staff=True)
        credito = Credito.objects.create(usuario=titular, linea='LIBRANZA',
                                         monto_solicitado=1000000, plazo_solicitado=3)
        self.datos = _imagen('PNG')
        self.ruta = self.raiz / 'recibo.pdf'
        self.ruta.write_bytes(self.datos)
        self.pago = HistorialPago.objects.create(credito=credito, monto=100, comprobante=self.ruta.name)
        self.url = reverse('gestion:pago_comprobante', args=[self.pago.pk])

    def autorizar(self):
        self.staff.user_permissions.add(Permission.objects.get(
            content_type__app_label='gestion_creditos', codename='view_credito',
        ))
        self.client.force_login(self.staff)

    def test_boton_y_descarga_del_expediente_apuntan_al_mismo_pago(self):
        html = render_to_string('cartera_v2/file.html', {'tab': 'documentos', 'rows': [self.pago]})
        self.assertIn(f'data-preview="{self.url}"', html)
        self.assertIn(f'href="{self.url}" download', html)
        self.assertNotIn(self.ruta.name, html)

    def test_misma_ruta_y_bytes_para_consulta_y_descarga(self):
        self.autorizar()
        cabecera = self.client.head(self.url)
        self.addCleanup(finalizar_respuesta_cliente, cabecera)
        descarga = self.client.get(self.url)
        self.addCleanup(finalizar_respuesta_cliente, descarga)
        for respuesta in (cabecera, descarga):
            self.assertEqual(respuesta.status_code, 200)
            self.assertEqual(respuesta['Content-Type'], 'image/png')
            self.assertTrue(respuesta['Content-Disposition'].startswith('inline;'))
            self.assertIn('no-store', respuesta['Cache-Control'])
        self.assertEqual(b''.join(descarga.streaming_content), self.datos)

    def test_staff_ajeno_sin_permiso_no_recibe_metadatos(self):
        self.client.force_login(self.staff)
        for metodo in (self.client.head, self.client.get):
            respuesta = metodo(self.url)
            self.assertEqual(respuesta.status_code, 404)
            self.assertIn('no-store', respuesta['Cache-Control'])
            self.assertNotIn('Content-Disposition', respuesta)

    def test_pagador_de_otra_empresa_no_hereda_acceso_staff(self):
        empresa = Empresa.objects.create(nombre='Empresa visor', convenio_activo=True)
        otra = Empresa.objects.create(nombre='Otra empresa visor', convenio_activo=True)
        CreditoLibranza.objects.create(credito=self.pago.credito, empresa=empresa, cedula='1234567')
        PerfilPagador.objects.create(usuario=self.staff, empresa=otra)
        self.autorizar()
        respuesta = self.client.get(self.url)
        self.assertEqual(respuesta.status_code, 404)
        self.assertNotIn('Content-Disposition', respuesta)

    def test_sesion_cerrada_redirige_sin_documento(self):
        self.autorizar()
        self.client.logout()
        respuesta = self.client.get(self.url)
        self.assertEqual(respuesta.status_code, 302)
        self.assertNotIn('Content-Disposition', respuesta)

    def test_referencia_sin_archivo_no_se_presenta_como_pdf(self):
        self.autorizar()
        self.ruta.unlink()
        respuesta = self.client.get(self.url)
        self.assertEqual(respuesta.status_code, 404)
        self.assertNotIn('Content-Disposition', respuesta)
        self.assertIn('no-store', respuesta['Cache-Control'])

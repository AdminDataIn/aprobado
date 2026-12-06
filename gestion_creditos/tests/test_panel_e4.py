from html.parser import HTMLParser
from io import BytesIO
from urllib.parse import urlsplit, parse_qs
from django.contrib.auth import get_user_model
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from openpyxl import load_workbook
from gestion_creditos.models import Empresa
from gestion_creditos.templatetags.consola_lab import mes_serie
from .test_pagos_breb import PagoBREBBaseMixin


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            self.links.append(dict(attrs).get('href', ''))


@override_settings(ADMIN_CONSOLA_V2=True, ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False)
class ObligacionesE4(PagoBREBBaseMixin, TransactionTestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser('operador-local'))
        self.url = reverse('gestion:v2-obligaciones')

    def test_paginacion_y_excel_sobre_universo_completo(self):
        for i in range(11):
            self.empresa = Empresa.objects.create(nombre=f'Sintética {i:02d}')
            self._crear_credito(f'E4-{i:02d}')
        query = {'vista':'empresa', 'filas':10, 'orden':'referencia'}
        first = self.client.get(self.url, query)
        more = self.client.get(self.url, {**query, 'page':2})
        classic = self.client.get(reverse('gestion:obligaciones_pendientes'), query)
        self.assertEqual(first.context['resumen_gerencial'], classic.context['resumen_gerencial'])
        self.assertEqual(first.context['obligation_kpis'], more.context['obligation_kpis'])
        self.assertEqual(len(first.context['obligation_kpis']), 8)
        self.assertEqual(len(more.context['empresas_obligaciones']), 1)
        xls = self.client.get(self.url, {**query, 'exportar':'xlsx'})
        rows = list(load_workbook(BytesIO(xls.content), read_only=True).active.values)
        self.assertEqual(len(rows), 13)
        self.assertEqual(rows[-1][1], 11)
        self.assertEqual(rows[-1][5], more.context['resumen_gerencial']['total_pendiente'])

    def test_detalle_regresa_al_filtro_original(self):
        self.empresa = Empresa.objects.create(nombre='Prueba empresa E4')
        self._crear_credito('E4-A')
        q = {'vista':'empresa','empresa':self.empresa.nombre,'credito':'E4-A','orden':'referencia'}
        def links(response):
            parser=Links()
            parser.feed(response.content.decode())
            return parser.links
        go=next(link for link in links(self.client.get(self.url,q)) if 'pagina_origen=' in link)
        response=self.client.get(self.url+go)
        self.assertEqual(response.context['obligaciones'][0]['numero_credito'],'E4-A')
        back=next(link for link in links(response) if 'vista=empresa' in link and 'page=1' in link and 'pagina_origen=' not in link)
        self.assertEqual(parse_qs(urlsplit(back).query)['empresa'],[self.empresa.nombre])
        self.assertEqual(self.client.get(self.url+back).context['credito_filter'],'E4-A')

    def test_catalogo_separa_ambos_universos(self):
        r=self.client.get('/gestion/v2/reportes/financieros/',{'informe':'obligaciones'})
        self.assertContains(r,'Vencimientos por cuota')
        self.assertContains(r,self.url+'?vista=empresa')
        self.assertEqual(mes_serie('2026-06 *'),'Junio 2026 *')
        self.assertEqual(mes_serie('Pagado'),'Pagado')

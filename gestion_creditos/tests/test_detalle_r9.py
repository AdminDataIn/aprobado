from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from gestion_creditos.models import (Credito, CreditoLibranza, CuotaAmortizacion, DetalleContablePago,
                                     Empresa, HistorialPago)
from gestion_creditos.services.indicadores_catalogo import CATALOGO
from gestion_creditos.services.reporte_sme import ZONA
from gestion_creditos.services.reportes_v2 import DETAILS
from gestion_creditos.templatetags.consola_lab import cop
from .test_pagos_breb import PagoBREBBaseMixin
from .test_panel_e4 import Links


def enlaces(response):
    parser = Links()
    parser.feed(response.content.decode())
    return {params['indicador'][0]: href for href in parser.links
            if 'indicador' in (params := parse_qs(urlsplit(href).query)) and 'revision' not in params}


@override_settings(ADMIN_CONSOLA_V2=True, ADMIN_CONSOLA_V2_OPERACIONES=True,
                   ALLOWED_HOSTS=['testserver'], SECURE_SSL_REDIRECT=False,
                   PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class DetalleIndicadoresR9(PagoBREBBaseMixin, TransactionTestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser('operador-r9'))
        self.url = reverse('gestion:v2r-section', args=['financieros'])
        self.hoy = timezone.localdate(timezone=ZONA)
        self.empresa = Empresa.objects.create(nombre='Grupo R9')
        self.credito, self.parcial = self._crear_credito('R9-0001', cuota='100.25')
        self.parcial.fecha_vencimiento = self.hoy - timedelta(days=3)
        self.parcial.monto_pagado = Decimal('30.14')
        self.parcial.save(update_fields=['fecha_vencimiento', 'monto_pagado'])
        self.filtros = dict(producto='LIBRANZA', empresa=self.empresa.pk, filas=10,
                            desde=self.hoy.isoformat(), corte=self.hoy.isoformat())

    def cuota(self, n, dias, **kwargs):
        return CuotaAmortizacion.objects.create(
            credito=self.credito, numero_cuota=n, fecha_vencimiento=self.hoy + timedelta(days=dias),
            capital_a_pagar=10, interes_a_pagar=Decimal('0.03'), saldo_capital_pendiente=0,
            valor_cuota=Decimal('10.03'), **kwargs)

    def excel(self, response):
        export = self.client.get(response.context['export'])
        self.assertEqual(export.status_code, 200)
        book = load_workbook(BytesIO(export.content), read_only=True)
        columns, *rows = book.active.values
        control = dict(book['Control'].values)
        book.close()
        return [dict(zip(columns, row)) for row in rows], control

    def test_clics_universo_completo_paginacion_retorno_y_excel(self):
        hoy = self.cuota(2, 0, monto_pagado=None)
        futura = self.cuota(3, 1)
        self.cuota(4, -5, pagada=True)
        self.cuota(5, -5, monto_pagado=Decimal('10.03'))
        self.cuota(6, -5, monto_pagado=Decimal('15.01'))
        vencidas = [self.parcial.pk] + [self.cuota(n, -1).pk for n in range(7, 17)]
        for n, estado in enumerate(('ANULADO', 'PAGADO')):
            other, _ = self._crear_credito(f'R9-CERRADO-{n}')
            Credito.objects.filter(pk=other.pk).update(estado=estado)
        self._crear_credito('R9-OTRA', empresa=Empresa.objects.create(nombre='Otro grupo'))
        externo, _ = self._crear_credito('R9-PREST')
        CreditoLibranza.objects.filter(credito=externo).update(es_prestador_servicios=True)

        resumen = self.client.get(self.url, self.filtros)
        links = enlaces(resumen)
        for key, ids, amount in [('cartera_plan', vencidas + [hoy.pk, futura.pk], Decimal('190.47')),
                                 ('mora_contractual', vencidas, Decimal('170.41'))]:
            with self.subTest(key=key):
                label = CATALOGO[key].nombre
                value = next(row[1] for row in resumen.context['table'].rows if row[0] == label)
                self.assertEqual(value, amount)
                first = self.client.get(links[key])
                self.assertContains(first, f'<h2>{label}</h2>')
                self.assertContains(first, 'Créditos abiertos con plan: 1/1')
                self.assertContains(first, f'name="indicador" value="{key}"')
                self.assertEqual(first.context['pager']['count'], len(ids))
                second = self.client.get(first.context['pager']['next'], HTTP_HX_REQUEST='true')
                self.assertContains(second, cop(amount))
                self.assertEqual(second.context['metric_total'], value)
                self.assertEqual([row[4] for page in (first, second) for row, _ in page.context['rows']], ids)
                back = self.client.get(second.context['back'])
                self.assertEqual(enlaces(back)[key], links[key])
                rows, control = self.excel(second)
                self.assertEqual([r['ID cuota'] for r in rows], ids)
                self.assertEqual({r['ID crédito'] for r in rows}, {self.credito.pk})
                self.assertEqual(sum(Decimal(str(r['Residuo · COP'])) for r in rows), amount)
                self.assertEqual(Decimal(control['Total · COP']), amount)
                self.assertEqual(control['Indicador'], label)
                self.assertEqual(control['Fecha de observación'], self.hoy.isoformat())
                self.assertEqual(control['Empresa ID'], str(self.empresa.pk))

    def test_centro_de_atencion_solo_desgloses_inconsistentes(self):
        pago = HistorialPago.objects.create(credito=self.credito, monto=42, estado='EXITOSO',
                                             referencia_pago='R9-CONTROL')
        data = dict(credito=self.credito, pago=pago, monto_total_aplicado=42, capital_principal_aplicado=37,
                    comision_aplicada=2, iva_aplicado=1, interes_aplicado=2, fecha_aplicacion=timezone.now())
        DetalleContablePago.objects.create(**data, capital_aplicado=40)
        parser = Links()
        parser.feed(self.client.get('/gestion/v2/').content.decode())
        href, = [link for link in parser.links if 'cohorte=sin_cuadre' in link]
        self.assertEqual(self.client.get(href).context['table'].rows, [])
        # El residual neto es cero, pero los dos controles intermedios fallan.
        row = DetalleContablePago.objects.create(**data, capital_aplicado=41)
        detail = self.client.get(href)
        self.assertEqual([r[0] for r in detail.context['table'].rows], [row.pk])
        self.assertEqual([r['Asiento'] for r in self.excel(detail)[0]], [row.pk])

    def test_resumen_enlaza_el_mismo_indicador_y_respeta_el_corte(self):
        self.cuota(2, 0)
        params = dict(producto='LIBRANZA', corte=self.hoy.isoformat())
        home = self.client.get('/gestion/v2/', params)
        links = enlaces(home)
        for key in ('cartera_plan', 'mora_contractual', 'capital_cabecera', 'recaudo_aplicado'):
            detail = self.client.get(links[key])
            self.assertEqual(detail.context['metric_total'], Decimal(home.context['data']['indicadores'][key]['valor']))
            self.assertEqual(self.client.get(detail.context['back']).context['filters'], params)
        ayer = self.hoy - timedelta(days=1)
        self.assertNotIn('cartera_plan', enlaces(self.client.get(self.url, {'corte':ayer})))
        self.assertEqual(self.client.get(self.url, dict(informe='obligaciones', indicador='mora_contractual',
                                                        corte=ayer)).status_code, 422)

    def test_vacio_cobertura_parcial_y_revision_vinculada_al_criterio(self):
        params = dict(informe='obligaciones', indicador='mora_contractual', credito=self.credito.pk)
        original = self.client.get(self.url, params).context['export']
        self.assertEqual(self.client.get(original.replace('mora_contractual', 'cartera_plan')).status_code, 409)
        self.assertEqual(self.client.get(self.url, {**params, 'indicador':'desconocido'}).status_code, 400)
        self.assertEqual(self.client.get(self.url, {**params, 'informe':'asientos'}).status_code, 400)
        self.credito.tabla_amortizacion.update(fecha_vencimiento=self.hoy)
        self.assertEqual(self.client.get(original).status_code, 409)
        empty = self.client.get(self.url, params)
        self.assertContains(empty, 'Sin registros')
        rows, control = self.excel(empty)
        self.assertEqual((rows, Decimal(control['Total · COP'])), ([], Decimal('0.00')))
        self.credito.tabla_amortizacion.all().delete()
        self.assertNotIn('mora_contractual', enlaces(self.client.get(self.url, self.filtros)))
        self.assertContains(self.client.get(self.url, params), 'Cobertura parcial', status_code=422)

    @override_settings(LIBRANZA_AUTO_MARK_MORA_ENABLED=False)
    def test_todos_los_indicadores_navegables_concilian_con_control(self):
        paid = HistorialPago.objects.create(credito=self.credito, monto=42, estado='EXITOSO',
                                           referencia_pago='R9-PAGO')
        DetalleContablePago.objects.create(credito=self.credito, pago=paid, monto_total_aplicado=42,
            capital_aplicado=40, capital_principal_aplicado=37, comision_aplicada=2, iva_aplicado=1,
            interes_aplicado=2, fecha_aplicacion=timezone.now())
        Credito.objects.filter(pk=self.credito.pk).update(fecha_desembolso=timezone.now())
        page = self.client.get(self.url, {**self.filtros, 'filas':50})
        links = enlaces(page)
        self.assertEqual(set(links), set(DETAILS))
        for key, href in links.items():
            with self.subTest(key=key):
                spec = CATALOGO[key]
                expected = next(row[1] for row in page.context['table'].rows if row[0] == spec.nombre)
                detail = self.client.get(href)
                self.assertEqual(detail.context['metric_total'], expected)
                rows, control = self.excel(detail)
                values = [Decimal(str(r[control['Columna']])) for r in rows]
                self.assertEqual(max(values) if key == 'antiguedad' else sum(values), expected)
                self.assertEqual(Decimal(control['Total · '+spec.unidad]), expected)

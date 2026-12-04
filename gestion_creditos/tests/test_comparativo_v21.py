from datetime import date
from decimal import Decimal
from django.test import SimpleTestCase
from gestion_creditos.views.consola_v2 import comparar_meses


class ComparativoTest(SimpleTestCase):
    rows = [('2026-10', 1, Decimal('100.38')), ('2026-11', 2, Decimal('90.17'))]

    def test_historical_month_end_and_centavos(self):
        result = comparar_meses(self.rows, None, date(2026,11,30), date(2026,12,1))
        self.assertEqual(result, (date(2026,11,1),date(2026,10,1),Decimal('-10.21')))

    def test_no_partial_month_or_gap(self):
        cut = date(2026,11,30)
        self.assertIsNone(comparar_meses(self.rows, None, cut, cut))
        self.assertIsNone(comparar_meses(self.rows, date(2026,10,2), cut, date(2026,12,3)))
        self.assertIsNone(comparar_meses(self.rows, None, date(2026,11,29), date(2026,12,3)))
        self.assertIsNone(comparar_meses([('2026-09',1,10),self.rows[1]], None, cut, date(2026,12,3)))

from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from gestion_creditos.models import Credito, CuotaAmortizacion, HistorialEstado
from gestion_creditos.services.credit_lifecycle import CierreAdministrativoNoPermitido, saldar_credito_formalmente


User = get_user_model()


class CreditLifecycleTest(TestCase):
    def setUp(self):
        self.actor = User.objects.create_user(
            username='admin-close',
            email='admin-close@aprobado.test',
            password='123456',
        )
        self.cliente = User.objects.create_user(
            username='cliente-close',
            email='cliente-close@aprobado.test',
            password='123456',
            first_name='CLIENTE',
        )

    def test_cierre_heredado_bloqueado_en_ambas_lineas(self):
        credito = Credito.objects.create(
            usuario=self.cliente,
            linea=Credito.LineaCredito.EMPRENDIMIENTO,
            estado=Credito.EstadoCredito.ACTIVO,
            numero_credito='CR-CLOSE-0001',
            monto_solicitado=Decimal('1000.00'),
            monto_aprobado=Decimal('1000.00'),
            plazo_solicitado=2,
            plazo=2,
            valor_cuota=Decimal('120.00'),
            total_a_pagar=Decimal('240.00'),
            saldo_pendiente=Decimal('120.00'),
            capital_pendiente=Decimal('90.00'),
            fecha_proximo_pago=date(2026, 5, 30),
        )
        CuotaAmortizacion.objects.create(
            credito=credito,
            numero_cuota=1,
            fecha_vencimiento=date(2026, 4, 30),
            capital_a_pagar=Decimal('60.00'),
            interes_a_pagar=Decimal('60.00'),
            valor_cuota=Decimal('120.00'),
            saldo_capital_pendiente=Decimal('60.00'),
            pagada=True,
            monto_pagado=Decimal('120.00'),
            fecha_pago=timezone.now(),
        )
        CuotaAmortizacion.objects.create(
            credito=credito,
            numero_cuota=2,
            fecha_vencimiento=date(2026, 5, 30),
            capital_a_pagar=Decimal('60.00'),
            interes_a_pagar=Decimal('60.00'),
            valor_cuota=Decimal('120.00'),
            saldo_capital_pendiente=Decimal('0.00'),
            pagada=False,
        )

        for linea in (Credito.LineaCredito.EMPRENDIMIENTO, Credito.LineaCredito.ADELANTO_NOMINA):
            with self.subTest(linea=linea):
                Credito.objects.filter(pk=credito.pk).update(linea=linea)
                with self.assertRaises(CierreAdministrativoNoPermitido):
                    saldar_credito_formalmente(credito, actor=self.actor)
                credito.refresh_from_db()
                self.assertEqual(credito.estado, Credito.EstadoCredito.ACTIVO)
                self.assertEqual(credito.saldo_pendiente, Decimal('120.00'))
                self.assertEqual(credito.capital_pendiente, Decimal('90.00'))
                self.assertFalse(credito.tabla_amortizacion.get(numero_cuota=2).pagada)
                self.assertFalse(HistorialEstado.objects.filter(credito=credito).exists())

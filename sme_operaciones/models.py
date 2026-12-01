"""Reporting evidence only. None of these records applies or reverses a payment."""
from django.conf import settings
from django.db import models


class DecisionReporte(models.Model):
    credito = models.ForeignKey('gestion_creditos.Credito', on_delete=models.PROTECT)
    titular = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    comprobante = models.UUIDField(unique=True)
    version = models.CharField(max_length=60)
    finalidad = models.CharField(max_length=80)
    texto = models.TextField()
    politica_sha256 = models.CharField(max_length=64)
    aceptada = models.BooleanField()
    fecha = models.DateTimeField(auto_now_add=True)
    hasta = models.DateField()
    datos_desde = models.DateField(null=True)
    canal = models.CharField(max_length=20)


class SoporteCampo(models.Model):
    credito = models.ForeignKey('gestion_creditos.Credito', on_delete=models.PROTECT)
    operador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    corte = models.DateField()
    grupo = models.CharField(max_length=24)
    datos = models.JSONField()
    # Immutable, private vault identifier and digest, not a URL or filesystem path.
    referencia = models.CharField(max_length=96)
    sha256 = models.CharField(max_length=64)
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['credito', 'corte', 'grupo'])]
        permissions = [('conciliar_sme', 'Incorporar soportes y conciliar reportes SME'),
                       ('descargar_oficial_sme', 'Descargar plano SME autorizado')]


class GiroBancario(models.Model):
    origen = models.CharField(max_length=48)
    referencia = models.CharField(max_length=80)
    obligacion = models.CharField(max_length=20)
    fecha_valor = models.DateField()
    neto = models.DecimalField(decimal_places=2, max_digits=14)
    lote_sha256 = models.CharField(max_length=64)
    importado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    importado = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['origen', 'referencia'], name='sme_mov_banco_unico')]


class ConciliacionGiro(models.Model):
    giro = models.OneToOneField(GiroBancario, on_delete=models.PROTECT)
    credito = models.OneToOneField('gestion_creditos.Credito', on_delete=models.PROTECT)
    operador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    referencia_liquidacion = models.CharField(max_length=96)
    sha256_liquidacion = models.CharField(max_length=64)
    neto_aceptado = models.DecimalField(decimal_places=2, max_digits=14)
    fecha = models.DateTimeField(auto_now_add=True)

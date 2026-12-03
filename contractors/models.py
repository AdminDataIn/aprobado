from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import Q

from gestion_creditos.models import Empresa
from gestion_creditos.storage import documentos_solicitud_storage, private_document_storage


class SolicitudPrestadorQuerySet(models.QuerySet):
    def activas(self):
        return self.filter(~models.Exists(ArchivoSolicitudPrestador.objects.filter(solicitud_id=models.OuterRef('pk'))))


class ContractorApplication(models.Model):
    objects = SolicitudPrestadorQuerySet.as_manager()

    class Estado(models.TextChoices):
        BORRADOR = 'BORRADOR', 'Borrador'
        DOCUMENTOS_PENDIENTES = 'DOCUMENTOS_PENDIENTES', 'Documentos pendientes'
        DOCUMENTOS_CARGADOS = 'DOCUMENTOS_CARGADOS', 'Documentos cargados'
        EVALUACION_PENDIENTE = 'EVALUACION_PENDIENTE', 'Evaluación pendiente'
        EN_EVALUACION = 'EN_EVALUACION', 'En evaluación'
        EVALUACION_COMPLETADA = 'EVALUACION_COMPLETADA', 'Evaluación completada'
        PENDIENTE_APROBACION_PAGADOR = (
            'PENDIENTE_APROBACION_PAGADOR',
            'Pendiente aprobación de la empresa',
        )
        APROBADO_POR_PAGADOR = 'APROBADO_POR_PAGADOR', 'Aprobado por la empresa'
        NO_APROBADO = 'NO_APROBADO', 'No aprobado'
        PENDIENTE_FIRMA = 'PENDIENTE_FIRMA', 'Pendiente de firma'
        FIRMADO = 'FIRMADO', 'Firmado'
        # Conserva el valor persistido previamente y precisa su semántica operativa.
        EN_REVISION_MANUAL = 'EN_REVISION', 'En revisión manual'

    class EscenarioCredito(models.TextChoices):
        NUEVO_CREDITO = 'NUEVO_CREDITO', 'Nuevo credito'
        SEGUNDO_CREDITO = 'SEGUNDO_CREDITO', 'Segundo credito'
        RECOGIDA_CARTERA = 'RECOGIDA_CARTERA', 'Recogida de cartera'

    class TipoDocumento(models.TextChoices):
        CEDULA_CIUDADANIA = 'CC', 'Cedula de ciudadania'
        CEDULA_EXTRANJERIA = 'CE', 'Cedula de extranjeria'

    class TipoContrato(models.TextChoices):
        PRESTACION_SERVICIOS = 'PRESTACION_SERVICIOS', 'Prestación de servicios'
        LABORAL = 'LABORAL', 'Laboral'
        OTRO = 'OTRO', 'Otro'

    class EstadoAnalisisContractual(models.TextChoices):
        NO_SOLICITADO = 'NO_SOLICITADO', 'No solicitado'
        NO_DISPONIBLE = 'NO_DISPONIBLE', 'No disponible'
        COMPLETADO = 'COMPLETADO', 'Completado'
        CON_ADVERTENCIAS = 'CON_ADVERTENCIAS', 'Con advertencias'
        BLOQUEADO = 'BLOQUEADO', 'Bloqueado'

    class EstadoContrato(models.TextChoices):
        VIGENTE = 'VIGENTE', 'Vigente'
        VENCIDO = 'VENCIDO', 'Vencido'
        SUSPENDIDO = 'SUSPENDIDO', 'Suspendido'
        TERMINADO = 'TERMINADO', 'Terminado'
        LIQUIDADO = 'LIQUIDADO', 'Liquidado'
        NO_DETERMINABLE = 'NO_DETERMINABLE', 'No determinable'

    class FormaPago(models.TextChoices):
        MENSUAL = 'MENSUAL', 'Mensual'
        QUINCENAL = 'QUINCENAL', 'Quincenal'
        SEMANAL = 'SEMANAL', 'Semanal'
        POR_ENTREGABLE = 'POR_ENTREGABLE', 'Por entregable'
        CONTRA_FACTURA = 'CONTRA_FACTURA', 'Contra factura'
        VARIABLE = 'VARIABLE', 'Variable'
        NO_IDENTIFICADA = 'NO_IDENTIFICADA', 'No identificada'
        OTRO = 'OTRO', 'Otro'

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='solicitudes_prestadores',
    )
    empresa = models.ForeignKey(
        Empresa,
        on_delete=models.PROTECT,
        related_name='solicitudes_prestadores',
    )
    escenario_credito = models.CharField(
        max_length=32,
        choices=EscenarioCredito.choices,
        default=EscenarioCredito.NUEVO_CREDITO,
    )
    tipo_documento = models.CharField(max_length=4, choices=TipoDocumento.choices)
    numero_documento = models.CharField(max_length=20)
    nombres = models.CharField(max_length=120)
    apellidos = models.CharField(max_length=120)
    celular = models.CharField(max_length=20)
    correo = models.EmailField()
    direccion = models.CharField(max_length=255)
    cargo = models.CharField(max_length=160)
    tipo_contrato = models.CharField(
        max_length=30,
        choices=TipoContrato.choices,
        default=TipoContrato.PRESTACION_SERVICIOS,
    )
    fecha_inicio_contrato = models.DateField(null=True, blank=True)
    fecha_fin_contrato = models.DateField(null=True, blank=True)
    duracion_contrato_meses = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text='Duracion contractual explicita en meses calendario.',
    )
    estado_contractual_declarado = models.CharField(
        max_length=20,
        choices=EstadoContrato.choices,
        default=EstadoContrato.NO_DETERMINABLE,
    )
    valor_total_contrato = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0.00'))],
    )
    valor_pendiente_cobrar = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0.00'))],
    )
    valor_pagado_contrato = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0.00'))],
    )
    forma_pago = models.CharField(
        max_length=24,
        choices=FormaPago.choices,
        default=FormaPago.NO_IDENTIFICADA,
    )
    frecuencia_pago = models.CharField(max_length=120, blank=True)
    valor_mensual_contractual = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0.00'))],
    )
    evidencia_forma_pago = models.CharField(max_length=500, blank=True)
    confianza_forma_pago = models.DecimalField(
        max_digits=5,
        decimal_places=4,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0')), MaxValueValidator(Decimal('1'))],
    )
    fuente_forma_pago = models.CharField(max_length=40, blank=True)
    observaciones_contrato = models.TextField(blank=True)
    monto_solicitado = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    plazo_meses = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
    )
    version_configuracion_financiera_simulacion = models.CharField(max_length=80, blank=True)
    version_politica_simulacion = models.CharField(max_length=80, blank=True)
    monto_simulado = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
    )
    plazo_simulado_meses = models.PositiveSmallIntegerField(null=True, blank=True)
    tasa_mensual_simulacion = models.DecimalField(
        max_digits=8,
        decimal_places=4,
        null=True,
        blank=True,
    )
    monto_maximo_configuracion_simulacion = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
    )
    plazo_maximo_configuracion_simulacion = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
    )
    simulada_en = models.DateTimeField(null=True, blank=True)
    acepta_terminos = models.BooleanField(default=False)
    acepta_politica_privacidad = models.BooleanField(default=False)
    autoriza_analisis_contractual_asistido = models.BooleanField(default=False)
    autoriza_consulta_centrales = models.BooleanField(default=False)
    estado_analisis_contractual = models.CharField(
        max_length=24,
        choices=EstadoAnalisisContractual.choices,
        default=EstadoAnalisisContractual.NO_SOLICITADO,
    )
    metadata_analisis_contractual = models.JSONField(default=dict, blank=True)
    fecha_analisis_contractual = models.DateTimeField(null=True, blank=True)
    estado = models.CharField(
        max_length=32,
        choices=Estado.choices,
        default=Estado.DOCUMENTOS_PENDIENTES,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Solicitud de prestador'
        verbose_name_plural = 'Solicitudes de prestadores'
        indexes = [
            models.Index(fields=['usuario', '-created_at'], name='prestador_usuario_fecha_idx'),
            models.Index(fields=['empresa', 'estado'], name='prestador_empresa_estado_idx'),
            models.Index(fields=['numero_documento'], name='prestador_documento_idx'),
        ]

    def __str__(self):
        return f'{self.nombres} {self.apellidos} - {self.numero_documento}'

    def save(self, *args, **kwargs):
        campos = kwargs.get('update_fields')
        actualiza_empresa = campos is None or bool({'empresa', 'empresa_id'}.intersection(campos))
        anterior = (type(self).objects.filter(pk=self.pk).values_list('empresa_id', flat=True).first()
                    if self.pk and actualiza_empresa else None)
        if self._state.adding or (actualiza_empresa and anterior != self.empresa_id):
            from gestion_creditos.services.restriccion_empresa import validar_nueva_solicitud
            with transaction.atomic():
                Empresa.objects.select_for_update().get(pk=self.empresa_id)
                validar_nueva_solicitud(self.empresa_id, 'PRESTADORES')
                return super().save(*args, **kwargs)
        return super().save(*args, **kwargs)

    @property
    def nombre_completo(self):
        return f'{self.nombres} {self.apellidos}'.strip()


class ArchivoSolicitudPrestador(models.Model):
    solicitud = models.OneToOneField(ContractorApplication, on_delete=models.PROTECT,
                                    related_name='archivo_operativo')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    archivada_en = models.DateTimeField(auto_now_add=True)
    motivo = models.CharField(max_length=500)

    class Meta:
        permissions = [('can_archive_contractor_application', 'Puede archivar solicitudes de prestadores')]


class IngresoNetoVerificadoPrestador(models.Model):
    class Accion(models.TextChoices):
        VERIFICADO = 'VERIFICADO', 'Verificado'
        INVALIDADO = 'INVALIDADO', 'Invalidado'

    solicitud = models.ForeignKey(ContractorApplication, on_delete=models.PROTECT,
                                  related_name='ingresos_netos_verificados')
    version = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    accion = models.CharField(max_length=12, choices=Accion.choices)
    fuente = models.CharField(max_length=24, default='MANUAL_VERIFICADA', editable=False)
    monto = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True,
                                validators=[MinValueValidator(Decimal('0.01'))])
    fecha_corte = models.DateField(null=True, blank=True)
    vigente_hasta = models.DateField(null=True, blank=True)
    verificado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                       related_name='ingresos_prestador_verificados')
    verificado_en = models.DateTimeField(auto_now_add=True)
    evidencias = models.JSONField(default=list, blank=True)
    observacion = models.CharField(max_length=1000)

    class Meta:
        ordering = ['-version']
        permissions = [('can_verify_contractor_net_income', 'Puede verificar e invalidar ingreso neto de prestadores')]
        constraints = [
            models.UniqueConstraint(fields=['solicitud', 'version'], name='unique_prestador_ingreso_version'),
            models.CheckConstraint(condition=Q(version__gte=1), name='prestador_ingreso_version_positiva'),
            models.CheckConstraint(condition=(
                Q(accion='VERIFICADO', monto__isnull=False, monto__gt=0, fecha_corte__isnull=False, vigente_hasta__isnull=False)
                | Q(accion='INVALIDADO', monto__isnull=True, fecha_corte__isnull=True, vigente_hasta__isnull=True)
            ), name='prestador_ingreso_datos_accion'),
        ]

    def clean(self):
        super().clean()
        if self.fuente != 'MANUAL_VERIFICADA' or not str(self.observacion).strip():
            raise ValidationError('Se requiere fuente manual y observacion interna.')
        if self.accion == self.Accion.VERIFICADO:
            if not self.evidencias or not self.fecha_corte or not self.vigente_hasta:
                raise ValidationError('La verificacion requiere evidencia y vigencia explicitas.')
            if self.vigente_hasta < self.fecha_corte:
                raise ValidationError('La vigencia no puede preceder al corte.')

    def save(self, *args, **kwargs):
        if not getattr(self, '_registro_por_servicio', False):
            raise ValidationError('Registra una nueva version mediante el servicio de ingreso neto.')
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError('Una version de ingreso neto es inmutable.')
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('El ingreso neto conserva su historial; registra una invalidacion.')

    def __str__(self):
        return f'Solicitud {self.solicitud_id} / ingreso v{self.version}'


class EvaluacionPrestadorJob(models.Model):
    """Durable delivery state, separate from immutable credit evaluation evidence."""

    class Estado(models.TextChoices):
        PENDIENTE_PUBLICACION = 'PENDIENTE_PUBLICACION', 'Pendiente de publicacion'
        ENCOLADA = 'ENCOLADA', 'Encolada'
        EN_EJECUCION = 'EN_EJECUCION', 'En ejecucion'
        FINALIZADA = 'FINALIZADA', 'Finalizada'
        REQUIERE_REVISION = 'REQUIERE_REVISION', 'Requiere revision'
        SUSPENDIDA_OPERATIVA = 'SUSPENDIDA_OPERATIVA', 'Suspendida'
        OBSOLETA = 'OBSOLETA', 'Obsoleta'

    solicitud = models.ForeignKey(ContractorApplication, on_delete=models.PROTECT, related_name='evaluacion_jobs')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    clave_contexto = models.CharField(max_length=64, unique=True)
    contexto = models.JSONField(default=dict)
    estado = models.CharField(max_length=24, choices=Estado.choices, default=Estado.PENDIENTE_PUBLICACION)
    codigo_operativo = models.CharField(max_length=64, blank=True)
    intentos_publicacion = models.PositiveIntegerField(default=0)
    proxima_publicacion = models.DateTimeField()
    publicada_en = models.DateTimeField(null=True, blank=True)
    iniciada_en = models.DateTimeField(null=True, blank=True)
    finalizada_en = models.DateTimeField(null=True, blank=True)
    lease_hasta = models.DateTimeField(null=True, blank=True)
    generacion = models.PositiveIntegerField(default=0)
    auditoria = models.ForeignKey('PredecisionPrestadorAudit', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=['estado', 'proxima_publicacion'], name='prest_job_dispatch_idx')]


class PredecisionPrestadorAudit(models.Model):
    class EstadoEjecucion(models.TextChoices):
        PENDIENTE = 'PENDIENTE', 'Pendiente'
        EN_PROCESO = 'EN_PROCESO', 'En proceso'
        COMPLETADA = 'COMPLETADA', 'Completada'
        ERROR_CONTROLADO = 'ERROR_CONTROLADO', 'Error controlado'

    class Resultado(models.TextChoices):
        NO_EVALUABLE = 'NO_EVALUABLE', 'No evaluable'
        REQUIERE_REVISION_MANUAL = 'REQUIERE_REVISION_MANUAL', 'Requiere revisión manual'
        BLOQUEADO_READ_ONLY = 'BLOQUEADO_READ_ONLY', 'Bloqueado read-only'
        PREAPROBADO_READ_ONLY = 'PREAPROBADO_READ_ONLY', 'Preaprobado read-only'
        ERROR_CONTROLADO = 'ERROR_CONTROLADO', 'Error controlado'

    solicitud = models.ForeignKey(
        ContractorApplication,
        on_delete=models.PROTECT,
        related_name='auditorias_predecision',
    )
    version_datos = models.CharField(max_length=64)
    clave_idempotencia = models.CharField(max_length=64, unique=True)
    estado_ejecucion = models.CharField(
        max_length=24,
        choices=EstadoEjecucion.choices,
        default=EstadoEjecucion.PENDIENTE,
    )
    resultado = models.CharField(
        max_length=32,
        choices=Resultado.choices,
        default=Resultado.NO_EVALUABLE,
    )
    score = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    version_score = models.CharField(max_length=80, blank=True)
    version_politica = models.CharField(max_length=80)
    version_configuracion_financiera = models.CharField(max_length=80, blank=True)
    tasa_mensual_configuracion = models.DecimalField(
        max_digits=8,
        decimal_places=4,
        null=True,
        blank=True,
    )
    monto_maximo_configuracion = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
    )
    plazo_maximo_configuracion = models.PositiveSmallIntegerField(null=True, blank=True)
    snapshot_midecisor = models.ForeignKey(
        'integrations.ConsultaDatacreditoSnapshot',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='auditorias_prestador_midecisor',
    )
    snapshot_hdcplus = models.ForeignKey(
        'integrations.ConsultaDatacreditoSnapshot',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='auditorias_prestador_hdcplus',
    )
    estado_midecisor = models.CharField(max_length=24, blank=True)
    estado_hdcplus = models.CharField(max_length=24, blank=True)
    evaluacion_centrales_completa = models.BooleanField(default=False)
    version_calculo_ingreso = models.CharField(max_length=80, blank=True)
    metodo_ingreso_contractual = models.CharField(max_length=40, blank=True)
    ingreso_contractual_mensual = models.DecimalField(
        max_digits=14, decimal_places=2, null=True, blank=True
    )
    cuota_mensual_hdc = models.DecimalField(
        max_digits=14, decimal_places=2, null=True, blank=True
    )
    cuota_nueva_estimada = models.DecimalField(
        max_digits=14, decimal_places=2, null=True, blank=True
    )
    relacion_carga_ingreso = models.DecimalField(
        max_digits=8, decimal_places=5, null=True, blank=True
    )
    capacidad_disponible = models.DecimalField(
        max_digits=14, decimal_places=2, null=True, blank=True
    )
    razones = models.JSONField(default=list, blank=True)
    alertas = models.JSONField(default=list, blank=True)
    bloqueos = models.JSONField(default=list, blank=True)
    snapshot_entrada = models.JSONField(default=dict, blank=True)
    snapshot_salida = models.JSONField(default=dict, blank=True)
    error_codigo = models.CharField(max_length=80, blank=True)
    error_etapa = models.CharField(max_length=80, blank=True)
    iniciada_en = models.DateTimeField()
    finalizada_en = models.DateTimeField(null=True, blank=True)
    creada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='auditorias_predecision_prestador_creadas',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'contractors_predecisionprestadoraudit_v2'
        ordering = ['-created_at', '-id']
        verbose_name = 'Auditoría de predecisión de prestador'
        verbose_name_plural = 'Auditorías de predecisión de prestadores'
        indexes = [
            models.Index(fields=['solicitud', '-created_at'], name='prest_audit_solic_fecha_idx'),
            models.Index(fields=['resultado'], name='prest_audit_resultado_idx'),
            models.Index(fields=['estado_ejecucion'], name='prest_audit_ejecucion_idx'),
        ]
        permissions = [
            (
                'can_evaluate_contractor_application',
                'Puede ejecutar la evaluacion formal de prestadores',
            ),
        ]

    def save(self, *args, **kwargs):
        if self.pk:
            estado_anterior = type(self).objects.filter(pk=self.pk).values_list(
                'estado_ejecucion', flat=True
            ).first()
            if estado_anterior == self.EstadoEjecucion.COMPLETADA:
                raise ValidationError('Una auditoría completada es inmutable.')
        return super().save(*args, **kwargs)

    def __str__(self):
        return f'Evaluación {self.id} - solicitud {self.solicitud_id}'


class ReciboAvisoEstadoPrestador(models.Model):
    """Resultado de transporte, no certificacion de lectura ni estado financiero."""

    class Estado(models.TextChoices):
        PENDIENTE = 'PENDIENTE'
        ENCOLADO = 'ENCOLADO'
        RESERVADO = 'RESERVADO'
        ACEPTADO = 'ACEPTADO'
        NO_ACEPTADO = 'NO_ACEPTADO'
        INCIERTO = 'INCIERTO'
        BLOQUEADO = 'BLOQUEADO'

    historial = models.OneToOneField('gestion_creditos.HistorialEstado', on_delete=models.PROTECT)
    titular = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    estado = models.CharField(max_length=20, choices=Estado.choices, default=Estado.PENDIENTE)
    intentos = models.PositiveIntegerField(default=0)
    actualizado_en = models.DateTimeField(auto_now=True)


class TimelinePrestador(models.Model):
    class TipoEvento(models.TextChoices):
        SOLICITUD_REGISTRADA = 'SOLICITUD_REGISTRADA', 'Solicitud registrada'
        EVALUACION_PENDIENTE = 'EVALUACION_PENDIENTE', 'Evaluación pendiente'
        EVALUACION_INICIADA = 'EVALUACION_INICIADA', 'Evaluación iniciada'
        EVALUACION_COMPLETADA = 'EVALUACION_COMPLETADA', 'Evaluación completada'
        REVISION_MANUAL_REQUERIDA = 'REVISION_MANUAL_REQUERIDA', 'Revisión manual requerida'
        DATOS_MODIFICADOS = 'DATOS_MODIFICADOS', 'Datos modificados'
        DATACREDITO_REUTILIZADO = 'DATACREDITO_REUTILIZADO', 'DataCrédito reutilizado'
        DATACREDITO_CONSULTADO = 'DATACREDITO_CONSULTADO', 'DataCrédito consultado'
        DATACREDITO_ERROR = 'DATACREDITO_ERROR', 'Error DataCrédito'

        REVISION_CREADA = 'REVISION_CREADA', 'Revision creada'
        REVISION_ASIGNADA = 'REVISION_ASIGNADA', 'Revision asignada'
        REVISION_INICIADA = 'REVISION_INICIADA', 'Revision iniciada'
        SUBSANACION_SOLICITADA = 'SUBSANACION_SOLICITADA', 'Subsanacion solicitada'
        SUBSANACION_ATENDIDA = 'SUBSANACION_ATENDIDA', 'Subsanacion atendida'
        VALIDACION_EMPRESA_SOLICITADA = (
            'VALIDACION_EMPRESA_SOLICITADA',
            'Validacion de empresa solicitada',
        )
        EVALUACION_REINTENTADA = 'EVALUACION_REINTENTADA', 'Evaluacion reintentada'
        REVISION_RESUELTA = 'REVISION_RESUELTA', 'Revision resuelta'
        REVISION_CANCELADA = 'REVISION_CANCELADA', 'Revision cancelada'
        APROBACION_INTERNA_CREADA = (
            'APROBACION_INTERNA_CREADA',
            'Aprobacion interna creada',
        )
        APROBACION_INTERNA_INICIADA = (
            'APROBACION_INTERNA_INICIADA',
            'Aprobacion interna iniciada',
        )
        APROBADA_PARA_ORIGINAR = (
            'APROBADA_PARA_ORIGINAR',
            'Aprobada para originar',
        )
        DEVUELTA_A_REVISION = 'DEVUELTA_A_REVISION', 'Devuelta a revision'
        CERRADA_SIN_ORIGINAR = 'CERRADA_SIN_ORIGINAR', 'Cerrada sin originar'
        APROBACION_INTERNA_CANCELADA = (
            'APROBACION_INTERNA_CANCELADA',
            'Aprobacion interna cancelada',
        )
        ORIGINACION_INICIADA = 'ORIGINACION_INICIADA', 'Originacion iniciada'
        ORIGINACION_COMPLETADA = 'ORIGINACION_COMPLETADA', 'Originacion completada'
        ORIGINACION_REUTILIZADA = 'ORIGINACION_REUTILIZADA', 'Originacion reutilizada'
        ORIGINACION_ERROR_CONTROLADO = (
            'ORIGINACION_ERROR_CONTROLADO',
            'Error controlado de originacion',
        )
        FORMALIZACION_INICIADA = 'FORMALIZACION_INICIADA', 'Formalizacion iniciada'
        PAGARE_GENERADO = 'PAGARE_GENERADO', 'Pagare generado'
        IDENTIDAD_VALIDADA_FIRMA = (
            'IDENTIDAD_VALIDADA_FIRMA',
            'Identidad validada para firma',
        )
        ENVIO_FIRMA_INICIADO = 'ENVIO_FIRMA_INICIADO', 'Envio a firma iniciado'
        PENDIENTE_FIRMA = 'PENDIENTE_FIRMA', 'Pendiente de firma'
        FIRMA_CONFIRMADA = 'FIRMA_CONFIRMADA', 'Firma confirmada'
        FIRMA_ERROR_CONTROLADO = (
            'FIRMA_ERROR_CONTROLADO',
            'Error controlado de firma',
        )
        FORMALIZACION_REUTILIZADA = (
            'FORMALIZACION_REUTILIZADA',
            'Formalizacion reutilizada',
        )
        NOVEDAD_OPERATIVA_GENERADA = (
            'NOVEDAD_OPERATIVA_GENERADA',
            'Novedad operativa generada',
        )
        NOVEDAD_OPERATIVA_ENVIO_INICIADO = (
            'NOVEDAD_OPERATIVA_ENVIO_INICIADO',
            'Envio de novedad operativa iniciado',
        )
        NOVEDAD_OPERATIVA_ENVIADA = (
            'NOVEDAD_OPERATIVA_ENVIADA',
            'Novedad operativa enviada',
        )
        NOVEDAD_OPERATIVA_RECIBIDA = (
            'NOVEDAD_OPERATIVA_RECIBIDA',
            'Novedad operativa recibida',
        )
        NOVEDAD_OPERATIVA_GESTIONADA = (
            'NOVEDAD_OPERATIVA_GESTIONADA',
            'Novedad operativa gestionada',
        )
        NOVEDAD_OPERATIVA_ERROR = (
            'NOVEDAD_OPERATIVA_ERROR',
            'Error de novedad operativa',
        )
        NOVEDAD_OPERATIVA_REENVIO = (
            'NOVEDAD_OPERATIVA_REENVIO',
            'Reenvio de novedad operativa',
        )
        APROBACION_PAGADOR_PENDIENTE = (
            'APROBACION_PAGADOR_PENDIENTE',
            'Aprobacion de empresa pendiente',
        )
        APROBACION_PAGADOR_REGISTRADA = (
            'APROBACION_PAGADOR_REGISTRADA',
            'Decision de empresa registrada',
        )

    solicitud = models.ForeignKey(
        ContractorApplication,
        on_delete=models.PROTECT,
        related_name='timeline_operativo',
    )
    tipo_evento = models.CharField(max_length=40, choices=TipoEvento.choices)
    titulo = models.CharField(max_length=160)
    descripcion = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    visible_cliente = models.BooleanField(default=False)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='timeline_prestador_creado',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'contractors_timelineprestador_v2'
        ordering = ['-created_at', '-id']
        verbose_name = 'Evento de timeline de prestador'
        verbose_name_plural = 'Timeline de prestadores'
        indexes = [
            models.Index(fields=['solicitud', '-created_at'], name='prest_timeline_solic_idx'),
            models.Index(fields=['tipo_evento', '-created_at'], name='prest_timeline_tipo_idx'),
        ]

    def __str__(self):
        return f'{self.tipo_evento} - solicitud {self.solicitud_id}'


class AprobacionInternaPrestador(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = 'PENDIENTE', 'Pendiente'
        EN_ANALISIS = 'EN_ANALISIS', 'En analisis'
        APROBADA_PARA_ORIGINAR = (
            'APROBADA_PARA_ORIGINAR',
            'Aprobada para originar',
        )
        DEVUELTA_A_REVISION = 'DEVUELTA_A_REVISION', 'Devuelta a revision'
        CERRADA_SIN_ORIGINAR = 'CERRADA_SIN_ORIGINAR', 'Cerrada sin originar'
        CANCELADA = 'CANCELADA', 'Cancelada'

    class Decision(models.TextChoices):
        APROBAR_PARA_ORIGINAR = (
            'APROBAR_PARA_ORIGINAR',
            'Aprobar para originar',
        )
        DEVOLVER_A_REVISION = 'DEVOLVER_A_REVISION', 'Devolver a revision'
        CERRAR_SIN_ORIGINAR = 'CERRAR_SIN_ORIGINAR', 'Cerrar sin originar'
        CANCELAR = 'CANCELAR', 'Cancelar'

    class Motivo(models.TextChoices):
        DATOS_MODIFICADOS = 'DATOS_MODIFICADOS', 'Datos modificados'
        CONTRATO_NO_VIGENTE = 'CONTRATO_NO_VIGENTE', 'Contrato no vigente'
        EMPRESA_SIN_CONVENIO = 'EMPRESA_SIN_CONVENIO', 'Empresa sin convenio activo'
        POLITICA_CAMBIO = 'POLITICA_CAMBIO', 'Cambio de politica'
        CONFIGURACION_FINANCIERA_CAMBIO = (
            'CONFIGURACION_FINANCIERA_CAMBIO',
            'Cambio de configuracion financiera',
        )
        SIMULACION_INVALIDA = 'SIMULACION_INVALIDA', 'Simulacion no vigente'
        AUTORIZACION_NO_VIGENTE = (
            'AUTORIZACION_NO_VIGENTE',
            'Autorizacion DataCredito no vigente',
        )
        SNAPSHOT_NO_VIGENTE = (
            'SNAPSHOT_NO_VIGENTE',
            'Snapshot DataCredito no vigente',
        )
        REVISION_ACTIVA = 'REVISION_ACTIVA', 'Revision manual activa'
        SUBSANACION_PENDIENTE = (
            'SUBSANACION_PENDIENTE',
            'Subsanacion pendiente',
        )
        CIERRE_OPERATIVO = 'CIERRE_OPERATIVO', 'Cierre operativo'
        CANCELACION_ADMINISTRATIVA = (
            'CANCELACION_ADMINISTRATIVA',
            'Cancelacion administrativa',
        )
        OTRA_VALIDACION_CONTROLADA = (
            'OTRA_VALIDACION_CONTROLADA',
            'Otra validacion controlada',
        )

    solicitud = models.ForeignKey(
        ContractorApplication,
        on_delete=models.PROTECT,
        related_name='aprobaciones_internas',
    )
    auditoria_predecision = models.ForeignKey(
        PredecisionPrestadorAudit,
        on_delete=models.PROTECT,
        related_name='aprobaciones_internas',
    )
    revision_manual = models.ForeignKey(
        'RevisionManualPrestador',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='aprobaciones_internas',
    )
    estado = models.CharField(
        max_length=28,
        choices=Estado.choices,
        default=Estado.PENDIENTE,
    )
    decision = models.CharField(max_length=28, choices=Decision.choices, blank=True)
    motivo = models.CharField(max_length=40, choices=Motivo.choices, blank=True)
    comentario_interno = models.TextField(blank=True)

    version_datos = models.CharField(max_length=64)
    version_politica = models.CharField(max_length=80)
    version_configuracion_financiera = models.CharField(max_length=80)
    tasa_mensual_snapshot = models.DecimalField(max_digits=8, decimal_places=4)

    monto_solicitado_snapshot = models.DecimalField(max_digits=14, decimal_places=2)
    monto_maximo_score_snapshot = models.DecimalField(
        max_digits=14, decimal_places=2, null=True, blank=True
    )
    monto_maximo_politica_snapshot = models.DecimalField(
        max_digits=14, decimal_places=2
    )
    monto_maximo_capacidad_snapshot = models.DecimalField(
        max_digits=14, decimal_places=2, null=True, blank=True
    )
    monto_maximo_contrato_snapshot = models.DecimalField(
        max_digits=14, decimal_places=2
    )
    monto_maximo_financiero_snapshot = models.DecimalField(
        max_digits=14, decimal_places=2
    )
    monto_maximo_evaluado = models.DecimalField(max_digits=14, decimal_places=2)
    monto_autorizado = models.DecimalField(max_digits=14, decimal_places=2)

    plazo_solicitado_snapshot = models.PositiveSmallIntegerField()
    plazo_maximo_score_snapshot = models.PositiveSmallIntegerField(null=True, blank=True)
    plazo_maximo_politica_snapshot = models.PositiveSmallIntegerField()
    plazo_maximo_contrato_snapshot = models.PositiveSmallIntegerField()
    plazo_maximo_financiero_snapshot = models.PositiveSmallIntegerField()
    plazo_maximo_evaluado = models.PositiveSmallIntegerField()
    plazo_autorizado = models.PositiveSmallIntegerField()

    creada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='aprobaciones_internas_prestador_creadas',
    )
    decidida_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='aprobaciones_internas_prestador_decididas',
    )
    creada_en = models.DateTimeField(auto_now_add=True)
    decidida_en = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-creada_en', '-id']
        verbose_name = 'Aprobacion interna de prestador'
        verbose_name_plural = 'Aprobaciones internas de prestadores'
        indexes = [
            models.Index(fields=['estado', '-creada_en'], name='prest_aprob_estado_idx'),
            models.Index(fields=['solicitud', '-creada_en'], name='prest_aprob_solic_idx'),
            models.Index(fields=['decidida_por', '-decidida_en'], name='prest_aprob_actor_idx'),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['auditoria_predecision'],
                name='unique_aprobacion_interna_auditoria',
            ),
            models.UniqueConstraint(
                fields=['solicitud'],
                condition=Q(estado__in=[
                    'PENDIENTE',
                    'EN_ANALISIS',
                    'APROBADA_PARA_ORIGINAR',
                ]),
                name='unique_aprobacion_interna_activa',
            ),
        ]
        permissions = [
            (
                'can_view_contractor_internal_approval',
                'Puede ver aprobaciones internas de prestadores',
            ),
            (
                'can_decide_contractor_internal_approval',
                'Puede decidir aprobaciones internas de prestadores',
            ),
            (
                'can_close_contractor_internal_approval',
                'Puede cerrar aprobaciones internas de prestadores',
            ),
            (
                'can_originate_contractor_credit',
                'Puede originar creditos de prestadores aprobados internamente',
            ),
        ]

    def __str__(self):
        return f'Aprobacion interna {self.id} - solicitud {self.solicitud_id}'


class AprobacionPagadorPrestador(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = 'PENDIENTE', 'Pendiente'
        APROBADO = 'APROBADO', 'Aprobado'
        RECHAZADO = 'RECHAZADO', 'Rechazado'
        REQUIERE_AJUSTE = 'REQUIERE_AJUSTE', 'Requiere ajuste'
        INVALIDADA = 'INVALIDADA', 'Invalidada'

    class Motivo(models.TextChoices):
        CONFIRMACION_COMPLETA = 'CONFIRMACION_COMPLETA', 'Confirmación completa'
        CONTRATO_NO_VIGENTE = 'CONTRATO_NO_VIGENTE', 'Contrato no vigente'
        VINCULO_NO_CONFIRMADO = 'VINCULO_NO_CONFIRMADO', 'Vínculo no confirmado'
        FORMA_PAGO_NO_MENSUAL = (
            'FORMA_PAGO_NO_MENSUAL',
            'Forma de pago no mensual',
        )
        VALORES_INCONSISTENTES = 'VALORES_INCONSISTENTES', 'Valores inconsistentes'
        SIN_CAPACIDAD_OPERATIVA = (
            'SIN_CAPACIDAD_OPERATIVA',
            'Sin capacidad operativa de pago',
        )
        DATOS_MODIFICADOS = 'DATOS_MODIFICADOS', 'Datos modificados'
        OTRO = 'OTRO', 'Otro'

    solicitud = models.ForeignKey(
        ContractorApplication,
        on_delete=models.PROTECT,
        related_name='aprobaciones_pagador',
    )
    aprobacion_interna = models.OneToOneField(
        AprobacionInternaPrestador,
        on_delete=models.PROTECT,
        related_name='aprobacion_pagador',
    )
    empresa = models.ForeignKey(
        Empresa,
        on_delete=models.PROTECT,
        related_name='aprobaciones_prestadores',
    )
    estado = models.CharField(
        max_length=24,
        choices=Estado.choices,
        default=Estado.PENDIENTE,
    )
    motivo = models.CharField(max_length=40, choices=Motivo.choices, blank=True)
    observacion = models.TextField(blank=True)
    version_datos = models.CharField(max_length=64)
    version_solicitud = models.PositiveIntegerField(default=1)
    confirma_vinculo = models.BooleanField(default=False)
    confirma_contrato_vigente = models.BooleanField(default=False)
    confirma_forma_pago_mensual = models.BooleanField(default=False)
    confirma_valores_contractuales = models.BooleanField(default=False)
    confirma_capacidad_operativa = models.BooleanField(default=False)
    acepta_gestionar_pago = models.BooleanField(default=False)
    snapshot_condiciones = models.JSONField(default=dict, blank=True)
    decidida_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='aprobaciones_pagador_prestadores',
    )
    decidida_en = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at', '-id']
        verbose_name = 'Aprobación de pagador para prestador'
        verbose_name_plural = 'Aprobaciones de pagador para prestadores'
        indexes = [
            models.Index(fields=['empresa', 'estado'], name='prest_pagador_emp_estado_idx'),
            models.Index(fields=['solicitud', '-created_at'], name='prest_pagador_solic_idx'),
        ]
        permissions = [
            (
                'can_decide_contractor_payer_approval',
                'Puede decidir aprobaciones de prestadores como pagador',
            ),
        ]

    def __str__(self):
        return f'Aprobacion pagador {self.id} - solicitud {self.solicitud_id}'


class FormalizacionCreditoPrestador(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = 'PENDIENTE', 'Pendiente'
        PREPARANDO_DOCUMENTO = 'PREPARANDO_DOCUMENTO', 'Preparando documento'
        DOCUMENTO_GENERADO = 'DOCUMENTO_GENERADO', 'Documento generado'
        PENDIENTE_VALIDACION_IDENTIDAD = (
            'PENDIENTE_VALIDACION_IDENTIDAD',
            'Pendiente de validacion de identidad',
        )
        IDENTIDAD_VALIDADA = 'IDENTIDAD_VALIDADA', 'Identidad validada'
        ENVIANDO_A_FIRMA = 'ENVIANDO_A_FIRMA', 'Enviando a firma'
        PENDIENTE_FIRMA = 'PENDIENTE_FIRMA', 'Pendiente de firma'
        FIRMADO = 'FIRMADO', 'Firmado'
        ERROR_CONTROLADO = 'ERROR_CONTROLADO', 'Error controlado'
        CANCELADO = 'CANCELADO', 'Cancelado'

    class EstadoIdentidad(models.TextChoices):
        PENDIENTE = 'IDENTIDAD_PENDIENTE', 'Identidad pendiente'
        VALIDADA = 'IDENTIDAD_VALIDADA', 'Identidad validada'
        EXPIRADA = 'IDENTIDAD_EXPIRADA', 'Identidad expirada'
        FALLIDA = 'IDENTIDAD_FALLIDA', 'Identidad fallida'

    origen_credito_prestador = models.OneToOneField(
        'gestion_creditos.OrigenCreditoPrestador',
        on_delete=models.PROTECT,
        related_name='formalizacion_prestador',
    )
    credito = models.OneToOneField(
        'gestion_creditos.Credito',
        on_delete=models.PROTECT,
        related_name='formalizacion_prestador',
    )
    credito_libranza = models.OneToOneField(
        'gestion_creditos.CreditoLibranza',
        on_delete=models.PROTECT,
        related_name='formalizacion_prestador',
    )
    pagare = models.OneToOneField(
        'gestion_creditos.Pagare',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='formalizacion_prestador',
    )
    estado = models.CharField(
        max_length=40,
        choices=Estado.choices,
        default=Estado.PENDIENTE,
    )
    clave_idempotencia = models.CharField(max_length=220, unique=True)
    version_origen = models.CharField(max_length=64)
    proveedor_firma = models.CharField(max_length=30, default='ZAPSIGN')
    proveedor_document_id_hash = models.CharField(
        max_length=64,
        unique=True,
        null=True,
        blank=True,
    )
    estado_identidad = models.CharField(
        max_length=28,
        choices=EstadoIdentidad.choices,
        default=EstadoIdentidad.PENDIENTE,
    )
    identidad_usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='identidades_firma_prestador',
    )
    identidad_referencia_hash = models.CharField(
        max_length=64,
        unique=True,
        null=True,
        blank=True,
    )
    identidad_validada_en = models.DateTimeField(null=True, blank=True)
    identidad_expira_en = models.DateTimeField(null=True, blank=True)
    identidad_selfie_validada = models.BooleanField(default=False)
    identidad_documento_validada = models.BooleanField(default=False)
    identidad_firmante_coincide = models.BooleanField(default=False)
    identidad_evidencia_hash = models.CharField(max_length=64, blank=True)
    firma_facial = models.JSONField(default=dict, db_default={}, blank=True, editable=False)
    intentos_firma = models.PositiveSmallIntegerField(default=0)
    enviada_firma_en = models.DateTimeField(null=True, blank=True)
    firmada_en = models.DateTimeField(null=True, blank=True)
    error_codigo = models.CharField(max_length=80, blank=True)
    error_etapa = models.CharField(max_length=80, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='formalizaciones_prestador_creadas',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at', '-id']
        verbose_name = 'Formalizacion de credito de prestador'
        verbose_name_plural = 'Formalizaciones de creditos de prestadores'
        indexes = [
            models.Index(fields=['estado', '-created_at'], name='prest_form_estado_idx'),
            models.Index(fields=['estado_identidad', '-created_at'], name='prest_form_ident_idx'),
        ]
        permissions = [
            (
                'can_prepare_contractor_formalization',
                'Puede preparar formalizaciones de prestadores',
            ),
            (
                'can_retry_contractor_signature',
                'Puede reintentar firmas de prestadores',
            ),
            (
                'can_view_contractor_formalization',
                'Puede ver formalizaciones de prestadores',
            ),
            (
                'can_prepare_contractor_transfer',
                'Puede preparar transferencia de creditos de prestadores',
            ),
            (
                'can_confirm_contractor_disbursement',
                'Puede confirmar desembolso de creditos de prestadores',
            ),
        ]

    def __str__(self):
        return f'Formalizacion {self.id} - credito {self.credito_id}'


class ExpedienteMutuoV2(models.Model):
    """Immutable review artifact, separate from the legally current Pagare."""

    id = models.UUIDField(default=uuid4, primary_key=True, editable=False)
    formalizacion = models.ForeignKey(FormalizacionCreditoPrestador, on_delete=models.PROTECT,
                                    related_name='expedientes_mutuo_v2')
    version = models.CharField(max_length=80)
    pdf = models.FileField(upload_to='mutuo_v2_borradores/', storage=private_document_storage)
    sha256_pdf = models.CharField(max_length=64)
    huella_manifest = models.CharField(max_length=64)
    manifest = models.JSONField()
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=('formalizacion', 'version'), name='prest_mutuo_v2_version_unica'),
        ]


class EvidenciaDesembolsoMutuoV2(models.Model):
    """Structured reconciliation of an existing Core event; never activates a credit."""

    expediente = models.OneToOneField(ExpedienteMutuoV2, on_delete=models.PROTECT, related_name='evidencia_desembolso')
    historial = models.OneToOneField('gestion_creditos.HistorialEstado', on_delete=models.PROTECT)
    referencia_bancaria = models.CharField(max_length=100)
    fecha_valor = models.DateField()
    importe_abonado = models.DecimalField(max_digits=16, decimal_places=2)
    cuenta_destino_huella = models.CharField(max_length=64)
    soporte_sha256 = models.CharField(max_length=64)
    conciliado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    conciliado_en = models.DateTimeField(auto_now_add=True)

    @property
    def estado_conciliacion(self):
        return 'CONCILIADO'  # Pending and mismatched receipts do not enter this registry.

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(condition=Q(importe_abonado__gt=0), name='prest_mutuo_abono_positivo'),
            models.UniqueConstraint(models.functions.Upper(models.functions.Trim('referencia_bancaria')),
                                    name='prest_mutuo_referencia_unica'),
            models.UniqueConstraint(fields=('soporte_sha256',), name='prest_mutuo_soporte_unico'),
        ]


class EnsayoFirmaMutuoV2(models.Model):
    """Receipt and audit data from the isolated transport, never provider evidence."""

    expediente = models.OneToOneField(ExpedienteMutuoV2, on_delete=models.PROTECT, related_name='ensayo_firma')
    titular = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    operador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    vinculo_huella = models.CharField(max_length=64)
    autorizada_en = models.DateTimeField(auto_now_add=True)
    evidencia = models.JSONField(default=dict)
    aceptaciones_calendario = models.JSONField(default=list)
    pdf_firmado = models.FileField(upload_to='mutuo_v2_firmados_sinteticos/', storage=private_document_storage,
                                  blank=True)

    class Meta:
        default_permissions = ()


class NovedadOperativaPrestador(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE_ENVIO = 'PENDIENTE_ENVIO', 'Pendiente de envio'
        ENVIANDO = 'ENVIANDO', 'Enviando'
        ENVIADA = 'ENVIADA', 'Enviada'
        RECIBIDA = 'RECIBIDA', 'Recibida'
        GESTIONADA = 'GESTIONADA', 'Gestionada'
        ERROR_CONTROLADO = 'ERROR_CONTROLADO', 'Error controlado'
        CANCELADA = 'CANCELADA', 'Cancelada'

    class TipoNovedad(models.TextChoices):
        CREDITO_PRESTADOR_FORMALIZADO = (
            'CREDITO_PRESTADOR_FORMALIZADO',
            'Credito de prestador formalizado',
        )

    class CanalEnvio(models.TextChoices):
        EMAIL = 'EMAIL', 'Correo electronico'

    formalizacion = models.OneToOneField(
        FormalizacionCreditoPrestador,
        on_delete=models.PROTECT,
        related_name='novedad_operativa',
    )
    credito = models.OneToOneField(
        'gestion_creditos.Credito',
        on_delete=models.PROTECT,
        related_name='novedad_operativa_prestador',
    )
    credito_libranza = models.OneToOneField(
        'gestion_creditos.CreditoLibranza',
        on_delete=models.PROTECT,
        related_name='novedad_operativa_prestador',
    )
    empresa = models.ForeignKey(
        Empresa,
        on_delete=models.PROTECT,
        related_name='novedades_operativas_prestadores',
    )
    clave_idempotencia = models.CharField(max_length=220, unique=True)
    estado = models.CharField(
        max_length=24,
        choices=Estado.choices,
        default=Estado.PENDIENTE_ENVIO,
    )
    tipo_novedad = models.CharField(
        max_length=40,
        choices=TipoNovedad.choices,
        default=TipoNovedad.CREDITO_PRESTADOR_FORMALIZADO,
    )
    canal_envio = models.CharField(
        max_length=20,
        choices=CanalEnvio.choices,
        default=CanalEnvio.EMAIL,
    )
    intentos_envio = models.PositiveSmallIntegerField(default=0)
    destinatarios_hash = models.JSONField(default=list, blank=True)
    destinatarios_enmascarados = models.JSONField(default=list, blank=True)
    enviada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='novedades_operativas_prestador_enviadas',
    )
    recibida_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='novedades_operativas_prestador_recibidas',
    )
    gestionada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='novedades_operativas_prestador_gestionadas',
    )
    generada_en = models.DateTimeField(auto_now_add=True)
    enviada_en = models.DateTimeField(null=True, blank=True)
    recibida_en = models.DateTimeField(null=True, blank=True)
    gestionada_en = models.DateTimeField(null=True, blank=True)
    error_codigo = models.CharField(max_length=80, blank=True)
    error_etapa = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at', '-id']
        verbose_name = 'Novedad operativa de prestador'
        verbose_name_plural = 'Novedades operativas de prestadores'
        indexes = [
            models.Index(fields=['estado', '-created_at'], name='prest_nov_estado_idx'),
            models.Index(fields=['empresa', '-created_at'], name='prest_nov_empresa_idx'),
        ]
        permissions = [
            (
                'can_create_contractor_operational_notice',
                'Puede crear novedades operativas de prestadores',
            ),
            (
                'can_retry_contractor_operational_notice',
                'Puede reintentar novedades operativas de prestadores',
            ),
            (
                'can_view_contractor_operational_notice',
                'Puede ver novedades operativas de prestadores',
            ),
            (
                'can_acknowledge_contractor_operational_notice',
                'Puede confirmar y gestionar novedades operativas de prestadores',
            ),
        ]

    def __str__(self):
        return f'Novedad operativa {self.id} - credito {self.credito_id}'


class RevisionManualPrestador(models.Model):
    class Estado(models.TextChoices):
        ABIERTA = 'ABIERTA', 'Abierta'
        ASIGNADA = 'ASIGNADA', 'Asignada'
        EN_ANALISIS = 'EN_ANALISIS', 'En analisis'
        PENDIENTE_SOLICITANTE = 'PENDIENTE_SOLICITANTE', 'Pendiente del solicitante'
        PENDIENTE_VALIDACION_EMPRESA = (
            'PENDIENTE_VALIDACION_EMPRESA',
            'Pendiente de validacion de empresa',
        )
        RESUELTA = 'RESUELTA', 'Resuelta'
        CANCELADA = 'CANCELADA', 'Cancelada'

    class Motivo(models.TextChoices):
        CONTRATO_NO_DETERMINABLE = 'CONTRATO_NO_DETERMINABLE', 'Contrato no determinable'
        CONTRATO_SUSPENDIDO = 'CONTRATO_SUSPENDIDO', 'Contrato suspendido'
        CONTRATO_VENCIDO = 'CONTRATO_VENCIDO', 'Contrato vencido'
        DOCUMENTOS_INCOMPLETOS = 'DOCUMENTOS_INCOMPLETOS', 'Documentos incompletos'
        IDENTIDAD_INCONSISTENTE = 'IDENTIDAD_INCONSISTENTE', 'Identidad inconsistente'
        CAPACIDAD_NO_DETERMINABLE = (
            'CAPACIDAD_NO_DETERMINABLE',
            'Capacidad no determinable',
        )
        CAPACIDAD_EXCEDIDA = 'CAPACIDAD_EXCEDIDA', 'Capacidad excedida'
        DATACREDITO_NO_DISPONIBLE = (
            'DATACREDITO_NO_DISPONIBLE',
            'Validacion externa no disponible',
        )
        DATACREDITO_ERROR = 'DATACREDITO_ERROR', 'Error de validacion externa'
        DATOS_MODIFICADOS = 'DATOS_MODIFICADOS', 'Datos modificados'
        POLITICA_INCOMPATIBLE = 'POLITICA_INCOMPATIBLE', 'Politica incompatible'
        VALIDACION_EMPRESA_REQUERIDA = (
            'VALIDACION_EMPRESA_REQUERIDA',
            'Validacion de empresa requerida',
        )
        OTRA_REVISION_CONTROLADA = (
            'OTRA_REVISION_CONTROLADA',
            'Otra revision controlada',
        )

    class Prioridad(models.TextChoices):
        BAJA = 'BAJA', 'Baja'
        MEDIA = 'MEDIA', 'Media'
        ALTA = 'ALTA', 'Alta'
        CRITICA = 'CRITICA', 'Critica'

    class Resultado(models.TextChoices):
        CONTINUAR_EVALUACION = 'CONTINUAR_EVALUACION', 'Continuar evaluacion'
        SOLICITAR_NUEVO_CONTRATO = (
            'SOLICITAR_NUEVO_CONTRATO',
            'Solicitar nuevo contrato',
        )
        SOLICITAR_DOCUMENTO = 'SOLICITAR_DOCUMENTO', 'Solicitar documento'
        SOLICITAR_CORRECCION_INFORMACION = (
            'SOLICITAR_CORRECCION_INFORMACION',
            'Solicitar correccion de informacion',
        )
        SOLICITAR_VALIDACION_EMPRESA = (
            'SOLICITAR_VALIDACION_EMPRESA',
            'Solicitar validacion de empresa',
        )
        MANTENER_BLOQUEO = 'MANTENER_BLOQUEO', 'Mantener bloqueo'
        CERRAR_SIN_CONTINUAR = 'CERRAR_SIN_CONTINUAR', 'Cerrar sin continuar'

    solicitud = models.ForeignKey(
        ContractorApplication,
        on_delete=models.PROTECT,
        related_name='revisiones_manuales',
    )
    auditoria_predecision = models.ForeignKey(
        PredecisionPrestadorAudit,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='revisiones_manuales',
    )
    estado = models.CharField(max_length=36, choices=Estado.choices, default=Estado.ABIERTA)
    motivo = models.CharField(max_length=40, choices=Motivo.choices)
    prioridad = models.CharField(
        max_length=12,
        choices=Prioridad.choices,
        default=Prioridad.MEDIA,
    )
    asignado_a = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='revisiones_prestador_asignadas',
    )
    creada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='revisiones_prestador_creadas',
    )
    resuelta_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='revisiones_prestador_resueltas',
    )
    comentario_interno = models.TextField(blank=True)
    resultado = models.CharField(max_length=44, choices=Resultado.choices, blank=True)
    creada_en = models.DateTimeField(auto_now_add=True)
    asignada_en = models.DateTimeField(null=True, blank=True)
    resuelta_en = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-creada_en', '-id']
        verbose_name = 'Revision manual de prestador'
        verbose_name_plural = 'Revisiones manuales de prestadores'
        indexes = [
            models.Index(fields=['estado', 'prioridad', '-creada_en'], name='prest_rev_estado_prio_idx'),
            models.Index(fields=['solicitud', '-creada_en'], name='prest_rev_solic_fecha_idx'),
            models.Index(fields=['asignado_a', 'estado'], name='prest_rev_asignado_idx'),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['solicitud', 'motivo'],
                condition=Q(estado__in=[
                    'ABIERTA',
                    'ASIGNADA',
                    'EN_ANALISIS',
                    'PENDIENTE_SOLICITANTE',
                    'PENDIENTE_VALIDACION_EMPRESA',
                ]),
                name='unique_revision_activa_solic_motivo',
            ),
        ]
        permissions = [
            ('can_view_contractor_review_queue', 'Puede ver la bandeja de revision de prestadores'),
            ('can_assign_contractor_review', 'Puede asignar revisiones de prestadores'),
            ('can_resolve_contractor_review', 'Puede resolver revisiones de prestadores'),
            ('can_request_contractor_correction', 'Puede solicitar correcciones a prestadores'),
            ('can_view_contractor_score_details', 'Puede ver el detalle de score de prestadores'),
        ]

    def save(self, *args, **kwargs):
        if self.pk:
            anterior = type(self).objects.filter(pk=self.pk).values_list('estado', flat=True).first()
            if anterior == self.Estado.RESUELTA:
                raise ValidationError('Una revision resuelta es inmutable.')
        return super().save(*args, **kwargs)

    def __str__(self):
        return f'Revision {self.id} - solicitud {self.solicitud_id}'


class RequerimientoSubsanacionPrestador(models.Model):
    class Tipo(models.TextChoices):
        NUEVO_CONTRATO = 'NUEVO_CONTRATO', 'Nuevo contrato'
        ACTUALIZAR_CONTRATO = 'ACTUALIZAR_CONTRATO', 'Actualizar contrato'
        DOCUMENTO_IDENTIDAD = 'DOCUMENTO_IDENTIDAD', 'Documento de identidad'
        DOCUMENTO_CONTRACTUAL = 'DOCUMENTO_CONTRACTUAL', 'Documento contractual'
        CERTIFICACION_BANCARIA = 'CERTIFICACION_BANCARIA', 'Certificacion bancaria'
        INFORMACION_CONTRACTUAL = 'INFORMACION_CONTRACTUAL', 'Informacion contractual'
        INFORMACION_PERSONAL = 'INFORMACION_PERSONAL', 'Informacion personal'

    class Estado(models.TextChoices):
        PENDIENTE = 'PENDIENTE', 'Pendiente'
        ATENDIDO = 'ATENDIDO', 'Atendido'
        VALIDADO = 'VALIDADO', 'Validado'
        RECHAZADO = 'RECHAZADO', 'Rechazado'
        CANCELADO = 'CANCELADO', 'Cancelado'

    solicitud = models.ForeignKey(
        ContractorApplication,
        on_delete=models.PROTECT,
        related_name='requerimientos_subsanacion',
    )
    revision = models.ForeignKey(
        RevisionManualPrestador,
        on_delete=models.PROTECT,
        related_name='requerimientos_subsanacion',
    )
    tipo = models.CharField(max_length=32, choices=Tipo.choices)
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.PENDIENTE)
    mensaje_publico = models.CharField(max_length=500)
    detalle_interno = models.TextField(blank=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='subsanaciones_prestador_creadas',
    )
    creado_en = models.DateTimeField(auto_now_add=True)
    atendido_en = models.DateTimeField(null=True, blank=True)
    cerrado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-creado_en', '-id']
        verbose_name = 'Requerimiento de subsanacion de prestador'
        verbose_name_plural = 'Requerimientos de subsanacion de prestadores'
        indexes = [
            models.Index(fields=['solicitud', 'estado'], name='prest_subsan_solic_estado_idx'),
            models.Index(fields=['revision', '-creado_en'], name='prest_subsan_revision_idx'),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['solicitud', 'tipo'],
                condition=Q(estado='PENDIENTE'),
                name='unique_subsanacion_pendiente_tipo',
            ),
        ]

    def __str__(self):
        return f'{self.get_tipo_display()} - solicitud {self.solicitud_id}'


class AutorizacionConsultaDatacreditoPrestador(models.Model):
    solicitud = models.ForeignKey(
        ContractorApplication,
        on_delete=models.PROTECT,
        related_name='autorizaciones_datacredito',
    )
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='autorizaciones_datacredito_prestador',
    )
    autorizada = models.BooleanField()
    version_texto = models.CharField(max_length=80)
    texto_hash = models.CharField(max_length=64)
    aceptada_en = models.DateTimeField()
    ip_hash = models.CharField(max_length=64, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'contractors_autorizaciondatacredito_v2'
        ordering = ['-aceptada_en', '-id']
        verbose_name = 'Autorización DataCrédito de prestador'
        verbose_name_plural = 'Autorizaciones DataCrédito de prestadores'
        constraints = [
            models.UniqueConstraint(
                fields=[
                    'solicitud',
                    'usuario',
                    'autorizada',
                    'version_texto',
                    'texto_hash',
                ],
                name='unique_autorizacion_datacredito_v2',
            ),
        ]
        indexes = [
            models.Index(
                fields=['solicitud', '-aceptada_en'],
                name='prest_auth_dc_solic_idx',
            ),
            models.Index(
                fields=['version_texto', 'texto_hash'],
                name='prest_auth_dc_version_idx',
            ),
        ]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError('La evidencia de autorización es inmutable.')
        return super().save(*args, **kwargs)

    def __str__(self):
        estado = 'autorizada' if self.autorizada else 'no autorizada'
        return f'Solicitud {self.solicitud_id} - {self.version_texto} - {estado}'


class ConfiguracionSimuladorPrestador(models.Model):
    activo = models.BooleanField(default=True)
    nombre = models.CharField(max_length=120, default='Simulador Prestadores')
    version = models.CharField(
        max_length=80,
        blank=True,
        help_text='Version administrativa de la configuracion financiera.',
    )
    monto_minimo = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('1000000'))
    monto_maximo = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('10000000'))
    plazo_minimo_meses = models.PositiveSmallIntegerField(default=3)
    plazo_maximo_meses = models.PositiveSmallIntegerField(default=8)
    tasa_mensual = models.DecimalField(
        max_digits=8,
        decimal_places=4,
        default=Decimal('1.9000'),
        help_text='Tasa efectiva mensual expresada como porcentaje. Ejemplo: 1.9.',
    )
    porcentaje_originacion = models.DecimalField(
        max_digits=8,
        decimal_places=4,
        default=Decimal('10.0000'),
        help_text='Porcentaje aplicado sobre el monto solicitado. Ejemplo: 10.',
    )
    porcentaje_iva_originacion = models.DecimalField(
        max_digits=8,
        decimal_places=4,
        default=Decimal('19.0000'),
        help_text='IVA sobre el costo de originación. Ejemplo: 19.',
    )
    porcentaje_fondo_garantia = models.DecimalField(
        max_digits=8,
        decimal_places=4,
        default=Decimal('2.0000'),
        help_text='Fondo de garantía, IVA incluido, sobre el monto solicitado.',
    )
    porcentaje_seguro_vida_primera_cuota = models.DecimalField(
        max_digits=8,
        decimal_places=4,
        default=Decimal('0.3711'),
        help_text='Seguro de vida de la primera cuota sobre el monto solicitado.',
    )
    texto_nota_simulacion = models.TextField(
        blank=True,
        default='',
        help_text='Nota informativa opcional mostrada debajo de la simulación.',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at', '-id']
        constraints = [
            models.UniqueConstraint(
                fields=['version'],
                condition=~Q(version=''),
                name='unique_simulador_prestador_version',
            ),
            models.UniqueConstraint(
                fields=['activo'],
                condition=Q(activo=True),
                name='unique_simulador_prestador_activo',
            ),
        ]
        verbose_name = 'Configuración del simulador de prestadores'
        verbose_name_plural = 'Configuraciones del simulador de prestadores'

    def __str__(self):
        return self.nombre

    def clean(self):
        super().clean()
        errores = {}
        if self.monto_minimo > self.monto_maximo:
            errores['monto_maximo'] = 'El monto maximo no puede ser menor al monto minimo.'
        if self.plazo_minimo_meses > self.plazo_maximo_meses:
            errores['plazo_maximo_meses'] = (
                'El plazo maximo no puede ser menor al plazo minimo.'
            )
        if self.activo and not self.version:
            errores['version'] = 'Una configuracion activa debe estar versionada.'
        if errores:
            raise ValidationError(errores)
        self._validar_inmutabilidad_si_fue_usada()

    def _validar_inmutabilidad_si_fue_usada(self):
        if not self.pk:
            return
        anterior = type(self).objects.filter(pk=self.pk).first()
        if anterior is None or not anterior.version:
            return
        if not PredecisionPrestadorAudit.objects.filter(
            version_configuracion_financiera=anterior.version,
        ).exists():
            return
        campos_semanticos = (
            'version', 'monto_minimo', 'monto_maximo', 'plazo_minimo_meses',
            'plazo_maximo_meses', 'tasa_mensual', 'porcentaje_originacion',
            'porcentaje_iva_originacion', 'porcentaje_fondo_garantia',
            'porcentaje_seguro_vida_primera_cuota', 'texto_nota_simulacion',
        )
        if any(getattr(anterior, campo) != getattr(self, campo) for campo in campos_semanticos):
            raise ValidationError(
                'Una configuracion financiera usada en auditorias no puede cambiar de '
                'significado; crea una nueva version.'
            )


class ConfiguracionScorePrestador(models.Model):
    class AccionExcesoCapacidad(models.TextChoices):
        BLOQUEAR = 'BLOQUEAR', 'Bloquear en modo read-only'
        REVISION = 'REVISION', 'Enviar a revision manual'

    class AccionDisponibilidadCentrales(models.TextChoices):
        PERMITIR_PARCIAL = 'PERMITIR_PARCIAL', 'Permitir evaluacion parcial'
        REVISION_MANUAL = 'REVISION_MANUAL', 'Enviar a revision manual'
        NO_EVALUABLE = 'NO_EVALUABLE', 'Marcar como no evaluable'

    politica_ingreso_evaluable = models.JSONField(default=dict, db_default={}, blank=True)
    nombre = models.CharField(max_length=120)
    version = models.CharField(max_length=80, unique=True)
    activa = models.BooleanField(default=False)
    fecha_vigencia_desde = models.DateField()
    fecha_vigencia_hasta = models.DateField(null=True, blank=True)
    configuracion_financiera = models.ForeignKey(
        ConfiguracionSimuladorPrestador,
        on_delete=models.PROTECT,
        related_name='politicas_score',
        null=True,
        blank=True,
        help_text='Configuracion financiera exacta aplicable a esta politica.',
    )

    peso_datacredito = models.DecimalField(max_digits=6, decimal_places=5)
    peso_midecisor = models.DecimalField(
        max_digits=6,
        decimal_places=5,
        null=True,
        blank=True,
        help_text='Peso MiDecisor para politicas duales. Nulo conserva la politica historica.',
    )
    peso_hdcplus = models.DecimalField(
        max_digits=6,
        decimal_places=5,
        null=True,
        blank=True,
        help_text='Peso HDCPlus/comportamiento para politicas duales.',
    )
    peso_capacidad = models.DecimalField(max_digits=6, decimal_places=5)
    peso_comportamiento = models.DecimalField(max_digits=6, decimal_places=5)
    peso_riesgo = models.DecimalField(max_digits=6, decimal_places=5)
    peso_referencias = models.DecimalField(max_digits=6, decimal_places=5)

    score_premium_min = models.PositiveSmallIntegerField(default=850)
    score_alta_min = models.PositiveSmallIntegerField(default=750)
    score_media_min = models.PositiveSmallIntegerField(default=680)
    score_entrada_min = models.PositiveSmallIntegerField(default=600)
    cuota_ingreso_maxima = models.DecimalField(
        max_digits=6,
        decimal_places=5,
        validators=[MinValueValidator(Decimal('0')), MaxValueValidator(Decimal('1'))],
    )
    tolerancia_ingreso_contractual = models.DecimalField(
        max_digits=6,
        decimal_places=5,
        default=Decimal('0.15000'),
        validators=[MinValueValidator(Decimal('0')), MaxValueValidator(Decimal('1'))],
        help_text='Diferencia relativa tolerada entre ingreso explícito y derivado.',
    )
    monto_maximo_politica = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    plazo_maximo_politica = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)],
    )
    tasa_mensual_referencia = models.DecimalField(
        max_digits=8,
        decimal_places=4,
        validators=[MinValueValidator(Decimal('0'))],
        help_text='Porcentaje mensual de referencia. Ejemplo: 2.2000.',
    )
    penalizacion_geolocalizacion = models.PositiveSmallIntegerField(default=80)
    umbral_geolocalizacion = models.PositiveSmallIntegerField(default=600)
    mora_bloqueo_dias = models.PositiveSmallIntegerField(default=90)
    consultas_recientes_revision = models.PositiveSmallIntegerField(default=6)
    requiere_referencias = models.BooleanField(default=False)
    permite_redistribuir_pesos_faltantes = models.BooleanField(default=False)
    requiere_midecisor = models.BooleanField(default=True)
    requiere_hdcplus = models.BooleanField(default=False)
    permite_evaluar_sin_hdc = models.BooleanField(default=True)
    permite_evaluar_sin_midecisor = models.BooleanField(default=False)
    accion_sin_informacion_centrales = models.CharField(
        max_length=24,
        choices=AccionDisponibilidadCentrales.choices,
        default=AccionDisponibilidadCentrales.REVISION_MANUAL,
    )
    accion_error_transitorio_centrales = models.CharField(
        max_length=24,
        choices=AccionDisponibilidadCentrales.choices,
        default=AccionDisponibilidadCentrales.REVISION_MANUAL,
    )
    accion_error_permanente_centrales = models.CharField(
        max_length=24,
        choices=AccionDisponibilidadCentrales.choices,
        default=AccionDisponibilidadCentrales.NO_EVALUABLE,
    )
    vigencia_midecisor_dias = models.PositiveSmallIntegerField(default=30)
    vigencia_hdcplus_dias = models.PositiveSmallIntegerField(default=30)
    accion_exceso_capacidad = models.CharField(
        max_length=16,
        choices=AccionExcesoCapacidad.choices,
        default=AccionExcesoCapacidad.REVISION,
    )
    version_score = models.CharField(max_length=80)
    version_politica = models.CharField(max_length=80)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-fecha_vigencia_desde', '-id']
        verbose_name = 'Configuracion de score de prestadores'
        verbose_name_plural = 'Configuraciones de score de prestadores'
        permissions = [
            (
                'can_activate_contractor_score_policy',
                'Puede activar politicas de score de prestadores',
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['activa'],
                condition=Q(activa=True),
                name='unique_score_prestador_activo',
            ),
        ]

    def clean(self):
        super().clean()
        from contractors.politica_ingresos import validar_politica_ingreso
        if self.politica_ingreso_evaluable != {}:
            validar_politica_ingreso(self.politica_ingreso_evaluable)
        if self.usa_fuentes_duales:
            if self.peso_midecisor is None or self.peso_hdcplus is None:
                raise ValidationError(
                    'Una politica dual requiere pesos explicitos para MiDecisor y HDCPlus.'
                )
            pesos = (
                self.peso_midecisor,
                self.peso_hdcplus,
                self.peso_capacidad,
                self.peso_comportamiento,
                self.peso_riesgo,
                self.peso_referencias,
            )
        else:
            pesos = (
                self.peso_datacredito,
                self.peso_capacidad,
                self.peso_comportamiento,
                self.peso_riesgo,
                self.peso_referencias,
            )
        if any(peso is None or peso < 0 or peso > 1 for peso in pesos):
            raise ValidationError('Cada peso debe estar entre 0 y 1.')
        if abs(sum(pesos, Decimal('0')) - Decimal('1')) > Decimal('0.00001'):
            raise ValidationError('Los pesos del score deben sumar 1.00000.')
        if not (
            1000 >= self.score_premium_min > self.score_alta_min
            > self.score_media_min > self.score_entrada_min >= 0
        ):
            raise ValidationError('Los umbrales deben ser descendentes y estar entre 0 y 1000.')
        if self.umbral_geolocalizacion > 1000:
            raise ValidationError({'umbral_geolocalizacion': 'El umbral no puede superar 1000.'})
        if self.fecha_vigencia_hasta and self.fecha_vigencia_hasta < self.fecha_vigencia_desde:
            raise ValidationError('La fecha final de vigencia no puede ser anterior a la inicial.')
        if self.requiere_hdcplus and self.permite_evaluar_sin_hdc:
            raise ValidationError(
                'HDCPlus no puede ser obligatorio y opcional al mismo tiempo.'
            )
        if self.requiere_midecisor and self.permite_evaluar_sin_midecisor:
            raise ValidationError(
                'MiDecisor no puede ser obligatorio y opcional al mismo tiempo.'
            )
        if self.activa:
            if not self.configuracion_financiera_id:
                raise ValidationError({
                    'configuracion_financiera': (
                        'Una politica activa requiere configuracion financiera vinculada.'
                    ),
                })
            configuracion = self.configuracion_financiera
            if not configuracion.activo or not configuracion.version:
                raise ValidationError({
                    'configuracion_financiera': (
                        'La configuracion financiera debe estar activa y versionada.'
                    ),
                })
            inconsistencias = []
            if self.monto_maximo_politica > configuracion.monto_maximo:
                inconsistencias.append('monto maximo superior al financiero')
            if self.plazo_maximo_politica > configuracion.plazo_maximo_meses:
                inconsistencias.append('plazo maximo superior al financiero')
            if self.tasa_mensual_referencia != configuracion.tasa_mensual:
                inconsistencias.append('tasa mensual')
            if inconsistencias:
                raise ValidationError({
                    'configuracion_financiera': (
                        'La politica no coincide con su configuracion financiera: '
                        + ', '.join(inconsistencias)
                        + '.'
                    ),
                })
        self._validar_inmutabilidad_si_fue_usada()

    def _validar_inmutabilidad_si_fue_usada(self):
        if not self.pk:
            return
        anterior = type(self).objects.filter(pk=self.pk).first()
        publicada = bool(anterior and CambioPoliticaScorePrestadorAudit.objects.filter(
            politica_nueva=anterior, snapshot_nuevo__ingreso_publicado=True,
        ).exists())
        if publicada and any(getattr(anterior, c) != getattr(self, c)
                             for c in ('fecha_vigencia_desde', 'fecha_vigencia_hasta')):
            raise ValidationError('La vigencia publicada requiere una nueva version de politica.')
        if anterior is None or not (
            PredecisionPrestadorAudit.objects.filter(version_politica=anterior.version_politica).exists()
            or publicada
        ):
            return
        campos_semanticos = (
            'politica_ingreso_evaluable',
            'version', 'peso_datacredito', 'peso_capacidad', 'peso_comportamiento',
            'peso_riesgo', 'peso_referencias', 'score_premium_min', 'score_alta_min',
            'score_media_min', 'score_entrada_min', 'cuota_ingreso_maxima',
            'tolerancia_ingreso_contractual',
            'monto_maximo_politica', 'plazo_maximo_politica',
            'tasa_mensual_referencia', 'penalizacion_geolocalizacion',
            'umbral_geolocalizacion', 'mora_bloqueo_dias',
            'consultas_recientes_revision', 'requiere_referencias',
            'permite_redistribuir_pesos_faltantes', 'accion_exceso_capacidad',
            'version_score', 'version_politica', 'configuracion_financiera_id',
            'peso_midecisor', 'peso_hdcplus', 'requiere_midecisor',
            'requiere_hdcplus', 'permite_evaluar_sin_hdc',
            'permite_evaluar_sin_midecisor',
            'accion_sin_informacion_centrales',
            'accion_error_transitorio_centrales',
            'accion_error_permanente_centrales', 'vigencia_midecisor_dias',
            'vigencia_hdcplus_dias',
        )
        if any(getattr(anterior, campo) != getattr(self, campo) for campo in campos_semanticos):
            raise ValidationError(
                'Una politica usada en auditorias no puede cambiar de significado; crea una nueva version.'
            )

    def __str__(self):
        return f'{self.nombre} ({self.version})'

    @property
    def usa_fuentes_duales(self):
        return bool(
            self.requiere_hdcplus
            or self.peso_midecisor is not None
            or self.peso_hdcplus is not None
        )


class CambioPoliticaScorePrestadorAudit(models.Model):
    class Accion(models.TextChoices):
        ACTIVACION = 'ACTIVACION', 'Activacion'
        REACTIVACION = 'REACTIVACION', 'Reactivacion'
        SIN_CAMBIO = 'SIN_CAMBIO', 'Sin cambio'

    politica_anterior = models.ForeignKey(
        ConfiguracionScorePrestador,
        on_delete=models.PROTECT,
        related_name='cambios_como_politica_anterior',
        null=True,
        blank=True,
    )
    politica_nueva = models.ForeignKey(
        ConfiguracionScorePrestador,
        on_delete=models.PROTECT,
        related_name='cambios_como_politica_nueva',
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='cambios_politica_score_prestador',
    )
    motivo = models.TextField()
    fecha = models.DateTimeField(auto_now_add=True)
    accion = models.CharField(max_length=16, choices=Accion.choices)
    snapshot_anterior = models.JSONField(default=dict, blank=True)
    snapshot_nuevo = models.JSONField(default=dict)
    clave_idempotencia = models.CharField(max_length=64, unique=True)

    class Meta:
        ordering = ['-fecha', '-id']
        verbose_name = 'Auditoria de cambio de politica de score de prestadores'
        verbose_name_plural = 'Auditorias de cambios de politica de score de prestadores'

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError('La auditoria de cambio de politica es inmutable.')
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('La auditoria de cambio de politica es inmutable.')

    def __str__(self):
        return f'{self.accion}: {self.politica_nueva.version}'


class BandaScorePrestador(models.Model):
    class Nombre(models.TextChoices):
        PREMIUM = 'PREMIUM', 'Premium'
        ALTA = 'ALTA', 'Alta'
        MEDIA = 'MEDIA', 'Media'
        ENTRADA = 'ENTRADA', 'Entrada'
        REVISION = 'REVISION', 'Revision'

    class Resultado(models.TextChoices):
        PREAPROBADO_READ_ONLY = 'PREAPROBADO_READ_ONLY', 'Preaprobado read-only'
        REQUIERE_REVISION_MANUAL = 'REQUIERE_REVISION_MANUAL', 'Requiere revision manual'

    configuracion = models.ForeignKey(
        ConfiguracionScorePrestador,
        on_delete=models.PROTECT,
        related_name='bandas',
    )
    nombre = models.CharField(max_length=16, choices=Nombre.choices)
    score_min = models.PositiveSmallIntegerField()
    score_max = models.PositiveSmallIntegerField(null=True, blank=True)
    monto_maximo = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0'))],
    )
    plazo_maximo = models.PositiveSmallIntegerField(default=0)
    resultado = models.CharField(max_length=32, choices=Resultado.choices)
    orden = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ['orden', '-score_min']
        verbose_name = 'Banda de score de prestadores'
        verbose_name_plural = 'Bandas de score de prestadores'
        constraints = [
            models.UniqueConstraint(
                fields=['configuracion', 'nombre'],
                name='unique_banda_score_prestador_nombre',
            ),
            models.UniqueConstraint(
                fields=['configuracion', 'orden'],
                name='unique_banda_score_prestador_orden',
            ),
            models.CheckConstraint(
                condition=Q(score_min__lte=1000),
                name='banda_score_prestador_min_lte_1000',
            ),
            models.CheckConstraint(
                condition=Q(score_max__isnull=True) | Q(score_max__lte=1000),
                name='banda_score_prestador_max_lte_1000',
            ),
        ]

    def clean(self):
        super().clean()
        limite_superior = 1000 if self.score_max is None else self.score_max
        if self.score_min > limite_superior:
            raise ValidationError('El score minimo no puede superar el maximo.')
        if not self.configuracion_id:
            return
        if self.plazo_maximo > self.configuracion.plazo_maximo_politica:
            raise ValidationError({
                'plazo_maximo': 'El plazo de la banda no puede superar el de la politica.',
            })
        if self.monto_maximo > self.configuracion.monto_maximo_politica:
            raise ValidationError({
                'monto_maximo': 'El monto de la banda no puede superar el de la politica.',
            })
        bandas = type(self).objects.filter(configuracion_id=self.configuracion_id)
        if self.pk:
            bandas = bandas.exclude(pk=self.pk)
        if bandas.filter(
            score_min__lte=limite_superior,
        ).filter(Q(score_max__isnull=True) | Q(score_max__gte=self.score_min)).exists():
            raise ValidationError('El rango de score se solapa con otra banda configurada.')
        if self.pk:
            anterior = type(self).objects.select_related('configuracion').filter(pk=self.pk).first()
            if anterior and (
                PredecisionPrestadorAudit.objects.filter(version_politica=anterior.configuracion.version_politica).exists()
                or CambioPoliticaScorePrestadorAudit.objects.filter(
                    politica_nueva_id=anterior.configuracion_id, snapshot_nuevo__ingreso_publicado=True,
                ).exists()
            ):
                campos = (
                    'nombre', 'score_min', 'score_max', 'monto_maximo',
                    'plazo_maximo', 'resultado', 'orden',
                )
                if any(getattr(anterior, campo) != getattr(self, campo) for campo in campos):
                    raise ValidationError(
                        'Una banda usada en auditorias no puede modificarse; crea una nueva politica.'
                    )

    def __str__(self):
        return f'{self.configuracion.version} - {self.nombre}'


def ruta_documento_prestador(instance, filename):
    if instance.tipo_documento == 'CERTIFICADO_BANCARIO':
        return f'certificados_prestador/{instance.solicitud_id}/{uuid4().hex}.pdf'
    extension = Path(filename or '').suffix.lower()
    return f'prestadores/solicitudes/{instance.solicitud_id}/{instance.tipo_documento}{extension}'


class ContractorApplicationDocument(models.Model):
    class TipoDocumento(models.TextChoices):
        CEDULA_FRONTAL = 'CEDULA_FRONTAL', 'Cedula frontal'
        CEDULA_TRASERA = 'CEDULA_TRASERA', 'Cedula trasera'
        CONTRATO = 'CONTRATO', 'Contrato vigente'
        CERTIFICADO_BANCARIO = 'CERTIFICADO_BANCARIO', 'Certificado bancario'

    solicitud = models.ForeignKey(
        ContractorApplication,
        on_delete=models.CASCADE,
        related_name='documentos',
    )
    tipo_documento = models.CharField(max_length=32, choices=TipoDocumento.choices)
    archivo = models.FileField(upload_to=ruta_documento_prestador, storage=documentos_solicitud_storage)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='documentos_prestadores_cargados',
    )
    metadata_captura = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['tipo_documento']
        verbose_name = 'Documento de prestador'
        verbose_name_plural = 'Documentos de prestadores'
        constraints = [
            models.UniqueConstraint(
                fields=['solicitud', 'tipo_documento'],
                name='unique_documento_por_solicitud_prestador',
            ),
        ]

    def __str__(self):
        return f'{self.solicitud_id} - {self.tipo_documento}'

    def clean(self):
        super().clean()
        nombre = (getattr(self.archivo, 'name', '') or '').lower()
        if self.tipo_documento == self.TipoDocumento.CERTIFICADO_BANCARIO and self.archivo and not self.archivo._committed:
            try:
                self._preparar_bancario()
            except ValidationError as exc:
                raise ValidationError({'archivo': exc}) from None
            nombre = self.archivo.name
        extension = Path(nombre).suffix
        if self.tipo_documento in {
            self.TipoDocumento.CONTRATO,
            self.TipoDocumento.CERTIFICADO_BANCARIO,
        } and extension != '.pdf':
            raise ValidationError({'archivo': 'Este documento debe cargarse en PDF.'})
        if self.tipo_documento in {
            self.TipoDocumento.CEDULA_FRONTAL,
            self.TipoDocumento.CEDULA_TRASERA,
        } and extension not in {'.jpg', '.jpeg', '.png'}:
            raise ValidationError({'archivo': 'Captura una imagen valida de la cedula.'})
        if self.archivo and self.archivo.size > 8 * 1024 * 1024:
            raise ValidationError({'archivo': 'El documento no debe superar 8MB.'})

    def _preparar_bancario(self):
        from contractors.services.pdf_bancario import preparar
        preparado = preparar(self.archivo.file)
        if preparado.derivado and (
            preparado.autorizante_id != self.uploaded_by_id or self.solicitud.usuario_id != self.uploaded_by_id
        ):
            raise ValidationError('Carga una versión PDF desbloqueada.')
        self.archivo = preparado
        return preparado

    def save(self, *args, **kwargs):
        if (self.tipo_documento != self.TipoDocumento.CERTIFICADO_BANCARIO or not self.archivo
                or self.archivo._committed or
                (kwargs.get('update_fields') is not None and 'archivo' not in kwargs['update_fields'])):
            return super().save(*args, **kwargs)
        preparado = self._preparar_bancario()
        from contractors.services.pdf_bancario import custodia_carga, registrar_archivo_nuevo
        with custodia_carga(), transaction.atomic():
            previa = (type(self).objects.select_for_update().filter(pk=self.pk, tipo_documento=self.tipo_documento)
                      .values_list('archivo', flat=True).first()) if self.pk else ''
            # Allocate the immutable name via the existing FileField, before the DB write.
            self.archivo.save(preparado.name, preparado, save=False)
            registrar_archivo_nuevo('ruta_original', self.archivo.name)
            ruta_derivado = ''
            if preparado.derivado:
                ruta_derivado = self.archivo.storage.save(
                    self.archivo.name[:-4] + '.procesamiento.pdf', ContentFile(preparado.derivado))
                registrar_archivo_nuevo('ruta_derivado', ruta_derivado)
            super().save(*args, **kwargs)
            VersionCertificadoBancario.objects.create(
                documento=self, ruta_original=self.archivo.name, hash_original=preparado.sha256,
                ruta_previa=previa or '',
                cargado_por_id=self.uploaded_by_id, autorizante_id=preparado.autorizante_id,
                metodo='APERTURA_TITULAR_V1' if preparado.derivado else 'PDF_SIN_CIFRAR',
                hash_derivado=sha256(preparado.derivado).hexdigest() if preparado.derivado else '',
                ruta_derivado=ruta_derivado,
            )


class VersionCertificadoBancario(models.Model):
    """Private processing copy; never substitutes the downloadable original."""
    documento = models.ForeignKey(ContractorApplicationDocument, on_delete=models.PROTECT, related_name='versiones_bancarias')
    ruta_original = models.CharField(max_length=255, unique=True)
    ruta_previa = models.CharField(max_length=255, blank=True)
    hash_original = models.CharField(max_length=64)
    metodo = models.CharField(max_length=32)
    hash_derivado = models.CharField(max_length=64, blank=True)
    ruta_derivado = models.CharField(max_length=255, blank=True)
    cargado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    autorizante = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='+')
    creado_en = models.DateTimeField(auto_now_add=True)


DOCUMENTOS_OBLIGATORIOS_PRESTADOR = (
    ContractorApplicationDocument.TipoDocumento.CEDULA_FRONTAL,
    ContractorApplicationDocument.TipoDocumento.CEDULA_TRASERA,
    ContractorApplicationDocument.TipoDocumento.CERTIFICADO_BANCARIO,
    ContractorApplicationDocument.TipoDocumento.CONTRATO,
)

MAPA_CAMPOS_DOCUMENTOS_PRESTADOR = {
    'documento_identidad_frontal': ContractorApplicationDocument.TipoDocumento.CEDULA_FRONTAL,
    'documento_identidad_reverso': ContractorApplicationDocument.TipoDocumento.CEDULA_TRASERA,
    'certificado_bancario': ContractorApplicationDocument.TipoDocumento.CERTIFICADO_BANCARIO,
    'contrato_actual': ContractorApplicationDocument.TipoDocumento.CONTRATO,
}

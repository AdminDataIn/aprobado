from decimal import Decimal, InvalidOperation
import re

from django import forms
from django.conf import settings
from contractors.services.pdf_bancario import preparar as preparar_certificado
from gestion_creditos.document_widgets import DocumentoPrivadoInput
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError

from contractors.models import (
    AprobacionInternaPrestador,
    AprobacionPagadorPrestador,
    ContractorApplication,
    ContractorApplicationDocument,
    MAPA_CAMPOS_DOCUMENTOS_PRESTADOR,
    RequerimientoSubsanacionPrestador,
    RevisionManualPrestador,
)
from gestion_creditos.models import Empresa
from contractors.validators import validar_campos_personales
from contractors.services.autorizacion_datacredito import (
    crear_confirmacion_consentimiento, obtener_configuracion_autorizacion_datacredito,
    validar_confirmacion_consentimiento,
)


def agregar_opcion_pdf(form):
    if settings.PRESTADORES_PDF4F_APERTURA_AUTORIZADA:
        form.fields['autoriza_apertura_pdf'] = forms.BooleanField(required=False, label=(
            'Autorizo un solo intento con mi número de documento para abrir este certificado protegido.'
        ))


def limpiar_certificado(form, datos, campo, numero, actor_id):
    if datos.get(campo):
        try:
            datos[campo] = preparar_certificado(datos[campo], numero=numero, actor_id=actor_id,
                                                aceptado=datos.get('autoriza_apertura_pdf') is True)
        except ValidationError as exc:
            form.add_error(campo, exc)


class ConsentimientoCentralesMixin:
    def __init__(self, *args, usuario=None, **kwargs):
        self.usuario_consentimiento = usuario
        super().__init__(*args, **kwargs)
        self.configuracion_consentimiento = obtener_configuracion_autorizacion_datacredito()
        self.fields['autoriza_consulta_centrales'] = forms.BooleanField(
            required=True, label='Autorizo la consulta ante centrales de informacion',
            widget=forms.CheckboxInput(attrs={'class': 'authorization-checkbox'}),
            error_messages={'required': 'Debes aceptar explicitamente la autorizacion de centrales.'},
        )
        self.fields['consentimiento_centrales'] = forms.CharField(widget=forms.HiddenInput())
        self.initial['autoriza_consulta_centrales'] = False
        self.initial['consentimiento_centrales'] = crear_confirmacion_consentimiento(usuario)

    def clean(self):
        datos = super().clean()
        if not self.configuracion_consentimiento.configurada:
            raise ValidationError('La autorizacion de centrales no esta configurada.')
        if datos.get('autoriza_consulta_centrales') and datos.get('consentimiento_centrales'):
            validar_confirmacion_consentimiento(datos['consentimiento_centrales'], self.usuario_consentimiento)
        return datos


class ConsentimientoCentralesForm(ConsentimientoCentralesMixin, forms.Form):
    pass


def normalizar_monto_colombiano(valor):
    if valor in (None, ''):
        return valor
    if isinstance(valor, (Decimal, int)):
        return str(valor)

    texto = re.sub(r'[\s\u00a0$]', '', str(valor).strip())
    if not texto or not re.fullmatch(r'\d[\d.,]*', texto):
        raise ValidationError('Ingresa un valor monetario válido.')

    if '.' in texto and ',' in texto:
        separador_decimal = '.' if texto.rfind('.') > texto.rfind(',') else ','
        separador_miles = ',' if separador_decimal == '.' else '.'
        entero, decimales = texto.rsplit(separador_decimal, 1)
        if len(decimales) not in (1, 2) or not decimales.isdigit():
            raise ValidationError('Ingresa un valor monetario válido.')
        entero = entero.replace(separador_miles, '')
        if not entero.isdigit():
            raise ValidationError('Ingresa un valor monetario válido.')
        return f'{entero}.{decimales}'

    separador = '.' if '.' in texto else ',' if ',' in texto else None
    if not separador:
        return texto

    partes = texto.split(separador)
    if any(not parte.isdigit() for parte in partes):
        raise ValidationError('Ingresa un valor monetario válido.')
    if len(partes) > 2 or len(partes[-1]) == 3:
        if any(len(parte) != 3 for parte in partes[1:]):
            raise ValidationError('Ingresa un valor monetario válido.')
        return ''.join(partes)
    if len(partes) == 2 and len(partes[-1]) in (1, 2):
        return f'{partes[0]}.{partes[1]}'
    raise ValidationError('Ingresa un valor monetario válido.')


class MontoContratoField(forms.DecimalField):
    def to_python(self, value):
        return super().to_python(normalizar_monto_colombiano(value))

    def prepare_value(self, value):
        if value in (None, ''):
            return value
        try:
            decimal = Decimal(normalizar_monto_colombiano(value))
        except (InvalidOperation, TypeError, ValueError, ValidationError):
            return value
        entero, _, decimales = format(decimal, 'f').partition('.')
        entero_formateado = f'{int(entero):,}'.replace(',', '.')
        decimales = decimales.rstrip('0')
        return f'{entero_formateado},{decimales}' if decimales else entero_formateado


class EmpresaSolicitudSelect(forms.Select):
    def __init__(self, *args, solicitud=None, **kwargs):
        self.solicitud = solicitud
        super().__init__(*args, **kwargs)

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        empresa = getattr(value, 'instance', None)
        if empresa:
            from gestion_creditos.services.restriccion_empresa import restriccion_vigente
            creada = (self.solicitud.created_at if self.solicitud and self.solicitud.pk
                      and self.solicitud.empresa_id == empresa.pk else None)
            regla = restriccion_vigente(empresa.pk, 'PRESTADORES', creada_en=creada)
            if regla:
                option['attrs'].update(disabled=True, **{'data-restriccion': regla.mensaje_publico})
        return option


class SimulacionPrestadorForm(forms.Form):
    monto = forms.DecimalField(
        label='Monto solicitado',
        max_digits=14,
        decimal_places=2,
        widget=forms.NumberInput(attrs={'step': '50000'}),
    )
    plazo_meses = forms.IntegerField(
        label='Plazo en meses',
        widget=forms.NumberInput(attrs={'step': '1'}),
    )

    def __init__(self, *args, **kwargs):
        configuracion = kwargs.pop('configuracion', None)
        horizonte = kwargs.pop('horizonte', None)
        solo_informativa = kwargs.pop('solo_informativa', False)
        super().__init__(*args, **kwargs)
        self.error_horizonte = ''
        if horizonte is not None and not solo_informativa:
            if not horizonte.disponible:
                self.error_horizonte = horizonte.motivo
            elif not horizonte.periodos_futuros:
                self.error_horizonte = 'El contrato no tiene flujos futuros disponibles para simular.'
        self.configuracion_disponible = configuracion is not None
        if configuracion is None:
            self.monto_minimo = None
            self.monto_maximo = None
            self.plazo_minimo = None
            self.plazo_maximo = None
            for campo in self.fields.values():
                campo.required = False
                campo.disabled = True
            return

        monto_minimo = Decimal(str(configuracion.monto_minimo))
        monto_maximo = Decimal(str(configuracion.monto_maximo))
        plazo_minimo = int(configuracion.plazo_minimo_meses)
        plazo_maximo = int(configuracion.plazo_maximo_meses)
        if solo_informativa:
            plazo_maximo = min(plazo_maximo, 8)
        elif horizonte is not None:
            from contractors.services.horizonte_simulacion import plazo_maximo_respaldado
            plazo_maximo = plazo_maximo_respaldado(horizonte, min(plazo_maximo, 8))
            if plazo_maximo < plazo_minimo and not self.error_horizonte:
                self.error_horizonte = 'No hay un plazo cuyas cuotas queden respaldadas por el calendario contractual.'

        self.fields['monto'].min_value = monto_minimo
        self.fields['monto'].max_value = monto_maximo
        self.fields['monto'].widget.attrs.update({
            'min': str(monto_minimo),
            'max': str(monto_maximo),
        })
        self.fields['plazo_meses'].min_value = plazo_minimo
        self.fields['plazo_meses'].max_value = plazo_maximo
        self.fields['plazo_meses'].widget.attrs.update({
            'min': str(plazo_minimo),
            'max': str(plazo_maximo),
        })
        self.monto_minimo = monto_minimo
        self.monto_maximo = monto_maximo
        self.plazo_minimo = plazo_minimo
        self.plazo_maximo = plazo_maximo

    def clean_monto(self):
        if not self.configuracion_disponible:
            return self.cleaned_data.get('monto')
        monto = self.cleaned_data['monto']
        if monto < self.monto_minimo or monto > self.monto_maximo:
            raise forms.ValidationError(
                f'El monto debe estar entre ${self.monto_minimo:,.0f} y ${self.monto_maximo:,.0f}.'
            )
        return monto

    def clean_plazo_meses(self):
        if not self.configuracion_disponible:
            return self.cleaned_data.get('plazo_meses')
        plazo = self.cleaned_data['plazo_meses']
        if plazo < self.plazo_minimo or plazo > self.plazo_maximo:
            raise forms.ValidationError(
                f'El plazo debe estar entre {self.plazo_minimo} y {self.plazo_maximo} meses.'
            )
        return plazo

    def clean(self):
        cleaned_data = super().clean()
        if self.error_horizonte:
            raise forms.ValidationError(self.error_horizonte)
        if not self.configuracion_disponible:
            raise forms.ValidationError(
                'La simulacion no esta disponible porque falta configuracion financiera activa.'
            )
        return cleaned_data


class SolicitudPrestadorForm(ConsentimientoCentralesMixin, forms.ModelForm):
    MAPA_DOCUMENTOS = MAPA_CAMPOS_DOCUMENTOS_PRESTADOR
    confirma_discrepancias = forms.BooleanField(required=False, label='Confirmo los datos que diligencie y solicito su revision.')
    reconciliacion_token = forms.CharField(required=False, widget=forms.HiddenInput)

    valor_total_contrato = MontoContratoField(
        label='Valor total contrato',
        max_digits=14,
        decimal_places=2,
        min_value=Decimal('0'),
        widget=forms.TextInput(attrs={
            'class': 'campo money-contract-input',
            'inputmode': 'decimal',
            'autocomplete': 'off',
            'placeholder': 'Ej. 80.000.000',
            'data-money-contract': 'true',
        }),
    )
    valor_pagado_contrato = MontoContratoField(
        label='Valor pagado del contrato',
        max_digits=14,
        decimal_places=2,
        min_value=Decimal('0'),
        widget=forms.TextInput(attrs={
            'class': 'campo money-contract-input',
            'inputmode': 'decimal',
            'autocomplete': 'off',
            'placeholder': 'Ej. 5.000.000',
            'data-money-contract': 'true',
        }),
    )
    valor_pendiente_cobrar = MontoContratoField(
        label='Valor pendiente por cobrar',
        max_digits=14,
        decimal_places=2,
        min_value=Decimal('0'),
        widget=forms.TextInput(attrs={
            'class': 'campo money-contract-input',
            'inputmode': 'decimal',
            'autocomplete': 'off',
            'placeholder': 'Ej. 75.000.000',
            'data-money-contract': 'true',
        }),
    )
    valor_mensual_contractual = MontoContratoField(
        label='Valor mensual contractual',
        max_digits=14,
        decimal_places=2,
        min_value=Decimal('0'),
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'campo money-contract-input',
            'inputmode': 'decimal',
            'autocomplete': 'off',
            'placeholder': 'Ej. 8.000.000',
            'data-money-contract': 'true',
        }),
    )

    documento_identidad_frontal = forms.FileField(
        label='Cédula frontal',
        required=True,
        widget=forms.ClearableFileInput(attrs={
            'class': 'campo documento-input',
            'accept': 'image/*',
            'capture': 'environment',
        }),
        error_messages={'required': 'Carga la cédula frontal.'},
    )
    documento_identidad_reverso = forms.FileField(
        label='Cédula trasera',
        required=True,
        widget=forms.ClearableFileInput(attrs={
            'class': 'campo documento-input',
            'accept': 'image/*',
            'capture': 'environment',
        }),
        error_messages={'required': 'Carga la cédula trasera.'},
    )
    certificado_bancario = forms.FileField(
        label='Certificado bancario PDF',
        required=True,
        widget=forms.ClearableFileInput(attrs={'class': 'campo documento-input', 'accept': 'application/pdf'}),
        error_messages={'required': 'Carga el certificado bancario en PDF.'},
    )
    contrato_actual = forms.FileField(
        label='Contrato vigente PDF',
        required=True,
        widget=forms.ClearableFileInput(attrs={'class': 'campo documento-input', 'accept': 'application/pdf'}),
        error_messages={'required': 'Carga el contrato vigente en PDF.'},
    )

    empresa = forms.ModelChoiceField(
        label='Empresa contratante',
        queryset=Empresa.objects.none(),
        empty_label='Selecciona una empresa registrada',
        widget=forms.Select(attrs={'class': 'campo'}),
        error_messages={
            'required': 'Selecciona una empresa de la lista',
            'invalid_choice': 'Selecciona una empresa de la lista',
        },
    )

    class Meta:
        model = ContractorApplication
        fields = [
            'escenario_credito',
            'tipo_documento',
            'numero_documento',
            'nombres',
            'apellidos',
            'celular',
            'correo',
            'direccion',
            'cargo',
            'tipo_contrato',
            'empresa',
            'fecha_inicio_contrato',
            'fecha_fin_contrato',
            'duracion_contrato_meses',
            'valor_total_contrato',
            'valor_pagado_contrato',
            'valor_pendiente_cobrar',
            'forma_pago',
            'valor_mensual_contractual',
            'observaciones_contrato',
            'acepta_terminos',
            'acepta_politica_privacidad',
            'autoriza_analisis_contractual_asistido',
            'autoriza_consulta_centrales',
        ]
        widgets = {
            'escenario_credito': forms.Select(attrs={'class': 'campo'}),
            'tipo_documento': forms.Select(attrs={'class': 'campo'}),
            'numero_documento': forms.TextInput(attrs={'class': 'campo', 'placeholder': 'Ej. 1020304050', 'inputmode': 'numeric', 'pattern': '[0-9]{6,12}', 'maxlength': 12}),
            'nombres': forms.TextInput(attrs={'class': 'campo', 'placeholder': 'Ej. Ana María'}),
            'apellidos': forms.TextInput(attrs={'class': 'campo', 'placeholder': 'Ej. Pérez Gómez'}),
            'celular': forms.TextInput(attrs={'class': 'campo', 'placeholder': '3001234567', 'inputmode': 'tel', 'pattern': r'[0-9 \(\)\-]+'}),
            'correo': forms.EmailInput(attrs={'class': 'campo', 'placeholder': 'correo@dominio.com'}),
            'direccion': forms.TextInput(attrs={'class': 'campo', 'placeholder': 'Ej. Calle 10 # 20-30, Bogotá'}),
            'cargo': forms.TextInput(attrs={'class': 'campo', 'placeholder': 'Cargo o servicio prestado'}),
            'tipo_contrato': forms.Select(attrs={'class': 'campo'}),
            'fecha_inicio_contrato': forms.DateInput(format='%Y-%m-%d', attrs={'class': 'campo', 'type': 'date'}),
            'fecha_fin_contrato': forms.DateInput(format='%Y-%m-%d', attrs={'class': 'campo', 'type': 'date'}),
            'duracion_contrato_meses': forms.NumberInput(attrs={
                'class': 'campo', 'min': 1, 'placeholder': 'Ej. 8',
            }),
            'forma_pago': forms.Select(attrs={'class': 'campo'}),
            'observaciones_contrato': forms.Textarea(attrs={'class': 'campo', 'rows': 3, 'placeholder': 'Observaciones contractuales opcionales'}),
            'acepta_terminos': forms.CheckboxInput(attrs={'class': 'authorization-checkbox'}),
            'acepta_politica_privacidad': forms.CheckboxInput(attrs={'class': 'authorization-checkbox'}),
            'autoriza_analisis_contractual_asistido': forms.CheckboxInput(attrs={'class': 'authorization-checkbox'}),
            'autoriza_consulta_centrales': forms.CheckboxInput(attrs={'class': 'authorization-checkbox'}),
        }
        labels = {
            'escenario_credito': 'Escenario',
            'tipo_documento': 'Tipo de documento',
            'numero_documento': 'Número de documento',
            'nombres': 'Nombres',
            'apellidos': 'Apellidos',
            'celular': 'Celular',
            'correo': 'Correo electrónico',
            'direccion': 'Dirección',
            'cargo': 'Cargo o actividad',
            'tipo_contrato': 'Tipo de contrato',
            'fecha_inicio_contrato': 'Fecha inicio contrato',
            'fecha_fin_contrato': 'Fecha fin contrato',
            'duracion_contrato_meses': 'Duracion contractual (meses)',
            'valor_total_contrato': 'Valor total contrato',
            'valor_pagado_contrato': 'Valor pagado actual declarado',
            'valor_pendiente_cobrar': 'Valor pendiente por cobrar',
            'forma_pago': 'Forma de pago',
            'valor_mensual_contractual': 'Valor mensual contractual',
            'observaciones_contrato': 'Observaciones del contrato',
            'acepta_terminos': 'Acepto los términos y condiciones',
            'acepta_politica_privacidad': 'Acepto la política de privacidad',
            'autoriza_analisis_contractual_asistido': 'Autorizo el análisis contractual asistido',
            'autoriza_consulta_centrales': 'Autorizo la consulta futura ante centrales de información',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['autoriza_consulta_centrales'].error_messages['required'] = 'Debes aceptar la autorización para continuar'
        self.metadata_contractual = getattr(self, 'metadata_contractual', {})
        agregar_opcion_pdf(self)
        self.fields['empresa'].widget = EmpresaSolicitudSelect(attrs={'class': 'campo'}, solicitud=self.instance)
        self.fields['empresa'].queryset = Empresa.objects.filter(
            convenio_activo=True,
        ).order_by('nombre')
        for campo in (
            'fecha_inicio_contrato',
            'valor_total_contrato',
            'valor_pagado_contrato',
            'valor_pendiente_cobrar',
        ):
            self.fields[campo].required = True

        documentos_existentes = set()
        if self.instance and self.instance.pk:
            documentos_existentes = set(
                self.instance.documentos.values_list('tipo_documento', flat=True)
            )
        for campo, tipo_documento in self.MAPA_DOCUMENTOS.items():
            existe = tipo_documento in documentos_existentes
            self.fields[campo].required = not existe
            self.fields[campo].widget.attrs['data-existing'] = 'true' if existe else 'false'

    def clean_empresa(self):
        empresa = self.cleaned_data['empresa']
        from gestion_creditos.services.restriccion_empresa import validar_nueva_solicitud
        misma = self.instance and self.instance.pk and self.instance.empresa_id == empresa.pk
        validar_nueva_solicitud(empresa.pk, 'PRESTADORES',
                               creada_en=self.instance.created_at if misma else None)
        return empresa

    def clean(self):
        cleaned_data = super().clean()
        fecha_inicio = cleaned_data.get('fecha_inicio_contrato')
        from contractors.services.reconciliacion_contractual import ajustar_datos_contractuales
        ajustar_datos_contractuales(cleaned_data, self.metadata_contractual)
        self.data = self.data.copy()
        for campo in ('forma_pago', 'valor_pendiente_cobrar'):
            if campo in cleaned_data:
                self.data[campo] = cleaned_data[campo]
        validar_campos_personales(self, cleaned_data)
        limpiar_certificado(self, cleaned_data, 'certificado_bancario', cleaned_data.get('numero_documento'),
                            getattr(self.usuario_consentimiento, 'pk', None))
        fecha_fin = cleaned_data.get('fecha_fin_contrato')
        duracion_meses = cleaned_data.get('duracion_contrato_meses')
        valor_total = cleaned_data.get('valor_total_contrato')
        valor_pagado = cleaned_data.get('valor_pagado_contrato')
        valor_pendiente = cleaned_data.get('valor_pendiente_cobrar')
        valor_mensual = cleaned_data.get('valor_mensual_contractual')
        archivos = {
            'documento_identidad_frontal': cleaned_data.get('documento_identidad_frontal'),
            'documento_identidad_reverso': cleaned_data.get('documento_identidad_reverso'),
            'certificado_bancario': cleaned_data.get('certificado_bancario'),
            'contrato_actual': cleaned_data.get('contrato_actual'),
        }

        if fecha_inicio and fecha_fin and fecha_fin < fecha_inicio:
            self.add_error('fecha_fin_contrato', 'La fecha fin no puede ser menor a la fecha inicio.')
        if not fecha_fin and not (fecha_inicio and duracion_meses):
            self.add_error(
                'fecha_fin_contrato',
                'Indica la fecha final o una duracion contractual explicita.',
            )

        if valor_total is not None and valor_pendiente is not None and valor_pendiente > valor_total:
            self.add_error('valor_pendiente_cobrar', 'El valor pendiente no puede superar el valor total del contrato.')

        if (
            valor_total is not None
            and valor_pagado is not None
            and valor_pendiente is not None
            and valor_pagado + valor_pendiente > valor_total
        ):
            self.add_error(
                'valor_pendiente_cobrar',
                'La suma del valor pagado y pendiente no puede superar el valor total del contrato.',
            )
        if valor_mensual is not None and valor_mensual <= 0:
            self.add_error(
                'valor_mensual_contractual',
                'El valor mensual contractual debe ser mayor a cero.',
            )

        for campo in ('certificado_bancario', 'contrato_actual'):
            archivo = archivos.get(campo)
            if archivo and not archivo.name.lower().endswith('.pdf'):
                self.add_error(campo, 'Este documento debe cargarse en PDF.')

        for campo in ('documento_identidad_frontal', 'documento_identidad_reverso'):
            archivo = archivos.get(campo)
            if archivo and not archivo.name.lower().endswith(('.jpg', '.jpeg', '.png')):
                self.add_error(campo, 'Captura una imagen válida de la cédula.')

        for campo, tipo_documento in self.MAPA_DOCUMENTOS.items():
            archivo = archivos.get(campo)
            existe = bool(
                self.instance
                and self.instance.pk
                and self.instance.documentos.filter(tipo_documento=tipo_documento).exists()
            )
            if not archivo and not existe and campo not in self.errors:
                self.add_error(campo, self.fields[campo].error_messages['required'])
            if archivo and archivo.size > 8 * 1024 * 1024:
                self.add_error(campo, 'El documento no debe superar 8MB.')

        return cleaned_data


class DocumentoPrestadorForm(forms.ModelForm):
    def __init__(self, *args, solicitud=None, usuario=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.solicitud_pdf = solicitud
        if solicitud and usuario:
            self.instance.solicitud = solicitud
            self.instance.uploaded_by = usuario
        agregar_opcion_pdf(self)

    class Meta:
        model = ContractorApplicationDocument
        fields = ['tipo_documento', 'archivo']
        widgets = {
            'tipo_documento': forms.Select(attrs={'class': 'campo'}),
            'archivo': DocumentoPrivadoInput(attrs={'class': 'campo'}),
        }
        labels = {
            'tipo_documento': 'Documento',
            'archivo': 'Archivo',
        }

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get('tipo_documento') == ContractorApplicationDocument.TipoDocumento.CERTIFICADO_BANCARIO:
            limpiar_certificado(self, cleaned_data, 'archivo', getattr(self.solicitud_pdf, 'numero_documento', ''),
                                self.instance.uploaded_by_id)
            return cleaned_data
        documento = ContractorApplicationDocument(
            tipo_documento=cleaned_data.get('tipo_documento'),
            archivo=cleaned_data.get('archivo'),
            solicitud=ContractorApplication(),
        )
        if cleaned_data.get('tipo_documento') and cleaned_data.get('archivo'):
            documento.clean()
        return cleaned_data


class CambiarEstadoPrestadorForm(forms.Form):
    estado = forms.ChoiceField(
        label='Estado',
        choices=(
            (
                ContractorApplication.Estado.DOCUMENTOS_PENDIENTES,
                ContractorApplication.Estado.DOCUMENTOS_PENDIENTES.label,
            ),
            (
                ContractorApplication.Estado.DOCUMENTOS_CARGADOS,
                ContractorApplication.Estado.DOCUMENTOS_CARGADOS.label,
            ),
            (
                ContractorApplication.Estado.EN_REVISION_MANUAL,
                ContractorApplication.Estado.EN_REVISION_MANUAL.label,
            ),
        ),
        widget=forms.Select(attrs={'class': 'campo'}),
    )


class AccionRevisionPrestadorForm(forms.Form):
    class Accion:
        ASIGNAR = 'ASIGNAR'
        INICIAR = 'INICIAR'
        SOLICITAR_SUBSANACION = 'SOLICITAR_SUBSANACION'
        VALIDAR_EMPRESA = 'VALIDAR_EMPRESA'
        REINTENTAR = 'REINTENTAR'
        RESOLVER = 'RESOLVER'
        CANCELAR = 'CANCELAR'

    accion = forms.ChoiceField(choices=(
        (Accion.ASIGNAR, 'Asignar revision'),
        (Accion.INICIAR, 'Iniciar analisis'),
        (Accion.SOLICITAR_SUBSANACION, 'Solicitar subsanacion'),
        (Accion.VALIDAR_EMPRESA, 'Solicitar validacion de empresa'),
        (Accion.REINTENTAR, 'Reintentar evaluacion'),
        (Accion.RESOLVER, 'Resolver revision'),
        (Accion.CANCELAR, 'Cancelar revision'),
    ))
    asignado_a = forms.ModelChoiceField(queryset=get_user_model().objects.none(), required=False)
    tipo_subsanacion = forms.ChoiceField(
        choices=RequerimientoSubsanacionPrestador.Tipo.choices,
        required=False,
    )
    resultado = forms.ChoiceField(
        choices=RevisionManualPrestador.Resultado.choices,
        required=False,
    )
    comentario_interno = forms.CharField(
        required=False,
        max_length=2000,
        widget=forms.Textarea(attrs={'rows': 3}),
    )

    def __init__(self, *args, usuarios_asignables=(), **kwargs):
        super().__init__(*args, **kwargs)
        ids = [usuario.pk for usuario in usuarios_asignables]
        self.fields['asignado_a'].queryset = get_user_model().objects.filter(pk__in=ids)

    def clean(self):
        cleaned = super().clean()
        accion = cleaned.get('accion')
        if accion == self.Accion.SOLICITAR_SUBSANACION and not cleaned.get('tipo_subsanacion'):
            self.add_error('tipo_subsanacion', 'Selecciona el tipo de subsanacion.')
        if accion == self.Accion.RESOLVER and not cleaned.get('resultado'):
            self.add_error('resultado', 'Selecciona el resultado de la revision.')
        return cleaned


class AccionAprobacionInternaPrestadorForm(forms.Form):
    class Accion:
        INICIAR = 'INICIAR'
        APROBAR = 'APROBAR'
        DEVOLVER = 'DEVOLVER'
        CERRAR = 'CERRAR'
        CANCELAR = 'CANCELAR'

    accion = forms.ChoiceField(choices=(
        (Accion.INICIAR, 'Iniciar analisis'),
        (Accion.APROBAR, 'Aprobar para originar'),
        (Accion.DEVOLVER, 'Devolver a revision'),
        (Accion.CERRAR, 'Cerrar sin originar'),
        (Accion.CANCELAR, 'Cancelar'),
    ))
    motivo = forms.ChoiceField(
        choices=AprobacionInternaPrestador.Motivo.choices,
        required=False,
    )
    comentario_interno = forms.CharField(
        required=False,
        max_length=2000,
        widget=forms.Textarea(attrs={'rows': 3}),
    )
    monto_autorizado = forms.DecimalField(
        required=False,
        max_digits=14,
        decimal_places=2,
        min_value=Decimal('0.01'),
    )
    plazo_autorizado = forms.IntegerField(required=False, min_value=1)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('accion') in {
            self.Accion.DEVOLVER,
            self.Accion.CERRAR,
            self.Accion.CANCELAR,
        }:
            if not cleaned.get('motivo'):
                self.add_error('motivo', 'Selecciona un motivo controlado.')
            if not str(cleaned.get('comentario_interno') or '').strip():
                self.add_error('comentario_interno', 'Registra un comentario interno.')
        return cleaned


class DecisionPagadorPrestadorForm(forms.Form):
    decision = forms.ChoiceField(
        choices=(
            (AprobacionPagadorPrestador.Estado.APROBADO, 'Aprobar'),
            (AprobacionPagadorPrestador.Estado.RECHAZADO, 'Rechazar'),
            (
                AprobacionPagadorPrestador.Estado.REQUIERE_AJUSTE,
                'Requiere ajuste',
            ),
        )
    )
    motivo = forms.ChoiceField(
        choices=AprobacionPagadorPrestador.Motivo.choices,
        required=False,
    )
    observacion = forms.CharField(
        required=False,
        max_length=2000,
        widget=forms.Textarea(attrs={'rows': 3}),
    )
    confirma_vinculo = forms.BooleanField(required=False)
    confirma_contrato_vigente = forms.BooleanField(required=False)
    confirma_forma_pago_mensual = forms.BooleanField(required=False)
    confirma_valores_contractuales = forms.BooleanField(required=False)
    confirma_capacidad_operativa = forms.BooleanField(required=False)
    acepta_gestionar_pago = forms.BooleanField(required=False)


class AtenderSubsanacionPrestadorForm(forms.Form):
    CAMPOS_PERSONALES = ('nombres', 'apellidos', 'celular', 'correo', 'direccion')
    CAMPOS_CONTRACTUALES = (
        'cargo', 'tipo_contrato', 'fecha_inicio_contrato', 'fecha_fin_contrato',
        'duracion_contrato_meses', 'estado_contractual_declarado',
        'valor_total_contrato', 'valor_pagado_contrato', 'valor_pendiente_cobrar',
        'forma_pago', 'valor_mensual_contractual', 'observaciones_contrato',
    )

    def clean(self):
        cleaned = super().clean()
        validar_campos_personales(self, cleaned)
        if self.requerimiento.tipo == RequerimientoSubsanacionPrestador.Tipo.CERTIFICACION_BANCARIA:
            solicitud = self.requerimiento.solicitud
            limpiar_certificado(self, cleaned, 'archivo', solicitud.numero_documento, solicitud.usuario_id)
        return cleaned

    def __init__(self, *args, requerimiento, **kwargs):
        super().__init__(*args, **kwargs)
        self.requerimiento = requerimiento
        tipo = requerimiento.tipo
        if tipo in {
            RequerimientoSubsanacionPrestador.Tipo.NUEVO_CONTRATO,
            RequerimientoSubsanacionPrestador.Tipo.ACTUALIZAR_CONTRATO,
            RequerimientoSubsanacionPrestador.Tipo.DOCUMENTO_CONTRACTUAL,
        }:
            self.fields['archivo'] = forms.FileField(
                label='Contrato vigente en PDF',
                widget=forms.FileInput(attrs={'accept': 'application/pdf'}),
            )

        elif tipo == RequerimientoSubsanacionPrestador.Tipo.DOCUMENTO_IDENTIDAD:
            self.fields['sesion_documental_id'] = forms.UUIDField(widget=forms.HiddenInput)
        elif tipo == RequerimientoSubsanacionPrestador.Tipo.CERTIFICACION_BANCARIA:
            agregar_opcion_pdf(self)
            self.fields['archivo'] = forms.FileField(
                label='Certificacion bancaria en PDF',
                widget=forms.FileInput(attrs={'accept': 'application/pdf'}),
            )
        elif tipo == RequerimientoSubsanacionPrestador.Tipo.INFORMACION_PERSONAL:
            self._agregar_campos_modelo(self.CAMPOS_PERSONALES)
        elif tipo == RequerimientoSubsanacionPrestador.Tipo.INFORMACION_CONTRACTUAL:
            self._agregar_campos_modelo(self.CAMPOS_CONTRACTUALES)

    def _agregar_campos_modelo(self, nombres):
        solicitud = self.requerimiento.solicitud
        for nombre in nombres:
            campo_modelo = ContractorApplication._meta.get_field(nombre)
            campo = campo_modelo.formfield()
            campo.required = False
            campo.initial = getattr(solicitud, nombre)
            self.fields[nombre] = campo

    @property
    def campos_actualizables(self):
        if self.requerimiento.tipo == RequerimientoSubsanacionPrestador.Tipo.INFORMACION_PERSONAL:
            return self.CAMPOS_PERSONALES
        if self.requerimiento.tipo == RequerimientoSubsanacionPrestador.Tipo.INFORMACION_CONTRACTUAL:
            return self.CAMPOS_CONTRACTUALES
        return ()

import hashlib
import hmac
import json
import logging
from functools import wraps
from pathlib import Path
from types import SimpleNamespace

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from contractors.forms import (
    ConsentimientoCentralesForm,
    AtenderSubsanacionPrestadorForm,
    DocumentoPrestadorForm,
    SimulacionPrestadorForm,
    SolicitudPrestadorForm,
)
from contractors.models import (
    ContractorApplication,
    ArchivoSolicitudPrestador,
    ContractorApplicationDocument,
    FormalizacionCreditoPrestador,
    DOCUMENTOS_OBLIGATORIOS_PRESTADOR,
    RequerimientoSubsanacionPrestador,
)
from contractors.services.capacidad_contractual import (
    evaluar_capacidad_contractual_preliminar,
    obtener_configuracion_simulador_prestador,
    obtener_configuracion_publica_simulador_prestador,
    simular_credito_prestador_informativo,
)
from contractors.services.confirmacion_simulacion import confirmar_condiciones_simulacion
from contractors.services.analisis_contractual_seguro import analizar_contrato_seguro
from contractors.services.horizonte_simulacion import (
    admite_estimacion_sin_calendario, horizonte_para_solicitud, plazo_maximo_respaldado,
)
from contractors.validators import documento_numerico
from contractors.services.reconciliacion_contractual import confirmar_reconciliacion, reconciliar, saldo_es_derivado
from contractors.services.extraccion_campos import ESQUEMA
from contractors.services.continuidad_solicitud import ESTADOS_EN_PROCESO, bloquear_solicitante, solicitud_en_proceso
from contractors.services.pdf_bancario import LISTO as CERTIFICADO_LISTO, custodia_carga
from contractors.services.solicitud import (
    actualizar_estado_documental,
    guardar_documento_prestador,
    guardar_documentos_formulario,
    solicitud_tiene_documentos_obligatorios,
)
from contractors.services.evaluacion_audit import (
    ESTADOS_CON_EVALUACION,
    invalidar_evaluacion_si_cambiaron_datos,
    registrar_solicitud_creada,
)
from contractors.services.evaluacion_versionado import construir_version_datos
from contractors.services.autorizacion_datacredito import (
    obtener_autorizacion_datacredito_vigente,
    obtener_configuracion_autorizacion_datacredito,
    registrar_autorizacion_datacredito_desde_solicitud,
)
from contractors.consentimiento_centrales import RESUMEN_CONSENTIMIENTO_CENTRALES
from contractors.services.presentacion_solicitud import (
    construir_condiciones_guardadas,
    construir_detalle_documento_publico,
    construir_estado_publico_solicitud,
    construir_presentacion_documentos,
    construir_timeline_publico_solicitud,
)
from contractors.services.subsanacion import atender_requerimiento_subsanacion


logger = logging.getLogger(__name__)


CLAVE_SESION_ANALISIS_CONTRATO = 'contractors_analisis_contrato_v1'
ESTADOS_ANALISIS_PERMITIDOS = {'COMPLETADO', 'CON_ADVERTENCIAS', 'NO_DISPONIBLE'}


@login_required
@require_POST
def autorizar_firma_facial_view(request, solicitud_id, formalizacion_id):
    from contractors.services.firma_facial import autorizar, entorno

    if not entorno():
        raise Http404
    solicitud = _obtener_solicitud_del_usuario(solicitud_id, request.user)
    formalizacion = get_object_or_404(FormalizacionCreditoPrestador,
                                     pk=formalizacion_id, credito__usuario=request.user)
    if request.POST.get('aceptar') != '1':
        messages.error(request, 'La autorización del ensayo no fue confirmada.')
    else:
        try:
            autorizar(formalizacion, titular=request.user, solicitud_id=solicitud.pk)
        except ValidationError as exc:
            messages.error(request, exc.messages[0])
        else:
            messages.success(request, 'Autorización registrada. Todavía no se ha enviado el documento.')
    return redirect('contractors:mi_credito')


def inicio_prestadores_view(request):
    return redirect('contractors:solicitar')


def titular_prestador_required(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if hasattr(request.user, 'perfil_pagador'):
            return HttpResponseForbidden(
                'Este acceso es para titulares. Ingresa con tu cuenta personal, no con la cuenta del pagador.',
                content_type='text/plain; charset=utf-8',
            )
        return view(request, *args, **kwargs)
    return wrapped


@titular_prestador_required
@require_POST
def analizar_contrato_prestador_view(request, solicitud_id=None):
    solicitud = None
    if solicitud_id is not None:
        solicitud = _obtener_solicitud_del_usuario(solicitud_id, request.user)

    autorizacion_enviada = _valor_booleano(request.POST.get('autoriza_analisis_contractual_asistido'))
    autorizacion_guardada = bool(
        solicitud and solicitud.autoriza_analisis_contractual_asistido
    )
    if not (autorizacion_enviada or autorizacion_guardada):
        return JsonResponse(
            {
                'success': False,
                'manual_allowed': True,
                'error': 'Debes autorizar el análisis contractual asistido antes de analizar el contrato.',
            },
            status=400,
        )

    documento = request.FILES.get('contrato_actual')
    if documento is None and solicitud is not None:
        contrato = solicitud.documentos.filter(
            tipo_documento=ContractorApplicationDocument.TipoDocumento.CONTRATO,
        ).first()
        documento = contrato.archivo if contrato and contrato.archivo else None
    if documento is None:
        return JsonResponse(
            {'success': False, 'manual_allowed': True, 'error': 'Carga el contrato vigente en PDF.'},
            status=400,
        )
    if not documento.name.lower().endswith('.pdf') or documento.size > 8 * 1024 * 1024:
        return JsonResponse(
            {'success': False, 'manual_allowed': True, 'error': 'El contrato debe ser un PDF de máximo 8MB.'},
            status=400,
        )

    try:
        documento.open('rb')
        encabezado = documento.read(5)
        documento.seek(0)
    except (FileNotFoundError, OSError):
        return JsonResponse(
            {'success': False, 'manual_allowed': True, 'error': 'El archivo del contrato no está disponible.'},
            status=400,
        )
    if not encabezado.startswith(b'%PDF'):
        return JsonResponse(
            {'success': False, 'manual_allowed': True, 'error': 'El archivo cargado no es un PDF válido.'},
            status=400,
        )

    hash_archivo = _hash_archivo(documento)

    numero_documento = (
        request.POST.get('numero_documento')
        or (solicitud.numero_documento if solicitud else '')
    )
    try:
        numero_documento = documento_numerico(numero_documento, request.POST.get('tipo_documento') or (solicitud.tipo_documento if solicitud else 'CC'))
    except ValidationError:
        return JsonResponse(
            {'success': False, 'manual_allowed': True, 'error': 'Ingresa el número de documento antes de analizar.'},
            status=400,
        )

    contexto_solicitud = SimpleNamespace(numero_documento=numero_documento)
    resultado = analizar_contrato_seguro(
        solicitud=contexto_solicitud,
        documento=documento,
    )
    evidencia = {
        'solicitud_id': solicitud_id,
        'reemplazo_pendiente': solicitud is not None and 'contrato_actual' in request.FILES,
        'archivo_hash_sha256': hash_archivo,
        'estado': resultado.estado,
        'analizado_en': timezone.now().isoformat(),
        'analizado_en_epoch': int(timezone.now().timestamp()),
        'documento_hash': _hash_documento(numero_documento),
        'metadata_segura': resultado.metadata,
    }
    # Uploaded replacements belong to the session until the complete form commits.
    if solicitud is not None and not evidencia['reemplazo_pendiente']:
        with transaction.atomic():
            solicitud = _obtener_solicitud_del_usuario(solicitud.pk, request.user, bloquear=True)
            vigente = solicitud.documentos.filter(tipo_documento='CONTRATO').first()
            try:
                hash_vigente = _hash_archivo(vigente.archivo) if vigente and vigente.archivo else ''
            except OSError:
                hash_vigente = ''
            if hash_vigente != hash_archivo:
                return JsonResponse({'success': False, 'error': 'El contrato guardado cambió. Analízalo nuevamente.'},
                                    status=409)
            version_anterior = construir_version_datos(solicitud)[0]
            solicitud.estado_analisis_contractual = resultado.estado
            solicitud.metadata_analisis_contractual = {
                **resultado.metadata,
                'archivo_hash_sha256': hash_archivo,
                'documento_hash': evidencia['documento_hash'],
            }
            solicitud.fecha_analisis_contractual = timezone.now()
            solicitud.save(update_fields=[
                'estado_analisis_contractual',
                'metadata_analisis_contractual',
                'fecha_analisis_contractual',
                'updated_at',
            ])
            invalidar_evaluacion_si_cambiaron_datos(
                solicitud,
                version_anterior=version_anterior,
                usuario=request.user,
                campos=['analisis_contractual', 'contrato_hash_sha256'],
                motivo='analisis_contractual_actualizado',
            )
    request.session[CLAVE_SESION_ANALISIS_CONTRATO] = evidencia
    request.session.modified = True
    respuesta = resultado.respuesta_publica()
    datos_formulario = {campo: request.POST.get(campo, getattr(solicitud, campo, '') if solicitud else '')
                       for campo in SolicitudPrestadorForm.Meta.fields if campo != 'empresa'}
    empresa_id = request.POST.get('empresa') or (solicitud.empresa_id if solicitud else None)
    from gestion_creditos.models import Empresa
    empresa_id = str(empresa_id or '')
    id_valido = (empresa_id.isascii() and empresa_id.isdigit() and len(empresa_id) <= 19
                 and 0 < int(empresa_id) <= 9223372036854775807)
    datos_formulario['empresa'] = Empresa.objects.filter(pk=empresa_id, convenio_activo=True).first() if id_valido else None
    respuesta['reconciliacion'] = reconciliar(resultado.metadata, datos_formulario)
    respuesta['campos_extraidos'] = resultado.metadata.get('campos_extraidos', {})
    return JsonResponse(respuesta)


def _valor_booleano(valor):
    return str(valor or '').strip().lower() in {'1', 'true', 'on', 'yes', 'si', 'sí'}


def _hash_archivo(archivo):
    archivo.open('rb')
    digest = hashlib.sha256()
    if hasattr(archivo, 'chunks'):
        for bloque in archivo.chunks():
            digest.update(bloque)
    else:
        while True:
            bloque = archivo.read(64 * 1024)
            if not bloque:
                break
            digest.update(bloque)
    archivo.seek(0)
    return digest.hexdigest()


def _hash_documento(numero_documento):
    normalizado = ''.join(caracter for caracter in str(numero_documento or '') if caracter.isdigit())
    return hmac.new(
        settings.SECRET_KEY.encode('utf-8'),
        normalizado.encode('utf-8'),
        hashlib.sha256,
    ).hexdigest()


def _validar_evidencia_analisis(*, request, form, solicitud):
    # Invalid uploads disappear from cleaned_data; never reconcile against the old PDF instead.
    archivo = request.FILES.get('contrato_actual')
    return _evidencia_contractual_vigente(
        request=request, archivo=archivo,
        numero_documento=form.cleaned_data.get('numero_documento'), solicitud=solicitud,
    )


def _evidencia_contractual_vigente(*, request, archivo, numero_documento, solicitud):
    evidencia_sesion = request.session.get(CLAVE_SESION_ANALISIS_CONTRATO) or {}
    if evidencia_sesion.get('solicitud_id') not in (None, getattr(solicitud, 'pk', None)):
        evidencia_sesion = {}
    if archivo is None and evidencia_sesion.get('reemplazo_pendiente'):
        return {}, 'El reemplazo analizado no se ha guardado. Selecciona otra vez el mismo PDF o analiza el contrato guardado.'
    if archivo is None and solicitud is not None:
        contrato = solicitud.documentos.filter(
            tipo_documento=ContractorApplicationDocument.TipoDocumento.CONTRATO,
        ).first()
        archivo = contrato.archivo if contrato and contrato.archivo else None
    if archivo is None:
        return {}, 'Carga y analiza el contrato antes de registrar la solicitud.'

    try:
        hash_archivo = _hash_archivo(archivo)
    except OSError:
        return {}, 'El archivo del contrato no esta disponible. Cargalo y analizalo nuevamente.'
    hash_documento = _hash_documento(numero_documento)
    evidencia_modelo = {}
    if solicitud is not None and solicitud.metadata_analisis_contractual:
        evidencia_modelo = {
            'archivo_hash_sha256': solicitud.metadata_analisis_contractual.get('archivo_hash_sha256'),
            'documento_hash': solicitud.metadata_analisis_contractual.get('documento_hash'),
            'estado': solicitud.estado_analisis_contractual,
            'analizado_en': (
                solicitud.fecha_analisis_contractual.isoformat()
                if solicitud.fecha_analisis_contractual else ''
            ),
            'analizado_en_epoch': (
                int(solicitud.fecha_analisis_contractual.timestamp())
                if solicitud.fecha_analisis_contractual else 0
            ),
            'metadata_segura': solicitud.metadata_analisis_contractual,
        }

    evidencia = evidencia_sesion if (
        evidencia_sesion.get('archivo_hash_sha256') == hash_archivo
        and evidencia_sesion.get('documento_hash') == hash_documento
    ) else evidencia_modelo
    if evidencia.get('archivo_hash_sha256') != hash_archivo:
        return {}, 'El contrato cambió después del análisis. Debes analizarlo nuevamente.'
    if evidencia.get('documento_hash') != hash_documento:
        return {}, 'El documento ingresado cambió después del análisis. Debes analizar el contrato nuevamente.'
    if evidencia.get('estado') == ContractorApplication.EstadoAnalisisContractual.BLOQUEADO:
        return {}, 'El análisis contractual tiene un bloqueo que debes resolver antes de continuar.'
    if evidencia.get('estado') not in ESTADOS_ANALISIS_PERMITIDOS:
        return {}, 'Debes analizar el contrato antes de registrar la solicitud.'
    analizado_en = int(evidencia.get('analizado_en_epoch') or 0)
    if not analizado_en or int(timezone.now().timestamp()) - analizado_en > 60 * 60:
        return {}, 'El análisis contractual venció. Debes analizar el contrato nuevamente.'
    return evidencia, ''


def _aplicar_evidencia_analisis(solicitud, evidencia):
    metadata = dict(evidencia.get('metadata_segura') or {})
    desglose = solicitud.metadata_analisis_contractual.get('simulacion_guardada')
    if desglose:
        metadata['simulacion_guardada'] = desglose
    metadata['archivo_hash_sha256'] = evidencia['archivo_hash_sha256']
    metadata['documento_hash'] = evidencia['documento_hash']
    solicitud.estado_analisis_contractual = evidencia['estado']
    solicitud.metadata_analisis_contractual = metadata
    solicitud.fecha_analisis_contractual = timezone.now()
    forma_pago = metadata.get('forma_pago_contractual') or {}
    if 'periodos_documentados_v1' in forma_pago or 'fechas_calendario_v1' in forma_pago:
        forma_pago = {**forma_pago, 'calendario_confirmado_v1': True}
        metadata['forma_pago_contractual'] = forma_pago
    solicitud.frecuencia_pago = str(forma_pago.get('frecuencia_pago') or '')[:120]
    solicitud.evidencia_forma_pago = str(forma_pago.get('evidencia') or '')[:500]
    try:
        solicitud.confianza_forma_pago = forma_pago.get('confianza') or None
    except (TypeError, ValueError):
        solicitud.confianza_forma_pago = None
    sugerida = str(forma_pago.get('forma_pago') or 'NO_IDENTIFICADA')
    solicitud.fuente_forma_pago = (
        str(forma_pago.get('fuente') or '')[:40]
        if solicitud.forma_pago == sugerida
        else 'CONFIRMACION_USUARIO'
    )


def _metadata_documentos_desde_sesion(sesion):
    ahora = timezone.now().isoformat()
    metadata = {}
    for campo in ('documento_identidad_frontal', 'documento_identidad_reverso'):
        metadata[campo] = {
            'source': 'sesion_documental',
            'captured_at': ahora,
            'sesion_id': str(sesion.pk) if sesion else '',
            'identidad': 'IDENTIDAD_NO_VERIFICADA',
        }
    for campo in ('certificado_bancario', 'contrato_actual'):
        metadata[campo] = {'source': 'upload', 'captured_at': ahora}
    return metadata


def _contexto_continuidad_solicitud(request, form, solicitud, *, paso_error_general=4,
                                   sesion_documental=None):
    campos_por_paso = {
        1: ('tipo_documento', 'numero_documento', 'nombres', 'apellidos',
            'celular', 'correo', 'direccion'),
        2: (*form.MAPA_DOCUMENTOS, 'autoriza_analisis_contractual_asistido'),
        3: ('empresa', 'escenario_credito'),
    }
    pasos = {campo: paso for paso, campos in campos_por_paso.items() for campo in campos}
    errores = []
    for campo in form.errors:
        general = campo == '__all__'
        paso = paso_error_general if general else pasos.get(campo, 4)
        destino = 'resumen-errores-solicitud' if general else form[campo].id_for_label
        if campo in ('documento_identidad_frontal', 'documento_identidad_reverso'):
            destino = 'errores-captura-solicitud'
        elif campo == 'empresa':
            destino = 'empresa_busqueda_visual'
        if general and getattr(form, 'error_revision_documental', False):
            destino = 'reconciliacion-title'
        errores.append({'paso': paso, 'destino': destino, 'nombre': campo})
    errores.sort(key=lambda error: error['paso'])

    existentes = set(solicitud.documentos.values_list('tipo_documento', flat=True)) if solicitud else set()
    documentos_guardados = []
    for campo, tipo in form.MAPA_DOCUMENTOS.items():
        if tipo in existentes:
            documentos_guardados.append(form[campo].label)
    if sesion_documental:
        for campo in ('documento_identidad_frontal', 'documento_identidad_reverso'):
            form.fields[campo].widget.attrs['data-existing'] = 'true'

    # Only a stored contract can survive a failed POST without reselecting a file.
    analisis_vigente = False
    if solicitud and 'contrato_actual' not in request.FILES:
        _, error = _evidencia_contractual_vigente(
            request=request, archivo=None, numero_documento=form['numero_documento'].value(),
            solicitud=solicitud,
        )
        analisis_vigente = not error
    estados_pdf = {}
    for campo in ('contrato_actual', 'certificado_bancario'):
        guardado = form.MAPA_DOCUMENTOS[campo] in existentes
        estado = 'Guardado' if guardado else 'Pendiente de cargar'
        if campo in request.FILES:
            estado = 'Debe seleccionarse nuevamente.'
            if guardado:
                estado += ' La versión anterior sigue guardada.'
        estados_pdf[campo] = estado
    return {
        'estados_pdf': estados_pdf,
        'paso_activo': errores[0]['paso'] if errores else (
            2 if solicitud and request.method == 'GET' and request.GET.get('revisar_contrato') == '1' else 1),
        'errores_solicitud': errores,
        'documentos_guardados': documentos_guardados,
        'captura_recuperada': bool(sesion_documental),
        'identidad_guardada': bool(sesion_documental) or {'CEDULA_FRONTAL', 'CEDULA_TRASERA'}.issubset(existentes),
        'archivos_sin_guardar': any(campo in request.FILES for campo in
                                   ('contrato_actual', 'certificado_bancario')),
        'analisis_contractual_vigente': analisis_vigente,
        'saldo_derivado_reintento': saldo_es_derivado(getattr(form, 'metadata_contractual', {}) or {}),
    }


@titular_prestador_required
@custodia_carga()
@transaction.atomic
def solicitar_prestador_view(request):
    solicitud_id = request.POST.get('solicitud_id') or request.GET.get('solicitud_id')
    if not solicitud_id:
        bloquear_solicitante(request.user)
        activa = solicitud_en_proceso(request.user)
        if activa:
            messages.info(request, 'Ya tienes una solicitud en proceso. Consulta su avance antes de iniciar otra.')
            return redirect('contractors:mi_credito')
    solicitud_existente = None
    if solicitud_id:
        if request.method == 'POST':
            bloquear_solicitante(request.user)
        solicitud_existente = _obtener_solicitud_del_usuario(
            solicitud_id, request.user, bloquear=request.method == 'POST')
        if request.method == 'POST':
            if solicitud_en_proceso(request.user, excluir=solicitud_existente.pk):
                messages.error(request, 'Ya tienes otra solicitud en proceso. Este registro permanece disponible para consulta.')
                return redirect('contractors:mi_credito')
    version_anterior = (
        construir_version_datos(solicitud_existente)[0]
        if solicitud_existente is not None else ''
    )
    sesion_documental = None
    paso_error_general = 4

    if request.method == 'POST':
        from gestion_creditos.services.captura_documental import preparar_identidad_formulario, consumir_documentos
        from django.core.exceptions import PermissionDenied, ValidationError
        error_captura = None
        try:
            sesion_documental, archivos = preparar_identidad_formulario(
                request, producto='PRESTADORES', solicitud=solicitud_existente)
        except (ValidationError, PermissionDenied):
            sesion_documental, archivos = None, request.FILES
            error_captura = 'Completa la sesion documental de tu cuenta antes de continuar.'
        form = SolicitudPrestadorForm(
            request.POST,
            archivos,
            instance=solicitud_existente,
            usuario=request.user,
        )
        evidencia_previa, error_previo = _evidencia_contractual_vigente(
            request=request, archivo=archivos.get('contrato_actual'),
            numero_documento=request.POST.get('numero_documento'), solicitud=solicitud_existente,
        )
        if not error_previo:
            form.metadata_contractual = evidencia_previa.get('metadata_segura', {})
        valido = form.is_valid()
        if error_captura:
            form.add_error(None, error_captura)
            paso_error_general = 2
        if not valido and not error_captura:
            evidencia, error_analisis = _validar_evidencia_analisis(
                request=request, form=form, solicitud=solicitud_existente)
            if not error_analisis:
                # Cross-field errors remove values from cleaned_data; retain them for comparison only.
                datos_revision = dict(form.cleaned_data)
                for campo in ESQUEMA:
                    if campo in form.fields and campo not in datos_revision:
                        try:
                            datos_revision[campo] = form.fields[campo].clean(form.data.get(campo))
                        except ValidationError:
                            continue
                form.reconciliacion = reconciliar(evidencia['metadata_segura'], datos_revision, sesion=sesion_documental)
        if valido and not error_captura:
            evidencia, error_analisis = _validar_evidencia_analisis(
                request=request,
                form=form,
                solicitud=solicitud_existente,
            )
            if not error_analisis:
                evidencia, error_analisis = confirmar_reconciliacion(
                    form=form, evidencia=evidencia, actor=request.user, sesion=sesion_documental)
                form.error_revision_documental = bool(error_analisis)
            if error_analisis:
                form.add_error(None, error_analisis)
                paso_error_general = 4 if hasattr(form, 'reconciliacion') else 2
            if not error_analisis:
                from gestion_creditos.services.restriccion_empresa import EmpresaRestringida
                try:
                    with transaction.atomic():
                        solicitud = form.save(commit=False)
                        es_nueva = not solicitud.pk
                        solicitud.usuario = request.user
                        if not solicitud.pk:
                            solicitud.estado = ContractorApplication.Estado.DOCUMENTOS_PENDIENTES
                        solicitud.save()
                        guardar_documentos_formulario(
                            solicitud=solicitud,
                            cleaned_data=form.cleaned_data,
                            usuario=request.user,
                            metadata_documentos=_metadata_documentos_desde_sesion(sesion_documental),
                        )
                        _aplicar_evidencia_analisis(solicitud, evidencia)
                        solicitud.save()
                        if sesion_documental:
                            consumir_documentos(sesion=sesion_documental, actor=request.user, solicitud=solicitud)
                        actualizar_estado_documental(solicitud)
                        registrar_autorizacion_datacredito_desde_solicitud(
                            solicitud,
                            usuario=request.user,
                            request=request,
                        )
                        if es_nueva:
                            registrar_solicitud_creada(solicitud, usuario=request.user)
                        else:
                            invalidar_evaluacion_si_cambiaron_datos(
                                solicitud,
                                version_anterior=version_anterior,
                                usuario=request.user,
                                campos=['empresa', 'datos_contractuales', 'autorizaciones'],
                                motivo='formulario_actualizado',
                            )
                except EmpresaRestringida as exc:
                    form.add_error('empresa', exc)
                else:
                    request.session.pop(CLAVE_SESION_ANALISIS_CONTRATO, None)
                    messages.success(request, 'Información y documentos guardados. El análisis corresponde al contrato guardado. Continúa con la simulación.')
                    return redirect(f'{reverse("contractors:simular")}?solicitud_id={solicitud.id}')
    else:
        form = SolicitudPrestadorForm(instance=solicitud_existente, usuario=request.user)

    return render(
        request,
        'contractors/solicitud_prestador.html',
        {
            'form': form,
            'solicitud': solicitud_existente,
            'allow_id_upload_fallback': settings.CONTRACTORS_ALLOW_ID_UPLOAD_FALLBACK,
            'resumen_consentimiento': RESUMEN_CONSENTIMIENTO_CENTRALES,
            **_contexto_continuidad_solicitud(
                request, form, solicitud_existente, paso_error_general=paso_error_general,
                sesion_documental=sesion_documental,
            ),
        },
    )


def legal_prestadores_view(request, seccion):
    if seccion == 'centrales':
        return render(request, 'contractors/legal_prestadores.html', {
            'contenido': {'titulo': 'Autorizacion para consulta ante centrales de informacion'},
            'consentimiento': obtener_configuracion_autorizacion_datacredito(),
        })
    contenidos = {
        'terminos': {
            'titulo': 'Términos y condiciones para Prestadores de Servicios',
            'actualizacion': 'Julio de 2026',
            'introduccion': 'Estas condiciones regulan el uso del canal digital de Aprobado para Prestadores de Servicios.',
            'destacado': 'Registrar una solicitud o realizar una simulación no implica aprobación, desembolso ni creación de un crédito.',
            'secciones': (
                ('01', 'Objeto del portal', 'El portal permite registrar datos personales, seleccionar una empresa contratante existente, cargar documentos y preparar una simulación informativa.'),
                ('02', 'Registro y veracidad', 'El usuario debe suministrar información completa, vigente y verificable. Aprobado podrá solicitar aclaraciones o soportes adicionales.'),
                ('03', 'Documentos y análisis contractual', 'Los documentos cargados se usan para gestionar la solicitud. El análisis asistido ayuda a extraer datos del contrato, pero el usuario debe revisarlos y confirmarlos.'),
                ('04', 'Simulación informativa', 'Los valores mostrados son estimaciones sujetas a validación documental, capacidad, políticas internas y verificaciones posteriores.'),
                ('05', 'Uso adecuado', 'El usuario se compromete a no suplantar identidades, alterar documentos ni usar el portal para fines contrarios a la ley.'),
                ('06', 'Modificaciones', 'Aprobado podrá actualizar estas condiciones e informar la versión vigente mediante sus canales institucionales.'),
            ),
        },
        'privacidad': {
            'titulo': 'Política de privacidad para Prestadores de Servicios',
            'actualizacion': 'Julio de 2026',
            'introduccion': 'Describe cómo Aprobado trata la información personal y documental recibida en el portal.',
            'destacado': 'Aprobado aplica controles de acceso y usa la información exclusivamente para gestionar y evaluar la solicitud.',
            'secciones': (
                ('01', 'Responsable del tratamiento', 'Aprobado S.A.S. es responsable del tratamiento de los datos recolectados mediante este canal digital.'),
                ('02', 'Datos recolectados', 'Podemos tratar datos de identificación, contacto, información contractual, empresa contratante y documentos aportados por el titular.'),
                ('03', 'Finalidades', 'La información se utiliza para identificar al solicitante, gestionar su solicitud, validar documentos, analizar el contrato y atender consultas o requerimientos.'),
                ('04', 'Análisis asistido', 'El contrato puede analizarse mediante herramientas asistidas para sugerir campos editables. Este proceso no toma decisiones financieras y requiere confirmación del usuario.'),
                ('05', 'Seguridad y conservación', 'Los documentos no se publican y se protegen mediante controles de acceso. Se conservan durante el tiempo necesario para las finalidades autorizadas y obligaciones aplicables.'),
                ('06', 'Derechos del titular', 'El titular puede conocer, actualizar, rectificar o solicitar la supresión de sus datos, y revocar la autorización cuando legalmente proceda.'),
                ('07', 'Canales de atención', 'Las solicitudes sobre datos personales pueden enviarse a info@aprobado.com.co, indicando la identificación del titular y la petición correspondiente.'),
                ('08', 'Vigencia', 'Esta política rige desde su fecha de actualización y podrá modificarse para reflejar cambios normativos u operativos.'),
            ),
        },
    }
    contenido = contenidos.get(seccion)
    if contenido is None:
        raise Http404('Contenido legal no encontrado.')
    return render(request, 'contractors/legal_prestadores.html', {'contenido': contenido})


@titular_prestador_required
def consentimiento_centrales_prestador_view(request, solicitud_id):
    from gestion_creditos.models import OrigenCreditoPrestador

    solicitud = _obtener_solicitud_del_usuario(solicitud_id, request.user)
    form = ConsentimientoCentralesForm(
        request.POST if request.method == 'POST' else None, usuario=request.user,
    )
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                solicitud = _obtener_solicitud_del_usuario(solicitud.pk, request.user, bloquear=True)
                version_anterior, _ = construir_version_datos(solicitud)
                if not solicitud.autoriza_consulta_centrales:
                    solicitud.autoriza_consulta_centrales = True
                    solicitud.save(update_fields=['autoriza_consulta_centrales', 'updated_at'])
                registrar_autorizacion_datacredito_desde_solicitud(
                    solicitud, usuario=request.user, request=request,
                )
                en_firma = solicitud.estado in {
                    ContractorApplication.Estado.PENDIENTE_FIRMA,
                    ContractorApplication.Estado.FIRMADO,
                }
                originada = OrigenCreditoPrestador.objects.filter(
                    gate_id__in=solicitud.aprobaciones_internas.values('pk'),
                    credito__isnull=False,
                ).exists()
                if not en_firma and not originada:
                    invalidar_evaluacion_si_cambiaron_datos(
                        solicitud, version_anterior=version_anterior, usuario=request.user,
                        campos=['autorizaciones'], motivo='consentimiento_centrales_actualizado',
                    )
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, 'Autorizacion de centrales registrada. No se ejecuto ninguna consulta externa.')
            return redirect('contractors:mi_credito')
    return render(request, 'contractors/consentimiento_centrales.html', {
        'form': form, 'solicitud': solicitud,
        'resumen_consentimiento': RESUMEN_CONSENTIMIENTO_CENTRALES,
    })


@titular_prestador_required
@custodia_carga()
@transaction.atomic
def documentos_prestador_view(request, solicitud_id):
    if request.method == 'POST':
        bloquear_solicitante(request.user)
    solicitud = _obtener_solicitud_del_usuario(solicitud_id, request.user, bloquear=request.method == 'POST')

    if request.method == 'POST':
        if solicitud_en_proceso(request.user, excluir=solicitud.pk):
            messages.error(request, 'Ya tienes otra solicitud en proceso. Este registro permanece disponible para consulta.')
            return redirect('contractors:mi_credito')
        form = DocumentoPrestadorForm(request.POST, request.FILES, solicitud=solicitud, usuario=request.user)
        valido = form.is_valid()
        if request.POST.get('tipo_documento') in {'CEDULA_FRONTAL', 'CEDULA_TRASERA'}:
            form.add_error(None, 'Reemplaza la cedula desde la sesion documental de la solicitud.')
            valido = False
        if valido:
            guardar_documento_prestador(
                solicitud=solicitud,
                tipo_documento=form.cleaned_data['tipo_documento'],
                archivo=form.cleaned_data['archivo'],
                usuario=request.user,
            )
            actualizar_estado_documental(solicitud)
            messages.success(request, CERTIFICADO_LISTO if form.cleaned_data['tipo_documento'] == 'CERTIFICADO_BANCARIO'
                             else 'Documento cargado correctamente.')
            return redirect('contractors:documentos', solicitud_id=solicitud.id)
    else:
        form = DocumentoPrestadorForm()

    estado_documentos = construir_presentacion_documentos(
        solicitud,
        DOCUMENTOS_OBLIGATORIOS_PRESTADOR,
    )
    documentos = {
        item['tipo']: item['documento']
        for item in estado_documentos
        if item['documento']
    }
    documentos_pendientes = [
        tipo for tipo in DOCUMENTOS_OBLIGATORIOS_PRESTADOR if tipo not in documentos
    ]

    return render(
        request,
        'contractors/documentos_prestador.html',
        {
            'solicitud': solicitud,
            'form': form,
            'documentos': documentos,
            'estado_documentos': estado_documentos,
            'documentos_pendientes': documentos_pendientes,
            'documentos_obligatorios': DOCUMENTOS_OBLIGATORIOS_PRESTADOR,
            'progreso_documental': calcular_progreso_documental(solicitud),
        },
    )


@titular_prestador_required
def ver_documento_prestador_view(request, solicitud_id, documento_id):
    solicitud = _obtener_solicitud_del_usuario(solicitud_id, request.user)
    try:
        documento = solicitud.documentos.get(id=documento_id)
    except ContractorApplicationDocument.DoesNotExist as exc:
        raise Http404('Documento no encontrado.') from exc

    return render(
        request,
        'contractors/detalle_documento_prestador.html',
        {
            'solicitud': solicitud,
            'documento': documento,
            'documento_publico': construir_detalle_documento_publico(documento),
        },
    )


@titular_prestador_required
def descargar_documento_prestador_view(request, solicitud_id, documento_id):
    solicitud = _obtener_solicitud_del_usuario(solicitud_id, request.user)
    try:
        documento = solicitud.documentos.get(id=documento_id)
    except ContractorApplicationDocument.DoesNotExist as exc:
        raise Http404('Documento no encontrado.') from exc

    from gestion_creditos.services.documentos_privados import exigir_acceso, respuesta_documental
    exigir_acceso(request.user, propietario_id=solicitud.usuario_id)
    return respuesta_documental(documento.archivo,
        nombre_base=construir_detalle_documento_publico(documento)['nombre_descarga'])


@titular_prestador_required
def simular_prestador_view(request):
    solicitud_id = request.POST.get('solicitud_id') or request.GET.get('solicitud_id')
    if not solicitud_id:
        messages.info(request, 'Primero registra tu solicitud para habilitar la simulación.')
        return redirect('contractors:solicitar')

    solicitud = _obtener_solicitud_del_usuario(solicitud_id, request.user)
    error_confirmacion = None
    if request.method == 'POST':
        try:
            confirmacion = confirmar_condiciones_simulacion(
                solicitud=solicitud, usuario=request.user,
                monto=request.POST.get('monto'), plazo_meses=request.POST.get('plazo_meses'),
            )
        except ValidationError as exc:
            if getattr(exc, 'code', None) == 'otra_solicitud_en_proceso':
                messages.error(request, exc.messages[0])
                return redirect('contractors:mi_credito')
            error_confirmacion = exc
        else:
            if confirmacion.reutilizada:
                messages.info(request, 'Estas condiciones ya estaban registradas. Consulta el estado de tu solicitud.')
            else:
                messages.success(
                    request,
                    'Tu solicitud fue registrada para validación. El siguiente paso es el análisis '
                    'de riesgo y validación documental.',
                    extra_tags='solicitud-registrada-modal',
                )
            return redirect('contractors:mi_credito')
        solicitud.refresh_from_db()
    documentos_cargados = _solicitud_tiene_documentos_obligatorios(solicitud)
    progreso_documental = calcular_progreso_documental(solicitud)
    configuracion = obtener_configuracion_simulador_prestador()
    if configuracion is None:
        logger.error(
            'Simulador de prestadores sin configuracion financiera activa. solicitud_id=%s',
            solicitud.id,
        )
    capacidad_contractual = evaluar_capacidad_contractual_preliminar(
        solicitud,
        documentos_completos=documentos_cargados,
        configuracion=configuracion,
    )
    analisis_habilita_simulacion = solicitud.estado_analisis_contractual in ESTADOS_ANALISIS_PERMITIDOS
    horizonte = horizonte_para_solicitud(solicitud, configuracion)
    horizonte_disponible = horizonte is None or (
        horizonte.disponible
        and plazo_maximo_respaldado(horizonte, min(8, configuracion.plazo_maximo_meses))
        >= configuracion.plazo_minimo_meses
    )
    puede_registrar = bool(
        configuracion and documentos_cargados and analisis_habilita_simulacion and horizonte_disponible
    )
    solo_informativa = bool(documentos_cargados and analisis_habilita_simulacion
                           and admite_estimacion_sin_calendario(solicitud, horizonte))
    monto_inicial = solicitud.monto_solicitado or (
        configuracion.monto_minimo if configuracion else None
    )
    plazo_inicial = solicitud.plazo_meses or (
        configuracion.plazo_minimo_meses if configuracion else None
    )
    initial = {'monto': monto_inicial, 'plazo_meses': plazo_inicial}
    form = SimulacionPrestadorForm(
        request.POST or None,
        initial=initial,
        configuracion=configuracion,
        horizonte=horizonte,
        solo_informativa=solo_informativa,
    )

    if error_confirmacion is not None:
        form.is_valid()
        if hasattr(error_confirmacion, 'error_dict'):
            for campo, errores in error_confirmacion.error_dict.items():
                if campo == '__all__' or campo not in form.errors:
                    form.add_error(campo if campo in form.fields else None, errores)
        else:
            form.add_error(None, error_confirmacion)

    return render(
        request,
        'contractors/simulador_prestador.html',
        {
            'solicitud': solicitud,
            'documentos_cargados': documentos_cargados,
            'progreso_documental': progreso_documental,
            'capacidad_contractual': capacidad_contractual,
            'analisis_habilita_simulacion': analisis_habilita_simulacion,
            'puede_registrar': puede_registrar,
            'horizonte_contractual': horizonte,
            'horizonte_disponible': horizonte_disponible,
            'solo_informativa': solo_informativa,
            'form': form,
            'configuracion_simulador': configuracion,
            'configuracion_publica_simulador': {
                clave: valor for clave, valor in obtener_configuracion_publica_simulador_prestador(configuracion).items()
                if clave != 'version'
            },
        },
    )


@titular_prestador_required
@require_POST
def calcular_simulacion_prestador_view(request):
    try:
        payload = json.loads((request.body or b'{}').decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({'ok': False, 'error': 'Solicitud de cálculo inválida.'}, status=400)

    solicitud = _obtener_solicitud_del_usuario(payload.get('solicitud_id'), request.user)
    if not _solicitud_tiene_documentos_obligatorios(solicitud):
        return JsonResponse({'ok': False, 'error': 'Completa los documentos obligatorios.'}, status=400)
    if solicitud.estado_analisis_contractual not in ESTADOS_ANALISIS_PERMITIDOS:
        return JsonResponse({'ok': False, 'error': 'El análisis contractual debe estar vigente.'}, status=400)

    configuracion = obtener_configuracion_simulador_prestador()
    if configuracion is None:
        logger.error(
            'Calculo de simulacion bloqueado por configuracion financiera ausente. '
            'solicitud_id=%s',
            solicitud.id,
        )
        return JsonResponse(
            {
                'ok': False,
                'error': 'La simulacion no esta disponible temporalmente por configuracion.',
            },
            status=503,
        )
    horizonte = horizonte_para_solicitud(solicitud, configuracion)
    solo_informativa = admite_estimacion_sin_calendario(solicitud, horizonte)
    form = SimulacionPrestadorForm(
        {
            'monto': payload.get('monto'),
            'plazo_meses': payload.get('plazo_meses'),
        },
        configuracion=configuracion,
        horizonte=horizonte,
        solo_informativa=solo_informativa,
    )
    if not form.is_valid():
        return JsonResponse(
            {'ok': False, 'error': form.error_horizonte or 'Selecciona un monto y plazo dentro de los rangos permitidos.'},
            status=400,
        )
    try:
        resultado = simular_credito_prestador_informativo(
            monto=form.cleaned_data['monto'],
            plazo_meses=form.cleaned_data['plazo_meses'],
            configuracion=configuracion,
            solicitud=None if solo_informativa else solicitud,
        )
    except ValidationError as exc:
        return JsonResponse({'ok': False, 'error': '; '.join(exc.messages)}, status=400)
    return JsonResponse({'ok': True, 'solo_informativa': solo_informativa, 'resultado': {
        clave: valor for clave, valor in _resultado_simulacion_json(resultado).items() if clave != 'fuente'
    }})


def _resultado_simulacion_json(resultado):
    return {
        clave: str(valor) if hasattr(valor, 'as_tuple') else valor
        for clave, valor in resultado.como_dict().items()
    }


@titular_prestador_required
def mi_credito_prestador_view(request):
    from contractors.services.estado_evaluacion import construir_seguimiento_evaluacion
    solicitudes = (
        ContractorApplication.objects.activas()
        .filter(usuario=request.user)
        .select_related('empresa')
        .prefetch_related(
            'documentos', 'auditorias_predecision', 'requerimientos_subsanacion',
            'revisiones_manuales',
        )
        .order_by('-created_at', '-id')
    )
    solicitudes_con_progreso = []
    for solicitud in solicitudes:
        progreso = calcular_progreso_documental(solicitud)
        estado_publico = construir_estado_publico_solicitud(solicitud)
        solicitudes_con_progreso.append((solicitud, progreso, estado_publico))
    solicitud_principal = solicitudes_con_progreso[0] if solicitudes_con_progreso else None
    estados_publicos = {
        solicitud.id: estado_publico
        for solicitud, _progreso, estado_publico in solicitudes_con_progreso
    }
    estado_publico_principal = (
        estados_publicos.get(solicitud_principal[0].id) if solicitud_principal else None
    )
    confirmacion = (solicitud_principal[0].aprobaciones_pagador.order_by('-created_at', '-id').first()
                    if solicitud_principal else None)
    return render(
        request,
        'contractors/mi_credito_prestador.html',
        {
            'solicitudes_con_progreso': solicitudes_con_progreso,
            'solicitud_principal': solicitud_principal,
            'permite_nueva_solicitud': not any(s.estado in ESTADOS_EN_PROCESO for s in solicitudes),
            'solicitudes_anteriores': solicitudes_con_progreso[1:],
            'estados_publicos': estados_publicos,
            'estado_publico_principal': estado_publico_principal,
            'seguimiento_evaluacion': (
                construir_seguimiento_evaluacion(solicitud_principal[0], estado_publico=estado_publico_principal)
                if solicitud_principal else None
            ),
            'validacion_contratante': confirmacion.get_estado_display() if confirmacion else 'Pendiente',
            'requiere_consentimiento_centrales': bool(
                solicitud_principal and obtener_autorizacion_datacredito_vigente(solicitud_principal[0]) is None
            ),
            'timeline_publico_principal': (
                construir_timeline_publico_solicitud(
                    solicitud_principal[0],
                    solicitud_principal[1],
                    estado_publico_principal,
                )
                if solicitud_principal else None
            ),
        },
    )


@titular_prestador_required
@require_GET
def estado_evaluacion_prestador_view(request, solicitud_id):
    from contractors.services.estado_evaluacion import construir_seguimiento_evaluacion
    solicitud = _obtener_solicitud_del_usuario(solicitud_id, request.user)
    respuesta = JsonResponse(construir_seguimiento_evaluacion(solicitud))
    respuesta['Cache-Control'] = 'private, no-store, max-age=0'
    respuesta['Pragma'] = 'no-cache'
    return respuesta


@titular_prestador_required
def condiciones_solicitud_prestador_view(request, solicitud_id):
    solicitud = _obtener_solicitud_del_usuario(solicitud_id, request.user)
    return render(
        request,
        'contractors/condiciones_solicitud_prestador.html',
        {
            'solicitud': solicitud,
            'condiciones': construir_condiciones_guardadas(solicitud),
            'estado_publico': construir_estado_publico_solicitud(solicitud),
        },
    )


@titular_prestador_required
@custodia_carga()
def atender_subsanacion_prestador_view(request, solicitud_id, requerimiento_id):
    try:
        requerimiento = (
            RequerimientoSubsanacionPrestador.objects
            .select_related('solicitud', 'revision')
            .get(
                id=requerimiento_id,
                solicitud_id=solicitud_id,
                solicitud__usuario=request.user,
            )
        )
    except RequerimientoSubsanacionPrestador.DoesNotExist as exc:
        raise Http404('Requerimiento no encontrado.') from exc

    if request.method == 'POST':
        form = AtenderSubsanacionPrestadorForm(
            request.POST,
            request.FILES,
            requerimiento=requerimiento,
        )
        if form.is_valid():
            try:
                atender_requerimiento_subsanacion(
                    requerimiento,
                    form=form,
                    usuario=request.user,
                )
            except ValidationError as exc:
                form.add_error(None, str(exc))
            except Exception:
                form.add_error(None, 'No fue posible registrar la informacion. Intenta nuevamente.')
            else:
                messages.success(
                    request,
                    'La informacion fue registrada y quedo pendiente de validacion interna.',
                )
                return redirect('contractors:mi_credito')
    else:
        form = AtenderSubsanacionPrestadorForm(requerimiento=requerimiento)
    return render(
        request,
        'contractors/atender_subsanacion_prestador.html',
        {'requerimiento': requerimiento, 'solicitud': requerimiento.solicitud, 'form': form},
    )


def _obtener_solicitud_del_usuario(solicitud_id, usuario, *, bloquear=False):
    try:
        solicitudes = ContractorApplication.objects.select_related('empresa', 'usuario')
        if bloquear:
            solicitud = solicitudes.select_for_update(of=('self',)).get(id=solicitud_id, usuario=usuario)
            if ArchivoSolicitudPrestador.objects.filter(solicitud=solicitud).exists():
                raise ContractorApplication.DoesNotExist
            return solicitud
        return solicitudes.activas().get(id=solicitud_id, usuario=usuario)
    except (ContractorApplication.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404('Solicitud no encontrada.') from exc


def _solicitud_tiene_documentos_obligatorios(solicitud):
    return solicitud_tiene_documentos_obligatorios(solicitud)


def _actualizar_estado_documental(solicitud):
    return actualizar_estado_documental(solicitud)


def calcular_progreso_documental(solicitud):
    documentos = getattr(solicitud, '_prefetched_objects_cache', {}).get('documentos')
    if documentos is None:
        tipos_cargados = set(solicitud.documentos.values_list('tipo_documento', flat=True))
    else:
        tipos_cargados = {documento.tipo_documento for documento in documentos}
    total = len(DOCUMENTOS_OBLIGATORIOS_PRESTADOR)
    cargados = len(set(DOCUMENTOS_OBLIGATORIOS_PRESTADOR).intersection(tipos_cargados))
    porcentaje = int((cargados / total) * 100) if total else 0
    return {
        'cargados': cargados,
        'total': total,
        'porcentaje': porcentaje,
        'completo': cargados == total,
    }

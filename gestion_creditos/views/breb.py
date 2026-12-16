import mimetypes
import os
from collections import defaultdict
from datetime import datetime, time, timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Case, IntegerField, Q, Value, When
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from gestion_creditos.services.documentos_privados import formato_comprobante
from gestion_creditos.forms import CierrePagoBREBForm, ResolucionConflictoBREBForm, RevisionPagoBREBForm
from gestion_creditos.models import Empresa, HistorialPago, PagoBREB
from gestion_creditos.services.breb_close import aplicaciones_para_cierre, cerrar_pago_breb, usuario_puede_cerrar_pago_breb
from gestion_creditos.services import breb_guard
from gestion_creditos.services.breb_payments import (
    aprobar_pago_breb,
    obtener_configuracion_breb_activa,
    rechazar_pago_breb,
    usuario_puede_consultar_pago_breb,
    usuario_puede_revisar_pago_breb,
)


def _notificar_breb_despues_commit(nombre_funcion, pago):
    from django.db import transaction
    from gestion_creditos import email_service

    funcion = getattr(email_service, nombre_funcion)
    transaction.on_commit(lambda: funcion(pago))


def _respuesta_archivo_privado(campo_archivo, *, inline, filename=None):
    if not campo_archivo:
        raise Http404('El archivo no esta disponible.')
    try:
        archivo = campo_archivo.open('rb')
    except (FileNotFoundError, OSError, ValueError):
        raise Http404('El archivo no esta disponible.')
    content_type = mimetypes.guess_type(campo_archivo.name)[0] or 'application/octet-stream'
    nombre = filename or f'comprobante-breb{os.path.splitext(campo_archivo.name)[1].lower()}'
    return FileResponse(
        archivo,
        content_type=content_type,
        as_attachment=not inline,
        filename=nombre,
    )


@login_required(login_url='/pagador/login/')
def pagador_qr_breb_view(request):
    perfil = getattr(request.user, 'perfil_pagador', None)
    if not perfil or not perfil.es_pagador:
        raise PermissionDenied('El QR BRE-B es exclusivo para pagadores autorizados.')
    configuracion = obtener_configuracion_breb_activa()
    if not configuracion or not configuracion.qr:
        raise Http404('El QR BRE-B no esta disponible.')
    return _respuesta_archivo_privado(configuracion.qr, inline=True, filename='qr-breb.png')


@login_required
def comprobante_pago_breb_view(request, pago_id):
    pago = get_object_or_404(PagoBREB.objects.select_related('usuario', 'empresa'), pk=pago_id)
    if not usuario_puede_consultar_pago_breb(usuario=request.user, pago_breb=pago):
        raise PermissionDenied('No puedes consultar este comprobante.')
    response = _respuesta_archivo_privado(pago.comprobante, inline=False)
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


def _pago_breb_para_revision(request, pago_id):
    pago = get_object_or_404(PagoBREB.objects.select_related('usuario', 'empresa'), pk=pago_id)
    if not usuario_puede_revisar_pago_breb(usuario=request.user, pago_breb=pago):
        raise PermissionDenied('La revision BRE-B es exclusiva del equipo interno autorizado.')
    return pago


@login_required
@permission_required('gestion_creditos.review_pagobreb', raise_exception=True)
def admin_comprobante_pago_breb_view(request, pago_id):
    pago = _pago_breb_para_revision(request, pago_id)
    return _respuesta_archivo_privado(pago.comprobante, inline=False)


@login_required
@permission_required('gestion_creditos.review_pagobreb', raise_exception=True)
def admin_previsualizar_comprobante_pago_breb_view(request, pago_id):
    pago = _pago_breb_para_revision(request, pago_id)
    if not pago.comprobante:
        raise Http404('Comprobante no disponible.')
    try:
        archivo = pago.comprobante.open('rb')
    except (OSError, ValueError):
        raise Http404('Comprobante no disponible.') from None
    try:
        extension, inline = formato_comprobante(archivo.file)
        archivo.seek(0)
        nombre = 'comprobante-breb' + (extension if inline else '.bin')
        response = FileResponse(archivo, as_attachment=not inline, filename=nombre,
                                content_type=mimetypes.guess_type(nombre)[0] if inline else 'application/octet-stream')
    except Exception:
        archivo.close()
        raise
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    response['Referrer-Policy'] = 'no-referrer'
    return response


@login_required
@permission_required('gestion_creditos.review_pagobreb', raise_exception=True)
def admin_pagos_breb_view(request, *, present=render, report_id=None):
    if not usuario_puede_revisar_pago_breb(usuario=request.user, pago_breb=None):
        raise PermissionDenied('La bandeja BRE-B es exclusiva del equipo interno autorizado.')

    queryset = PagoBREB.objects.select_related(
        'usuario', 'empresa', 'revisado_por', 'credito', 'historial_pago'
    ).prefetch_related(
        'detalles__credito__usuario',
        'detalles__cuota',
        'detalles__historial_pago',
        'detalles__vinculo_cierre__asiento__pago',
    ).annotate(
        prioridad_revision=Case(
            When(estado=PagoBREB.Estado.PENDIENTE_VERIFICACION, then=Value(0)),
            default=Value(1),
            output_field=IntegerField(),
        )
    ).order_by('prioridad_revision', '-creado_en', '-pk')
    puede_resolver = breb_guard.puede_resolver_conflicto(request.user)
    if puede_resolver:
        queryset = queryset.prefetch_related('resoluciones_conflicto__revisor')
    estado = (request.GET.get('estado') or '').strip()
    empresa_id = (request.GET.get('empresa') or '').strip()
    referencia = (request.GET.get('referencia') or '').strip()
    fecha_desde = (request.GET.get('fecha_desde') or '').strip()
    fecha_hasta = (request.GET.get('fecha_hasta') or '').strip()
    reportado_por = (request.GET.get('reportado_por') or '').strip()
    if estado in PagoBREB.Estado.values:
        queryset = queryset.filter(estado=estado)
    if empresa_id.isdigit():
        queryset = queryset.filter(empresa_id=int(empresa_id))
    if referencia:
        queryset = queryset.filter(referencia_reportada__icontains=referencia)
    zona_horaria = timezone.get_current_timezone()
    if fecha_desde and (fecha_desde_valida := parse_date(fecha_desde)):
        inicio = timezone.make_aware(datetime.combine(fecha_desde_valida, time.min), zona_horaria)
        queryset = queryset.filter(creado_en__gte=inicio)
    if fecha_hasta and (fecha_hasta_valida := parse_date(fecha_hasta)):
        fin_exclusivo = timezone.make_aware(
            datetime.combine(fecha_hasta_valida + timedelta(days=1), time.min),
            zona_horaria,
        )
        queryset = queryset.filter(creado_en__lt=fin_exclusivo)
    if reportado_por:
        queryset = queryset.filter(
            Q(usuario__username__icontains=reportado_por)
            | Q(usuario__email__icontains=reportado_por)
            | Q(usuario__first_name__icontains=reportado_por)
            | Q(usuario__last_name__icontains=reportado_por)
        )

    if report_id is not None:
        queryset = queryset.filter(pk=report_id)
        get_object_or_404(queryset, pk=report_id)
    page_obj = Paginator(queryset, 10).get_page(request.GET.get('page'))
    revisables = [
        p for p in page_obj if p.estado == PagoBREB.Estado.PENDIENTE_VERIFICACION
        and usuario_puede_cerrar_pago_breb(usuario=request.user, pago_breb=p)
    ]
    por_obligacion = defaultdict(list)
    if revisables:
        ids = {d.cuota_id for p in revisables for d in p.detalles.all() if d.cuota_id}
        for asiento in aplicaciones_para_cierre(ids):
            por_obligacion[asiento.cuota_id, asiento.credito_id, asiento.monto_total_aplicado].append(asiento)
        for pago in revisables:
            detalles = list(pago.detalles.all())
            for detalle in detalles:
                detalle.candidatos_cierre = por_obligacion[detalle.cuota_id, detalle.credito_id, detalle.valor_reportado]
            pago.puede_cerrar_ui = bool(detalles) and all(d.candidatos_cierre for d in detalles)
    for pago in page_obj.object_list:
        extension = os.path.splitext(pago.comprobante.name or '')[1].lower()
        pago.comprobante_tipo_ui = 'pdf' if extension == '.pdf' else 'image'

    query_params = request.GET.copy()
    query_params.pop('page', None)
    empresas = Empresa.objects.filter(pagos_breb__isnull=False).distinct().order_by('nombre')
    return present(request, 'gestion_creditos/admin_pagos_breb.html', {
        'pagos_breb': page_obj,
        'estados_breb': PagoBREB.Estado.choices,
        'estado_actual': estado,
        'empresa_actual': empresa_id,
        'empresas_breb': empresas,
        'referencia_actual': referencia,
        'fecha_desde_actual': fecha_desde,
        'fecha_hasta_actual': fecha_hasta,
        'reportado_por_actual': reportado_por,
        'puede_resolver_breb': puede_resolver,
        'permite_mismo_operador': breb_guard.mismo_operador_habilitado(request.user),
        'querystring_without_page': query_params.urlencode(),
    })


@login_required
@permission_required('gestion_creditos.review_pagobreb', raise_exception=True)
@require_POST
def admin_decidir_pago_breb_view(request, pago_id):
    pago = get_object_or_404(PagoBREB, pk=pago_id)
    if not usuario_puede_revisar_pago_breb(usuario=request.user, pago_breb=pago):
        raise PermissionDenied('La revision BRE-B es exclusiva del equipo interno autorizado.')

    cierre = request.POST.get('accion') == 'cerrar_sin_aplicacion'
    if cierre and not usuario_puede_cerrar_pago_breb(usuario=request.user, pago_breb=pago):
        raise PermissionDenied('Se requiere el permiso explícito de cierre BRE-B.')
    form = CierrePagoBREBForm(request.POST) if cierre else RevisionPagoBREBForm(request.POST)
    if not form.is_valid():
        for errores in form.errors.values():
            for error in errores:
                messages.error(request, error)
        return redirect('gestion:pagos_breb')

    try:
        if cierre:
            vinculos = {d.pk: request.POST.get(f'asiento_{d.pk}') for d in pago.detalles.all()}
            _, efectuado = cerrar_pago_breb(pago_breb=pago, usuario=request.user, vinculos=vinculos, **form.cleaned_data)
            if efectuado:
                messages.success(request, 'Reporte cerrado sin aplicación. No se registró un nuevo pago.')
            else:
                messages.info(request, 'El reporte ya estaba cerrado con esta conciliación.')
        elif request.POST.get('accion') == 'aprobar':
            valores_aprobados = {
                detalle.pk: request.POST.get(f'valor_detalle_{detalle.pk}')
                for detalle in pago.detalles.all()
            }
            pago, aplicado = aprobar_pago_breb(
                pago_breb=pago,
                usuario=request.user,
                valores_aprobados=valores_aprobados,
                valor_aprobado=form.cleaned_data.get('valor_aprobado'),
                importe_conciliado=request.POST.get('importe_conciliado'),
                referencia_conciliada=request.POST.get('referencia_conciliada'),
            )
            if aplicado:
                _notificar_breb_despues_commit('enviar_pago_breb_aprobado', pago)
                messages.success(request, 'El pago BRE-B agrupado fue verificado y aplicado completamente.')
            else:
                messages.info(request, 'El pago BRE-B ya habia sido aplicado.')
        else:
            pago = rechazar_pago_breb(
                pago_breb=pago,
                usuario=request.user,
                motivo=form.cleaned_data.get('motivo_rechazo'),
            )
            _notificar_breb_despues_commit('enviar_pago_breb_rechazado', pago)
            messages.success(request, 'El reporte BRE-B fue rechazado sin modificar la cartera.')
    except ValidationError as exc:
        for error in exc.messages:
            messages.error(request, error)
    return redirect('gestion:pagos_breb')


@login_required
@permission_required('gestion_creditos.resolve_pagobreb_conflict', raise_exception=True)
@require_POST
def admin_resolver_conflicto_breb_view(request, pago_id):
    if not breb_guard.puede_resolver_conflicto(request.user):
        raise PermissionDenied('Se requiere un revisor interno autorizado.')
    reporte = get_object_or_404(PagoBREB, pk=pago_id)
    form = ResolucionConflictoBREBForm(request.POST, request.FILES)
    if not form.is_valid():
        for errores in form.errors.values():
            for error in errores:
                messages.error(request, error)
        return redirect('gestion:pagos_breb')
    datos = form.cleaned_data
    detalle = get_object_or_404(reporte.detalles.select_related('credito'), pk=datos.pop('credito'))
    actor = get_object_or_404(get_user_model(), pk=datos.pop('ejecutor'), is_active=True, is_staff=True)
    canal = datos.pop('canal')
    reporte_pago_id = datos.pop('reporte_pago')
    comprobante = datos.pop('comprobante')
    destino = get_object_or_404(PagoBREB, pk=reporte_pago_id, empresa_id=reporte.empresa_id) if reporte_pago_id else None
    if canal == 'BREB':
        datos['metodo'] = HistorialPago.MetodoPago.BREB
    elif not datos['metodo']:
        messages.error(request, 'Selecciona el método exacto de la aplicación manual.')
        return redirect('gestion:pagos_breb')
    try:
        resolucion, nueva = breb_guard.resolver_conflicto(
            reporte=reporte, credito=detalle.credito, revisor=request.user, ejecutor=actor,
            origen=breb_guard.ADMIN if canal == 'ADMIN' else breb_guard.BREB,
            reporte_pago=destino, huella=breb_guard.obtener_huella_pago(comprobante), **datos,
        )
        if nueva:
            messages.success(request, f'Resolución #{resolucion.pk} registrada. No se aplicó dinero.')
        else:
            messages.info(request, f'Ya existe la resolución #{resolucion.pk}; no se modificó ni duplicó.')
    except ValidationError as exc:
        for error in exc.messages:
            messages.error(request, error)
    return redirect('gestion:pagos_breb')

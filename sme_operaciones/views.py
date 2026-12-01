from datetime import date
from hashlib import sha256
from pathlib import Path
import re

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from openpyxl import Workbook

from gestion_creditos.models import CierreCarteraSME
from gestion_creditos.services import sme_mensual as m
from gestion_creditos.services.facilidat_xlsx import ENCABEZADOS_FACILIDAT, _bytes, _filas_internas
from gestion_creditos.views.reporte_sme import adjunto, requiere_operador, serializar
from . import consentimiento, preparacion
from .conciliacion import importar, vincular
from .formularios import GRUPOS
from .models import DecisionReporte, GiroBancario, SoporteCampo


@never_cache
@login_required(login_url='/libranza/login/')
@require_http_methods(['GET', 'POST'])
def decision(request, credito_id):
    if hasattr(request.user, 'perfil_pagador'):
        raise PermissionDenied
    c = get_object_or_404(consentimiento.libranzas(), pk=credito_id, usuario=request.user)
    p = consentimiento.presentacion(request.user, c.pk)
    if not p:
        raise Http404
    if request.method == 'POST':
        try:
            consentimiento.registrar(request.user, c, request.POST)
        except ValidationError as exc:
            return HttpResponse(exc.messages[0], status=400)
        return redirect('libranza:sme_decision', c.pk)
    return render(request, 'sme_operaciones/titular.html', dict(credito=c, presentacion_sme=p,
        recibo=DecisionReporte.objects.filter(credito=c, titular=request.user).order_by('-fecha', '-pk').first()))


def obtener(pk):
    c = get_object_or_404(CierreCarteraSME, pk=pk, producto='LIBRANZA')
    if sha256(serializar(c.contenido)).hexdigest() != c.sha256:
        raise m.CustodiaNoDisponible
    return c


def error_custodia():
    return HttpResponse('NO REMITIR. Falta una fuente privada de la edición o no coincide su huella.', status=409)


@requiere_operador
@require_GET
def bandeja(request, cierre_id, accion='bandeja'):
    try:
        c = obtener(cierre_id)
        filas, motivos, huella, acta = preparacion.evaluar(c)
        if accion in ('preparar', 'administrativo'):
            wb = Workbook()
            ws = wb.active
            ws.title = 'Positivas NO REMITIR' if accion == 'preparar' else 'Administrativo NO REMITIR'
            _filas_internas(ws, ENCABEZADOS_FACILIDAT, (
                [r['celdas'].get(k) for k in preparacion.COLUMNAS] for r in filas if accion == 'administrativo' or r['positiva']))
            _filas_internas(wb.create_sheet('Pendientes'), ('ID Core', 'Categoría', 'Campos', 'Conciliación'), (
                [r['id'], r['categoria'], ', '.join(r['faltantes']), ' '.join(r['motivos'])] for r in filas))
            _filas_internas(wb.create_sheet('Control'), ('Uso', 'Referencia'),
                            [('NO REMITIR', huella), *[('Pendiente', x) for x in motivos]])
            clase = 'PRIMERA_POSITIVA' if accion == 'preparar' else 'ADMINISTRATIVO_CONCILIADO'
            return adjunto(_bytes(wb), f'SME_{clase}_{c.corte}_NO_REMITIR.xlsx')
        if accion in ('validar', 'autorizado') and not motivos:
            if accion == 'autorizado' and not request.user.has_perm('sme_operaciones.descargar_oficial_sme'):
                raise PermissionDenied
            nombre = acta.get('plano_archivo', '')
            if not re.fullmatch(r'[a-zA-Z0-9_-]+\.txt', nombre, re.I):
                raise m.CustodiaNoDisponible
            contenido = m._leer(Path(settings.SME_ACTA_ARCHIVO).parent / nombre, acta['plano_sha256'], 32 << 20)
            if not contenido.strip():
                raise m.CustodiaNoDisponible
            if accion == 'autorizado':
                return adjunto(contenido, nombre, 'application/octet-stream')
        if accion not in ('bandeja', 'validar', 'autorizado'):
            raise Http404
        return render(request, 'sme_operaciones/bandeja.html', dict(cierre=c, filas=filas, motivos=motivos,
            huella=huella), status=409 if motivos and accion == 'autorizado' else 200)
    except m.CustodiaNoDisponible:
        return error_custodia()


@requiere_operador
@require_POST
def lote(request, cierre_id):
    if not request.user.has_perm('sme_operaciones.conciliar_sme'):
        raise PermissionDenied
    try:
        obtener(cierre_id)
        f = request.FILES.get('lote')
        if not f:
            return HttpResponse('Seleccione un CSV.', status=400)
        importar(f, request.user)
    except m.CustodiaNoDisponible:
        return error_custodia()
    except ValidationError as exc:
        return HttpResponse(exc.messages[0], status=400)
    return redirect('gestion:sme_trabajo', cierre_id, 'bandeja')


@requiere_operador
@require_http_methods(['GET', 'POST'])
def caso(request, cierre_id, pk):
    if request.method == 'POST' and not request.user.has_perm('sme_operaciones.conciliar_sme'):
        raise PermissionDenied
    try:
        c = obtener(cierre_id)
        filas, _, _, _ = preparacion.evaluar(c, pk)
        if len(filas) != 1:
            raise Http404
        fila = filas[0]
        credito = get_object_or_404(consentimiento.libranzas(), pk=pk, numero_credito=fila['numero'])
        grupo = request.POST.get('grupo') if request.method == 'POST' else request.GET.get('grupo', 'Identificacion')
        if grupo not in GRUPOS:
            raise Http404
        form = GRUPOS[grupo](request.POST if request.method == 'POST' else None, request.FILES or None)
        if request.method == 'POST' and form.is_valid():
            d = form.cleaned_data
            try:
                with transaction.atomic():
                    if grupo == 'Liquidacion':
                        vincular(credito, d['giro'], request.user, d['referencia'], d['soporte'], d['neto'],
                                 d['beneficiario'])
                    else:
                        valores = {k: v.strftime('%Y%m%d') if isinstance(v, date) else str(v)
                                   for k, v in d.items() if k in preparacion.COLUMNAS and v not in (None, '')}
                        if grupo == 'Cartera' and d.get('L') and (d['K'] == '0' or d['L'] > c.corte):
                            raise ValidationError('En situación normal se usa F. El evento no puede ser posterior al corte.')
                        if any(d.get(k) and d[k] > c.corte for k in ('AB', 'P')):
                            raise ValidationError('La evidencia corresponde a una fecha posterior al corte.')
                        if grupo == 'Cartera':
                            valores['registros_cotejados'] = sorted(d['registros'])
                            valores['reestructuraciones_core'] = list(credito.reestructuraciones.filter(
                                fecha_reestructuracion__date__lte=c.corte).order_by('pk').values_list('pk', flat=True))
                            valores['origen_cotejado'] = True
                        SoporteCampo.objects.create(credito=credito, corte=c.corte, grupo=grupo, datos=valores,
                            referencia=d['referencia'], sha256=d['soporte'], operador=request.user)
            except ValidationError as exc:
                form.add_error(None, exc)
            except IntegrityError:
                form.add_error(None, 'El movimiento ya está vinculado. Revise la conciliación.')
            else:
                return redirect('gestion:sme_caso', c.pk, pk)
        return render(request, 'sme_operaciones/caso.html', dict(form=form, grupo=grupo, grupos=GRUPOS,
            cierre=c, fila=fila, giros=GiroBancario.objects.filter(obligacion=credito.numero_credito),
            fuente=next(r for r in c.contenido['filas'] if r['credito_id_interno'] == pk),
            eventos=credito.reestructuraciones.filter(fecha_reestructuracion__date__lte=c.corte),
            soportes=SoporteCampo.objects.filter(credito=credito, corte=c.corte).order_by('-pk')))
    except m.CustodiaNoDisponible:
        return error_custodia()

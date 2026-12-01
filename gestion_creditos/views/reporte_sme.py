"""Staff-only preview and downloads; never provides a provider artifact."""
from datetime import date, datetime
from functools import wraps
from hashlib import sha256
import json

from django import forms
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import DatabaseError, transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from gestion_creditos.models import CierreCarteraSME
from gestion_creditos.services.facilidat_xlsx import (
    REFERENCIA_FACILIDAT_SHA256, XLSX_CONTENT_TYPE, xlsx_cartera_interna, xlsx_excepciones,
    xlsx_preparacion_facilidat, xlsx_sintetico_facilidat, soporte_excepcion,
)
from gestion_creditos.services.reporte_sme import PRODUCTOS, construir_cierre, validar_parametros
from gestion_creditos.services import sme_mensual as mensual


PERMISO = 'gestion_creditos.operar_cierre_cartera_sme'
CLASES_PREPARACION = {'facilidat-preparacion': None, 'primera-positiva': 'positiva', 'primera-mixta': 'mixta'}


def requiere_operador(func):
    @wraps(func)
    def comprobar(request, *args, **kwargs):
        if not request.user.has_perm(PERMISO) or hasattr(request.user, 'perfil_pagador'):
            raise PermissionDenied
        return func(request, *args, **kwargs)
    return never_cache(staff_member_required(comprobar))


def serializar(data):
    return json.dumps(data, cls=DjangoJSONEncoder, sort_keys=True, ensure_ascii=False, indent=2).encode('utf-8')


def guardar(datos, usuario):
    datos.update(plantilla_sha256=REFERENCIA_FACILIDAT_SHA256, operador_id=usuario.pk)
    crudo = serializar(datos)
    return CierreCarteraSME.objects.create(corte=datos['corte'], producto=datos['producto'],
        generado_por=usuario, plantilla_sha256=REFERENCIA_FACILIDAT_SHA256,
        sha256=sha256(crudo).hexdigest(), contenido=json.loads(crudo))


def adjunto(contenido, nombre, tipo=XLSX_CONTENT_TYPE):
    respuesta = HttpResponse(contenido, content_type=tipo)
    respuesta['Content-Disposition'] = f'attachment; filename="{nombre}"'
    respuesta['X-Content-Type-Options'] = 'nosniff'
    respuesta['X-Reporte-SHA256'] = sha256(contenido).hexdigest()
    return respuesta


@requiere_operador
@require_GET
def archivo_privado(request, clave):
    try:
        if clave == 'plantilla':
            return adjunto(mensual.plantilla_original(), mensual.PLANTILLA, 'application/vnd.ms-excel')
        if clave == 'kit-nativo':
            from gestion_creditos.services.sme_nativo import kit_validacion
            return adjunto(kit_validacion(), 'FACILIDAT_ENSAYO_NATIVO_NO_REMITIR.zip', 'application/zip')
        if clave not in mensual.ARCHIVOS:
            raise Http404
        nombre, contenido = mensual.archivado(clave)
    except mensual.CustodiaNoDisponible:
        return HttpResponse('Archivo privado no disponible o huella no válida.', status=409)
    return adjunto(contenido, nombre)


@requiere_operador
@require_POST
def generar_mes(request):
    mes=request.POST.get('periodo','')
    try:
        corte, preliminar = mensual.periodo(mes)
    except ValueError:
        return HttpResponse('Seleccione un período desde junio de 2026 hasta el mes actual.',status=400)
    try:
        if mes in mensual.ARCHIVOS and mes!='2026-11':
            datos=mensual.desde_archivo(mes)
        elif mes=='2026-11' and request.POST.get('edicion')=='archivada':
            datos=mensual.desde_archivo(mes)
        else:
            datos=mensual.enriquecer(construir_cierre(corte,'LIBRANZA',preliminar=preliminar))
            datos['periodo']=mes
        cierre=guardar(datos,request.user)
    except mensual.CustodiaNoDisponible:
        return HttpResponse('Falta el paquete de custodia verificado. No se sustituyó la edición acreditada.',status=409)
    except (RuntimeError,DatabaseError):
        return HttpResponse('No se pudo guardar un cierre consistente.',status=503)
    return redirect('gestion:cartera_sme_detalle',cierre.pk)


@requiere_operador
@require_POST
def revisar_fila(request, cierre_id):
    anterior=get_object_or_404(CierreCarteraSME,pk=cierre_id,producto='LIBRANZA')
    datos=anterior.contenido
    if sha256(serializar(datos)).hexdigest()!=anterior.sha256 or not datos.get('periodo'):
        return HttpResponse('No se acreditó un cierre mensual íntegro.',status=409)
    if datos.get('preliminar'):
        return HttpResponse('La edición preliminar es inmutable. Genere el corte final después de cerrar el mes.',status=409)
    try:
        identificador=int(request.POST.get('obligacion',''))
        fila=next(r for r in datos['filas'] if r['credito_id_interno']==identificador and r.get('incidencia_financiera'))
    except (ValueError,StopIteration):
        return HttpResponse('Excepción no incluida en este cierre.',status=400)
    # Recalculate only after evidence has been corrected by its owner, never override the cause manually.
    try:
        nueva=mensual.enriquecer(construir_cierre(anterior.corte,'LIBRANZA',ids_revision=[identificador]))['filas']
    except (RuntimeError,DatabaseError):
        return HttpResponse('No fue posible cotejar la obligación.',status=503)
    if len(nueva)!=1 or nueva[0].get('incidencia_financiera'):
        return HttpResponse('La fuente aún no acredita la resolución. Se conserva el cierre anterior.',status=409)
    with transaction.atomic():
        CierreCarteraSME.objects.select_for_update().get(pk=cierre_id)
        previa=CierreCarteraSME.objects.filter(contenido__revision_sme__origen=str(cierre_id)).first()
        if previa:
            return redirect('gestion:cartera_sme_detalle',previa.pk)
        fila.clear()
        fila.update(nueva[0])
        datos['revision_sme']={'origen':str(cierre_id),'huella':anterior.sha256,'obligacion':identificador}
        copia=guardar(mensual.resumir(datos),request.user)
    return redirect('gestion:cartera_sme_detalle',copia.pk)


class CierreCarteraSMEForm(forms.Form):
    corte = forms.DateField(label='Fecha de corte', widget=forms.DateInput(
        format='%Y-%m-%d', attrs={'type': 'date', 'class': 'form-control'}))
    producto = forms.ChoiceField(label='Producto', choices=PRODUCTOS, required=False,
                                 widget=forms.Select(attrs={'class': 'form-select'}))

    def clean(self):
        cleaned = super().clean()
        if not self.errors:
            try:
                validar_parametros(cleaned['corte'], cleaned['producto'])
            except ValueError:
                self.add_error('corte', 'Seleccione un día ya cerrado en la hora de Bogotá.')
        return cleaned


@requiere_operador
@require_http_methods(['GET', 'POST'])
def cartera_sme(request, cierre_id=None):
    cierre = get_object_or_404(CierreCarteraSME, pk=cierre_id) if cierre_id else None
    form = CierreCarteraSMEForm(
        request.POST if request.method == 'POST' else None,
        initial={'corte': cierre.corte if cierre else date(2026, 10, 31),
                 'producto': cierre.producto if cierre else ''},
    )
    if request.method == 'POST' and form.is_valid():
        try:
            datos = construir_cierre(**form.cleaned_data)
        except (RuntimeError, DatabaseError):
            form.add_error(None, 'No fue posible obtener una lectura histórica consistente. No se guardó un cierre.')
        else:
            copia = guardar(datos,request.user)
            return redirect('gestion:cartera_sme_detalle', cierre_id=copia.pk)
    incidencias = [(r, soporte_excepcion(r['incidencia_financiera'])) for r in cierre.contenido['filas']
                   if r.get('incidencia_financiera')] if cierre else []
    return render(request, 'gestion_creditos/admin_cartera_sme.html', {
        'incidencias_sme': incidencias,
        'form': form, 'cierre': cierre, 'historial': CierreCarteraSME.objects.defer('contenido')[:30],
        'mes_actual': datetime.now(mensual.core.ZONA).strftime('%Y-%m'),
        'meses_archivo': list(mensual.ARCHIVOS)[:6], 'pendientes_oficiales': mensual.PENDIENTES,
    })


@requiere_operador
@require_GET
def descargar_cartera_sme(request, cierre_id, clase):
    if clase not in ('conciliacion', 'excepciones', 'excepciones-xlsx', 'cartera-xlsx',
                     'facilidat-sintetico', 'facilidat-real', 'mensual', *CLASES_PREPARACION):
        raise Http404
    cierre = get_object_or_404(CierreCarteraSME, pk=cierre_id)
    contenido = serializar(cierre.contenido)
    if sha256(contenido).hexdigest() != cierre.sha256:
        return HttpResponse('Huella del cierre no coincide. Descarga bloqueada.', status=409)
    if clase == 'facilidat-real':
        return HttpResponse('Archivo oficial pendiente de validación. '+' '.join(mensual.PENDIENTES), status=409)
    tipo = 'application/json; charset=utf-8'
    nombre = f'sme-interno-{clase}-{cierre.corte}-{cierre.pk}.json'
    if clase == 'mensual':
        if not cierre.contenido.get('periodo'):
            raise Http404
        try:
            contenido=mensual.mensual_xlsx(cierre.contenido,cierre.sha256)
        except mensual.CustodiaNoDisponible:
            return HttpResponse('Archivo de custodia no verificable.',status=409)
        sufijo='_PRELIMINAR' if cierre.contenido['preliminar'] else ''
        respuesta=adjunto(contenido,'SME_'+cierre.contenido['periodo'].replace('-','')+sufijo+'.xlsx')
        respuesta['X-Cierre-SHA256']=cierre.sha256
        return respuesta
    if clase == 'excepciones':
        contenido = serializar({
            'tipo': 'EXCEPCIONES_INTERNAS_NO_REMITIR', 'corte': cierre.corte,
            'huella_conciliacion': cierre.sha256,
            'filas': [{k: row[k] for k in ('credito_id_interno', 'numero_obligacion_interno', 'producto', 'categoria',
                                           'incidencia_financiera', 'impedimentos_reporte') if k in row}
                      for row in cierre.contenido['filas'] if row['impedimentos_reporte']],
        })
    elif clase == 'excepciones-xlsx':
        contenido = xlsx_excepciones(cierre.contenido, cierre.sha256)
        tipo = XLSX_CONTENT_TYPE
        nombre = f'SME_EXCEPCIONES_{cierre.corte}_NO_REMITIR.xlsx'
    elif clase == 'facilidat-sintetico':
        contenido = xlsx_sintetico_facilidat()
        tipo = XLSX_CONTENT_TYPE
        nombre = 'FACILIDAT_CARGA_SINTETICA_NO_REMITIR.xlsx'
    elif clase == 'cartera-xlsx':
        contenido = xlsx_cartera_interna(cierre.contenido, cierre.sha256)
        tipo = XLSX_CONTENT_TYPE
        nombre = f'SME_CARTERA_{cierre.corte}_NO_REMITIR.xlsx'
    elif clase in CLASES_PREPARACION:
        try:
            contenido = xlsx_preparacion_facilidat(
                cierre.contenido, cierre.sha256, escenario=CLASES_PREPARACION[clase],
            )
        except ValueError as exc:
            if str(exc) != 'FACILIDAT_REQUIERE_ULTIMO_DIA_DEL_MES':
                raise
            return HttpResponse('Facilidat requiere el último día del mes. El cierre interno sigue disponible.', status=409)
        tipo = XLSX_CONTENT_TYPE
        nombre = f'SME_{clase.upper()}_{cierre.corte}_NO_REMITIR.xlsx'
    respuesta = HttpResponse(contenido, content_type=tipo)
    respuesta['Content-Disposition'] = f'attachment; filename="{nombre}"'
    respuesta['X-Content-Type-Options'] = 'nosniff'
    respuesta['X-Reporte-SHA256'] = sha256(contenido).hexdigest()
    respuesta['X-Cierre-SHA256'] = cierre.sha256
    return respuesta

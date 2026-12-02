from django import forms
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import ValidationError
from django.core.exceptions import ObjectDoesNotExist
from decimal import Decimal
from pathlib import Path
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from django.http import FileResponse

from gestion_creditos.models import Credito, CuotaAmortizacion, Empresa, OperacionTesoreriaLibranza as Acta
from gestion_creditos.services import tesoreria_libranza as servicio


class TransferenciaForm(forms.Form):
    referencia = forms.CharField(label='Referencia bancaria',max_length=100)
    fecha_valor = forms.DateField(label='Fecha efectiva',widget=forms.DateInput(attrs={'type':'date'}))
    recibido = forms.DecimalField(label='Importe recibido (COP)',max_digits=12,decimal_places=2,min_value=0)
    comprobante = forms.FileField(widget=forms.FileInput(attrs={'accept':'.pdf,.jpg,.jpeg,.png'}))


class AgrupadoForm(TransferenciaForm):
    previo = forms.IntegerField(label='ID del pago ya registrado (opcional)',min_value=1,required=False)

    def __init__(self,*args,empresa,**kwargs):
        super().__init__(*args,**kwargs)
        self.cuotas = list(CuotaAmortizacion.objects.filter(pagada=False,credito__linea='LIBRANZA',
            credito__estado__in=('ACTIVO','EN_MORA'),credito__detalle_libranza__es_prestador_servicios=False,
            credito__detalle_libranza__empresa=empresa).select_related('credito')
            .order_by('credito_id','numero_cuota','pk').distinct('credito_id'))
        for q in self.cuotas:
            maximo = min(q.valor_cuota-(q.monto_pagado or 0),q.credito.saldo_pendiente or 0)
            self.fields[f'cuota_{q.pk}'] = forms.DecimalField(required=False,min_value=Decimal('.01'),
                max_value=maximo,decimal_places=2,max_digits=12,widget=forms.NumberInput(attrs={'placeholder':str(maximo)}),
                label=f'{q.credito.numero_credito} · cuota {q.numero_cuota} · pendiente {maximo}')


@staff_member_required
@never_cache
@require_http_methods(['GET','POST'])
def agrupado(request,empresa_id):
    servicio.exigir_operador(request.user)
    e = get_object_or_404(Empresa,pk=empresa_id)
    form = AgrupadoForm(request.POST or None,request.FILES or None,empresa=e)
    if form.is_valid():
        datos = form.cleaned_data
        cuotas = [[q.credito_id,q.pk,format(datos[f'cuota_{q.pk}'],'.2f')] for q in form.cuotas if datos[f'cuota_{q.pk}']]
        try:
            a = servicio.preparar(actor=request.user,tipo='AGRUPADO',empresa_id=e.pk,
                seleccion={'previo':datos['previo'],'cuotas':cuotas},**{k:datos[k] for k in TransferenciaForm.base_fields})
            return redirect('gestion:tesoreria_acta',pk=a.pk)
        except ObjectDoesNotExist:
            form.add_error(None,'La referencia interna del pago no existe.')
        except ValidationError as exc:
            form.add_error(None,exc)
    recientes = Acta.objects.filter(empresa=e,actor=request.user,tipo='AGRUPADO').order_by('-pk')[:20]
    return render(request,'gestion_creditos/tesoreria.html',dict(form=form,titulo=f'Registrar pago agrupado · {e}',recientes=recientes))


@staff_member_required
@never_cache
@require_http_methods(['GET','POST'])
def cancelar(request,credito_id):
    servicio.exigir_operador(request.user)
    c = get_object_or_404(Credito,pk=credito_id,linea='LIBRANZA',detalle_libranza__es_prestador_servicios=False)
    form = TransferenciaForm(request.POST or None,request.FILES or None)
    if form.is_valid():
        try:
            a = servicio.preparar(actor=request.user,tipo='CANCELACION',empresa_id=c.detalle_libranza.empresa_id,
                                  seleccion={'credito':c.pk},**form.cleaned_data)
            return redirect('gestion:tesoreria_acta',pk=a.pk)
        except ValidationError as exc:
            form.add_error(None,exc)
    recientes = Acta.objects.filter(tipo='CANCELACION',actor=request.user,seleccion__credito=c.pk).order_by('-pk')[:20]
    return render(request,'gestion_creditos/tesoreria.html',{'form':form,'titulo':'Cancelar anticipadamente','credito':c,'recientes':recientes})


@staff_member_required
@never_cache
@require_http_methods(['GET'])
def soporte(request,pk):
    servicio.exigir_operador(request.user)
    a = get_object_or_404(Acta,pk=pk,actor=request.user)
    return FileResponse(a.comprobante.open('rb'),as_attachment=True,filename='comprobante'+
                        Path(a.comprobante.name).suffix,content_type='application/octet-stream')


@staff_member_required
@never_cache
@require_http_methods(['GET','POST'])
def acta(request,pk):
    servicio.exigir_operador(request.user)
    a = get_object_or_404(Acta,pk=pk,actor=request.user)
    error = None
    if request.method == 'POST':
        try:
            servicio.aplicar(actor=request.user,acta_id=a.pk,revision_confirmada=request.POST.get('revision'))
            return redirect('gestion:tesoreria_acta',pk=a.pk)
        except ValidationError as exc:
            error = '; '.join(exc.messages)
    return render(request,'gestion_creditos/tesoreria.html',dict(titulo='Conciliación del recaudo',acta=a,
                  revision=servicio.revision(a),error=error), status=409 if error else 200)

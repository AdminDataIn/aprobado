from django import forms
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from gestion_creditos.models import Credito, OperacionTesoreriaLibranza as Acta
from gestion_creditos.services import tesoreria_libranza as servicio


class TransferenciaForm(forms.Form):
    referencia = forms.CharField(label='Referencia bancaria',max_length=100)
    fecha_valor = forms.DateField(label='Fecha efectiva',widget=forms.DateInput(attrs={'type':'date'}))
    recibido = forms.DecimalField(label='Importe recibido (COP)',max_digits=12,decimal_places=2,min_value=0)
    comprobante = forms.FileField(widget=forms.FileInput(attrs={'accept':'.pdf,.jpg,.jpeg,.png'}))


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
    return render(request,'gestion_creditos/tesoreria.html',{'form':form,'titulo':'Cancelar anticipadamente','credito':c})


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

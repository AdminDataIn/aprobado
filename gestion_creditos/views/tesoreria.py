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
from django.core.files import File
from django.core.paginator import Paginator
from django.db.models import Q
from django.urls import reverse

from gestion_creditos.models import Credito, CuotaAmortizacion, Empresa, HistorialPago, OperacionTesoreriaLibranza as Acta
from gestion_creditos.services.breb_guard import normalizar_ref
from gestion_creditos.models import calcular_hash_archivo
from gestion_creditos.services import tesoreria_libranza as servicio




def recuperacion_manual(actor, credito, referencia, archivo):
    detalle = getattr(credito,'detalle_libranza',None)
    if not servicio.es_operador(actor) or credito.linea != 'LIBRANZA' or not detalle or detalle.es_prestador_servicios:
        return None
    return recuperacion_empresa(actor, detalle.empresa_id, referencia, archivo)


def recuperacion_empresa(actor, empresa, referencia, archivo):
    servicio.exigir_operador(actor)
    ref = normalizar_ref(referencia)
    h = calcular_hash_archivo(archivo) if archivo else None
    filtro = Q(referencia=ref) if ref else Q(pk__in=[])
    pagos = Q(referencia_pago__iexact=ref) | Q(identidad_breb_guard__referencia=ref) if ref else Q(pk__in=[])
    if h:
        filtro |= Q(huella=h)
        pagos |= Q(identidad_breb_guard__huella=h)
    actas = Acta.objects.filter(filtro,empresa_id=empresa,actor=actor,tipo='AGRUPADO')
    destino = reverse('gestion:tesoreria_agrupado',args=[empresa])
    ids = list(actas.values_list('pk',flat=True)[:2])
    if ids:
        return reverse('gestion:tesoreria_acta',args=[ids[0]]) if len(ids)==1 else destino
    previos = list(HistorialPago.objects.filter(pagos,credito__detalle_libranza__empresa_id=empresa,
        credito__detalle_libranza__es_prestador_servicios=False,credito__linea='LIBRANZA',
        estado='EXITOSO').order_by('pk').values_list('pk',flat=True)[:2])
    if previos:
        if len(previos)==1:
            acta = Acta.objects.filter(empresa_id=empresa,actor=actor,tipo='AGRUPADO').filter(
                Q(pago_previo_id=previos[0]) | Q(seleccion__adicionales__contains=previos)).first()
            if acta:
                return reverse('gestion:tesoreria_acta',args=[acta.pk])
        return f'{destino}?previo={previos[0]}' if len(previos)==1 else destino
    return None


class TransferenciaForm(forms.Form):
    referencia = forms.CharField(label='Referencia bancaria',max_length=100)
    fecha_valor = forms.DateField(label='Fecha efectiva',widget=forms.DateInput(attrs={'type':'date'}))
    recibido = forms.DecimalField(label='Importe recibido (COP)',max_digits=12,decimal_places=2,min_value=0)
    comprobante = forms.FileField(widget=forms.FileInput(attrs={'accept':'.pdf,.jpg,.jpeg,.png'}))


class AgrupadoForm(TransferenciaForm):
    previo = forms.TypedChoiceField(label='Pago previo con el comprobante principal',coerce=int,empty_value=None,required=False)
    adicionales = forms.TypedMultipleChoiceField(label='Otros pagos del mismo giro, sin reaplicar',
        required=False,coerce=int)
    referencia_cotejada = forms.CharField(label='Si vincula otros pagos, transcriba la referencia bancaria que verificó en todos los soportes',
        required=False,max_length=100)

    def __init__(self,*args,empresa,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['comprobante'].required = False
        self.fields['comprobante'].help_text = 'Si indica un pago previo, puede reutilizar su comprobante privado.'
        self.previos = HistorialPago.objects.filter(credito__detalle_libranza__empresa=empresa,
            credito__linea='LIBRANZA',credito__detalle_libranza__es_prestador_servicios=False,
            estado='EXITOSO',origen_registro__in=('REGISTRO_MANUAL_ADMIN','REGISTRO_MANUAL_PAGADOR')
            ).exclude(comprobante='').order_by('-pk')
        opciones = [(pk,f'Pago #{pk} · crédito #{c} · {v}')
            for pk,c,v in self.previos.values_list('pk','credito_id','monto')]
        self.fields['previo'].choices = [('', 'Sin pago previo')] + opciones
        self.fields['adicionales'].choices = opciones
        self.cuotas = list(CuotaAmortizacion.objects.filter(pagada=False,credito__linea='LIBRANZA',
            credito__estado__in=('ACTIVO','EN_MORA'),credito__detalle_libranza__es_prestador_servicios=False,
            credito__detalle_libranza__empresa=empresa).select_related('credito')
            .order_by('credito_id','numero_cuota','pk').distinct('credito_id'))
        for q in self.cuotas:
            maximo = min(q.valor_cuota-(q.monto_pagado or 0),q.credito.saldo_pendiente or 0)
            self.fields[f'cuota_{q.pk}'] = forms.DecimalField(required=False,min_value=Decimal('.01'),
                max_value=maximo,decimal_places=2,max_digits=12,widget=forms.NumberInput(attrs={'placeholder':str(maximo)}),
                label=f'{q.credito.numero_credito} · cuota {q.numero_cuota} · pendiente {maximo}')

    def clean(self):
        data = super().clean()
        if self.data.get('seleccion_explicita') == '1':
            selected = self.data.getlist('incluir_cuota')
            eligible = {str(q.pk) for q in self.cuotas}
            amounts = {k[6:] for k in self.data if k.startswith('cuota_') and self.data.get(k)}
            if (len(set(selected)) != len(selected) or not set(selected) <= eligible
                    or set(selected) != amounts):
                raise forms.ValidationError('Revisa las cuotas seleccionadas y sus importes antes de continuar.')
        return data


@staff_member_required
@never_cache
@require_http_methods(['GET'])
def empresas_agrupado(request):
    servicio.exigir_operador(request.user)
    empresas = Empresa.objects.order_by('nombre').values('pk','nombre')
    historial = Paginator(Acta.objects.filter(actor=request.user,tipo='AGRUPADO')
                          .select_related('empresa').order_by('-pk'),25).get_page(request.GET.get('pagina'))
    return render(request,'gestion_creditos/tesoreria_empresas.html',dict(empresas=empresas,historial=historial))


@staff_member_required
@never_cache
@require_http_methods(['GET','POST'])
def agrupado(request,empresa_id,*,present=render):
    servicio.exigir_operador(request.user)
    e = get_object_or_404(Empresa,pk=empresa_id)
    form = AgrupadoForm(request.POST or None,request.FILES or None,empresa=e,initial={'previo':request.GET.get('previo')})
    if form.is_valid():
        datos = form.cleaned_data
        cuotas = [[q.credito_id,q.pk,format(datos[f'cuota_{q.pk}'],'.2f')] for q in form.cuotas if datos[f'cuota_{q.pk}']]
        try:
            seleccion = {'previo':datos['previo'],'cuotas':cuotas}
            if datos['adicionales']:
                seleccion.update(adicionales=sorted(datos['adicionales']),
                                 referencia_cotejada=normalizar_ref(datos['referencia_cotejada']))
            campos = {k:datos[k] for k in TransferenciaForm.base_fields}
            if campos['comprobante'] is None and datos['previo']:
                previo = form.previos.get(pk=datos['previo'])
                with previo.comprobante.open('rb') as f:
                    campos['comprobante'] = File(f,name=Path(f.name).name)
                    a = servicio.preparar(actor=request.user,tipo='AGRUPADO',empresa_id=e.pk,seleccion=seleccion,**campos)
            else:
                a = servicio.preparar(actor=request.user,tipo='AGRUPADO',empresa_id=e.pk,seleccion=seleccion,**campos)
            return redirect('gestion:tesoreria_acta',pk=a.pk)
        except ObjectDoesNotExist:
            form.add_error(None,'La referencia interna del pago no existe.')
        except ValidationError as exc:
            form.add_error(None,exc)
    recientes = Acta.objects.filter(empresa=e,actor=request.user,tipo='AGRUPADO').order_by('-pk')[:20]
    soportes = Paginator(form.previos,25).get_page(request.GET.get('pagina'))
    return present(request,'gestion_creditos/tesoreria.html',dict(form=form,titulo=f'Registrar pago agrupado · {e}',
                  recientes=recientes,pagos_empresa=soportes))


@staff_member_required
@never_cache
@require_http_methods(['GET','POST'])
def cancelar(request,credito_id,*,present=render):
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
    return present(request,'gestion_creditos/tesoreria.html',{'form':form,'titulo':'Cancelar anticipadamente','credito':c,'recientes':recientes})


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
def acta(request,pk,*,present=render):
    servicio.exigir_operador(request.user)
    a = get_object_or_404(Acta,pk=pk,actor=request.user)
    error = None
    if request.method == 'POST':
        try:
            servicio.aplicar(actor=request.user,acta_id=a.pk,revision_confirmada=request.POST.get('revision'))
            return redirect('gestion:tesoreria_acta',pk=a.pk)
        except ValidationError as exc:
            error = '; '.join(exc.messages)
    return present(request,'gestion_creditos/tesoreria.html',dict(titulo='Conciliación del recaudo',acta=a,
                  revision=servicio.revision(a),error=error), status=409 if error else 200)

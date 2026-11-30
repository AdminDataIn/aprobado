from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import OperationalError
from django.shortcuts import redirect

from .models import TransicionContencionBREB
from .services.breb_contencion import autorizado, transicionar


class FormularioTransicion(forms.Form):
    accion = forms.ChoiceField(choices=(('contener', 'Contener'), ('retirar', 'Retirar')))
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    ticket = forms.CharField(max_length=80)
    motivo = forms.CharField(max_length=300)


@admin.register(TransicionContencionBREB)
class ContencionAdmin(admin.ModelAdmin):
    change_list_template = 'admin/breb_contencion.html'
    list_display = ('fecha', 'contenida', 'actor_id', 'ticket', 'motivo')
    ordering = ('-pk',)
    actions = None

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return (super().has_view_permission(request, obj) or autorizado(request.user, True)
                or autorizado(request.user, False))

    def changelist_view(self, request, extra_context=None):
        if not self.has_view_permission(request):
            raise PermissionDenied
        ultimo = TransicionContencionBREB.objects.order_by('-pk').first()
        contenida = bool(ultimo and ultimo.contenida)
        form = FormularioTransicion(request.POST if request.method == 'POST' else None,
                                    initial={'revision': ultimo.pk if ultimo else 0})
        opciones = [('retirar', 'Retirar') if contenida else ('contener', 'Contener')]
        form.fields['accion'].choices = opciones
        if request.method == 'POST':
            if not autorizado(request.user, not contenida):
                raise PermissionDenied
            if form.is_valid():
                data = form.cleaned_data
                try:
                    transicionar(actor=request.user, contener=data['accion'] == 'contener',
                                 ticket=data['ticket'], motivo=data['motivo'], revision=data['revision'])
                except ValidationError as exc:
                    form.add_error(None, exc)
                except OperationalError as exc:
                    cause = exc.__cause__
                    if (getattr(cause, 'sqlstate', None) or getattr(cause, 'pgcode', None)) != '55P03':
                        raise
                    form.add_error(None, 'El drenaje no termino. No se registro la transicion.')
                else:
                    messages.success(request, 'Transicion registrada.')
                    return redirect(request.path)
        return super().changelist_view(request, extra_context={
            'form_transicion': form, 'contenida': contenida, 'puede_operar': autorizado(request.user, not contenida),
        })

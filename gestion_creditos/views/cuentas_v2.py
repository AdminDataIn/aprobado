"""Mantenimiento nominal; no otorga roles, ni escribe perfiles financieros."""
from django.conf import settings
from django.contrib.admin.models import ADDITION, CHANGE, LogEntry
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django import forms
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.urls import reverse
from usuarios.models import ExecutiveAccessToken, PagadorAccessToken, SuspensionAcceso
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .consola_acceso import BASE
from .indicadores_v1 import puede_consultar


def profiles(user):
    labels = ['Superusuario'] if user.is_superuser else ['Administración'] if user.is_staff else []
    for attr, label in [('perfil_pagador','Pagador'), ('asesor_comercial','Ejecutivo'), ('investor_account','Inversionista'),
                        ('perfil_marketing','Administración marketplace')]:
        if hasattr(user, attr):
            labels.append(label)
    if hasattr(user,'perfilusuario'):
        labels.append(user.perfilusuario.get_tipo_usuario_display())
    if hasattr(user,'product_access_profile'):
        labels.append(user.product_access_profile.get_flow_display())
    return list(dict.fromkeys(labels)) or ['Sin perfil funcional acreditado']


def permitted_grants(target):
    scope = ('usuarios.view_perfilpagador' if hasattr(target,'perfil_pagador') else
             'gestion_creditos.view_asesorcomercial' if hasattr(target,'asesor_comercial') else '')
    return {scope} if scope and f'{target.pk}:{scope}' in settings.ADMIN_CONSOLA_V2_DELEGACIONES else set()


def manageable(actor, target, *, suspended=False):
    if not (settings.ADMIN_CONSOLA_V2_CUENTAS and target.pk in settings.ADMIN_CONSOLA_V2_CUENTAS_NOMINALES
            and target.pk != actor.pk and actor.has_perms(('auth.change_user','auth.view_user'))
            and (target.is_active and target.has_usable_password() or suspended and not target.is_active)
            and not target.is_staff and not target.is_superuser):
        return False
    if any(hasattr(target, a) for a in ('investor_account','perfil_marketing','product_access_profile','perfilusuario')):
        return False
    payer, advisor = getattr(target,'perfil_pagador',None), getattr(target,'asesor_comercial',None)
    return (bool(payer and payer.es_pagador) != bool(advisor and advisor.activo)
            and not (payer and advisor) and not target.groups.exists() and {f'{app}.{code}' for app,code in target.user_permissions.values_list('content_type__app_label','codename')} <= permitted_grants(target)
            and actor.has_perm('usuarios.change_perfilpagador' if payer else 'gestion_creditos.change_asesorcomercial'))


@never_cache
@sensitive_post_parameters()
@require_http_methods(['GET','POST'])
@csrf_protect
def password(request, pk, action='clave'):
    if not (settings.ADMIN_CONSOLA_V2 and settings.ADMIN_CONSOLA_V2_CUENTAS):
        raise Http404
    if not request.user.is_authenticated or not puede_consultar(request.user):
        raise PermissionDenied
    with transaction.atomic():
        target = get_object_or_404(get_user_model().objects.select_for_update(),pk=pk)
        suspended=SuspensionAcceso.objects.filter(usuario=target).exists()
        if (action=='activar') != suspended or not manageable(request.user,target,suspended=suspended):
            raise PermissionDenied
        if action=='suspender':
            form=None
        else:
            form=SetPasswordForm(target,request.POST if request.method=='POST' else None)
        if request.method=='POST' and (form is None or form.is_valid()):
            if action=='suspender':
                SuspensionAcceso.objects.create(usuario=target)
                target.set_unusable_password()
                target.is_active=False
                target.save(update_fields=['password','is_active'])
            else:
                form.save()
                if action=='activar':
                    SuspensionAcceso.objects.get(usuario=target).delete()
                    target.is_active=True
                    target.save(update_fields=['is_active'])
            for model in (PagadorAccessToken,ExecutiveAccessToken):
                model.objects.filter(usuario=target,used_at__isnull=True,invalidated_at__isnull=True).update(invalidated_at=timezone.now())
            reason={'clave':'Restablecimiento administrativo de contraseña','activar':'Reactivación nominal','suspender':'Suspensión nominal'}[action]
            LogEntry.objects.log_actions(user_id=request.user.pk,queryset=[target],action_flag=CHANGE,
                                        change_message=reason+' (V2).')
            return redirect(reverse('gestion:v2-usuarios')+'?cuenta='+str(target.pk))
    from .gestion_interna_v2 import contexto
    return render(request,'consola_v2/cuenta_password.html',dict(contexto('Cuenta nominal'),form=form,subject=target,title={'clave':'Restablecer contraseña','activar':'Reactivar cuenta','suspender':'Suspender acceso'}[action]))


class AltaCuenta(forms.ModelForm):
    class Meta:
        model=get_user_model()
        fields=('username','first_name','last_name','email')

    def clean_email(self):
        email=self.cleaned_data.get('email','').strip()
        if not email or get_user_model().objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('Se requiere un correo propio no asociado a otra cuenta.')
        return email


@never_cache
@require_http_methods(['GET','POST'])
@csrf_protect
def alta(request):
    if not (settings.ADMIN_CONSOLA_V2 and settings.ADMIN_CONSOLA_V2_CUENTAS):
        raise Http404
    if not request.user.is_authenticated or not puede_consultar(request.user) or not request.user.has_perms(('auth.view_user','auth.add_user')):
        raise PermissionDenied
    form=AltaCuenta(request.POST if request.method=='POST' else None)
    if request.method=='POST' and form.is_valid():
        try:
            with transaction.atomic():
                u=form.save(commit=False)
                u.is_active=u.is_staff=u.is_superuser=False
                u.set_unusable_password()
                u.save(force_insert=True)
                LogEntry.objects.log_actions(user_id=request.user.pk,queryset=[u],action_flag=ADDITION,change_message='Alta nominal inactiva (V2).')
        except IntegrityError:
            form.add_error('username','El usuario ya existe.')
        else:
            return redirect(reverse('gestion:v2-usuarios')+'?cuenta='+str(u.pk))
    from .gestion_interna_v2 import contexto
    return render(request,'consola_v2/cuenta_alta.html',dict(contexto('Crear cuenta nominal'),form=form))


@never_cache
@require_http_methods(['GET','POST'])
@csrf_protect
def permisos(request,pk):
    if not (settings.ADMIN_CONSOLA_V2 and settings.ADMIN_CONSOLA_V2_CUENTAS):
        raise Http404
    if not request.user.is_authenticated or not puede_consultar(request.user) or not request.user.has_perm('auth.change_permission'):
        raise PermissionDenied
    with transaction.atomic():
        target=get_object_or_404(get_user_model().objects.select_for_update(),pk=pk)
        options={p for p in permitted_grants(target) if request.user.has_perm(p)}
        if not options or not manageable(request.user,target):
            raise PermissionDenied
        code=next(iter(options))
        app,name=code.split('.')
        grant=Permission.objects.get(content_type__app_label=app,codename=name)
        enabled=target.user_permissions.filter(pk=grant.pk).exists()
        if request.method=='POST':
            if request.POST.get('permiso')!=code or request.POST.get('decision') not in ('otorgar','retirar'):
                raise PermissionDenied
            enable=request.POST['decision']=='otorgar'
            if enable!=enabled:
                (target.user_permissions.add if enable else target.user_permissions.remove)(grant)
                LogEntry.objects.log_actions(user_id=request.user.pk,queryset=[target],action_flag=CHANGE,
                    change_message=('Concedido ' if enable else 'Retirado ')+code+' (V2).')
            return redirect(reverse('gestion:v2-usuarios')+'?cuenta='+str(pk))
    from .gestion_interna_v2 import contexto
    return render(request,'consola_v2/cuenta_permiso.html',dict(contexto('Permiso delegado'),subject=target,
                  code=code,enabled=enabled,grant=grant))

from urllib.parse import urlencode

from allauth.account.adapter import DefaultAccountAdapter
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from allauth.socialaccount.providers.base.constants import AuthProcess
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db.models import Q
from django.shortcuts import redirect
from django.urls import reverse
from contractors.auth_redirects import destino_local_admitido

from .models import ProductAccessProfile
from .product_flow import ProductFlowConflict, assign_user_flow, get_flow_home_path, get_flow_label, get_user_flow


def _target_flow_from_next(next_url):
    if next_url and next_url.startswith('/libranza/'):
        return ProductAccessProfile.ProductFlow.LIBRANZA
    if next_url and next_url.startswith('/emprendimiento/'):
        return ProductAccessProfile.ProductFlow.EMPRENDIMIENTO
    if next_url and next_url.startswith('/marketplace/'):
        return ProductAccessProfile.ProductFlow.MARKETPLACE_BUYER
    if next_url and next_url.startswith('/inversionista/'):
        return ProductAccessProfile.ProductFlow.INVERSIONISTA
    return None


class AccountAdapter(DefaultAccountAdapter):
    def is_safe_url(self, url):
        if getattr(self.request, 'urlconf', None) == 'aprobado_web.urls_contractors':
            return destino_local_admitido(self.request, url)
        return super().is_safe_url(url)

    def get_login_redirect_url(self, request):
        if getattr(request, 'urlconf', None) == 'aprobado_web.urls_contractors':
            return '/mi-credito/'
        if hasattr(request.user, 'perfil_pagador'):
            return '/pagador/'
        if hasattr(request.user, 'perfil_marketing') and request.user.perfil_marketing.activo:
            return '/marketplace/panel/'
        flow = get_user_flow(request.user)
        if flow:
            return get_flow_home_path(flow)
        return super().get_login_redirect_url(request)


class CustomSocialAccountAdapter(DefaultSocialAccountAdapter):
    def can_authenticate_by_email(self, login, email):
        # A shared local account cannot be claimed by matching an OAuth email.
        return False

    def pre_social_login(self, request, sociallogin):
        if sociallogin.is_existing:
            return

        email = (sociallogin.user.email or '').strip()
        if not email:
            return
        owners = get_user_model().objects.filter(
            Q(email__iexact=email) | Q(emailaddress__email__iexact=email)
        ).distinct()
        if sociallogin.state.get('process') == AuthProcess.CONNECT and request.user.is_authenticated:
            owners = owners.exclude(pk=request.user.pk)
        if owners.exists():
            messages.info(request, 'Inicia sesión con tu cuenta o recupera el acceso antes de vincular Google.')
            destination = reverse('socialaccount_connections')
            if request.user.is_authenticated:
                raise ImmediateHttpResponse(redirect(destination))
            raise ImmediateHttpResponse(redirect(reverse('account_login') + '?' + urlencode({'next': destination})))

    def save_user(self, request, sociallogin, form=None):
        """
        Guarda el usuario social y, si el flujo viene desde libranza,
        intenta asignarlo al grupo Empleados.
        """
        user = super().save_user(request, sociallogin, form)
        target_flow = _target_flow_from_next(sociallogin.state.get('next'))

        if target_flow:
            try:
                assign_user_flow(user, target_flow)
            except ProductFlowConflict as exc:
                current_flow = exc.args[0] if exc.args else get_user_flow(user)
                messages.error(
                    request,
                    f'Tu cuenta ya pertenece al flujo de {get_flow_label(current_flow)} y no puede usarse aqui.'
                )

        if not sociallogin.is_existing:
            next_url = sociallogin.state.get('next')
            if next_url in {'/gestion_creditos/solicitar/libranza/', '/libranza/solicitar/'}:
                try:
                    empleados_group = Group.objects.get(name='Empleados')
                    user.groups.add(empleados_group)
                except Group.DoesNotExist:
                    pass
        return user

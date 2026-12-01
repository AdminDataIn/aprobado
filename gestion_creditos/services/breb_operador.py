from django.conf import settings


def es_operador_universal(usuario):
    return bool(
        usuario.pk and str(usuario.pk) == settings.BREB_OPERADOR_UNIVERSAL_ID
        and usuario.is_authenticated and usuario.is_active and usuario.is_staff
        and usuario.is_superuser and not hasattr(usuario, 'perfil_pagador')
    )

"""Perfil efectivo de la cuenta de servicio, compartido por CLI y worker."""
CUENTA = 'svc_prestadores_evaluacion'
PERFILES = {
    'v1': {'can_evaluate_contractor_application'},
    'v3': {'can_evaluate_contractor_application', 'can_decide_contractor_internal_approval'},
}


def perfil(actor):
    if (not actor or actor.username != CUENTA or not actor.is_active or not actor.is_staff
            or actor.is_superuser or actor.has_usable_password() or actor.groups.exists()
            or hasattr(actor, 'perfil_pagador')):
        return None
    permisos = actor.get_all_permissions()
    return next((p for p, codes in PERFILES.items()
                 if permisos == {'contractors.' + c for c in codes}), None)

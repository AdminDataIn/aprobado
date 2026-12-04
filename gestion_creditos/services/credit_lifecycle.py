import uuid
from django.core.exceptions import PermissionDenied


class CierreAdministrativoNoPermitido(PermissionDenied):
    pass


def exigir_saldado_administrativo_permitido(credito):
    raise CierreAdministrativoNoPermitido('El cierre administrativo directo no está permitido.')


def saldar_credito_formalmente(credito, *, actor=None, motivo='', fecha_operacion=None):
    # Retain the legacy call signature, not its ability to extinguish a balance.
    exigir_saldado_administrativo_permitido(credito)



def build_saldo_formal_reference(credito):
    return f"SALDO-{credito.numero_credito}-{uuid.uuid4().hex[:8].upper()}"

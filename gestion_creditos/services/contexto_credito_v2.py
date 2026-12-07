"""Contexto identificativo mínimo para presentar un crédito ya autorizado."""
from django.db.models import Subquery, OuterRef
from gestion_creditos.models import Empresa
from .indicadores_v1 import grupo_empresa


def identificados(qs):
    return qs.annotate(grupo=grupo_empresa()).annotate(
        empresa_contexto=Subquery(Empresa.objects.filter(pk=OuterRef('grupo')).values('nombre')[:1])
    ).select_related('usuario','detalle_libranza','detalle_emprendimiento','detalle_adelanto_nomina__vinculo_laboral')


def contexto(c):
    return (c.numero_credito,(c.nombre_cliente if c.detalle else c.usuario.get_full_name()) or 'Sin registro',c.empresa_contexto or 'Sin empresa')


def participantes(key,table,qs):
    if key not in ('obligaciones','asientos','recaudo','colocacion','pagos','obligacion'):
        return None
    keys={i:link[1] for i,link in table.links.items()}
    by_id={c.pk:contexto(c) for c in identificados(qs.filter(pk__in=set(keys.values())))}
    return [by_id[keys[i]] for i in range(len(table.rows))]

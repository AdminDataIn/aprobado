"""API administrativa de lectura v1; no retorna titulares ni soportes."""
from datetime import date
from urllib.parse import urlencode

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.db.models.functions import Coalesce
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from gestion_creditos.models import Credito, Empresa
from gestion_creditos.services.indicadores_catalogo import catalogo
from gestion_creditos.services.indicadores_v1 import periodo, puente, resumen, universo
from gestion_creditos.services.reporte_sme import ZONA, cierre_solo_lectura, fin_exclusivo

PERMISOS = tuple('gestion_creditos.view_'+m for m in (
    'credito','empresa','cuotaamortizacion','historialpago','detallecontablepago',
    'reestructuracioncredito','historialestado'))
TAM = 40


def puede_consultar(user):
    return user.is_active and user.is_staff and not hasattr(user, 'perfil_pagador') and user.has_perms(PERMISOS)


@never_cache
@require_GET
@transaction.non_atomic_requests
def indicadores(request, nivel='resumen', grupo=None, credito=None, cuota=None, *, empresa_nombre=''):
    u = request.user
    if not puede_consultar(u):
        raise PermissionDenied
    observado = timezone.now()
    hoy = observado.astimezone(ZONA).date()
    q = request.GET
    try:
        if set(q) - {'producto','corte','desde','despues'} or any(len(q.getlist(k)) != 1 for k in q):
            raise ValueError
        corte = date.fromisoformat(q['corte']) if 'corte' in q else hoy
        desde = date.fromisoformat(q['desde']) if 'desde' in q else None
        cursor = int(q.get('despues', '0'))
        prod = q.get('producto')
        if (prod is not None and prod not in {*Credito.LineaCredito.values,'PRESTADORES'}
                or corte > hoy or desde and desde > corte or not 0 <= cursor <= 2**63-1):
            raise ValueError
        if 'despues' in q and nivel not in {'empresas','creditos','cuotas','aplicaciones','sin_cuota'}:
            raise ValueError
    except (ValueError, OverflowError):
        return JsonResponse({'error':'FILTRO_INVALIDO'},status=400)
    filtros = {k:v for k,v in q.items() if k!='despues'}
    def url(name, args=(), after=None):
        params = dict(filtros)
        if after is not None:
            params['despues'] = after
        return reverse('gestion:indicadores_'+name,args=args)+('?' + urlencode(params) if params else '')
    def pagina(rows, key, args):
        filas = list(rows[:TAM+1])
        mas = len(filas)>TAM
        filas = filas[:TAM]
        return dict(filas=filas,siguiente=url(nivel,args,filas[-1][key]) if mas else None)
    result = dict(version=1, observado=observado, corte=corte, desde=desde, zona=ZONA.key,
                  producto=prod, grupo_empresa=grupo, moneda='COP',catalogo=url('catalogo'))
    if nivel=='catalogo':
        return JsonResponse(dict(result,definiciones=catalogo()))
    if corte != hoy and nivel not in {'resumen','resumen_empresa'}:
        return JsonResponse(dict(result,error='SIN_SNAPSHOT_DE_STOCK_AL_CORTE'), status=422)
    with cierre_solo_lectura():
        qs = universo(prod)
        if grupo is not None:
            qs = qs.filter(grupo=grupo or None)
        if nivel in {'resumen','resumen_empresa'}:
            result.update(resumen(qs,corte,desde,observado), empresas=url('empresas') if corte==hoy else None)
        elif nivel=='empresas':
            # El grupo sin empresa tiene clave 0. Permitirlo en la primera pagina.
            if empresa_nombre:
                match = Q(grupo__in=Empresa.objects.filter(nombre__icontains=empresa_nombre).values('pk'))
                if empresa_nombre.casefold() in 'sin empresa':
                    match |= Q(grupo__isnull=True)
                qs = qs.filter(match)
            grupos = qs.order_by('grupo').values('grupo').annotate(creditos=Count('pk'))
            grupos = grupos.annotate(clave=Coalesce('grupo',0)).order_by('clave')
            if 'despues' in q:
                grupos = grupos.filter(clave__gt=cursor)
            pp = pagina(grupos,'clave',())
            nombres = Empresa.objects.in_bulk([r['grupo'] for r in pp['filas'] if r['grupo']])
            for r in pp['filas']:
                e = nombres.get(r['grupo'])
                r.update(nombre=e.nombre if e else 'Sin empresa',detalle=url('creditos',[r['clave']]),
                         resumen=url('resumen_empresa',[r['clave']]))
            result.update(pp)
        elif nivel=='creditos':
            pp = pagina(qs.filter(pk__gt=cursor).order_by('pk').values('id','estado','linea'),'id',[grupo])
            for r in pp['filas']:
                r['detalle'] = url('credito',[grupo,r['id']])
            result.update(pp)
        else:
            c = get_object_or_404(qs,pk=credito)
            args = [grupo,credito]
            if nivel=='credito':
                result.update(credito=c.pk,puente=puente(c,hoy),cuotas=url('cuotas',args),
                              sin_cuota=url('sin_cuota',args))
            elif nivel=='cuotas':
                pp = pagina(c.tabla_amortizacion.filter(pk__gt=cursor).order_by('pk').values(
                    'id','numero_cuota','fecha_vencimiento','valor_cuota','monto_pagado','pagada',
                    'extincion_anticipada_id'),'id',args)
                for r in pp['filas']:
                    r['aplicaciones'] = url('aplicaciones',args+[r['id']])
                result.update(pp)
            else:
                if cuota is not None and not c.tabla_amortizacion.filter(pk=cuota).exists():
                    raise Http404
                filas=c.detalles_contables_pago.filter(cuota_id=cuota,pk__gt=cursor).order_by('pk')
                filas=periodo(filas,'fecha_aplicacion',desde,min(fin_exclusivo(corte),observado))
                result.update(pagina(filas.values('id','pago_id','cuota_id','fecha_aplicacion','metodologia_calculo',
                    'monto_total_aplicado','capital_aplicado','capital_principal_aplicado','interes_aplicado',
                    'comision_aplicada','iva_aplicado'),'id',args+([cuota] if cuota is not None else [])))
    return JsonResponse(result)

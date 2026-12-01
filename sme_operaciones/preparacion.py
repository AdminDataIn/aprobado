"""Projection for the working copy; signed historical exports are never rewritten."""
from calendar import monthrange
from datetime import date
from hashlib import sha256
import json
from pathlib import Path

from django.conf import settings
from openpyxl.utils import get_column_letter

from gestion_creditos.services import sme_mensual as m
from gestion_creditos.services.facilidat_homologacion import candidato_positivo, campos_preparacion
from gestion_creditos.services.facilidat_xlsx import REFERENCIA_FACILIDAT_SHA256
from gestion_creditos.views.reporte_sme import serializar
from .conciliacion import capital
from .consentimiento import autorizada, libranzas
from .models import SoporteCampo


MATRIZ = '8b603205fdc8ee2a940948f8cb1e57a3b5c53aa34aff8a669f8e525f33840601'
REGLAS = 'd33778a36ae1f429bc4cac9aabaf936d7e2f4e89a454a5a8cea3bd9ffd5833dc'
COLUMNAS = tuple(get_column_letter(i) for i in range(1, 37))
TIPOS = {'CC': '1', 'NUIP': '1', 'NIT': '2', 'CE': '4', 'PAS': '5', 'PPT': '6',
         'TI': '7', 'DNI': '8', 'PEP': '9'}
REGISTROS = ('compras', 'reestructuraciones', 'refinanciaciones', 'transferencias')


def normal_acreditada(inventario, credito, fila, corte):
    """One certified register can cover the portfolio; empty/missing input is not negative evidence."""
    if not isinstance(inventario, dict) or not fila.get('desembolso_acreditado'):
        return False
    apertura = str(fila.get('fecha_desembolso_registrada') or '')
    if not (inventario.get('id_core') == credito.pk and inventario.get('origen') == 'PROPIA'
            and inventario.get('suscriptor') == '287922' and inventario.get('soporte_originacion')
            and inventario.get('apertura') == apertura and credito.fecha_desembolso
            and credito.fecha_desembolso.astimezone(m.core.ZONA).date().isoformat() == apertura):
        return False
    registros = inventario.get('registros')
    if not isinstance(registros, dict) or set(registros) != set(REGISTROS):
        return False
    for r in registros.values():
        if not (isinstance(r, dict) and r.get('desde') == apertura and r.get('hasta') == corte.isoformat()
                and r.get('referencia') and r.get('completo') is True and r.get('eventos') == []):
            return False
    # Recalculations require individual review; they do not prove a change of K by themselves.
    return not credito.reestructuraciones.filter(fecha_reestructuracion__date__lte=corte).exists()


def fuentes(cierre):
    if sha256(serializar(cierre.contenido)).hexdigest() != cierre.sha256:
        raise m.CustodiaNoDisponible
    carpeta = Path(settings.SME_REGLAS_PRIVADAS)
    m._leer(carpeta / 'Matriz_36_reglas_SME.md', MATRIZ, 128 << 10)
    reglas = json.loads(m._leer(carpeta / 'Reglas_aplicadas_NO_REMITIR.json', REGLAS, 256 << 10))
    if reglas['plantilla_sha256'] != sha256(m.plantilla_original()).hexdigest():
        raise m.CustodiaNoDisponible
    mes = cierre.contenido.get('archivo_origen')
    base = m._matriz_archivada(mes) if mes else {}
    extra = {}
    if mes == '2026-10' and cierre.corte == date(2026, 10, 31):
        for clave, campo in [('positiva', 'base_positiva_sha256'), (mes, 'base_inventario_sha256')]:
            if sha256(m.archivado(clave)[1]).hexdigest() != reglas[campo]:
                raise m.CustodiaNoDisponible
        base.update(m._matriz_archivada('positiva'))
        for r in reglas['positiva']:
            extra[r['id_core']] = r['celdas_acreditadas_adicionales']
        for r in reglas['inventario_sin_seleccion_de_negativas']:
            extra[r['id_core']] = r['solo_inventario']
    return base, extra


def acta(cierre):
    if not settings.SME_ACTA_SHA256:
        return {}
    a = json.loads(m._leer(Path(settings.SME_ACTA_ARCHIVO), settings.SME_ACTA_SHA256, 262144))
    if (not isinstance(a, dict) or a.get('suscriptor') != '287922' or a.get('fin_periodo') != cierre.corte.isoformat()
            or a.get('plantilla_sha256') != REFERENCIA_FACILIDAT_SHA256 or not a.get('referencia_habilitacion')):
        return {}
    return a


def proyectar(cierre, fila, base, extra, acta_periodo):
    pk = fila['credito_id_interno']
    numero = str(fila['numero_obligacion_interno'])
    positiva = candidato_positivo(fila)
    motivos = []
    celdas = {}
    evidencia = {}

    def combinar(valores):
        for k, v in valores.items():
            if k not in COLUMNAS or v is None or v == '':
                continue
            v = str(v)
            if k in celdas and celdas[k] != v:
                from decimal import Decimal
                if k in ('S', 'T', 'U', 'V', 'W', 'X', 'Y', 'Z') and Decimal(celdas[k]) == Decimal(v):
                    continue
                motivos.append(f'{k}: fuentes contradictorias.')
            else:
                celdas[k] = v

    if cierre.contenido.get('archivo_origen'):
        if numero not in base:
            raise m.CustodiaNoDisponible
        combinar(dict(zip(COLUMNAS, base[numero])))
    combinar(fila.get('campos_mensuales', {}))
    combinar(campos_preparacion(fila, cierre.corte))
    combinar(extra.get(pk, {}))
    if positiva:
        combinar({'I': '0', 'J': '01', 'M': '1', 'R': '000'})
    elif fila.get('categoria') == 'VENCIDA' and fila.get('desembolso_acreditado') and not fila.get('incidencia_financiera'):
        combinar({'I': '0', 'M': '2'})
        if type(fila.get('dias_mora')) is int and 0 < fila['dias_mora'] <= 999:
            combinar({'R': str(fila['dias_mora']).zfill(3)})
    credito = libranzas().filter(pk=pk, numero_credito=numero).select_related('detalle_libranza').first()
    if credito:
        ficha = credito.detalle_libranza
        if not cierre.contenido.get('archivo_origen') and not fila.get('campos_mensuales'):
            combinar(m.campos_ficha({k: getattr(ficha, k) for k in
                                    ('cedula', 'nombres', 'apellidos', 'correo_electronico', 'telefono')}))
        if str(ficha.cedula) == celdas.get('B'):
            combinar({'A': TIPOS.get(ficha.tipo_documento.upper())})
        elif celdas.get('B'):
            motivos.append('B: la ficha actual no coincide con el titular del corte.')
        if normal_acreditada(acta_periodo.get('origen_por_obligacion', {}).get(numero), credito, fila, cierre.corte):
            combinar({'K': '0'})
        ultimos = {s.grupo: s for s in SoporteCampo.objects.filter(credito=credito, corte=cierre.corte).order_by('pk')}
        for s in ultimos.values():
            if s.grupo == 'Cartera':
                ids = list(credito.reestructuraciones.filter(fecha_reestructuracion__date__lte=cierre.corte
                    ).order_by('pk').values_list('pk', flat=True))
                if (not s.datos.get('origen_cotejado') or set(s.datos.get('registros_cotejados', [])) != {
                    'Compras', 'Reestructuraciones', 'Refinanciaciones', 'Transferencias'
                } or ids != s.datos.get('reestructuraciones_core')):
                    motivos.append('K/L: cambio de registros o revisión incompleta.')
                    continue
            combinar(s.datos)
            evidencia[s.grupo] = [s.pk, s.sha256]
        if celdas.get('K') == '0':
            combinar({'L': celdas.get('F')})
        if celdas.get('AA') == '0':
            combinar({'AB': '00000000'})
        if celdas.get('O') == '00':
            combinar({'P': '00000000'})
        if positiva:
            valores, razon = capital(credito, fila, cierre.corte)
            combinar(valores)
            if razon:
                motivos.append('S/T: ' + razon)
            decision = credito.decisionreporte_set.filter(titular_id=credito.usuario_id).order_by('-fecha', '-pk').first()
            if decision:
                evidencia['decision'] = [str(decision.comprobante), decision.politica_sha256]
            if not autorizada(credito, cierre.corte, decision=decision):
                motivos.append('Autorización: sin decisión vigente que cubra este período.')
    else:
        motivos.append('No se vinculó la ficha de Libranza del mismo titular y obligación.')
    if acta_periodo and celdas.get('M'):
        combinar({'N': cierre.corte.strftime('%Y%m%d')})
    if fila.get('incidencia_financiera'):
        motivos.append(fila['incidencia_financiera'])
    if fila.get('novedad_posterior'):
        motivos.append('Novedad posterior: requiere conciliación antes de remitir.')
    # Applicability must be certified for this specific obligation. Never dispense with identity, S/T or consent.
    dispensas = acta_periodo.get('no_aplica_documentado', {}).get(numero, {})
    no_aplica = {k: dispensas[k] for k in ('Q', 'AA', 'AB', 'AE', 'AF', 'AG', 'AH', 'AI', 'AJ')
                 if isinstance(dispensas, dict) and isinstance(dispensas.get(k), str) and dispensas[k].strip()}
    if celdas.get('AA') or celdas.get('AB') or ('AA' in no_aplica) != ('AB' in no_aplica):
        no_aplica.pop('AA', None)
        no_aplica.pop('AB', None)
    faltantes = [k for k in COLUMNAS if k not in celdas and k not in no_aplica] if positiva else []
    return dict(id=pk, numero=numero, positiva=positiva, categoria=fila.get('categoria'), celdas=celdas,
                faltantes=faltantes, motivos=motivos, evidencia=evidencia, no_aplica=no_aplica,
                elegible=positiva and not faltantes and not motivos)


def evaluar(cierre, pk=None):
    base, extra = fuentes(cierre)
    a = acta(cierre)
    filas = [proyectar(cierre, f, base, extra, a) for f in cierre.contenido['filas']
             if pk is None or f['credito_id_interno'] == pk]
    motivos = []
    if not a:
        motivos.append('Período del suscriptor sin habilitación acreditada.')
    if (cierre.contenido.get('preliminar') or cierre.corte.day != monthrange(cierre.corte.year, cierre.corte.month)[1]):
        motivos.append('No es un cierre mensual definitivo.')
    if (not any(r['positiva'] for r in filas)
            or any(r['categoria'] not in ('AL_DIA', 'VENCIDA', 'PAGADA') for r in filas)
            or len({r['id'] for r in filas}) != len(filas) or len({r['numero'] for r in filas}) != len(filas)):
        motivos.append('Universo positivo incompleto o con incidencias financieras.')
    if any(r['positiva'] and not r['elegible'] for r in filas):
        motivos.append('Obligaciones positivas con pendientes individuales.')
    huella = sha256(serializar(dict(cierre=cierre.sha256, reglas=REGLAS, filas=filas))).hexdigest()
    if (pk is not None or a.get('preparacion_sha256') != huella or not a.get('acta_validacion_nativa')
            or not a.get('aprobacion_manual') or a.get('cobertura_y_reclamos_verificados') is not True
            or not a.get('plano_sha256')):
        motivos.append('Falta aprobación y validación nativa del plano para esta preparación exacta.')
    return filas, motivos, huella, a

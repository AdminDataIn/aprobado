"""Administrative monthly dossiers. Never authorize release or invoke a provider."""
from calendar import monthrange
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re

from django.conf import settings
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from gestion_creditos.models import CreditoLibranza
from . import reporte_sme as core
from .facilidat_homologacion import campos_preparacion
from .facilidat_xlsx import (ENCABEZADOS_FACILIDAT, REFERENCIA_FACILIDAT_SHA256,
                             _bytes, _filas_internas, _texto, xlsx_cartera_interna)

INICIO = '2026-06'
ARCHIVOS = {f'2026-{m:02}': f'SME_2026{m:02}' + ('_PRELIMINAR' if m == 11 else '') + '.xlsx'
            for m in range(6, 12)}
ARCHIVOS.update(consolidado='CONSOLIDADO_HISTORICO_SME_JUN_NOV_2026.xlsx',
                positiva='PRIMERA_ENTREGA_POSITIVA_202610_ESCENARIO_NO_REMITIR.xlsx')
PLANTILLA = '901949137.287922.PLANILLA__SME_RESUMIDA.xls'
RECIBO = 'd8ea74e9f604d4b03d723ed2cd5f2af3037a42eb9c21a7e58e4fecb3865db6cc'
FUENTE = '9dc4d5596c2d6e1a1afde6bc7913b1bb38650e654f59aa78171daffd37b2e225'
PENDIENTES = (
    'S/T: acreditar el giro neto y el principal pendiente; no sustituirlos por capital financiado.',
    'A, AC y correspondencia: cotejar tipo documental, regla de primer vencimiento y datos faltantes.',
    'Acreditar autorización individual de reporte, reclamos y cobertura completa de la población.',
    'Confirmar período y parámetros asignados al suscriptor 287922.',
    'Validar y generar en la plantilla SME original conservando sus controles ActiveX.',
)


class CustodiaNoDisponible(Exception):
    pass


def periodo(valor, hoy=None):
    hoy = hoy or datetime.now(core.ZONA).date()
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', valor or '') or not INICIO <= valor <= hoy.strftime('%Y-%m'):
        raise ValueError('Período fuera del intervalo administrativo.')
    y, m = map(int, valor.split('-'))
    fin = date(y, m, monthrange(y, m)[1])
    return min(hoy, fin), fin >= hoy


def _leer(ruta, digest, maximo):
    try:
        if not ruta.is_absolute() or ruta.is_symlink():
            raise CustodiaNoDisponible
        real = ruta.resolve(strict=True)
        if any(real.is_relative_to(Path(base).resolve()) for base in
               (settings.MEDIA_ROOT, settings.STATIC_ROOT, settings.BASE_DIR) if base):
            raise CustodiaNoDisponible
        with real.open('rb') as f:
            data = f.read(maximo + 1)
        if len(data) > maximo or sha256(data).hexdigest() != digest:
            raise CustodiaNoDisponible
        return data
    except OSError as exc:
        raise CustodiaNoDisponible from exc


def raiz():
    path = getattr(settings, 'SME_ARCHIVO_PRIVADO', '')
    if not path:
        raise CustodiaNoDisponible
    return Path(path)


def archivado(clave):
    nombre = ARCHIVOS[clave]
    recibo = json.loads(_leer(raiz() / 'Recibo_archivos.json', RECIBO, 65536))
    esperado, = [x['sha'] for x in recibo['archivos'] if x['name'] == nombre]
    return nombre, _leer(raiz() / nombre, esperado, 32 << 20)


def plantilla_original():
    return _leer(Path(getattr(settings, 'SME_PLANTILLA_PRIVADA', '')), REFERENCIA_FACILIDAT_SHA256, 32 << 20)


def resumir(datos):
    # Persisted snapshots encode Decimal as strings. Rebuild summaries, not the ledgers.
    filas = [{**r, **{k: Decimal(str(r[k])) for k in ('saldo_vencido','capital_pendiente') if r.get(k) is not None}}
             for r in datos['filas']]
    datos['total'] = core._resumen(filas)
    datos['por_producto'] = {'LIBRANZA': datos['total']}
    return datos


def _matriz_archivada(mes):
    _, contenido = archivado(mes)
    libro = load_workbook(BytesIO(contenido), read_only=True, data_only=True)
    try:
        tabla = {str(row[2]): row for row in libro['Matriz SME'].iter_rows(min_row=5, values_only=True)}
    finally:
        libro.close()
    return tabla


def desde_archivo(mes):
    fuente = json.loads(_leer(raiz() / 'Fuente_core_solo_lectura.json', FUENTE, 32 << 20))
    tabla = _matriz_archivada(mes)
    corte, = [d for d in fuente['cortes'] if d.startswith(mes+'-')]
    filas = []
    for original in fuente['cortes'][corte]:
        r = dict(original, credito_id_interno=original['id'], impedimentos_reporte=list(core.MOTIVOS_BLOQUEO_OFICIAL))
        tabla.pop(str(r['numero_obligacion_interno']))
        filas.append(r)
    if tabla:
        raise CustodiaNoDisponible
    return resumir(dict(corte=corte, periodo=mes, producto='LIBRANZA', filas=filas, version=fuente['version'],
                        instantanea=fuente['instantanea'], preliminar=mes=='2026-11', archivo_origen=mes))


def campos_ficha(d):
    nombre = ' '.join((' '.join(filter(None, [d.get('nombres'), d.get('apellidos')]))).upper().split())
    movil = re.sub(r'[\s()-]', '', str(d.get('telefono') or '')).removeprefix('+57')
    return {k: valor for k, valor, ok in [
        ('B', d.get('cedula'), str(d.get('cedula') or '').isdigit()),
        ('D', nombre, 0 < len(nombre) <= 45 and all(v.isalpha() or v == ' ' for v in nombre)),
        ('AI', d.get('correo_electronico'), re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', d.get('correo_electronico') or '')),
        ('AJ', movil, re.fullmatch(r'3\d{9}', movil)),
    ] if ok}


def enriquecer(datos):
    rows=datos['filas']
    fichas={d['credito_id']:d for d in CreditoLibranza.objects.filter(credito_id__in=[r['credito_id_interno'] for r in rows]).values(
        'credito_id','cedula','nombres','apellidos','correo_electronico','telefono')}
    for r in rows:
        f=campos_preparacion(r,date.fromisoformat(str(datos['corte'])))
        f['C']=r['numero_obligacion_interno']
        d=fichas.get(r['credito_id_interno'],{})
        f.update(campos_ficha(d))
        r['campos_mensuales']={k:v for k,v in f.items() if v is not None}
    return datos


def mensual_xlsx(datos, huella):
    if datos.get('archivo_origen') and not datos.get('revision_sme'):
        return archivado(datos['archivo_origen'])[1]
    if datos.get('archivo_origen'):
        tabla = _matriz_archivada(datos['archivo_origen'])
        for r in datos['filas']:
            if 'campos_mensuales' not in r:
                r['campos_mensuales'] = {get_column_letter(i):v for i,v in
                    enumerate(tabla[str(r['numero_obligacion_interno'])],1) if v is not None}
    wb=load_workbook(BytesIO(xlsx_cartera_interna(datos,huella)))
    ws=wb.create_sheet('Matriz SME',0)
    _filas_internas(ws,ENCABEZADOS_FACILIDAT,(
        [r['campos_mensuales'].get(get_column_letter(i)) for i in range(1,37)] for r in datos['filas']),
        montos=range(19,27))
    for titulo,cat in [('Positivas candidatas','AL_DIA'),('Vencidas','VENCIDA'),('Pagadas o cerradas','PAGADA'),('Excepciones','NO_CONCILIADA')]:
        _filas_internas(wb.create_sheet(titulo),('ID Core','Obligación','Categoría','Incidencia'),(
            [r['credito_id_interno'],r['numero_obligacion_interno'],r['categoria'],r.get('incidencia_financiera')]
            for r in datos['filas'] if r['categoria']==cat or (cat=='PAGADA' and r.get('estado')=='PAGADO')))
    _filas_internas(wb.create_sheet('Pendientes'),('ID Core','Columnas sin dato','Remisión'),(
        [r['credito_id_interno'],', '.join(get_column_letter(i) for i in range(1,37) if r['campos_mensuales'].get(get_column_letter(i)) is None),
         'NO REMITIR'] for r in datos['filas']))
    ws=wb.create_sheet('Resumen',0)
    _filas_internas(ws,('Concepto','Valor'),[('Uso','Administrativo | NO REMITIR'),('Período',datos['periodo']),
        ('Instantánea',datos['instantanea']),('Preliminar','Sí' if datos['preliminar'] else 'No'),
        *datos['total'].items(),('Finanzas','Capital interno no equivale a S/T.'),
        ('Datos declarados','Ficha Libranza a la fecha de extracción, no historial de contactos.')])
    return _bytes(wb)

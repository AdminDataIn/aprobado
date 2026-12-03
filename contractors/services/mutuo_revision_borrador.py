"""Editable and printable V2 review built from the same proposed legal delta."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
from io import BytesIO
from xml.dom import minidom
from zipfile import ZipFile

from django.core.exceptions import ValidationError

from contractors.services.documento_mutuo import (
    CAMPOS_CON_FUENTE_CORE, PATRON, original_verificado, texto_documento, validar_campos,
)
from contractors.services.mutuo_pdf_directo import (
    MARCA, DesbordePDF, Region, _FUENTE_LOCK, _cargar_fuente, _componer,
    _dibujar_revision, _ensamblar_revision, _espacios, _escribir_maestro,
    _inspeccionar, _leer_tramos,
)
from contractors.services.mutuo_revision_texto import CAMBIOS, VERSION_REVISION


APTOS_BOLD_SHA256 = 'ae318584be8737164e24842e0b27ab180ee6761c1bedd799f5a29c93a8a4e65c'
FUENTE_NEGRITA = 'AptosMutuoNegrita-' + APTOS_BOLD_SHA256[:12]
FUENTES_INSTITUCIONALES_BORRADOR = {
    'mutuante_nombre': 'APROBADO SOLUCIONES DIGITALES SAS',
    'mutuante_nit': '901949137-2',
    'mutuante_ciudad': 'Villavicencio, Meta',
    'mutuante_representante': 'Jhonatan Alejandro Díaz Hurtado',
    'runeol_registro': '90194913700009305',
}
FUENTES_REUSADAS = CAMPOS_CON_FUENTE_CORE | FUENTES_INSTITUCIONALES_BORRADOR.keys() | frozenset((
    'dia_pago', 'fecha_primer_descuento', 'fecha_ultimo_pago', 'monto_letras',
))
FICHAS = {
    'mutuario_nombre': ('F01', 'Nombre completo del titular'),
    'direccion': ('F02', 'Dirección del titular'),
    'monto_letras': ('F03', 'Monto aprobado en letras (COP)'),
    'ciudad': ('F04', 'Municipio del domicilio del titular'),
    'numero_contrato': ('F05', 'Número del contrato de prestación de servicios'),
    'tipo_vinculo': ('F06', 'Tipo de vínculo'),
    'empresa_ciudad': ('F07', 'Municipio de la empresa pagadora'),
    'empresa_nombre': ('F08', 'Razón social de la empresa pagadora'),
    'empresa_contratante': ('F09', 'Razón social de la empresa contratante'),
    'mutuante_nombre': ('F10', 'Razón social del acreedor'),
    'empresa_representante': ('F11', 'Representante de la empresa pagadora'),
    'mutuante_representante': ('F12', 'Representante del acreedor'),
    'mutuante_ciudad': ('F13', 'Domicilio institucional del acreedor'),
}


@dataclass(frozen=True)
class Ficha:
    campo: str
    codigo: str
    rotulo: str
    valor: str


@dataclass(frozen=True)
class RevisionPDF:
    maestro: bytes
    mutuo: bytes
    fichas: tuple[Ficha, ...]
    valores_visibles: dict


def _texto_parrafo(parrafo):
    return ''.join(n.firstChild.data if n.firstChild else ''
                   for n in parrafo.getElementsByTagName('w:t'))


def _editar_parrafo(parrafo, cambio):
    # Retain the same runs, properties, paragraph style, and section structure.
    por_estilo = {}
    for run in parrafo.getElementsByTagName('w:r'):
        for nodo in run.getElementsByTagName('w:t'):
            bold = bool(run.getElementsByTagName('w:b'))
            if nodo.firstChild:
                nodo.firstChild.data = ''
                por_estilo.setdefault(bold, nodo)
    for estilo, texto in ((True, cambio.titulo), (False, cambio.cuerpo)):
        if texto:
            nodo = por_estilo.get(estilo)
            if nodo is None and not (cambio.titulo and cambio.cuerpo) and len(por_estilo) == 1:
                nodo = next(iter(por_estilo.values()))
            if nodo is None:
                raise ValidationError(f'MUTUO_DOCX_ESTILO_NO_COINCIDE:{cambio.parrafo}')
            nodo.firstChild.data = texto
            nodo.setAttribute('xml:space', 'preserve')


def _marcar_encabezado(contenido):
    dom = minidom.parseString(contenido)
    parrafo, = dom.getElementsByTagName('w:p')
    props, = parrafo.getElementsByTagName('w:pPr')
    centro = dom.createElement('w:jc')
    centro.setAttribute('w:val', 'center')
    props.appendChild(centro)
    run = dom.createElement('w:r')
    propiedades = dom.createElement('w:rPr')
    for etiqueta, atributos in (
        ('rFonts', {'ascii': 'Aptos', 'hAnsi': 'Aptos'}), ('b', {}),
        ('color', {'val': '832626'}), ('sz', {'val': '18'}),
    ):
        n = dom.createElement('w:' + etiqueta)
        for k, v in atributos.items():
            n.setAttribute('w:' + k, v)
        propiedades.appendChild(n)
    run.appendChild(propiedades)
    literal = dom.createElement('w:t')
    literal.appendChild(dom.createTextNode(MARCA))
    run.appendChild(literal)
    parrafo.appendChild(run)
    return dom.toxml(encoding='UTF-8')


def preparar_docx_borrador():
    salida, original = BytesIO(), original_verificado()
    with ZipFile(BytesIO(original)) as fuente, ZipFile(salida, 'w') as destino:
        for entrada in fuente.infolist():
            contenido = fuente.read(entrada.filename)
            if entrada.filename == 'word/document.xml':
                dom = minidom.parseString(contenido)
                parrafos = dom.getElementsByTagName('w:p')
                for cambio in CAMBIOS:
                    p = parrafos[cambio.parrafo - 1]
                    _editar_parrafo(p, cambio)
                    if _texto_parrafo(p) != cambio.texto:
                        raise ValidationError(f'MUTUO_DOCX_CAMBIO_NO_CONCILIA:{cambio.parrafo}')
                contenido = dom.toxml(encoding='UTF-8')
            if entrada.filename == 'word/header1.xml':
                contenido = _marcar_encabezado(contenido)
            destino.writestr(entrada, contenido)
    return salida.getvalue()


def preparar_maestro_borrador(referencia):
    lector, originales = _inspeccionar(referencia)
    literales = texto_documento(original_verificado()).splitlines()
    filas = defaultdict(list)
    for p, page in enumerate(lector.pages, 1):
        for tramo in _leer_tramos(page.get_contents().operations):
            filas[(p, tramo.y)].append(tramo)

    cambios, ocupados = [], set()
    for c in CAMBIOS:
        lineas = [sorted((t for t in filas[(c.pagina, y)] if t.x >= c.x), key=lambda t: t.x)
                  for y in c.bases]
        selecciones = [t for linea in lineas for t in linea]
        reconstruido = _espacios(' '.join(''.join(t.texto() for t in linea) for linea in lineas))
        if reconstruido != _espacios(literales[c.parrafo - 1]):
            raise ValidationError(f'MUTUO_REVISION_PDF_LITERAL_NO_COINCIDE:{c.parrafo}')
        puntos, = {t.puntos for t in selecciones}
        ids = tuple(t.indice for t in selecciones)
        ocupados.update((c.pagina - 1, i) for i in ids)
        cambios.append(Region(c.pagina - 1, selecciones[0].x, c.bases, puntos, c.texto, ids,
                              titulo=c.titulo))
    conservadas = []
    for r in originales:
        solape = sum((r.pagina, i) in ocupados for i in r.indices)
        if solape == 0:
            conservadas.append(r)
        elif solape != len(r.indices):
            raise ValidationError('MUTUO_REVISION_REGION_PARCIAL')
    regiones = tuple(conservadas + cambios)
    texto = texto_documento(preparar_docx_borrador())
    if Counter(c for r in regiones for c in r.campos) != Counter(PATRON.findall(texto)):
        raise ValidationError('MUTUO_REVISION_MARCADORES_NO_CONCILIAN')
    return _escribir_maestro(lector, regiones, VERSION_REVISION), regiones


def proyectar_campos_borrador(origen, anexo, *, referencia_credito,
                              neto_previsto=None, cuenta_desembolso=None, cuenta_recaudo=None):
    """Use the Core plan as-is; missing evidence is never filled from another role."""
    from gestion_creditos.services.pagare_utils import formatear_cop, numero_a_letras

    campos = dict(origen)
    c, filas = anexo.componentes, anexo.filas
    if (not filas or len(filas) != c.plazo or any(
            not isinstance(v, Decimal) or not v.is_finite() or v <= 0 for v in
            (c.monto_base, c.capital_total_financiado, c.total_a_pagar, c.cuota_aprobada))):
        raise ValidationError('MUTUO_REVISION_SNAPSHOT_INCOMPLETO')
    if neto_previsto is not None and (not isinstance(neto_previsto, Decimal)
                                      or not neto_previsto.is_finite() or not 0 < neto_previsto <= c.monto_base):
        raise ValidationError('MUTUO_REVISION_NETO_PREVISTO_INVALIDO')
    campos.update(
        monto_aprobado=formatear_cop(c.monto_base),
        capital_financiado=formatear_cop(c.capital_total_financiado),
        costos_financiados=formatear_cop(c.capital_total_financiado - c.monto_base),
        total_proyectado=formatear_cop(c.total_a_pagar),
        monto_letras=numero_a_letras(c.monto_base).removesuffix(' M/CTE'),
        neto_previsto='COP ' + formatear_cop(neto_previsto) if neto_previsto is not None else 'pendiente de definición',
        cuenta_desembolso=cuenta_desembolso or 'Pendiente de cotejo de titularidad',
        cuenta_recaudo=cuenta_recaudo or 'Pendiente de habilitación institucional',
        referencia_credito=referencia_credito,
        dia_pago=str(filas[0].fecha_prevista.day),
        fecha_primer_descuento=filas[0].fecha_prevista.strftime('%d/%m/%Y'),
        fecha_ultimo_pago=filas[-1].fecha_prevista.strftime('%d/%m/%Y'),
        numero_cuotas=str(c.plazo),
        tasa_interes=format(c.tasa_mensual, '.4f'),
        valor_cuota=formatear_cop(c.cuota_aprobada),
    )
    esperados = set(PATRON.findall(texto_documento(preparar_docx_borrador())))
    return {k: campos.get(k) for k in sorted(esperados)}


def proyectar_borrador_formalizacion(formalizacion, *, fecha_activacion_prevista):
    from contractors.services.anexo_mutuo import _anexo_y_oferta
    from contractors.services.documento_mutuo import _campos_de_oferta

    anexo, gate = _anexo_y_oferta(formalizacion, fecha_activacion_prevista=fecha_activacion_prevista)
    campos = _campos_de_oferta(formalizacion, anexo.componentes, gate)
    return proyectar_campos_borrador(campos, anexo, referencia_credito=formalizacion.credito.numero_credito)


def renderizar_borrador(campos, *, referencia, aptos, aptos_bold):
    """Generate marked review bytes and the inseparable continuation entries."""
    base, regiones = preparar_maestro_borrador(referencia)
    validar_campos(campos, esperados={c for r in regiones for c in r.campos})
    if any(v != _espacios(v) for v in campos.values()):
        raise ValidationError('MUTUO_PDF_ESPACIADO_NO_ADMITIDO')
    visibles, fichas = dict(campos), []
    with _FUENTE_LOCK:
        regular = _cargar_fuente(aptos)
        bold = _cargar_fuente(aptos_bold, APTOS_BOLD_SHA256, FUENTE_NEGRITA)
        while True:
            try:
                bloques = _componer(regiones, visibles, regular, bold)
            except DesbordePDF as exc:
                usados = {f.campo for f in fichas}
                elegibles = (c for c in exc.campos if c in FICHAS and c not in usados)
                campo = max(elegibles, key=lambda c: (regular.stringWidth(visibles[c], 8.52), c), default=None)
                if campo is None:
                    raise
                codigo, rotulo = FICHAS[campo]
                fichas.append(Ficha(campo, codigo, rotulo, campos[campo]))
                visibles[campo] = 'véase Anexo 1 / ' + codigo
            else:
                mascara = _dibujar_revision(bloques)
                break
    return RevisionPDF(base, _ensamblar_revision(base, mascara, VERSION_REVISION),
                       tuple(sorted(fichas, key=lambda f: f.codigo)), visibles)

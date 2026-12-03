"""Controlled PDF composition for V2 review. Not a contractual custody path."""
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from hashlib import sha256
from io import BytesIO
from threading import Lock
from unicodedata import category, normalize

from django.core.exceptions import ValidationError

from contractors.services.documento_mutuo import (
    PATRON, original_verificado, texto_documento, validar_campos,
)


REFERENCIA_SHA256 = '6af9427eb2e068f5dc7a4ac7b55133ef75f3fefdcc2c6593e3ef9e623ee2aeac'
APTOS_SHA256 = '01bbd2d3bd483045e1dbf4f106935cb86478b937f8d334258ad12eea60554a05'
MARCA = 'BORRADOR NO AUTORIZADO PARA FIRMA - DATOS DE ENSAYO'
PAGINAS = 7
A4 = (595.32, 841.92)
LIMITE_DERECHO = 548.52
VERSION_COMPOSICION = 'prestadores-mutuo-pdf-directo-ensayo-1'

# Line baselines (bottom-left PDF coordinates) from the pinned Word export.
PARRAFOS = {
    4: ((564.43, 553.51, 542.59), (335.21, 325.01, 314.81, 304.49)),
    6: ((607.54, 596.62, 585.82, 574.87),),
}
FILAS_FIRMA = {(6, 530.11), (6, 516.31), (6, 502.39)}
FUENTE = 'AptosMutuo-' + APTOS_SHA256[:12]
_FUENTE_LOCK = Lock()


@dataclass(frozen=True)
class Region:
    pagina: int
    x: float
    bases: tuple[float, ...]
    puntos: float
    plantilla: str
    indices: tuple[int, ...]
    centrada: bool = False
    continuacion_x: float | None = None
    titulo: str = ''
    limite_derecho: float = LIMITE_DERECHO

    @property
    def campos(self):
        return tuple(PATRON.findall(self.plantilla))


@dataclass(frozen=True)
class Tramo:
    x: float
    y: float
    puntos: float
    fuente: str
    indice: int
    glifos: tuple[bytes, ...]

    def texto(self):
        if self.fuente in ('/F1', '/F3'):
            return b''.join(self.glifos).decode('cp1252')
        # One subset CID is the master's dash in the fixed mora disclosure.
        if self.fuente in ('/F4', '/F5'):
            cid = {b'\x00\x00': ' ', b'\x00\x01': '\u2014' if self.fuente == '/F4' else '\u2013'}
            glifos = b''.join(self.glifos)
            try:
                return ''.join(cid[glifos[i:i+2]] for i in range(0, len(glifos), 2))
            except KeyError:
                pass
        raise ValidationError('MUTUO_PDF_TRAMO_NO_ADMITIDO')


def _lector(pdf):
    from pypdf import PdfReader

    return PdfReader(BytesIO(pdf), strict=True)


def _leer_tramos(ops):
    from pypdf.generic import ByteStringObject, TextStringObject

    matriz = fuente = None
    for i, (a, op) in enumerate(ops):
        if op == b'BT':
            matriz = fuente = None
        elif op == b'Tm':
            matriz = a
        elif op == b'Tf':
            fuente = a
        elif op == b'TJ':
            if matriz is None or fuente is None or tuple(matriz[:4]) != (1, 0, 0, 1):
                raise ValidationError('MUTUO_PDF_TRAMO_NO_ADMITIDO')
            glifos = tuple(t.original_bytes if isinstance(t, TextStringObject) else bytes(t)
                           for t in a[0] if isinstance(t, (TextStringObject, ByteStringObject)))
            yield Tramo(float(matriz[4]), round(float(matriz[5]), 2),
                        float(fuente[1]), str(fuente[0]), i, glifos)


def _espacios(s):
    return ' '.join(s.split())


def _region(pagina, filas, literales, *, retirar_rotulo=False, centrada=False):
    afectados, fragmentos = [], []
    for fila in filas:
        tramos = [t for t in fila if retirar_rotulo or t.fuente != '/F3']
        afectados.extend(tramos)
        fragmentos.append(''.join(t.texto() for t in tramos))
    plantilla = _espacios(' '.join(fragmentos))
    prefijo = ''.join(t.texto() for t in filas[0] if not retirar_rotulo and t.fuente == '/F3')
    if _espacios(prefijo + plantilla) not in literales or not PATRON.search(plantilla):
        raise ValidationError(f'MUTUO_PDF_LITERAL_NO_CONCILIA:{pagina + 1}')
    if len({t.puntos for t in afectados}) != 1:
        raise ValidationError('MUTUO_PDF_TIPOGRAFIA_MIXTA_NO_ADMITIDA')
    return Region(pagina, afectados[0].x, tuple(fila[0].y for fila in filas),
                  afectados[0].puntos, plantilla, tuple(t.indice for t in afectados), centrada)


def _inspeccionar(pdf_origen):
    if sha256(pdf_origen).hexdigest() != REFERENCIA_SHA256:
        raise ValidationError('MUTUO_PDF_REFERENCIA_NO_COINCIDE')
    docx = texto_documento(original_verificado())
    literales = {_espacios(s) for s in docx.splitlines()}
    lector = _lector(pdf_origen)
    if len(lector.pages) != PAGINAS:
        raise ValidationError('MUTUO_PDF_PAGINACION_INVALIDA')
    regiones = []
    for p, page in enumerate(lector.pages):
        filas = defaultdict(list)
        for t in _leer_tramos(page.get_contents().operations):
            filas[t.y].append(t)
        for fila in filas.values():
            fila.sort(key=lambda t: t.x)
        reservadas = set()
        for bases in PARRAFOS.get(p, ()):
            regiones.append(_region(p, [filas[y] for y in bases], literales, retirar_rotulo=True))
            reservadas.update(bases)
        for y, fila in filas.items():
            if y in reservadas:
                continue
            visible = ''.join(t.texto() for t in fila if t.fuente in ('/F1', '/F3'))
            if '{{' in visible or '}}' in visible:
                region = _region(p, [fila], literales, centrada=(p, y) in FILAS_FIRMA)
                if (p, y) == (0, 255.41) and region.campos == ('tasa_mora',):
                    # The approved filled Word PDF wraps mora and leaves this
                    # second baseline before the following instalment label.
                    region = replace(region, bases=(255.41, 243.41), continuacion_x=52.44)
                if (p, y) == (0, 241.49) and region.campos == ('numero_cuotas',):
                    region = replace(region, bases=(229.49,))
                regiones.append(region)
    comparacion = Counter(c for r in regiones for c in r.campos)
    if comparacion != Counter(PATRON.findall(docx)):
        raise ValidationError('MUTUO_PDF_OCURRENCIAS_NO_CONCILIAN')
    return lector, tuple(regiones)


def preparar_maestro(pdf_origen):
    """Delete dynamic text-showing operators; do not redact or paint over them."""
    lector, regiones = _inspeccionar(pdf_origen)
    return _escribir_maestro(lector, regiones, VERSION_COMPOSICION), regiones


def _escribir_maestro(lector, regiones, version):
    from pypdf import PdfWriter
    from pypdf.generic import FloatObject

    maestro = PdfWriter()
    maestro.add_metadata({'/Title': 'Aprobado Mutuo V2 - maestro tecnico incompleto',
                          '/Subject': version})
    for p, page in enumerate(lector.pages):
        quitados = {i for r in regiones if r.pagina == p for i in r.indices}
        destino = maestro.add_page(page, excluded_keys=('/StructParents', '/Annots', '/Metadata'))
        # The new PDF has no original tag tree; drop dangling marked-content
        # IDs, leaving all graphics and other text operators untouched.
        contenido = destino.get_contents()
        operaciones = []
        for i, (args, op) in enumerate(contenido.operations):
            if i in quitados or op in (b'BDC', b'BMC', b'EMC'):
                continue
            if p == 0 and op == b'Tm' and tuple(map(float, args[4:])) == (52.44, 241.49):
                # Retain the Word label operator and its original glyphs.
                args = [*args[:5], FloatObject(229.49)]
            operaciones.append((args, op))
        contenido.operations = operaciones
        destino.replace_contents(contenido)
    salida = BytesIO()
    maestro.compress_identical_objects(remove_identicals=False, remove_orphans=True)
    maestro.write(salida)
    return salida.getvalue()


def _cargar_fuente(fuente, esperada=APTOS_SHA256, nombre=FUENTE):
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    if sha256(fuente).hexdigest() != esperada:
        raise ValidationError('MUTUO_PDF_APTOS_NO_COINCIDE')
    font = TTFont(nombre, BytesIO(fuente))
    pdfmetrics.registerFont(font)
    return pdfmetrics.getFont(nombre)


def _ajustar(texto, anchos, medir):
    if medir(texto, 0) <= anchos[0]:
        return [texto]
    if len(anchos) == 1:
        return []
    lineas, linea = [], ''
    for palabra in texto.split():
        propuesta = (linea + ' ' + palabra).strip()
        if medir(propuesta, len(lineas)) > anchos[len(lineas)]:
            if not linea:
                return []
            lineas.append(linea)
            if len(lineas) == len(anchos) or medir(palabra, len(lineas)) > anchos[len(lineas)]:
                return []
            linea = palabra
        else:
            linea = propuesta
    lineas.append(linea)
    return lineas


class DesbordePDF(ValidationError):
    def __init__(self, campos):
        self.campos = campos
        super().__init__('MUTUO_PDF_CAMPO_NO_CABE:' + ','.join(campos))


def _componer(regiones, campos, font, negrita=None):
    textos = defaultdict(list)
    for r in regiones:
        remplazo = PATRON.sub(lambda m: campos[m[1]], r.plantilla)
        if not remplazo:
            continue
        if (normalize('NFC', remplazo) != remplazo or any(
                category(c)[0] in 'CM' or c.isspace() and c != ' '
                or ord(c) not in font.face.charWidths for c in remplazo)
                or r.titulo and (not negrita or any(ord(c) not in negrita.face.charWidths for c in r.titulo))):
            raise ValidationError('MUTUO_PDF_GLIFO_NO_ADMITIDO:' + ','.join(r.campos))
        x_min = 86 if r.centrada else r.x
        x_max = A4[0] - x_min if r.centrada else r.limite_derecho
        # Leave one point for edge bearings. Do not shrink the original fonts.
        inicios = [x_min] + [r.continuacion_x or x_min] * (len(r.bases) - 1)
        anchos = [x_max - x - 1 for x in inicios]
        def tramos(s, linea):
            if linea == 0 and r.titulo:
                hasta = min(len(s), len(r.titulo))
                return ((negrita, s[:hasta]), (font, s[hasta:]))
            return ((font, s),)

        def medir(s, linea):
            return sum(f.stringWidth(v, r.puntos) for f, v in tramos(s, linea))

        lineas = _ajustar(remplazo, anchos, medir)
        if not lineas or r.titulo and not lineas[0].startswith(r.titulo.rstrip()):
            raise DesbordePDF(r.campos)
        for i, s in enumerate(lineas):
            ancho_real = medir(s, i)
            x = (A4[0] - ancho_real) / 2 if r.centrada else inicios[i]
            justificacion = 0
            if r.continuacion_x is None and i < len(lineas) - 1 and ' ' in s:
                justificacion = (anchos[i] - ancho_real) / s.count(' ')
            for f, v in tramos(s, i):
                if v:
                    textos[r.pagina].append((x, r.bases[i], r.puntos, v, justificacion, f.fontName))
                    x += f.stringWidth(v, r.puntos) + justificacion * v.count(' ')
    return textos


def _dibujar_revision(textos):
    from reportlab.pdfgen.canvas import Canvas

    superposicion = BytesIO()
    canvas = Canvas(superposicion, pagesize=A4, invariant=1, initialFontName=FUENTE)
    for p in range(PAGINAS):
        for x, y, puntos, s, wordspace, fuente in textos[p]:
            canvas.setFillColorRGB(0, 0, 0)
            canvas.setFont(fuente, puntos)
            canvas.drawString(x, y, s, wordSpace=wordspace)
        canvas.setFillColorRGB(.075, .2, .24)
        canvas.rect(0, A4[1] - 17, A4[0], 17, fill=1, stroke=0)
        canvas.setFillColorRGB(1, 1, 1)
        canvas.setFont(FUENTE, 8.52)
        canvas.drawCentredString(A4[0] / 2, A4[1] - 11, MARCA)
        canvas.showPage()
    canvas.save()
    return superposicion.getvalue()


def renderizar_pdf_directo(campos, *, referencia, fuente_aptos):
    """Return marked review bytes only; never persist or send a document."""
    validar_campos(campos)
    if any(s != _espacios(s) for s in campos.values()):
        raise ValidationError('MUTUO_PDF_ESPACIADO_NO_ADMITIDO')
    base, regiones = preparar_maestro(referencia)
    # ReportLab registers and subsets fonts in a process-global registry.
    with _FUENTE_LOCK:
        font = _cargar_fuente(fuente_aptos)
        textos = _componer(regiones, campos, font)
        mascara = _dibujar_revision(textos)
    return _ensamblar_revision(base, mascara, VERSION_COMPOSICION)


def _ensamblar_revision(base, mascara, version):
    from pypdf import PdfWriter

    salida = BytesIO()
    pdf = PdfWriter()
    pdf.add_metadata({'/Title': MARCA, '/Subject': version})
    for pagina, marcas in zip(_lector(base).pages, _lector(mascara).pages, strict=True):
        hoja = pdf.add_page(pagina)
        hoja.merge_page(marcas)
    pdf.compress_identical_objects(remove_identicals=False, remove_orphans=True)
    pdf.write(salida)
    return salida.getvalue()

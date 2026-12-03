"""Compose the frozen, non-signable Mutuo V2 review package."""
import json
from dataclasses import dataclass
from hashlib import sha256
from html import escape
from io import BytesIO

from contractors.services.mutuo_revision_borrador import RevisionPDF, preparar_docx_borrador, renderizar_borrador


def contexto_anexo_mutuo(componentes, plan, anexo, origen, *, referencia, neto,
                        cuenta_desembolso='ENSAYO TITULAR-01 (NO OPERATIVA)',
                        cuenta_recaudo='ENSAYO ACREEDOR-02 (NO OPERATIVA)'):
    from contractors.services.mutuo_revision_borrador import proyectar_campos_borrador
    from gestion_creditos.services.pagare_utils import formatear_cop as cop

    campos = proyectar_campos_borrador(
        origen, anexo, referencia_credito=referencia, neto_previsto=neto,
        cuenta_desembolso=cuenta_desembolso, cuenta_recaudo=cuenta_recaudo,
    )
    resumen = (
        ('Monto solicitado', cop(anexo.monto_solicitado)),
        ('Monto aprobado', campos['monto_aprobado']),
        ('Comisión financiada', cop(componentes.comision)),
        ('IVA de comisión', cop(componentes.iva)),
        ('Seguro de vida financiado', cop(componentes.seguro_vida)),
        ('Fondo de garantía financiado', cop(componentes.fondo_garantia)),
        ('Otros costos financiados', cop(componentes.otros_costos_total)),
        ('Costos financiados totales', campos['costos_financiados']),
        ('Capital financiado', campos['capital_financiado']),
        ('Interés del plan', cop(componentes.total_intereses)),
        ('Total proyectado a pagar', campos['total_proyectado']),
        ('Neto previsto (hipótesis de ensayo)', cop(neto)),
        ('Desembolso efectivo', 'No ejecutado ni acreditado'),
        ('Cuota y plazo', f"{campos['valor_cuota']} × {campos['numero_cuotas']}"),
    )
    assert len(plan) == len(anexo.filas) == componentes.plazo and plan[-1].saldo == 0
    return {
        'campos': campos,
        'huella_core': anexo.huella_financiera,
        'activacion': anexo.fecha_activacion_prevista.strftime('%d/%m/%Y'),
        'resumen': resumen,
        'filas': [
            [str(f.cuota_core.numero), f.fecha_prevista.strftime('%d/%m/%Y'), cop(f.cuota_core.capital),
             cop(f.cuota_core.interes), cop(f.cuota_core.valor), cop(f.cuota_core.saldo)]
            for f in anexo.filas
        ],
    }


ANEXO = 'Anexo N.º 1'
PLAN = 'Plan de amortización'
LIQUIDACION = 'Liquidación financiera'
PLAN_CABECERA = ('Cuota', 'Fecha prevista', 'Capital', 'Interés', 'Valor de cuota', 'Saldo pendiente')
PLAN_ANCHOS = (46, 79, 89, 79, 99, 100)
RESUMEN_ANCHOS = (169, 126, 137, 60)
AVISO_NETO = ('Cálculo de ensayo a partir del snapshot del Core. No acredita una operación ni un abono. '
              'El neto solo modela un escenario sin deducciones adicionales.')
AVISO_ABONO = 'El estado de desembolso no se deduce del monto aprobado, de la firma ni de la formalización.'
AVISO_FICHAS = ('Los códigos del Mutuo remiten a estos datos completos. Las fichas integran el mismo '
                'expediente de revisión y no acreditan identidad. Su uso contractual está pendiente.')


def _datos_anexo(contexto):
    campos = contexto['campos']
    valores = dict(contexto['resumen'])
    plazo = campos['numero_cuotas']
    return (
        ('Neto previsto para desembolso', 'Capital financiado', 'Cuota de referencia', 'Plazo'),
        (campos['neto_previsto'], campos['capital_financiado'], campos['valor_cuota'],
         plazo + (' mes' if plazo == '1' else ' meses')),
        ('Totales', '', valores['Capital financiado'], valores['Interés del plan'],
         valores['Total proyectado a pagar'], contexto['filas'][-1][-1]),
    )


def _aviso_plan(contexto):
    return ('Cronograma proyectado. Activación prevista: ' + contexto['activacion']
            + '. La fecha de cada cuota procede del Core. Las fechas de ensayo no son exigibles.')


def _partes_titulo(contexto, visibles, huella):
    from contractors.services.mutuo_revision_texto import CARTA, PAGARE, TITULO_CARTA, TITULO_PAGARE

    ref = contexto['campos']['referencia_credito']
    vinculo = f'Crédito: {ref} · Pagaré: PV2-{ref} · Expediente: {huella[:16]}.'
    partes = ('Suscriptor de ensayo: ' + visibles['mutuario_nombre'] + ' · C.C.: '
              + visibles['mutuario_documento'] + '.')
    pagare = tuple(zip(('Obligación respaldada', 'Acreedor y promesa de pago', 'Campos reservados',
                        'Lugar y fecha de creación', 'Firma electrónica'), PAGARE, strict=True))
    carta = tuple(zip(('I. Identificación del pagaré', 'II. Circunstancias de diligenciamiento',
                       'III. Determinación del importe', 'IV. Fecha de vencimiento',
                       'V. Controles y conservación de evidencias', 'VI. Firma del titular'),
                      CARTA, strict=True))
    return ((TITULO_PAGARE, vinculo, partes, pagare), (TITULO_CARTA, vinculo, partes, carta))


def _membrete(referencia):
    from pypdf import PdfWriter
    from pypdf.generic import NameObject

    from contractors.services.mutuo_pdf_directo import _lector

    # The same approved artwork, without any text operators from the source page.
    original = _lector(referencia)
    pagina = original.pages[3]
    contenido = pagina.get_contents()
    contenido.operations = [(args, op) for args, op in contenido.operations
                            if op not in (b'TJ', b'Tj', b"'", b'"')]
    pagina[NameObject('/Contents')] = contenido
    writer, salida = PdfWriter(), BytesIO()
    writer.add_page(pagina)
    writer.write(salida)
    return salida.getvalue()


def _complementos(contexto, revision, huella, fonts, miembro):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import (
        BaseDocTemplate, Frame, KeepTogether, PageTemplate, Paragraph, Spacer, Table, TableStyle,
    )

    from pypdf import PdfWriter

    from contractors.services.mutuo_pdf_directo import A4, FUENTE, MARCA, _FUENTE_LOCK, _cargar_fuente, _lector
    from contractors.services.mutuo_revision_borrador import APTOS_BOLD_SHA256, FUENTE_NEGRITA
    from contractors.services.mutuo_revision_texto import CONTACTO_ACREEDOR

    secciones = []
    hdr = colors.HexColor('#153b46')
    acento = colors.HexColor('#edc32a')
    display_sha = '2863d62831c885e44134c72070efadd6aa7d7b487afcba46fdc6d2d5ffafaa37'
    display = 'AptosDisplayMutuo-' + display_sha[:12]
    body = ParagraphStyle('cuerpo', fontName=FUENTE, fontSize=10.5, leading=13.5,
                          textColor=colors.HexColor('#192b32'), spaceAfter=8)
    titulo = ParagraphStyle('titulo', parent=body, fontName=display, fontSize=19, leading=23,
                            textColor=hdr, spaceAfter=6)
    h2 = ParagraphStyle('seccion', parent=body, fontName=FUENTE_NEGRITA, fontSize=11.5,
                        leading=14, spaceBefore=7, spaceAfter=3, keepWithNext=True)
    fila = ParagraphStyle('fila', parent=body, fontSize=9.5, leading=12, spaceAfter=0)
    etiqueta = ParagraphStyle('etiqueta', parent=fila, fontName=FUENTE_NEGRITA)
    cifras = ParagraphStyle('cifras', parent=fila, alignment=TA_RIGHT)
    total = ParagraphStyle('totales', parent=cifras, fontName=FUENTE_NEGRITA, textColor=hdr)
    parrafo = ParagraphStyle('parrafo', parent=body, spaceAfter=4)
    inciso = ParagraphStyle('inciso', parent=h2, spaceBefore=4, spaceAfter=2)
    tenor = ParagraphStyle('tenor', parent=parrafo, spaceAfter=2)
    micro = ParagraphStyle('traza', parent=fila, fontSize=8, leading=10,
                           textColor=colors.HexColor('#45636e'), spaceBefore=2)

    def par(s, estilo=body):
        return Paragraph(escape(s), estilo)

    def tabla(cabecera, datos, anchos, *, importes=(), destacados=(), padding=2.5, ultima=False,
              repetir_titulo=''):
        filas = [[par(str(v), etiqueta) for v in cabecera]]
        for i, valores in enumerate(datos, 1):
            filas.append([par(str(v), (total if j in importes else etiqueta) if i in destacados
                              else (cifras if j in importes else fila))
                          for j, v in enumerate(valores)])
        cabeceras = 1
        if repetir_titulo:
            filas.insert(0, [par(repetir_titulo, etiqueta), *([''] * (len(anchos) - 1))])
            cabeceras += 1
        t = Table(filas, colWidths=anchos, repeatRows=cabeceras, hAlign='LEFT')
        reglas = [
            ('BACKGROUND', (0, 0), (-1, cabeceras-1), colors.HexColor('#ddecf1')),
            ('ROWBACKGROUNDS', (0, cabeceras), (-1, -1), [colors.white, colors.HexColor('#f4f8f9')]),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('TOPPADDING', (0, 0), (-1, -1), padding),
            ('BOTTOMPADDING', (0, 0), (-1, -1), padding),
            ('GRID', (0, 0), (-1, -1), .35, colors.HexColor('#b9d5df')),
        ]
        if repetir_titulo:
            reglas.append(('SPAN', (0, 0), (-1, 0)))
        for i in destacados:
            i += cabeceras - 1
            reglas.extend([('BACKGROUND', (0, i), (-1, i), colors.HexColor('#e5f2f6')),
                           ('LINEABOVE', (0, i), (-1, i), .85, acento)])
        if ultima:
            reglas.append(('NOSPLIT', (0, -2), (-1, -1)))
        t.setStyle(TableStyle(reglas))
        return t

    def crear(nombre, elementos):
        inicio = 7 + sum(len(_lector(datos).pages) for _, datos in secciones)
        ref = contexto['campos']['referencia_credito']

        def pagina(canvas, documento):
            ancho, alto = A4
            canvas.setFillColor(hdr)
            canvas.rect(0, alto - 17, ancho, 17, fill=1, stroke=0)
            canvas.setFillColor(colors.white)
            canvas.setFont(FUENTE_NEGRITA, 8.52)
            canvas.drawCentredString(ancho / 2, alto - 11, MARCA)
            canvas.drawRightString(ancho - 45, alto - 11, f'Pág. {inicio + documento.page}')
            if documento.page > 1:
                canvas.setFillColor(hdr)
                canvas.setFont(FUENTE_NEGRITA, 10.5)
                canvas.drawString(51, alto - 146, f'{nombre} · Continuación')
                canvas.setFont(FUENTE, 9)
                canvas.drawRightString(ancho - 54, alto - 146, ref)
                canvas.setStrokeColor(acento)
                canvas.line(51, alto - 152, ancho - 54, alto - 152)

        output = BytesIO()
        doc = BaseDocTemplate(output, pagesize=A4, title=nombre, subject=MARCA, invariant=1)
        ancho, alto = A4
        def marco(arriba):
            return Frame(45, 232, ancho - 90, alto - 232 - arriba)

        doc.addPageTemplates([
            PageTemplate(id='inicio', frames=[marco(130)], onPage=pagina, autoNextPageTemplate='continuacion'),
            PageTemplate(id='continuacion', frames=[marco(161)], onPage=pagina),
        ])
        doc.build([par('PRESTADORES / REVISIÓN CONTRACTUAL · ' + ref, etiqueta),
                   par(nombre, titulo), *elementos])
        pdf, compuesto = PdfWriter(), BytesIO()
        for contenido in _lector(output.getvalue()).pages:
            base = _lector(miembro).pages[0]
            base.merge_page(contenido)
            pdf.add_page(base)
        pdf.write(compuesto)
        secciones.append((nombre, compuesto.getvalue()))

    with _FUENTE_LOCK:
        _cargar_fuente(fonts[0])
        _cargar_fuente(fonts[1], APTOS_BOLD_SHA256, FUENTE_NEGRITA)
        _cargar_fuente(fonts[2], display_sha, display)
        cabecera, resumen, totales = _datos_anexo(contexto)
        valores = contexto['resumen']
        anexo = [
            tabla(cabecera, [resumen], RESUMEN_ANCHOS, importes=(0, 1, 2), destacados=(1,)),
            par(LIQUIDACION, h2),
            tabla(('Concepto', 'Importe COP / estado'), valores, (294, 198), importes=(1,),
                  destacados=tuple(i for i, (rotulo, _) in enumerate(valores, 1)
                                   if rotulo in ('Costos financiados totales', 'Capital financiado',
                                                 'Total proyectado a pagar')), padding=.8),
            Spacer(1, 4), par(AVISO_NETO + ' ' + AVISO_ABONO, parrafo),
            Spacer(1, 5),
            tabla(PLAN_CABECERA, [*contexto['filas'], totales], PLAN_ANCHOS,
                  importes=(2, 3, 4, 5), destacados=(len(contexto['filas']) + 1,), ultima=True,
                  repetir_titulo=PLAN + ' · ' + contexto['campos']['referencia_credito']),
            par(_aviso_plan(contexto), parrafo), par(CONTACTO_ACREEDOR, micro),
        ]
        if revision.fichas:
            anexo.extend([
                par('Fichas de continuación del Mutuo y mandato', h2),
                par(AVISO_FICHAS, parrafo),
            ])
            for f in revision.fichas:
                anexo.append(KeepTogether([par(f.codigo + ' · ' + f.rotulo, h2), par(f.valor, parrafo)]))
        crear(ANEXO, anexo)
        for nombre, vinculo, suscriptor, bloques in _partes_titulo(contexto, revision.valores_visibles, huella):
            contenido = [tabla(('Identificación',), [(vinculo,), (suscriptor,)], (492,))]
            for i, (rotulo, cuerpo) in enumerate(bloques):
                bloque = [par(rotulo, inciso), par(cuerpo, tenor)]
                if i == len(bloques) - 1:
                    bloque.extend([Spacer(1, 7), par('___________________________________', etiqueta)])
                contenido.append(KeepTogether(bloque))
            crear(nombre, contenido)
    return secciones


def _ensamblar(partes, *, huella_core):
    from pypdf import PdfWriter

    from contractors.services.mutuo_pdf_directo import MARCA, _lector
    from contractors.services.mutuo_revision_texto import VERSION_REVISION

    pdf = PdfWriter()
    pdf.add_metadata({'/Title': 'Mutuo V2 - expediente integral de revisión', '/Subject': MARCA,
                      '/ContractVersion': VERSION_REVISION, '/CoreSnapshotSHA256': huella_core})
    for titulo, datos in partes:
        primera = len(pdf.pages)
        for p in _lector(datos).pages:
            pdf.add_page(p)
        nodo = pdf.add_outline_item(titulo, primera)
        if titulo == 'Contrato de Mutuo de Dinero':
            pdf.add_outline_item('Autorización y mandato de pago', primera + 4, parent=nodo)
    pdf.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
    salida = BytesIO()
    pdf.write(salida)
    return salida.getvalue()


@dataclass(frozen=True)
class PaqueteMutuoPdf:
    pdf: bytes
    revision: RevisionPDF
    huella: str


def componer_expediente_mutuo(contexto, *, referencia, fuentes):
    """Use the same immutable layout for homologation and for the offline review runner."""
    docx = preparar_docx_borrador()
    r = renderizar_borrador(contexto['campos'], referencia=referencia,
                            aptos=fuentes[0], aptos_bold=fuentes[1])
    huella = sha256(docx + json.dumps(contexto, sort_keys=True).encode()).hexdigest()
    partes = _complementos(contexto, r, huella, fuentes, _membrete(referencia))
    pdf = _ensamblar((('Contrato de Mutuo de Dinero', r.mutuo), *partes),
                     huella_core=contexto['huella_core'])
    return PaqueteMutuoPdf(pdf, r, huella)

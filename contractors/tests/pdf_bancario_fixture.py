from io import BytesIO

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


def pdf_sintetico(clave=None, paginas=1):
    writer = PdfWriter()
    font = DictionaryObject({NameObject(k): NameObject(v) for k, v in
                             [('/Type', '/Font'), ('/Subtype', '/Type1'), ('/BaseFont', '/Helvetica')]})
    resources = DictionaryObject({NameObject('/Font'): DictionaryObject({NameObject('/F1'): font})})
    for _ in range(paginas):
        page = writer.add_blank_page(width=320, height=480)
        page[NameObject('/Resources')] = resources
        stream = DecodedStreamObject()
        stream.set_data(b'BT /F1 12 Tf 24 360 Td (CERTIFICADO FICTICIO PDF4F) Tj ET')
        page[NameObject('/Contents')] = writer._add_object(stream)
    writer.add_metadata({'/Title': 'Certificado sintetico de pruebas'})
    if clave is not None:
        writer.encrypt(clave, algorithm='AES-256')
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()

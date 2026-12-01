"""Offline handoff: never execute Office on the Django server."""
import json
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from .facilidat_xlsx import filas_sinteticas
from .sme_mensual import plantilla_original


def kit_validacion():
    original = plantilla_original()
    fixture = json.dumps(filas_sinteticas(), separators=(',', ':')).encode('ascii')
    script = Path(__file__).with_name('sme_ensayo_nativo.ps1').read_text(encoding='ascii')
    stream = BytesIO()
    with ZipFile(stream, 'w', ZIP_DEFLATED) as z:
        z.writestr('Ensayo_SME_NO_REMITIR.xls', original)
        z.writestr('fixture.json', fixture)
        z.writestr('sme_ensayo_nativo.ps1', script.replace('DIGEST_FIXTURE', sha256(fixture).hexdigest()))
        z.writestr('LEEME.txt', (
            'ENSAYO SINTETICO. NO REMITIR. No usar datos reales.\n'
            '1. Extraiga en una carpeta privada vacia. En un puesto con Excel compatible, aislado de la red, '
            'abra Ensayo_SME_NO_REMITIR.xls como copia de trabajo. No cambie politicas de Office.\n'
            '2. Con esa copia activa ejecute sme_ensayo_nativo.ps1 en Windows PowerShell. '
            'Carga el fixture en memoria, no guarda ni cambia el original.\n'
            '3. Use los controles originales para autorrellenar, validar y generar el plano solo si no hay errores. '
            'Si Excel bloquea ActiveX, faltan controles o advierte perdida al guardar, detengase. '
            'No convertir el XLS ni forzar macros. Conserve el resultado nativo y cierre la copia sin guardar.\n'
            '4. Este ZIP NO es el archivo de cargue. Un ensayo conforme tampoco valida una cartera real.\n'
        ))
    return stream.getvalue()

"""Package only the verified r5 files from a separate collectstatic destination."""
from argparse import ArgumentParser
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import json
from zipfile import ZipFile, ZIP_DEFLATED

FILES = {'console.js', 'design.css', 'skin.css', 'refinement.css',
         'icons.svg', 'jakarta.woff2', 'LICENCIAS.txt'}


def main():
    args = ArgumentParser()
    args.add_argument('collected', type=Path)
    args.add_argument('output', type=Path)
    paths = args.parse_args()
    root = paths.collected
    if (root / 'maps/colombia.geo.json').exists():
        args.error('Usa una recolección aislada sin el contorno no acreditado.')
    manifest = json.loads(Path(__file__).with_name('manifest-r5.json').read_text('utf-8'))
    folder = root / 'consola_v2/r5/assets'
    if set(manifest) != FILES or {p.name for p in folder.iterdir()} != FILES:
        args.error('Contenido inesperado.')
    buf = BytesIO()
    with ZipFile(buf, 'w', ZIP_DEFLATED) as out:
        for name in sorted(FILES):
            path = folder / name
            content = path.read_bytes()
            if path.is_symlink() or sha256(content).hexdigest() != manifest[name]:
                args.error('Estático distinto del manifiesto.')
            out.writestr(path.relative_to(root).as_posix(), content)
    with paths.output.open('xb') as output:
        output.write(buf.getvalue())
    print('Paquete verificado: siete archivos bajo consola_v2/r5/assets.')


if __name__ == '__main__':
    main()

"""Check the shipped artifact or a collected console directory, without networking."""
import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT = HERE.parent / 'static' / 'consola_v2' / 'r1' / 'assets'
FILES = ('console.js','design.css','skin.css','icons.svg','jakarta.woff2','LICENCIAS.txt')

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('directory',type=Path,nargs='?',default=DEFAULT)
    args=parser.parse_args()
    expected=json.loads((HERE/'manifest.json').read_text('utf-8'))
    actual={name:hashlib.sha256((args.directory/name).read_bytes()).hexdigest() for name in FILES}
    if actual!=expected:
        raise SystemExit('Artefacto distinto del homologado')
    print('6/6 huellas SHA-256 verificadas')
if __name__=='__main__':main()

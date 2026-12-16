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
    parser.add_argument('--version',choices=('r1','r2','r3','r4','r5','r6','r7','r8','r9','r10','r11','r12','r13','r14'),default='r1')
    args=parser.parse_args()
    folder=DEFAULT.parent.parent / args.version / 'assets' if args.directory==DEFAULT else args.directory
    manifest='manifest.json' if args.version=='r1' else f'manifest-{args.version}.json'
    files=FILES if args.version=='r1' else (*FILES,'refinement.css')
    expected=json.loads((HERE/manifest).read_text('utf-8'))
    actual={name:hashlib.sha256((folder/name).read_bytes()).hexdigest() for name in files}
    if actual!=expected or (args.version in ('r5','r6','r7','r8','r9','r10','r11','r12','r13','r14') and set(actual)!={p.name for p in folder.iterdir()}):
        raise SystemExit('Artefacto distinto del homologado')
    print(f'{len(files)}/{len(files)} huellas SHA-256 verificadas')
if __name__=='__main__':main()

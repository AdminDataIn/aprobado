import { build } from 'vite';
import fs from 'node:fs';
import {createHash} from 'node:crypto';
import path from 'node:path';
import './resources.mjs';
const out=path.resolve('../static/consola_v2/r12/assets');
await build({configFile:false,base:'./',build:{outDir:out,emptyOutDir:false,target:'es2022',
  rollupOptions:{input:{console:'src/console.js',skin:'src/console.css',design:'src/design.css',refinement:'src/refinement.css'},
  output:{entryFileNames:'[name].js',assetFileNames:'[name][extname]'}}}});
for (const n of ['icons.svg','jakarta.woff2','LICENCIAS.txt'])fs.copyFileSync('dist/'+n,path.join(out,n));
const manifest=Object.fromEntries(fs.readdirSync(out).sort().map(n=>[n,createHash('sha256').update(fs.readFileSync(path.join(out,n))).digest('hex')]));
fs.writeFileSync('manifest-r12.json',JSON.stringify(manifest,null,2)+'\n');

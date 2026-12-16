import fs from 'node:fs';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {CircleCheck,CircleX,CalendarDays,Hash,History,ArrowLeft,Sheet,Search,Moon,Sun,UserRound,LogOut,X,Download,Eye,TriangleAlert,Info,PanelsTopLeft,Layers3,WalletCards,Landmark,Building2,ShieldCheck,Files,ChartNoAxesCombined,Settings,PanelLeft,ChevronRight,ExternalLink,FlaskConical,LockKeyhole,Menu} from 'lucide-react';
fs.mkdirSync('dist',{recursive:true});
const icons={approve:CircleCheck,deny:CircleX,calendar:CalendarDays,reference:Hash,history:History,back:ArrowLeft,sheet:Sheet,search:Search,moon:Moon,sun:Sun,user:UserRound,logout:LogOut,close:X,download:Download,eye:Eye,warning:TriangleAlert,info:Info,panels:PanelsTopLeft,layers:Layers3,wallet:WalletCards,bank:Landmark,building:Building2,shield:ShieldCheck,files:Files,chart:ChartNoAxesCombined,settings:Settings,sidebar:PanelLeft,chevron:ChevronRight,external:ExternalLink,flask:FlaskConical,lock:LockKeyhole,menu:Menu};
fs.writeFileSync('dist/icons.svg','<svg xmlns="http://www.w3.org/2000/svg">'+Object.entries(icons).map(([id,Icon])=>{
 const svg=renderToStaticMarkup(React.createElement(Icon));return '<symbol id="'+id+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">'+svg.slice(svg.indexOf('>')+1,svg.lastIndexOf('</svg>'))+'</symbol>';
}).join('')+'</svg>');
const lock=JSON.parse(fs.readFileSync('package-lock.json'));
const list=['Natural Earth 5.1.2 · Admin 1 · Colombia (simplified)\nPublic domain · https://www.naturalearthdata.com/about/terms-of-use/'];
for(const [where,p] of Object.entries(lock.packages)){
 if(!['chart.js','@kurkle/color','htmx.org','lucide-react','@fontsource-variable/plus-jakarta-sans'].some(name=>where==='node_modules/'+name))continue;
 const info=JSON.parse(fs.readFileSync(where+'/package.json'));
 const files=fs.readdirSync(where).filter(k=>/^licen[cs]e($|\.)|^copyright$/i.test(k));
 list.push([info.name,info.version,info.license,files.map(k=>fs.readFileSync(where+'/'+k,'utf8')).join('\n')].join('\n'));
}
fs.writeFileSync('dist/LICENCIAS.txt',list.join('\n\n').replace(/\r\n/g,'\n').replace(/[ \t]+$/gm,'').trimEnd()+'\n');
fs.copyFileSync('node_modules/@fontsource-variable/plus-jakarta-sans/files/plus-jakarta-sans-latin-wght-normal.woff2','dist/jakarta.woff2');

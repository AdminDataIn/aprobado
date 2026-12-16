// Natural Earth 5.1.2, Admin 1. Preprojected to the same 30 units per degree as the pins.
import boundaries from './colombia-ne.json';

export function paintMap(){
 const select=document.querySelector('[data-location]');
 if(!select || select.dataset.ready)return;
 select.dataset.ready='1';
 const points=JSON.parse(document.querySelector('#geo-points').textContent);
 const svg=document.querySelector('[data-territory]');
 const list=document.querySelector('[data-companies]');
 const rows=[...document.querySelectorAll('[data-location-row]')];
 const pins=new Map();
 const shape=(tag,attrs)=>{
   const node=document.createElementNS('http://www.w3.org/2000/svg',tag);
   for(const [name,val] of Object.entries(attrs))node.setAttribute(name,val);
   return node;
 };
 for(const d of boundaries)svg.append(shape('path',{d,'fill-rule':'evenodd'}));
 const ring=shape('circle',{'class':'selection-ring','aria-hidden':'true'});
 svg.append(ring);
 let zoom=0;
 function fit(){
   const factor=2**zoom, w=480/factor,h=565/factor;
   const pin=pins.get(select.selectedIndex);
   const x=Math.max(0,Math.min(480-w,(pin?.x??240)-w/2));
   const y=Math.max(0,Math.min(565-h,(pin?.y??282)-h/2));
   svg.setAttribute('viewBox',[x,y,w,h].join(' '));
   for(const p of pins.values())p.el.setAttribute('r',p.size/factor);
   ring.setAttribute('visibility',pin?'visible':'hidden');
   if(pin){
     ring.setAttribute('cx',pin.x);
     ring.setAttribute('cy',pin.y);
     ring.setAttribute('r',(pin.size+5)/factor);
   }
   for(const b of document.querySelectorAll('[data-zoom]'))b.disabled=zoom+Number(b.dataset.zoom)<0||zoom+Number(b.dataset.zoom)>5;
 }
 function show(i){
   const point=points[i];
   if(!point)return;
   select.selectedIndex=i;
   document.querySelector('[data-city]').textContent=point.municipio||'Sin municipio';
   document.querySelector('[data-count]').textContent=point.empresas+(point.empresas===1?' empresa':' empresas');
   list.replaceChildren();
   for(const name of point.nombres_empresas.length?point.nombres_empresas:['Sin empresas en esta selección']){
     const li=document.createElement('li');li.textContent=name;list.append(li);
   }
   list.scrollTop=0;
   for(const [index,p] of pins){
     p.el.classList.toggle('selected',index===i);
     p.el.setAttribute('aria-pressed',String(index===i));
   }
   for(const row of rows){
     const selected=Number(row.dataset.locationRow)===i+1;
     row.classList.toggle('current-city',selected);
     row.querySelector('button').setAttribute('aria-pressed',String(selected));
   }
   if(!pins.has(i))zoom=0;
   fit();
 }
 points.forEach((point,i)=>{
   if(!point.ubicacion_representable)return;
   const x=(Number(point.longitud)+82)*30,y=(14-point.latitud)*30;
   if(!Number.isFinite(x+y)||x<0||x>480||y<0||y>565)return;
   const label=select.options[i].text+' · '+point.empresas;
   const el=shape('circle',{cx:x,cy:y,tabindex:0,role:'button','aria-label':label});
   const title=shape('title',{});title.textContent=label;el.append(title);
   el.addEventListener('click',()=>show(i));
   el.addEventListener('keydown',e=>{
     if(['Enter',' '].includes(e.key)){e.preventDefault();show(i)}
   });
   svg.insertBefore(el,ring);
   pins.set(i,{el,x,y,size:Math.min(18,8+Math.sqrt(point.empresas)*2)});
 });
 for(const row of rows)row.addEventListener('click',()=>{
   show(Number(row.dataset.locationRow)-1);
   if(list.getBoundingClientRect().top<0)select.scrollIntoView({block:'center'});
 });
 for(const b of document.querySelectorAll('[data-zoom]'))b.addEventListener('click',()=>{
   zoom=Math.max(0,Math.min(5,zoom+Number(b.dataset.zoom)));fit();
 });
 select.addEventListener('change',()=>show(select.selectedIndex));
 show(rows.length?Number(rows[0].dataset.locationRow)-1:0);
}

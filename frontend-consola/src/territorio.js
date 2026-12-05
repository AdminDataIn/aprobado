let boundaries;
const ns='http://www.w3.org/2000/svg';
function el(tag,attrs){const node=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))node.setAttribute(k,v);return node}
const xy=([lon,lat])=>[(Number(lon)+82)*27,(14-Number(lat))*27];
export async function paintMap(){
 const box=document.querySelector('[data-country]');if(!box || box.dataset.ready)return;
 box.dataset.ready='1';
 const select=document.querySelector('[data-location]'),detail=document.querySelector('[data-companies]'),points=JSON.parse(document.querySelector('#geo-points').textContent);
 const circles=[];
 function activate(index){select.value=String(index);const p=points[index];detail.textContent=p?p.municipio+' · '+p.empresas+' empresas: '+p.nombres_empresas.join(', '):'Selecciona un municipio.';circles.forEach((c,i)=>c.classList.toggle('selected',i===Number(index)&&index!==''))}
 select.addEventListener('change',()=>activate(select.value));
 try{
   const u=new URL(box.dataset.country,location.origin);if(u.origin!==location.origin)throw Error();
   boundaries??=fetch(u).then(r=>{if(!r.ok)throw Error();return r.json()}).catch(e=>{boundaries=null;throw e});
   const geo=await boundaries;if(!box.isConnected)return;
   const svg=el('svg',{viewBox:'0 0 480 530',role:'group','aria-label':'Departamentos y municipios de Colombia'});
   for(const f of geo.features){const polys=f.geometry.type==='Polygon'?[f.geometry.coordinates]:f.geometry.coordinates;
     const d=polys.flatMap(poly=>poly.map(ring=>'M'+ring.map(pt=>xy(pt).map(v=>v.toFixed(1)).join(',')).join('L')+'Z')).join('');
     svg.append(el('path',{d,fill:'var(--region-fill,#d9e8e8)',stroke:'#7d969b','stroke-width':'.65','fill-rule':'evenodd'}));}
   points.forEach((p,i)=>{const [cx,cy]=xy([p.longitud,p.latitud]),c=el('circle',{cx,cy,r:4+Math.min(7,Math.sqrt(p.empresas)),tabindex:'0',role:'button','aria-label':p.municipio+' · '+p.empresas+' empresas'});c.addEventListener('click',()=>activate(i));c.addEventListener('keydown',e=>{if([' ','Enter'].includes(e.key)){e.preventDefault();activate(i)}});circles.push(c);svg.append(c)});
   box.replaceChildren(svg);
 }catch{box.textContent='Mapa no disponible. Consulta la tabla y el selector territorial.'}
}

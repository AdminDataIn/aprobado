import htmx from 'htmx.org';
import {Chart,BarController,BarElement,CategoryScale,LinearScale,Tooltip,DoughnutController,ArcElement,Legend} from 'chart.js';
import './shell';

Chart.register(BarController,BarElement,CategoryScale,LinearScale,Tooltip,DoughnutController,ArcElement,Legend);
Chart.defaults.plugins.legend.display=false;
const pesos=new Intl.NumberFormat('es-CO',{style:'currency',currency:'COP',currencyDisplay:'code'});
htmx.config.allowEval=false;
htmx.config.historyCacheSize=0;
htmx.config.selfRequestsOnly=true;
Chart.defaults.font.family='Jakarta, Segoe UI, sans-serif';
Chart.defaults.color='#475e6c';
Chart.defaults.borderColor='#e0e8ed';
const motion=()=>matchMedia('(prefers-reduced-motion: reduce)').matches?false:{duration:360};
let chart,trend;
const compact=document.querySelector('#compact');
function setCompact(on){
 document.body.classList.toggle('compact',on);compact?.setAttribute('aria-expanded',String(!on));
 if(on)document.querySelectorAll('.nav-group').forEach(d=>d.open=true);
}
compact?.addEventListener('click',()=>{const on=!document.body.classList.contains('compact');setCompact(on);sessionStorage.setItem('v2nav',on?'1':'0')});
setCompact(sessionStorage.getItem('v2nav')==='1');
function sync(){
  for(const badge of document.querySelectorAll('.badge,.tag21')){
    const state=badge.textContent.trim().toLowerCase();
    badge.dataset.tone=/^(activo|pagado|conciliado|aprobado)$/.test(state)?'ok':
      /anulad|rechaz|mora|no conciliado/.test(state)?'stop':/pendiente|parcial|revisión/.test(state)?'warn':'info';
  }
  chart?.destroy();trend?.destroy();
  Chart.defaults.color=document.body.classList.contains('dark-rail')?'#c3d9e5':'#365363';
  Chart.defaults.borderColor=document.body.classList.contains('dark-rail')?'#405763':'#d8e2e9';
  const view=document.querySelector('#view');
  if(!view){
    const heading=document.querySelector('#treasury h1');
    if(heading){document.title=heading.textContent+' · Aprobado';document.querySelector('#crumb').textContent=heading.textContent;}
    return;
  }
  const level=view.dataset.level;
  const selected=view.dataset.section || (['resumen','catalogo','cartera'].includes(level)?level:'empresas');
  for(const [name,link] of Object.entries({resumen:'home',empresas:'directory',catalogo:'catalog',cartera:'portfolio'})){
    const a=document.querySelector('[data-section="'+name+'"]');
    if(!a)continue;
    if(view.dataset[link])a.href=view.dataset[link];
    a.classList.toggle('selected',name===selected);
    if(name===selected)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');
  }
  const title=view.querySelector('h1').textContent;
  document.title=title+' · Aprobado';
  document.querySelector('#crumb').textContent=title;
  const flow=view.querySelector('#flow');
  if(flow){
    const {labels:months,values,partial=[]}=JSON.parse(view.querySelector('#flow-data').textContent);
    const formatter=new Intl.DateTimeFormat('es-CO',{month:'short',year:'2-digit',timeZone:'UTC'});
    const labels=months.map((m,i)=>formatter.format(new Date(m+'-01T12:00:00Z'))+(partial[i]?' *':''));
    trend=new Chart(flow,{type:'bar',data:{labels,datasets:[{label:'Aplicado · COP',data:values,backgroundColor:months.map((_,i)=>partial[i]?'#91b9bf':'#2f8290'),borderRadius:5,maxBarThickness:48}]},
      options:{responsive:true,maintainAspectRatio:false,animation:motion(),plugins:{tooltip:{callbacks:{label:i=>new Intl.NumberFormat('es-CO',{style:'currency',currency:'COP'}).format(i.raw)}}},
      scales:{y:{beginAtZero:true,title:{display:true,text:'Recaudo aplicado (COP)'},ticks:{maxTicksLimit:4,callback:v=>Intl.NumberFormat('es-CO',{notation:'compact'}).format(v)}},x:{grid:{display:false}}}}});
  }
  if(selected==='reportes'){
    const key=view.querySelector('.r-tabs [aria-current]')?.pathname.split('/').filter(Boolean).pop();
    document.querySelectorAll('[data-report]').forEach(a=>{a.classList.toggle('selected',a.dataset.report===key);if(a.dataset.report===key)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current')});
  }
  const canvas=view.querySelector('#composition');
  if(!canvas)return;
  const {labels,values,unit,partes}=JSON.parse(view.querySelector('#composition-data').textContent);
  if(partes===true){
    chart=new Chart(canvas,{type:'doughnut',data:{labels,datasets:[{data:values.map(Number),
      backgroundColor:['#145da8','#398580','#ac8b2d','#7389a2'],borderWidth:1}]},
      options:{responsive:true,maintainAspectRatio:false,animation:motion(),cutout:'62%',
        plugins:{legend:{display:true,position:'bottom',labels:{boxWidth:10}},tooltip:{callbacks:{
          label:i=>i.label+': '+pesos.format(i.raw)}}}}});
    return;
  }
  chart=new Chart(canvas,{type:'bar',data:{labels,datasets:[{data:values.map(v=>v===null?null:Number(v)),
    backgroundColor:['#145da8','#398580','#ac8b2d','#7389a2'],maxBarThickness:18,borderRadius:5}]},
    options:{indexAxis:'y',animation:motion(),responsive:true,maintainAspectRatio:false,
    plugins:{tooltip:{callbacks:{label:x=>unit?Intl.NumberFormat('es-CO').format(x.raw)+' '+unit:new Intl.NumberFormat('es-CO',{style:'currency',currency:'COP'}).format(x.raw)}}},
    scales:{x:{beginAtZero:true,ticks:{maxTicksLimit:5,callback:v=>Intl.NumberFormat('es-CO',{notation:'compact'}).format(v)}},
            y:{grid:{display:false}}}}});
}
const activeReads=new Set();
document.addEventListener('htmx:beforeRequest',e=>{
 if(e.detail.requestConfig?.verb?.toLowerCase()!=='get')return;
 activeReads.add(e.detail.xhr);document.querySelector('main')?.setAttribute('aria-busy','true');
});
document.addEventListener('htmx:afterRequest',e=>{
 activeReads.delete(e.detail.xhr);
 if(!activeReads.size)document.querySelector('main')?.removeAttribute('aria-busy');
});
document.addEventListener('pointerover',e=>{const d=e.target.closest('.kpi .method');if(d&&e.pointerType==='mouse')d.open=true});
document.addEventListener('pointerout',e=>{const d=e.target.closest('.kpi .method');if(d&&!d.contains(e.relatedTarget)&&!d.contains(document.activeElement))d.open=false});
document.addEventListener('keydown',e=>{if(e.key==='Escape')document.querySelectorAll('.method[open]').forEach(d=>d.open=false)});
function failed(){const box=document.querySelector('.network-error');if(box)box.hidden=false;}
document.body.addEventListener('htmx:afterSwap',()=>{sync();document.querySelector('main').focus()});
document.body.addEventListener('htmx:beforeSwap',e=>{
  if([400,422].includes(e.detail.xhr.status)){e.detail.shouldSwap=true;e.detail.isError=false;}
});
for(const event of ['htmx:sendError','htmx:responseError','htmx:timeout'])document.body.addEventListener(event,failed);
document.addEventListener('submit',event=>{
  const form=event.target;
  if(form.method.toLowerCase()!=='post'||!form.closest('#principal'))return;
  if(form.getAttribute('aria-busy')==='true'){event.preventDefault();return}
  form.setAttribute('aria-busy','true');
});
window.addEventListener('pageshow',()=>document.querySelectorAll('#principal form[aria-busy]').forEach(f=>f.removeAttribute('aria-busy')));
document.addEventListener('click',async e=>{
 const button=e.target.closest('[data-preview]');if(!button)return;
 const dlg=document.getElementById('doc-review'),href=new URL(button.dataset.preview,location.origin);
 if(!dlg||href.origin!==location.origin||dlg.open)return;
 const status=dlg.querySelector('[role=status]'),view=dlg.querySelector('.doc-view'),ctrl=new AbortController();
 dlg.addEventListener('close',()=>{ctrl.abort();view.replaceChildren();button.focus()},{once:true});
 dlg.showModal();status.textContent='Consultando documento…';
 try{
  const res=await fetch(href,{method:'HEAD',cache:'no-store',redirect:'error',signal:ctrl.signal});
  const mime=res.headers.get('Content-Type')?.split(';')[0];
  if(!res.ok||!res.headers.get('Cache-Control')?.includes('no-store')||!['application/pdf','image/jpeg','image/png','image/webp'].includes(mime))throw Error();
  if(mime==='application/pdf'){
   const a=document.createElement('a');a.href=href.href;a.target='_blank';a.rel='noopener noreferrer';
   a.className='btn';a.textContent='Abrir PDF privado';view.replaceChildren(a);
   status.textContent='PDF protegido. Ábrelo en el visor del navegador o utiliza la descarga.';return;
  }
  const el=document.createElement('img');
  el.title=el.alt='Comprobante privado';el.referrerPolicy='no-referrer';el.src=href.href;view.replaceChildren(el);status.textContent='';
 }catch{if(!ctrl.signal.aborted)status.textContent='Vista previa no disponible. Utiliza la descarga autorizada.'}
});
const pending=new WeakMap();
document.addEventListener('input',async e=>{
 const input=e.target,box=input.closest('.object-search');if(!box||input.type!=='search')return;
 const id=box.querySelector('[type=hidden]'),list=box.querySelector('.matches'),note=box.querySelector('small'),form=input.form;
 id.value='';pending.get(input)?.abort();list.hidden=true;list.replaceChildren();note.textContent='';
 input.setCustomValidity(input.value?'Elige una coincidencia.':'');
 if(box.contains(form.elements.empresa)){const other=form.elements.credito?.closest('.object-search');if(other){other.querySelector('input[type=search]').value='';other.querySelector('input[type=search]').setCustomValidity('');form.elements.credito.value='';}}
 if(!input.value.trim())return;
 const ctrl=new AbortController();pending.set(input,ctrl);
 const url=new URL(box.dataset.search,location.origin);url.search=new URLSearchParams({q:input.value,producto:form.elements.producto.value,empresa:form.elements.empresa.value});
 try{const res=await fetch(url,{signal:ctrl.signal});if(!res.ok)throw Error();const d=await res.json();if(ctrl.signal.aborted)return;
 for(const [pk,name] of d.items){const b=document.createElement('button');b.type='button';b.textContent=name+' · #'+pk;b.onclick=()=>{id.value=pk;input.value=b.textContent;input.setCustomValidity('');list.hidden=true;note.textContent='';input.focus()};list.append(b)}
 list.hidden=!d.items.length;note.textContent=d.more?'Más coincidencias; afina la búsqueda.':d.items.length?'Elige una coincidencia.':'Sin coincidencias.';
 }catch(err){if(err.name!=='AbortError')note.textContent='Consulta no disponible. Vuelve a buscar.';}
});
document.addEventListener('change',e=>{if(e.target.matches('.r-filter [name=producto]'))for(const box of e.target.form.querySelectorAll('.object-search')){const input=box.querySelector('input[type=search]');pending.get(input)?.abort();input.value='';input.setCustomValidity('');box.querySelector('[type=hidden]').value='';box.querySelector('.matches').hidden=true;box.querySelector('small').textContent='';}});
const theme=document.querySelector('#rail-theme');
function themeRail(dark){document.body.classList.toggle('dark-rail',dark);theme?.setAttribute('aria-pressed',String(dark))}
themeRail(sessionStorage.getItem('rail-dark')==='1');sync();theme?.addEventListener('click',()=>{const dark=!document.body.classList.contains('dark-rail');themeRail(dark);sync();sessionStorage.setItem('rail-dark',dark?'1':'0')});
document.addEventListener('click',e=>{if(e.target.closest('[data-open-basis]'))document.getElementById('basis')?.showModal()});
document.addEventListener('keydown',e=>{if(e.key==='Escape'){const box=e.target.closest('.object-search');if(box){box.querySelector('.matches').hidden=true;box.querySelector('input[type=search]').focus()}}});

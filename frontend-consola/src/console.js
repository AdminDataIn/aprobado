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
let chart,trend;
const compact=document.querySelector('#compact');
function setCompact(on){
 document.body.classList.toggle('compact',on);compact?.setAttribute('aria-expanded',String(!on));
 if(on)document.querySelectorAll('.nav-group').forEach(d=>d.open=true);
}
compact?.addEventListener('click',()=>{const on=!document.body.classList.contains('compact');setCompact(on);sessionStorage.setItem('v2nav',on?'1':'0')});
setCompact(sessionStorage.getItem('v2nav')==='1');
function sync(){
  chart?.destroy();trend?.destroy();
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
    a.href=view.dataset[link];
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
      options:{responsive:true,maintainAspectRatio:false,animation:false,plugins:{tooltip:{callbacks:{label:i=>new Intl.NumberFormat('es-CO',{style:'currency',currency:'COP'}).format(i.raw)}}},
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
      options:{responsive:true,maintainAspectRatio:false,animation:false,cutout:'62%',
        plugins:{legend:{display:true,position:'bottom',labels:{boxWidth:10}},tooltip:{callbacks:{
          label:i=>i.label+': '+pesos.format(i.raw)}}}}});
    return;
  }
  chart=new Chart(canvas,{type:'bar',data:{labels,datasets:[{data:values.map(v=>v===null?null:Number(v)),
    backgroundColor:['#145da8','#398580','#ac8b2d','#7389a2'],maxBarThickness:18,borderRadius:5}]},
    options:{indexAxis:'y',animation:false,responsive:true,maintainAspectRatio:false,
    plugins:{tooltip:{callbacks:{label:x=>unit?Intl.NumberFormat('es-CO').format(x.raw)+' '+unit:new Intl.NumberFormat('es-CO',{style:'currency',currency:'COP'}).format(x.raw)}}},
    scales:{x:{beginAtZero:true,ticks:{maxTicksLimit:5,callback:v=>Intl.NumberFormat('es-CO',{notation:'compact'}).format(v)}},
            y:{grid:{display:false}}}}});
}
function failed(){const box=document.querySelector('.network-error');if(box)box.hidden=false;}
document.body.addEventListener('htmx:afterSwap',()=>{sync();document.querySelector('main').focus()});
document.body.addEventListener('htmx:beforeSwap',e=>{
  if([400,422].includes(e.detail.xhr.status)){e.detail.shouldSwap=true;e.detail.isError=false;}
});
for(const event of ['htmx:sendError','htmx:responseError','htmx:timeout'])document.body.addEventListener(event,failed);
sync();
document.addEventListener('submit',event=>{
  const form=event.target;
  if(!form.closest('#treasury')||form.method.toLowerCase()!=='post')return;
  if(form.getAttribute('aria-busy')==='true'){event.preventDefault();return}
  form.setAttribute('aria-busy','true');
});
window.addEventListener('pageshow',()=>document.querySelectorAll('#treasury form[aria-busy]').forEach(f=>f.removeAttribute('aria-busy')));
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
themeRail(sessionStorage.getItem('rail-dark')==='1');theme?.addEventListener('click',()=>{const dark=!document.body.classList.contains('dark-rail');themeRail(dark);sessionStorage.setItem('rail-dark',dark?'1':'0')});
document.addEventListener('click',e=>{if(e.target.closest('[data-open-basis]'))document.getElementById('basis')?.showModal()});
document.addEventListener('keydown',e=>{if(e.key==='Escape'){const box=e.target.closest('.object-search');if(box){box.querySelector('.matches').hidden=true;box.querySelector('input[type=search]').focus()}}});

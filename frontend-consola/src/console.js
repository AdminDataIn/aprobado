import htmx from 'htmx.org';
import './wait.js';
import {Chart,Filler,LineController,LineElement,PointElement,BarController,BarElement,CategoryScale,LinearScale,Tooltip,DoughnutController,ArcElement,Legend} from 'chart.js';
import './shell';
import {paintMap} from './territorio';

Chart.register(Filler,LineController,LineElement,PointElement,BarController,BarElement,CategoryScale,LinearScale,Tooltip,DoughnutController,ArcElement,Legend);
Chart.defaults.plugins.legend.display=false;
const pesos=new Intl.NumberFormat('es-CO',{style:'currency',currency:'COP',currencyDisplay:'code'});
htmx.config.allowEval=false;
htmx.config.historyCacheSize=0;
// Financial pages are deliberately not cached. Restore the whole authenticated shell on Back.
htmx.config.refreshOnHistoryMiss=true;
htmx.config.selfRequestsOnly=true;
Chart.defaults.font.family='Jakarta, Segoe UI, sans-serif';
Chart.defaults.color='#475e6c';
Chart.defaults.borderColor='#e0e8ed';
let update=false;
const motion=()=>matchMedia('(prefers-reduced-motion: reduce)').matches?false:{duration:update?520:1020};
let chart,trend,periodKey,frame;
const palette=['#1365ef','#009b85','#f59a16','#914be5'];
const payload=id=>JSON.parse(document.getElementById(id)?.textContent || '{}');
function schedule(){cancelAnimationFrame(frame);frame=requestAnimationFrame(()=>sync());}
const monthFormat=['long','short'].map(month=>new Intl.DateTimeFormat('es-CO',{month,timeZone:'UTC'}));
function monthName(key,short=false){
 if(!/^\d{4}-(0[1-9]|1[0-2])$/.test(key))return key;
 const label=monthFormat[Number(short)].format(new Date(key+'-01T00:00:00Z'));
 return label[0].toUpperCase()+label.slice(1)+' '+key.slice(0,4);
}
function fitCategories(canvas,labels){
 const lines=Math.max(1,...labels.map(x=>wrapLabel(x).length));
 canvas.parentElement.style.minHeight=(44+labels.length*Math.max(42,18*lines+12))+'px';
}
function wrapLabel(value){
 const lines=[''];for(const word of String(value).split(/\s+/)){const i=lines.length-1;if(lines[i]&&lines[i].length+word.length>22)lines.push(word);else lines[i]+=(lines[i]?' ':'')+word}
 return lines;
}
document.addEventListener('click',event=>{
 const trigger=event.target.closest('[data-series-open]'),delta=event.target.closest('#series-values [data-delta]');
 if(!trigger&&!delta)return;
 const dialog=document.querySelector('#series-values');
 if(!dialog)return;
 const rows=Array.from(dialog.querySelectorAll('tbody tr')),count=Math.ceil(rows.length/10);
 const page=trigger?0:Math.max(0,Math.min(count-1,Number(dialog.dataset.page)+Number(delta.dataset.delta)));
 rows.forEach((row,i)=>row.hidden=Math.floor(i/10)!==page);
 dialog.dataset.page=page;
 dialog.querySelector('[role=status]').textContent='Página '+(page+1)+' de '+count;
 dialog.querySelector('[data-delta="-1"]').disabled=page===0;dialog.querySelector('[data-delta="1"]').disabled=page>=count-1;
 if(trigger){dialog.addEventListener('close',()=>trigger.focus(),{once:true});dialog.showModal()}
});
function chooseMonth(value){const select=document.getElementById('collection-period');if(select&&[...select.options].some(o=>o.value===value)){select.value=value;schedule()}}
document.addEventListener('change',e=>{if(['collection-period','company-mode'].includes(e.target.id))schedule()});
const compact=document.querySelector('#compact');
function setCompact(on){
 document.body.classList.toggle('compact',on);compact?.setAttribute('aria-expanded',String(!on));
 if(on)document.querySelectorAll('.nav-group').forEach(d=>d.open=true);
}
compact?.addEventListener('click',()=>{const on=!document.body.classList.contains('compact');setCompact(on);sessionStorage.setItem('v2nav',on?'1':'0')});
setCompact(sessionStorage.getItem('v2nav')==='1');
function sync(force=false){
  paintMap();
  for(const badge of document.querySelectorAll('.badge,.tag21')){
    const state=badge.textContent.trim().toLowerCase();
    badge.dataset.tone=/^(activo|pagado|conciliado|aprobado)$/.test(state)?'ok':
      /anulad|rechaz|mora|no conciliado/.test(state)?'stop':/pendiente|parcial|revisión/.test(state)?'warn':'info';
  }
  if(force){chart?.destroy();trend?.destroy()}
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
  const selectedSeries=view.querySelector('.series-picker [aria-current]');
  const seriesField=view.querySelector('.filters [name=grafica]');
  if(selectedSeries && seriesField)seriesField.value=new URL(selectedSeries.href).searchParams.get('grafica')||'flujos';
  const flow=view.querySelector('#flow');
  if(flow && trend?.canvas!==flow){
    const series=JSON.parse(view.querySelector('#flow-data').textContent);
    const {values,unit,name,secondary=[]}=series,labels=series.labels.map((v,i)=>monthName(v)+(series.partial?.[i]?' *':''));
    const fmt=(v,u)=>u==='COP'?pesos.format(v):new Intl.NumberFormat('es-CO').format(v)+' '+u;
    const datasets=[{label:name+' · '+unit,data:values,backgroundColor:'#237e87',borderRadius:5,maxBarThickness:44}];
    const scales={y:{beginAtZero:true,title:{display:true,text:unit},ticks:{maxTicksLimit:5,callback:v=>Intl.NumberFormat('es-CO',{notation:'compact'}).format(v)}},x:{grid:{display:false}}};
    const stacked=series.key==='flujos', months=payload('collection-months');
    if(['flujos','colocacion','solicitudes'].includes(series.key)){
      scales.x.ticks={callback:function(i){return monthName(series.labels[i],true)+(series.partial?.[i]?' *':'')}};
    }
    if(stacked){datasets.splice(0,datasets.length,...payload('composition-data').labels.map((label,i)=>({label,data:series.labels.map(m=>months[m]?.values[i]??null),backgroundColor:palette[i],borderWidth:0.5,borderColor:Chart.defaults.borderColor,maxBarThickness:48})));scales.x.stacked=scales.y.stacked=true;}
    if(secondary.length){datasets.push({type:'line',label:'Créditos',data:secondary,yAxisID:'count',order:-1,borderColor:'#c27b22',pointRadius:3,spanGaps:false});
      scales.count={position:'right',beginAtZero:true,title:{display:true,text:'Créditos'},ticks:{precision:0},grid:{drawOnChartArea:false}};}
    const horizontal=['empresas','estados'].includes(series.key);
    if(horizontal){fitCategories(flow,labels);scales.x=scales.y;scales.y={grid:{display:false},ticks:{autoSkip:false,callback:function(i){return wrapLabel(this.getLabelForValue(i))}}};flow.parentElement.classList.add('ranking-chart')}
    const area=series.key==='solicitudes';
    if(area)Object.assign(datasets[0],{fill:'origin',borderColor:'#087e75',backgroundColor:'rgba(8,126,117,.20)',pointRadius:4,spanGaps:false,tension:0});
    trend=new Chart(flow,{type:area?'line':'bar',data:{labels,datasets},options:{indexAxis:horizontal?'y':'x',responsive:true,maintainAspectRatio:false,animation:motion(),scales,interaction:{mode:"index",intersect:false},onClick:(_,items)=>{const index=items[0]?.index;if(index==null)return;if(stacked)chooseMonth(series.labels[index]);else if(series.links?.[index])location.assign(series.links[index])},
      plugins:{legend:{display:stacked||!!secondary.length,labels:{usePointStyle:true,pointStyle:'circle',padding:16,font:{size:13,weight:650}}},tooltip:{callbacks:{label:i=>i.dataset.label+': '+fmt(i.raw,i.dataset.yAxisID==='count'?'créditos':unit),footer:items=>{const m=stacked&&months[series.labels[items[0]?.dataIndex]];return !m?'':m.partes?'Total aplicado: '+pesos.format(m.total):'Diferencia de conciliación: '+(m.residual==null?'Sin dato':pesos.format(m.residual))}}}}}});
  }
  if(selected==='reportes'){
    const key=view.dataset.reportSection;
    document.querySelectorAll('[data-report]').forEach(a=>{a.classList.toggle('selected',a.dataset.report===key);if(a.dataset.report===key)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current')});
  }
  const canvas=view.querySelector('#composition');
  if(!canvas)return;
  const period=document.getElementById('collection-period')?.value||'';
  const share=document.querySelector('#company-mode')?.value==='share', key=period+'|'+share;
  if(chart?.canvas===canvas && periodKey===key)return;
  chart?.destroy();periodKey=key;
  const raw=payload('composition-data'), base=share?raw.participacion:raw, {labels,unit}=base;
  const {values,partes,total,residual}=period?payload('collection-months')[period]:base;
  const note=document.getElementById('collection-note'), breakdown=document.getElementById('collection-breakdown');
  if(note){note.textContent=(period?document.querySelector('#collection-period option:checked').textContent:'Acumulado filtrado')+' · Aplicado: '+(total==null?'Sin dato':pesos.format(total))+(partes?'':' · Sin composición porcentual acreditada. Diferencia: '+(residual==null?'Sin dato':pesos.format(residual)));}
  if(breakdown){breakdown.replaceChildren();labels.forEach((label,i)=>{const dt=document.createElement('dt'),dd=document.createElement('dd');dt.textContent=label;dt.style.borderColor=palette[i];dd.textContent=values[i]==null?'Sin dato':pesos.format(values[i])+(partes?' · '+Intl.NumberFormat('es-CO',{style:'percent',maximumFractionDigits:1}).format(Number(values[i])/Number(total)):'');breakdown.append(dt,dd)});}
  const colors=share?[...palette,'#38647e','#ab4971','#617a33','#196976','#796a57']:palette;
  const legend=document.getElementById('company-legend');
  if(legend){
    legend.replaceChildren();legend.hidden=!share;
    if(share)labels.forEach((name,i)=>{const term=document.createElement('dt'),amount=document.createElement('dd');term.textContent=name;term.style.borderInlineStartColor=colors[i];amount.textContent=pesos.format(values[i]);const pct=document.createElement('small');pct.textContent=Intl.NumberFormat('es-CO',{style:'percent',maximumFractionDigits:1}).format(Number(values[i])/Number(total));amount.append(pct);legend.append(term,amount)});
    canvas.setAttribute('aria-label',share?'Participación sobre saldo informado, valores en la leyenda':'Mayores saldos informados por empresa');
  }
  canvas.parentElement.style.minHeight='';
  if(partes===true){
    const center={id:'central',afterDraw(c){const arc=c.getDatasetMeta(0).data[0];if(!arc||total==null)return;
      const g=c.ctx;g.save();g.fillStyle=Chart.defaults.color;g.font='bold 13px Jakarta, sans-serif';g.textAlign='center';g.textBaseline='middle';if(share){g.font='12px Jakarta, sans-serif';g.fillText('Saldo informado',arc.x,arc.y-22);g.font='bold 20px Jakarta, sans-serif'}g.fillText(pesos.format(total),arc.x,arc.y,arc.innerRadius*1.75);g.restore()}};
    chart=new Chart(canvas,{type:'doughnut',plugins:[center],data:{labels,datasets:[{data:values.map(Number),
      backgroundColor:colors,borderWidth:1}]},
      options:{responsive:true,maintainAspectRatio:false,animation:motion(),cutout:'62%',
        plugins:{legend:{display:!breakdown&&!legend,position:'bottom',labels:{usePointStyle:true,pointStyle:'circle',boxWidth:10}},tooltip:{callbacks:{
          label:i=>i.label+': '+pesos.format(i.raw)}}}}});
    return;
  }
  if(canvas.dataset.series==='flujos'){
    // Keep every observed month. Only thin the labels, never the underlying series.
    canvas.parentElement.classList.add('monthly-chart');
    chart=new Chart(canvas,{type:'bar',
      data:{labels:labels.map(key=>monthName(key,true)),datasets:[{
        label:'Recaudo aplicado',data:values.map(v=>v===null?null:Number(v)),
        backgroundColor:'#0b9994',hoverBackgroundColor:'#1872d9',borderRadius:4,maxBarThickness:36
      }]},
      options:{animation:motion(),responsive:true,maintainAspectRatio:false,
        interaction:{intersect:false,mode:'index'},
        plugins:{tooltip:{callbacks:{title:items=>monthName(labels[items[0].dataIndex]),
          label:item=>pesos.format(item.raw)}}},
        scales:{x:{grid:{display:false},ticks:{autoSkip:true,maxRotation:0,autoSkipPadding:22,maxTicksLimit:12}},
          y:{beginAtZero:true,title:{display:true,text:'COP'},ticks:{maxTicksLimit:6,
            callback:v=>Intl.NumberFormat('es-CO',{notation:'compact'}).format(v)}}}
      }});
    return;
  }
  fitCategories(canvas,labels);
  chart=new Chart(canvas,{type:'bar',data:{labels,datasets:[{data:values.map(v=>v===null?null:Number(v)),
    backgroundColor:palette,maxBarThickness:18,borderRadius:5}]},
    options:{indexAxis:'y',animation:motion(),responsive:true,maintainAspectRatio:false,
    plugins:{tooltip:{callbacks:{label:x=>unit?Intl.NumberFormat('es-CO').format(x.raw)+' '+unit:new Intl.NumberFormat('es-CO',{style:'currency',currency:'COP'}).format(x.raw)}}},
    scales:{x:{beginAtZero:true,ticks:{maxTicksLimit:5,callback:v=>Intl.NumberFormat('es-CO',{notation:'compact'}).format(v)}},
            y:{grid:{display:false},ticks:{autoSkip:false,callback:function(i){return wrapLabel(this.getLabelForValue(i))}}}}}});
}
document.addEventListener('htmx:beforeCleanupElement',e=>{
 for(const c of [chart,trend])if(c?.canvas && e.detail.elt.contains(c.canvas))c.destroy();
});
document.addEventListener('click',event=>{
 const trigger=event.target.closest('[data-reason]');
 if(!trigger)return;
 const modal=document.getElementById(trigger.dataset.reason);
 modal.addEventListener('close',()=>trigger.focus(),{once:true});
 modal.showModal();
});
document.addEventListener('pointerover',e=>{const d=e.target.closest('.kpi .method');if(d&&e.pointerType==='mouse')d.open=true});
document.addEventListener('pointerout',e=>{const d=e.target.closest('.kpi .method');if(d&&!d.contains(e.relatedTarget)&&!d.contains(document.activeElement))d.open=false});
document.addEventListener('keydown',e=>{if(e.key==='Escape')document.querySelectorAll('.method[open]').forEach(d=>d.open=false)});
function failed(){const box=document.querySelector('.network-error');if(box)box.hidden=false;}
document.body.addEventListener('htmx:afterSettle',()=>{update=true;schedule()});
window.addEventListener('pageshow',schedule);
document.body.addEventListener('htmx:beforeSwap',e=>{
  if(e.detail.target?.id!=='series-panel' && [400,422].includes(e.detail.xhr.status)){e.detail.shouldSwap=true;e.detail.isError=false;}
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
 const button=e.target.closest('[data-preview]');
 const dlg=document.getElementById('doc-review');
 if(!button||!dlg||dlg.open)return;
 const href=new URL(button.dataset.preview,location.origin);
 if(href.origin!==location.origin||href.protocol!==location.protocol)return;
 const status=dlg.querySelector('[role=status]'),view=dlg.querySelector('.doc-view');
 const downloadURL=new URL(button.dataset.download||href.href,location.origin);
 if(downloadURL.origin!==location.origin||downloadURL.protocol!==location.protocol)return;
 const ctrl=new AbortController(),{signal}=ctrl;
 let fileURL;
 function cleanup(){
  ctrl.abort();
  view.replaceChildren();
  view.removeAttribute('aria-busy');
  if(fileURL)URL.revokeObjectURL(fileURL);
 }
 dlg.addEventListener('close',()=>{cleanup();button.focus()},{signal});
 dlg.addEventListener('htmx:beforeCleanupElement',cleanup,{signal});
 window.addEventListener('pagehide',()=>{dlg.close();cleanup()},{signal});
 function actions(label){
  const row=document.createElement('div');
  row.className='refactions';
  if(label){
   const open=document.createElement('a');
   open.href=href.href;open.target='_blank';open.rel='noopener noreferrer';
   open.className='btn';open.textContent=label;row.append(open);
  }
  const download=document.createElement('a');
  download.href=downloadURL.href;download.download='';download.textContent='Descargar';
  download.className='r-download';row.append(download);
  return row;
 }
 dlg.showModal();
 status.textContent='Consultando documento…';
 view.setAttribute('aria-busy','true');
 try{
  // Un solo GET: la imagen se decodifica desde la misma respuesta que se valida.
  const res=await fetch(href,{mode:'same-origin',cache:'no-store',redirect:'manual',signal});
  if(signal.aborted)return;
  const mime=res.headers.get('Content-Type')?.split(';')[0].trim().toLowerCase();
  if(res.type==='opaqueredirect'||res.redirected||res.status===401||res.status===403||mime==='text/html'&&res.ok){
   status.textContent='No se pudo verificar el acceso. Revisa tu sesión y tus permisos.';return;
  }
  if(res.status===404){status.textContent='Documento no encontrado o sin acceso.';return}
  const cache=res.headers.get('Cache-Control')?.toLowerCase().split(',').map(s=>s.trim());
  const disposition=res.headers.get('Content-Disposition')?.split(';')[0].trim().toLowerCase();
  if(res.status!==200||!cache?.includes('private')||!cache.includes('no-store')||
     !['inline','attachment'].includes(disposition))throw Error();
  if(disposition==='attachment'||!['application/pdf','image/jpeg','image/png','image/webp'].includes(mime)){
   status.textContent='El archivo no admite vista previa o está dañado.';
   view.replaceChildren(actions());return;
  }
  if(mime==='application/pdf'){
   const pdf=await res.blob();
   const header=await pdf.slice(0,5).text();
   if(signal.aborted)return;
   if(header!=='%PDF-')throw Error();
   if(button.dataset.download){
     if(!navigator.pdfViewerEnabled){
       status.textContent='Este navegador no permite previsualizar el PDF. Puedes descargarlo.';
       view.replaceChildren(actions());return;
     }
     const frame=document.createElement('iframe');
     frame.title='Comprobante privado BRE-B';
     fileURL=URL.createObjectURL(pdf);
     frame.src=fileURL+'#view=Fit';
     view.replaceChildren(frame,actions());
     status.textContent='Comprobante PDF';
     return;
   }
   status.textContent='PDF privado disponible en una pestaña nueva.';
   view.replaceChildren(actions('Abrir PDF privado'));return;
  }
  const image=await res.blob();
  if(signal.aborted)return;
  const el=document.createElement('img');
  el.alt='Comprobante privado';
  fileURL=URL.createObjectURL(image);
  el.src=fileURL;
  await el.decode();
  if(signal.aborted)return;
  view.replaceChildren(el,actions(button.dataset.download?'':'Abrir imagen original'));
  status.textContent='Imagen cargada.';
 }catch{
  if(!signal.aborted)status.textContent='No se pudo cargar el documento. Intenta de nuevo.';
 }finally{
  if(!signal.aborted)view.removeAttribute('aria-busy');
 }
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
themeRail(sessionStorage.getItem('rail-dark')==='1');sync();theme?.addEventListener('click',()=>{const dark=!document.body.classList.contains('dark-rail');themeRail(dark);sync(true);sessionStorage.setItem('rail-dark',dark?'1':'0')});
document.addEventListener('click',e=>{if(e.target.closest('[data-open-basis]'))document.getElementById('basis')?.showModal()});
document.addEventListener('keydown',e=>{if(e.key==='Escape'){const box=e.target.closest('.object-search');if(box){box.querySelector('.matches').hidden=true;box.querySelector('input[type=search]').focus()}}});
const tip=document.createElement('div');
tip.id='indicator-help';tip.className='floating-help';tip.hidden=true;tip.setAttribute('role','tooltip');document.body.append(tip);
let owner;
function closeHelp(){owner?.removeAttribute('aria-describedby');owner=null;tip.hidden=true}
function reveal(el){closeHelp();owner=el;el.setAttribute('aria-describedby',tip.id);tip.textContent=el.dataset.help;tip.hidden=false;
 const rect=el.getBoundingClientRect(),box=tip.getBoundingClientRect();
 tip.style.left=Math.max(8,Math.min(innerWidth-box.width-8,rect.left))+'px';
 tip.style.top=Math.max(8,rect.bottom+box.height+8<innerHeight?rect.bottom+6:rect.top-box.height-6)+'px';}
for(const evt of ['focusin','click','pointerover'])document.addEventListener(evt,e=>{
 const el=e.target.closest('[data-help]');if(el)reveal(el);else if(evt!=='pointerover')closeHelp();
});
document.addEventListener('pointerout',e=>{if(owner && owner.contains(e.target)&&!owner.contains(e.relatedTarget)&&document.activeElement!==owner)closeHelp()});
document.addEventListener('focusout',e=>{if(owner===e.target)closeHelp()});
document.addEventListener('keydown',e=>{if(e.key==='Escape')closeHelp()});
window.addEventListener('resize',closeHelp);document.addEventListener('scroll',closeHelp,true);
document.addEventListener('htmx:beforeSwap',closeHelp);
function initReviewControls(){
 const dialog=document.querySelector('[data-account-dialog]');
 if(dialog && !dialog.open && !dialog.dataset.seen){
   dialog.dataset.seen='1';dialog.showModal();
   dialog.addEventListener('close',()=>{
     const url=new URL(location.href);url.searchParams.delete('cuenta');history.replaceState(history.state,'',url);
     document.querySelector('[data-account="'+CSS.escape(dialog.dataset.accountDialog)+'"]')?.focus();
   },{once:true});
 }
 for(const grid of document.querySelectorAll('[data-distribution]:not([data-ready])')){
   grid.dataset.ready='1';let page=0;const rows=Array.from(grid.querySelectorAll('[data-allocation]'));
   const box=row=>row.querySelector('[data-select-alloc]'),amt=row=>row.querySelector('input[type=number]');
   const form=grid.closest('form'), master=grid.querySelector('[data-page-select]');
   function summary(){
     if(!form?.querySelector('[data-proposed]'))return;
     const chosen=rows.filter(row=>box(row).checked),received=form.elements.recibido;
     const valid=input=>input.value!=='' && input.validity.valid;
     form.querySelector('[data-received]').textContent=valid(received)?pesos.format(received.valueAsNumber):'Sin importe válido';
     // This is only the sum of entered amounts, never a settlement or an available balance.
     form.querySelector('[data-proposed]').textContent=!chosen.length?'Sin selección':chosen.every(r=>valid(amt(r)))?
       pesos.format(chosen.reduce((sum,r)=>sum+Math.round(amt(r).valueAsNumber*100),0)/100):'Revisar importes';
     const prior=(form.elements.previo?.value?1:0)+form.querySelectorAll('[name=adicionales]:checked').length;
     const label=form.querySelector('[data-prior-count]');if(label)label.textContent=prior+' seleccionados';
     form.querySelector('[data-prior]').textContent=prior?'Por verificar en revisión':'Sin pagos vinculados';
   }
   form?.addEventListener('input',summary);form?.addEventListener('change',summary);
   function render(){
     const term=grid.querySelector('[data-filter-alloc]').value.trim().toLocaleLowerCase();
     const matches=rows.filter(row=>row.textContent.toLocaleLowerCase().includes(term));
     const pages=Math.max(1,Math.ceil(matches.length/10));page=Math.max(0,Math.min(pages-1,page));
     const visible=new Set(matches.slice(page*10,page*10+10));
     rows.forEach(row=>{row.hidden=!visible.has(row);amt(row).disabled=!box(row).checked});
     if(master){const n=[...visible].filter(r=>box(r).checked).length;master.disabled=!visible.size;master.checked=!!n&&n===visible.size;master.indeterminate=n>0&&n<visible.size}summary();
     grid.querySelector('output').textContent=rows.filter(row=>box(row).checked).length+' cuotas seleccionadas';
     grid.querySelector('[data-page-label]').textContent=matches.length?'Página '+(page+1)+' de '+pages:'Sin coincidencias';
     for(const b of grid.querySelectorAll('[data-page]'))b.disabled=Number(b.dataset.page)<0?page===0:page===pages-1;
   }
   function select(row,on){box(row).checked=on;const field=amt(row);if(on&&!field.value&&field.max)field.value=field.max}
   grid.addEventListener('change',e=>{if(e.target===master){rows.filter(r=>!r.hidden).forEach(r=>select(r,master.checked));render()}else if(e.target.matches('[data-select-alloc]')){select(e.target.closest('tr'),e.target.checked);render()}});
   grid.addEventListener('click',e=>{
     const b=e.target.closest('button');if(!b)return;
     if(b.dataset.page)page+=Number(b.dataset.page);
     else if(b.matches('[data-visible],[data-clear-visible]'))rows.filter(row=>!row.hidden).forEach(row=>select(row,b.hasAttribute('data-visible')));
     render();
   });
   grid.querySelector('[data-filter-alloc]').addEventListener('input',()=>{page=0;render()});render();
 }
}
initReviewControls();window.addEventListener('pageshow',initReviewControls);document.body.addEventListener('htmx:afterSettle',initReviewControls);

const clean=value=>value.normalize('NFD').replace(/\p{M}/gu,'').trim().toLowerCase();
// The obligations backend accepts a company name, never a free-text fragment.
function checkCompany(input){
 const q=clean(input.value);
 if(!q){input.value='';input.setCustomValidity('');return}
 const choices=Array.from(input.list.options,o=>o.value);
 const exact=choices.find(v=>v===input.value);
 const matches=choices.filter(v=>clean(v).includes(q));
 const name=exact||(matches.length===1?matches[0]:null);
 input.setCustomValidity(q&&!name?'Selecciona una empresa de la lista o borra el texto para ver todas.':'');
 if(name)input.value=name;
}
document.addEventListener('input',e=>{
 if(e.target.matches('[data-company-choice]'))e.target.setCustomValidity('');
});
document.addEventListener('submit',e=>{
 const input=e.target.querySelector('[data-company-choice]');
 if(!input)return;
 checkCompany(input);
 if(!input.reportValidity())e.preventDefault();
},true);

const payment=document.querySelector('#exec-payment');
if(payment){
  const accounts=JSON.parse(document.querySelector('#exec-summaries').textContent);
  const select=payment.querySelector('[name=asesor]');
  const amount=payment.querySelector('[name=monto]');
  const due=payment.querySelector('.exec-due');
  const format=new Intl.NumberFormat('es-CO',{minimumFractionDigits:2,maximumFractionDigits:2});
  function showAccount(fill){
    const account=accounts.find(a=>String(a.id)===select.value);
    due.hidden=!account;
    if(fill)amount.value=account?format.format(account.comision_pendiente):'';
    if(!account)return;
    const values=[account.comision_generada,account.comision_pagada,account.comision_pendiente];
    due.querySelectorAll('dd').forEach((dd,i)=>dd.textContent='$ '+format.format(values[i]));
  }
  const form=select.form;
  form.addEventListener('submit',event=>{
    const button=form.querySelector('[type=submit]');
    if(button.disabled)event.preventDefault();
    if(!event.defaultPrevented)button.disabled=true;
  });
  window.addEventListener('pageshow',()=>{form.querySelector('[type=submit]').disabled=false});
  select.addEventListener('change',()=>showAccount(true));
  document.querySelector('[data-pay-open]').addEventListener('click',()=>payment.showModal());
  showAccount(!payment.hasAttribute('data-invalid')&&!amount.value);
  if(payment.hasAttribute('data-invalid'))payment.showModal();
}

const firms=document.querySelector('#linked-firms');
if(firms){
  const search=firms.querySelector('input');
  const list=firms.querySelector('ul');
  const count=firms.querySelector('[role=status]');
  const empty=firms.querySelector('p');
  function filterFirms(){
    const query=clean(search.value);
    let shown=0;
    for(const row of list.children){
      row.hidden=!clean(row.textContent).includes(query);
      if(!row.hidden)shown++;
    }
    count.textContent=shown+' de '+list.children.length;
    empty.hidden=shown!==0;
    list.hidden=shown===0;
    list.scrollTop=0;
  }
  search.addEventListener('input',filterFirms);
  for(const button of document.querySelectorAll('.exec-firms')){
    button.addEventListener('click',()=>{
      firms.querySelector('#firm-owner').textContent=button.dataset.executive;
      list.replaceChildren(button.nextElementSibling.content.cloneNode(true));
      search.value='';
      filterFirms();
      firms.showModal();
    });
  }
}

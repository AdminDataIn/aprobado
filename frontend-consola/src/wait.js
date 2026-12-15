import animation from '../../static/animations/loading.json';

// Read the four original layers, without evaluating embedded After Effects expressions.
const panel=document.getElementById('console-wait');
const busy=new Set();
const navigation=Symbol('navigation');
const reduced=matchMedia('(prefers-reduced-motion: reduce)');
const dots=animation.layers.map(layer=>{
 const [ellipse,stroke,fill,transform]=layer.shapes[0].it;
 const frames=layer.ks.p.k;
 const dot=document.createElement('i');
 dot.style.backgroundColor='rgb('+fill.c.k.slice(0,3).map(c=>Math.round(c*255)).join(',')+')';
 dot.style.width=(ellipse.s.k[0]+stroke.w.k)*.2+'px';
 dot.style.left=(frames[0].s[0]+transform.p.k[0]-100)*.2+'px';
 panel.firstElementChild.append(dot);
 const keys=frames.map(({t,s,i,o})=>({offset:t/animation.op,
   transform:'translateY('+((s[1]-frames[0].s[1])*.2)+'px)',
   easing:i?'cubic-bezier('+[o.x,o.y,i.x,i.y].join(',')+')':'linear'}));
 return dot.animate([{transform:'none',offset:0},...keys,{transform:'none',offset:1}],
   {duration:1000*animation.op/animation.fr,iterations:Infinity});
});
function update(){
 const active=busy.size>0;
 panel.hidden=!active;
 for(const dot of dots)active&&!reduced.matches?dot.play():dot.cancel();
 const main=document.querySelector('main');
 if(active)main?.setAttribute('aria-busy','true');
 else main?.removeAttribute('aria-busy');
}
reduced.addEventListener('change',update);
function finish(id){if(busy.delete(id))update()}
document.addEventListener('htmx:beforeSend',({detail:{xhr}})=>{
 busy.add(xhr);update();
 xhr.addEventListener('loadend',()=>finish(xhr),{once:true});
});
for(const event of ['afterRequest','sendError','sendAbort','timeout','responseError'])
 document.addEventListener('htmx:'+event,e=>finish(e.detail.xhr));
// Navigation API excludes downloads, hash changes and HTMX history updates.
const nav=window.navigation;
if(nav){
 nav.addEventListener('navigate',e=>{
   if(e.downloadRequest!=null||e.hashChange||e.destination.sameDocument||new URL(e.destination.url).searchParams.get("exportar")==="xlsx")return;
   busy.add(e.signal);update();
   e.signal.addEventListener('abort',()=>finish(e.signal),{once:true});
 });
}else{
 document.addEventListener('click',e=>{
   const a=e.target.closest('a[href]');
   if(!a||e.defaultPrevented||e.ctrlKey||e.metaKey||e.shiftKey||a.target||a.hasAttribute('download')||a.closest('[hx-get]')||a.origin!==location.origin||a.hash||new URL(a.href).searchParams.has('exportar'))return;
   busy.add(navigation);update();
 });
}
window.addEventListener('pageshow',e=>{
 if(e.persisted)busy.clear();
 finish(navigation);update();
});
if(document.readyState!=='complete'){
 busy.add(navigation);
 window.addEventListener('load',()=>finish(navigation),{once:true});
}
update();

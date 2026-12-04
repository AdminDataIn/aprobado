const button=document.querySelector<HTMLButtonElement>('#drawer')!, veil=document.querySelector<HTMLElement>('#veil')!;
function toggle(open:boolean){
 document.body.classList.toggle('open',open);button.setAttribute('aria-expanded',String(open));veil.hidden=!open;
 document.querySelector<HTMLElement>('#canvas')!.inert=open;
 if(open)document.querySelector<HTMLAnchorElement>('#rail nav a')?.focus();else button.focus();
}
button.onclick=()=>toggle(!document.body.classList.contains('open'));
veil.onclick=()=>toggle(false);
document.querySelector<HTMLButtonElement>('#close-nav')!.onclick=()=>toggle(false);
window.matchMedia('(min-width:851px)').addEventListener('change',e=>{if(e.matches&&document.body.classList.contains('open'))toggle(false)});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&document.body.classList.contains('open'))toggle(false)});
document.querySelector('#rail')?.addEventListener('click',e=>{if((e.target as Element).closest('a')&&document.body.classList.contains('open'))toggle(false)});
export function breadcrumb(title:string,empresa=false){
 document.querySelector('#crumb')!.textContent=title;
 document.querySelectorAll<HTMLAnchorElement>('nav [data-nav]').forEach(a=>{
 const active=a.dataset.nav===(empresa?'Empresas':'Resumen');
 a.classList.toggle('selected',active);if(active)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');
 });
}

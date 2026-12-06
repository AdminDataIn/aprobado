export function paintMap(){
 const select=document.querySelector('[data-location]');
 if(!select || select.dataset.ready)return;
 select.dataset.ready='1';
 const detail=document.querySelector('[data-companies]');
 const points=JSON.parse(document.querySelector('#geo-points').textContent);
 select.addEventListener('change',()=>{
   const point=select.value!=='' && points[Number(select.value)];
   detail.textContent=point?point.municipio+' · '+point.empresas+' empresas: '+point.nombres_empresas.join(', '):'Selecciona un municipio.';
 });
}

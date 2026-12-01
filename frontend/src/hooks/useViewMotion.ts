import {useEffect,useRef} from 'react';

/** Animate content without remounting editors, delaying actions or moving focus. */
export function useViewMotion(viewKey:string,ready=true){
 const ref=useRef<HTMLElement>(null);
 useEffect(()=>{
  const node=ref.current;
  if(!node||!ready||typeof node.animate!=='function')return;
  const preference=matchMedia('(prefers-reduced-motion: reduce)');
  let animation:Animation|undefined;
  const stop=()=>animation?.cancel();
  const reduced=()=>preference.matches||document.documentElement.dataset.reduced==='true';
  if(!reduced())animation=node.animate([
   {opacity:.65,transform:'translateY(6px)'},
   {opacity:1,transform:'translateY(0)'},
  ],{duration:220,easing:'cubic-bezier(.2,.7,.2,1)'});
  const observer=new MutationObserver(()=>{if(reduced())stop()});
  observer.observe(document.documentElement,{attributes:true,attributeFilter:['data-reduced']});
  preference.addEventListener('change',stop);
  return()=>{stop();observer.disconnect();preference.removeEventListener('change',stop)};
 },[viewKey,ready]);
 return ref;
}

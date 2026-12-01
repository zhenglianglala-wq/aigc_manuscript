import {createContext,useContext,useEffect,useRef,useState} from 'react';
import type {ReactNode} from 'react';
import {api} from '../api/client';
import type {WorkspacePreferences} from '../domain/preferences';
const defaults:WorkspacePreferences={theme:'light',reduce_motion:false,solid_material:false,photo_style:'写实摄影',photo_aspect_ratio:'1:1',photo_direction:'faithful',video_performance_mode:'standard'};
type Value={preferences:WorkspacePreferences;loading:boolean;loaded:boolean;saving:boolean;error:string;reload:()=>void;savePreferences:(patch:Partial<WorkspacePreferences>)=>Promise<boolean>};
const Context=createContext<Value|null>(null);
export function WorkspacePreferencesProvider({children}:{children:ReactNode}){
 const [preferences,setPreferences]=useState(defaults),[loading,setLoading]=useState(true),[loaded,setLoaded]=useState(false),[saving,setSaving]=useState(false),[error,setError]=useState('');
 const queue=useRef(Promise.resolve());const readEpoch=useRef(0);const pending=useRef(0);
 async function reload(){const epoch=++readEpoch.current;setLoading(true);try{await queue.current;const value=await api<WorkspacePreferences>('/preferences');if(epoch===readEpoch.current){setPreferences(value);setLoaded(true);setError('')}}catch(e){if(epoch===readEpoch.current)setError(e instanceof Error?e.message:'偏好读取失败')}finally{if(epoch===readEpoch.current)setLoading(false)}}
 useEffect(()=>{void reload()},[]);
 useEffect(()=>{const root=document.documentElement;root.dataset.theme=preferences.theme;root.dataset.reduced=String(preferences.reduce_motion);root.dataset.solid=String(preferences.solid_material);localStorage.setItem('studio:theme',preferences.theme);localStorage.setItem('studio:reduced',String(preferences.reduce_motion));localStorage.setItem('studio:solid',String(preferences.solid_material))},[preferences]);
 const savePreferences=(patch:Partial<WorkspacePreferences>):Promise<boolean>=>{
  pending.current++;setSaving(true);
  const result=queue.current.then(async()=>{try{setPreferences(await api<WorkspacePreferences>('/preferences','PATCH',patch));setError('');return true}catch(e){setError(e instanceof Error?e.message:'偏好保存失败');return false}finally{pending.current--;setSaving(pending.current>0)}});
  queue.current=result.then(()=>undefined);return result;
 };
 return <Context.Provider value={{preferences,loading,loaded,saving,error,reload:()=>void reload(),savePreferences}}>{children}</Context.Provider>;
}
export function useWorkspacePreferences(){const value=useContext(Context);if(!value)throw new Error('Missing workspace preferences provider');return value}

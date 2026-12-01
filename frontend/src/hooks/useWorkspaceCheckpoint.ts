import {useEffect,useRef,useState} from 'react';
import {api} from '../api/client';
import type {WorkspaceState} from '../domain/preferences';
const queues:Record<'video'|'photo',Promise<void>>={video:Promise.resolve(),photo:Promise.resolve()};
export async function readWorkspaceState(product:'video'|'photo'){await queues[product];return api<WorkspaceState>(`/workspace-state/${product}`)}
/** Serialize checkpoints so a slow older request cannot replace the latest selection. */
export function useWorkspaceCheckpoint(product:'video'|'photo',state:WorkspaceState,enabled:boolean){
 const [error,setError]=useState('');const alive=useRef(true);const last=useRef('');
 useEffect(()=>{alive.current=true;return()=>{alive.current=false}},[]);
 const serialized=JSON.stringify(state);
 useEffect(()=>{
  if(!enabled||last.current===serialized)return;
  last.current=serialized;const snapshot=JSON.parse(serialized) as WorkspaceState;
  queues[product]=queues[product].then(async()=>{try{await api(`/workspace-state/${product}`,'PATCH',snapshot);if(alive.current)setError('')}catch(e){last.current='';if(alive.current)setError(e instanceof Error?e.message:'工作位置保存失败')}});
 },[serialized,enabled,product]);
 return error;
}

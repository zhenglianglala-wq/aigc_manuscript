import {useEffect,useState} from 'react';
import {api} from '../../api/client';
type Status={status:string;provider:string;model:string;available:boolean;confirmed_episodes:number;indexed:number;pending:number;error?:string;cache_bytes:number;resource:string;paid:boolean};
export default function SemanticSettings(){
 const [status,setStatus]=useState<Status|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
 async function read(signal?:AbortSignal){try{setStatus(await api<Status>('/memories/semantic/status','GET',undefined,signal))}catch(e){if(!signal?.aborted)setError(e instanceof Error?e.message:'语义检索状态不可用')}}
 useEffect(()=>{const c=new AbortController();void read(c.signal);return()=>c.abort()},[]);
 async function index(){setBusy(true);setError('');try{await api('/memories/semantic/reindex','POST');await read()}catch(e){setError(e instanceof Error?e.message:'索引更新失败')}finally{setBusy(false)}}
 return <section className="card"><h2>创作事件语义检索</h2><p className="muted">使用本地中文嵌入模型按语义召回最多5条已确认事件。原文更新后旧向量立即失效，后续重建；不会调用收费 API。</p>{error&&<p role="alert">{error}</p>}{status&&<><p>模型：{status.model}</p><p>状态：{status.status==='ready'?'已就绪':status.status==='disabled'?'已明确停用':'待加载'} · 已索引 {status.indexed}/{status.confirmed_episodes} 条{status.pending?`，待更新 ${status.pending} 条`:''}</p>{status.error&&<p role="alert">{status.error}</p>}<p className="muted">首次使用会下载免费模型到本地缓存，缓存上限500 MiB；后续查询复用模型和有界查询缓存。</p></>}<div className="actions"><button disabled={busy||status?.status==='disabled'} onClick={()=>void index()}>{busy?'正在更新本地索引…':'更新语义索引'}</button><button disabled={busy} onClick={()=>void read()}>刷新状态</button></div></section>;
}

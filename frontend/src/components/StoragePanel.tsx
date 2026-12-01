import {useEffect,useState} from 'react';
import {api} from '../api/client';

type Storage={backend?:string;total_bytes:number;managed_bytes:number;limit_bytes:number;database:{allocated_bytes:number;reusable_bytes:number;limit_bytes:number};policy:{context_days:number;full_contexts:number;backup_count:number;backup_days:number};counts:Record<string,number>};
const size=(n:number)=>`${(n/1024/1024).toFixed(1)} MiB`;
export function StoragePanel(){
 const [stats,setStats]=useState<Storage|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
 async function refresh(signal?:AbortSignal){try{setStats(await api<Storage>('/storage','GET',undefined,signal));setError('')}catch(e){if(!signal?.aborted)setError(e instanceof Error?e.message:'无法读取存储状态')}}
 useEffect(()=>{const ctrl=new AbortController();void refresh(ctrl.signal);return()=>ctrl.abort()},[]);
 async function clean(){setBusy(true);setError('');setNotice('');try{await api('/storage/maintenance?reclaim=true','POST');await refresh();setNotice('已清理过期快照和备份。执行中任务结束后可再次回收空间。')}catch(e){setError(e instanceof Error?e.message:'清理失败')}finally{setBusy(false)}}
 return <section className="card" aria-label="存储管理"><h2>存储管理</h2>{stats?.backend&&<p>数据库：{stats.backend==='postgresql'?'PostgreSQL + pgvector':'SQLite（明确的离线兼容模式）'}</p>}{error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}{stats&&<><p>持久数据 {size(stats.managed_bytes)} / {size(stats.limit_bytes)}</p><meter min={0} max={stats.limit_bytes} value={Math.min(stats.managed_bytes,stats.limit_bytes)} aria-label="本地存储用量"/><p>目录实际占用 {size(stats.total_bytes)}（含临时日志）。数据库 {size(stats.database.allocated_bytes)} / {size(stats.database.limit_bytes)}，可回收 {size(stats.database.reusable_bytes)}。</p><p className="muted">完整上下文最多保留 {stats.policy.context_days} 天、每项目最近 {stats.policy.full_contexts} 份。更早的正文会清理，来源关系继续保留。备份最多 {stats.policy.backup_count} 份、{stats.policy.backup_days} 天。</p><p className="muted">原始对话、正式版本和图片由你管理；容量不足时会停止新增任务。自动维护每15分钟执行。</p></>}<div className="actions"><button disabled={busy} onClick={()=>void clean()}>{busy?'正在清理…':'清理并回收空间'}</button><button disabled={busy} onClick={()=>void refresh()}>刷新用量</button></div></section>;
}

import {Tag} from './UI';
export function WorkStatus({runs,pending,onRuns,onHistory}:{runs:{id:string;status:string}[];pending:number;onRuns:()=>void;onHistory:()=>void}){
 const active=runs.filter(r=>['queued','running','validating'].includes(r.status)).length;
 const interrupted=runs.filter(r=>r.status==='interrupted').length;
 const failed=runs.filter(r=>r.status==='failed').length;
 return <section className="work-status" aria-label="工作状态"><div><span className="work-status-label">工作状态</span><Tag tone={active?'':pending||interrupted?'warning':'success'}>{active?`${active} 项执行中`:pending?'等待处理候选':'空闲'}</Tag><span className="work-status-detail">{pending} 项候选 · {interrupted} 项中断 · {failed} 项失败</span></div><div className="actions"><button onClick={onRuns}>运行记录</button><button onClick={onHistory}>历史记录</button></div>{interrupted>0&&<p>重启前未完成的任务已保留为中断状态，需要手动重试。</p>}</section>;
}

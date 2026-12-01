import type {Approval,Model} from './types';
export function usableApprovals(approvals:Approval[],projectId:string,model:Model){
 return approvals.filter(a=>a.project_id===projectId&&a.status==='active'&&a.calls_used<a.max_calls&&(a.budget===null||a.spent+(a.reserved??0)<a.budget)&&((model.input_price_per_million!==null&&model.output_price_per_million!==null)||a.accept_unknown_cost)&&Date.parse(a.expires_at)>Date.now()&&(!a.model_binding||Object.entries(a.model_binding).every(([key,value])=>model[key as keyof Model]===value)));
}

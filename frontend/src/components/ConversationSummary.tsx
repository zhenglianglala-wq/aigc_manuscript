import {useEffect,useState} from 'react';
import {api} from '../api/client';

type Summary={version:number;method:'incremental-extractive';text:string;source_message_ids:string[];updated_source_ids:string[];updated_at:string};
export default function ConversationSummary({conversationId,refreshKey}:{conversationId:string|null;refreshKey?:string|number}){
 const [summary,setSummary]=useState<Summary|null>(null),[error,setError]=useState(''),[loading,setLoading]=useState(false);
 useEffect(()=>{
  setSummary(null);setError('');if(!conversationId){setLoading(false);return}
  const controller=new AbortController();setLoading(true);
  api<Summary>(`/conversations/${conversationId}/summary`,'GET',undefined,controller.signal).then(value=>{if(!controller.signal.aborted)setSummary(value)}).catch(e=>{if(!controller.signal.aborted)setError(e instanceof Error?e.message:'摘要暂不可用。')}).finally(()=>{if(!controller.signal.aborted)setLoading(false)});
  return ()=>controller.abort();
 },[conversationId,refreshKey]);
 if(!conversationId)return null;
 return <details className="card conversation-summary"><summary>会话摘要{summary?` · 版本 ${summary.version}`:''}{loading?' · 正在同步':''}</summary><p className="photo-small-info">编辑或删除原文后，仅更新相关片段，不产生额外模型调用。</p>{error&&<p role="alert" className="notice">摘要同步失败：{error}</p>}{summary&&<><p role="status" className="muted">已按来源更新 · {summary.source_message_ids.length} 条来源{summary.updated_source_ids.length?` · 本次涉及 ${summary.updated_source_ids.length} 条`:''}</p>{summary.text?<p style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{summary.text}</p>:<p className="muted">还没有可摘要的消息。</p>}</>}</details>;
}

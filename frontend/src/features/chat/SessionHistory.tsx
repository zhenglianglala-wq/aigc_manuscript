import {useRef,useState} from 'react';
import {Field,Tag} from '../../components/UI';
import './session-history.css';

type ContextPolicy='isolated'|'project_memory';
type Session={id:string;title:string;created_at:string;updated_at?:string;context_policy?:ContextPolicy;message_count?:number;last_message_at?:string|null;active_run_count?:number};
type SessionEdit={title:string;policy:ContextPolicy;baseTitle:string;basePolicy:ContextPolicy};
type SessionHistoryProps={conversations:Session[];selectedId:string|null;busy:boolean;onSelect:(id:string|null)=>void;onCreate:(title:string,policy:ContextPolicy)=>Promise<boolean>;onUpdate:(id:string,changes:{title?:string;context_policy?:ContextPolicy})=>Promise<boolean>};
const savedPolicy=(session:Session):ContextPolicy=>session.context_policy??'isolated';
const activityTime=(session:Session)=>session.last_message_at||session.updated_at||session.created_at;
function timeLabel(value:string){const date=new Date(value);return Number.isNaN(date.getTime())?'时间未提供':date.toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'});}
const policyLabel=(policy:ContextPolicy)=>policy==='isolated'?'独立会话':'共享已确认记忆';
function PolicyChoice({label,value,disabled,onChange}:{label:string;value:ContextPolicy;disabled:boolean;onChange:(value:ContextPolicy)=>void}){
 return <Field label={label} hint={value==='isolated'?'使用本会话历史和当前项目内容，不自动带入其他会话或长期记忆。':'允许使用本项目可访问的已确认记忆，其他会话原文不会自动并入。'}><select value={value} disabled={disabled} onChange={e=>onChange(e.target.value as ContextPolicy)}><option value="isolated">独立会话（默认）</option><option value="project_memory">共享已确认记忆</option></select></Field>;
}
export function SessionHistory({conversations,selectedId,busy,onSelect,onCreate,onUpdate}:SessionHistoryProps){
 const [creating,setCreating]=useState(false),[title,setTitle]=useState(''),[policy,setPolicy]=useState<ContextPolicy>('isolated');
 const [edits,setEdits]=useState<Record<string,SessionEdit>>({}),[submitting,setSubmitting]=useState(false),[feedback,setFeedback]=useState<{text:string;error:boolean}|null>(null);
 const inFlight=useRef(false),previousSelection=useRef<string|null>(selectedId);
 const disabled=busy||submitting;
 const selected=conversations.find(session=>session.id===selectedId)??null;
 const edit=selected?(edits[selected.id]??{title:selected.title,policy:savedPolicy(selected),baseTitle:selected.title,basePolicy:savedPolicy(selected)}):null;
 const dirty=!!selected&&!!edit&&(edit.title!==selected.title||edit.policy!==savedPolicy(selected));
 const incomingChanged=!!selected&&!!edit&&(selected.title!==edit.baseTitle||savedPolicy(selected)!==edit.basePolicy)&&dirty;
 const ordered=conversations.slice().sort((a,b)=>(Date.parse(activityTime(b))||0)-(Date.parse(activityTime(a))||0));
 const changeEdit=(changes:Partial<Pick<SessionEdit,'title'|'policy'>>)=>{
  if(!selected||!edit)return;const id=selected.id;
  setFeedback(null);setEdits(current=>{const next={...edit,...changes};const result={...current};if(next.title===selected.title&&next.policy===savedPolicy(selected))delete result[id];else result[id]=next;return result});
 };
 const discardEdit=()=>{if(!selected)return;setEdits(current=>{const next={...current};delete next[selected.id];return next});setFeedback(null)};
 async function create(){
  if(inFlight.current||disabled||!title.trim())return;inFlight.current=true;setSubmitting(true);setFeedback(null);
  try{if(await onCreate(title.trim(),policy)){setFeedback({text:`已创建会话「${title.trim()}」。`,error:false});setTitle('');setPolicy('isolated');setCreating(false);}else setFeedback({text:'创建未完成，名称与选项已保留。',error:true});}
  catch(error){setFeedback({text:error instanceof Error?error.message:'创建失败，输入已保留。',error:true});}
  finally{inFlight.current=false;setSubmitting(false);}
 }
 async function save(){
  if(!selected||!edit||!dirty||!edit.title.trim()||inFlight.current||disabled)return;const id=selected.id,submitted={...edit};inFlight.current=true;setSubmitting(true);setFeedback(null);
  try{if(await onUpdate(id,{title:submitted.title.trim(),context_policy:submitted.policy})){setEdits(current=>{const next={...current};if(next[id]?.title===submitted.title&&next[id]?.policy===submitted.policy)delete next[id];return next});setFeedback({text:'会话设置已保存，之后的调用使用此选项。',error:false});}else setFeedback({text:'保存未完成，当前编辑已保留。',error:true});}
  catch(error){setFeedback({text:error instanceof Error?error.message:'保存失败，当前编辑已保留。',error:true});}
  finally{inFlight.current=false;setSubmitting(false);}
 }
 return <details className="session-manager"><summary>会话与记录 <span>{selected?.title??'新讨论 · 自动保存'}</span></summary><section className="session-history" aria-label="项目会话历史"><div className="session-history__heading"><div><h2>会话历史</h2><p>按话题保留讨论与上下文。</p></div><button type="button" disabled={disabled} onClick={()=>{previousSelection.current=selectedId;setCreating(true);setFeedback(null);onSelect(null)}}>新建会话</button></div>
  <nav className="session-history__list" aria-label="会话历史">{ordered.map(session=><button type="button" key={session.id} aria-label={`打开会话：${session.title}`} aria-current={selectedId===session.id?'true':undefined} disabled={disabled} onClick={()=>{setCreating(false);setFeedback(null);onSelect(session.id)}}><span className="session-history__row-title">{session.title}</span><span className="session-history__row-meta"><span>{policyLabel(savedPolicy(session))}{typeof session.message_count==='number'?` · ${session.message_count} 条消息`:''}</span><time dateTime={activityTime(session)}>{timeLabel(activityTime(session))}</time></span>{typeof session.active_run_count==='number'&&session.active_run_count>0&&<span className="session-history__running">{session.active_run_count} 个任务进行中</span>}</button>)}</nav>
  {!conversations.length&&<p className="session-history__empty">直接发送即可开始，系统会自动建立会话。需要分开讨论时，再新建命名会话。</p>}
  {creating&&!selected&&<form className="session-history__editor" onSubmit={e=>{e.preventDefault();void create()}}><h3>命名新会话</h3><Field label="新会话名称"><input required minLength={1} maxLength={200} value={title} disabled={disabled} onChange={e=>{setTitle(e.target.value);setFeedback(null)}} placeholder="例如：开场的情绪与镜头"/></Field><PolicyChoice label="新会话上下文" value={policy} disabled={disabled} onChange={setPolicy}/><div className="session-history__actions"><button type="submit" className="primary" disabled={disabled||!title.trim()}>{submitting?'正在保存…':'创建命名会话'}</button><button type="button" disabled={disabled} onClick={()=>{setCreating(false);const previous=previousSelection.current;if(previous&&conversations.some(session=>session.id===previous))onSelect(previous)}}>取消新建</button></div></form>}
  {selected&&edit&&<details className="session-options"><summary>重命名与记忆范围</summary><form className="session-history__editor" onSubmit={e=>{e.preventDefault();void save()}}><div className="session-history__editor-title"><h3>当前会话设置</h3>{dirty&&<Tag>未保存</Tag>}</div><Field label="当前会话名称"><input required minLength={1} maxLength={200} value={edit.title} disabled={disabled} onChange={e=>changeEdit({title:e.target.value})}/></Field><PolicyChoice label="当前会话上下文" value={edit.policy} disabled={disabled} onChange={value=>changeEdit({policy:value})}/>{incomingChanged&&<p className="session-history__notice">已保存的会话设置有更新，你的编辑已保留。保存会采用当前表单。</p>}<p className="session-history__help">更改只影响之后的上下文组装，不改写旧消息或已保存任务。创建和保存会话不会调用模型。</p><div className="session-history__actions"><button className="primary" type="submit" disabled={disabled||!dirty||!edit.title.trim()}>保存会话设置</button>{dirty&&<button type="button" disabled={disabled} onClick={discardEdit}>恢复已保存会话设置</button>}</div></form></details>}
  {feedback&&<p className={`session-history__feedback ${feedback.error?'is-error':''}`} role={feedback.error?'alert':'status'}>{feedback.text}</p>}
 </section></details>;
}
export default SessionHistory;

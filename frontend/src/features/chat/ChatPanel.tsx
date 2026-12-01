import {useState} from 'react';
import type {Message,Reference} from '../../domain/types';
import {Field} from '../../components/UI';
import ConversationSummary from '../../components/ConversationSummary';
type EditMessage=(id:string,content:string,version:number)=>Promise<boolean>;
export function ChatPanel({projectId,conversationId,messages,reference,onClearReference,busy,onSend,onDelete,onRemember,onEdit}:{projectId:string;conversationId:string|null;messages:Message[];reference:Reference|null;onClearReference:()=>void;busy:boolean;onSend:(content:string,intent:string)=>Promise<boolean>;onDelete:(id:string)=>void;onRemember:(m:Message)=>void;onEdit?:EditMessage}){
 const key=`studio:chat:${projectId}:${conversationId??'new'}`;const [text,setText]=useState(()=>localStorage.getItem(key)||'');const [intent,setIntent]=useState('chat');
 const summaryKey=messages.map(m=>`${m.id}:${m.version??1}:${m.content.length}`).join('|');
 return <section className="chat-panel"><div className="section-heading"><h2>讨论与修改</h2></div><p className="muted">输入想法即可开始，无需先命名会话。剧本修改会先生成候选，应用后才生效。</p><ConversationSummary conversationId={conversationId} refreshKey={summaryKey}/><div className="chat-messages" aria-label="对话记录">{!messages.length&&<p className="chat-welcome">例如：“开场更紧凑一点”或“这个动作怎么写成 Prompt？”</p>}{messages.map(m=><ChatMessage key={m.id} message={m} busy={busy} onEdit={onEdit} onDelete={onDelete} onRemember={onRemember}/>)}</div><form onSubmit={async e=>{e.preventDefault();if(await onSend(text,intent)){setText('');localStorage.removeItem(key)}}}>{reference&&<div className="reference-chip">引用 {reference.type==='beat'?'第 '+(Number(reference.id)+1)+' 秒':reference.type==='shot'?'当前分镜':'当前版本'}<button type="button" aria-label="移除引用" onClick={onClearReference}>×</button></div>}<Field label="你的想法"><textarea disabled={busy} required rows={4} maxLength={6000} value={text} placeholder="把结尾留白，让人物用动作表达情绪。" onChange={e=>{setText(e.target.value);localStorage.setItem(key,e.target.value)}}/></Field><details className="chat-options"><summary>高级：讨论或生成修改候选</summary><Field label="对话方式"><select disabled={busy} value={intent} onChange={e=>setIntent(e.target.value)}><option value="chat">讨论与解释</option><option value="rewrite">提出修改候选</option></select></Field></details><button type="submit" className="primary" disabled={busy||!text.trim()}>{busy?'正在回复…':'发送'}</button></form></section>;
}
function ChatMessage({message:m,busy,onEdit,onDelete,onRemember}:{message:Message;busy:boolean;onEdit?:EditMessage;onDelete:(id:string)=>void;onRemember:(m:Message)=>void}){
 const [editing,setEditing]=useState(false),[draft,setDraft]=useState(''),[baseVersion,setBaseVersion]=useState(1),[saving,setSaving]=useState(false),[error,setError]=useState('');
 const changed=(m.version??1)!==baseVersion;
 async function save(){
  if(!onEdit||saving||busy||!draft.trim())return;setSaving(true);setError('');
  try{if(await onEdit(m.id,draft,baseVersion)){setEditing(false);setDraft('')}else setError('保存失败，草稿已保留。请根据错误提示重试。')}
  catch(e){setError(e instanceof Error?e.message:'保存失败，草稿已保留。')}
  finally{setSaving(false)}
 }
 return <article className={`message ${m.role}`} id={`message-${m.id}`}><div className="message-meta"><strong>{m.role==='user'?'你':m.role==='assistant'?'编剧 Agent':'工具'}</strong><time>{new Date(m.created_at).toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit'})}</time></div>
 {editing?<div><Field label="编辑消息原文"><textarea rows={4} maxLength={6000} value={draft} disabled={saving} onChange={e=>setDraft(e.target.value)}/></Field><p className="photo-small-info">保存会更新相关摘要并使依赖旧原文的候选失效。</p>{changed&&<p className="notice">原文已在其他位置修改。当前草稿保留；可复制后取消编辑，再基于最新版本修改。</p>}{error&&<p role="alert" className="notice">{error}</p>}<div className="actions"><button disabled={saving||busy||!draft.trim()||changed} onClick={()=>void save()}>{saving?'正在保存…':'保存消息'}</button><button disabled={saving} onClick={()=>{setEditing(false);setDraft('');setError('')}}>取消编辑</button></div></div>:<p>{m.content}</p>}
 {m.references.length>0&&<small>引用：{m.references.map(r=>`${r.type} ${r.id}`).join(' · ')}</small>}<details className="message-tools"><summary>消息操作</summary><div className="message-actions">{onEdit&&m.role==='user'&&<button disabled={busy||editing} onClick={()=>{setDraft(m.content);setBaseVersion(m.version??1);setError('');setEditing(true)}}>编辑原文</button>}<button disabled={busy||saving} onClick={()=>onRemember(m)}>提取记忆候选</button><button className="text-danger" disabled={busy||saving} onClick={()=>onDelete(m.id)}>删除消息</button></div></details></article>;
}

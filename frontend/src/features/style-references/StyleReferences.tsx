import {useEffect,useRef,useState} from 'react';
import {api} from '../../api/client';
import {Field,Tag} from '../../components/UI';
import {statusLabel,terminal} from '../../domain/types';
import {prepareMedia} from './media';

const facetLabels={style:'风格',composition:'构图',palette:'配色',lighting:'光线',characters:'人物',scene:'场景',camera:'镜头',sequence:'时间顺序'};
type Facet=keyof typeof facetLabels;
type Analysis=Record<Facet|'avoid'|'reference_prompt',string>;
type ReferenceItem={id:string;name:string;media_type:'image'|'video';duration_seconds:number;frames:{at_seconds:number;url:string}[];analysis:Analysis|null;confirmed:boolean;version:number;created_at:string};
type Selection={reference_ids:string[];facets:Facet[]};
type AnalysisRun={id:string;status:string;mode:string;error?:{message:string}|null};
type Props={projectId:string|null;product:'video'|'photo';approvalId:string|null;onChanged?:()=>void};
const analysisLabels:Record<keyof Analysis,string>={...facetLabels,avoid:'避免项',reference_prompt:'参考 Prompt'};
const emptyAnalysis=Object.fromEntries(Object.keys(analysisLabels).map(k=>[k,''])) as Analysis;
const errorText=(error:unknown)=>error instanceof DOMException&&error.name==='AbortError'?'操作已取消。':error instanceof Error?error.message:'操作失败，请重试。';

export default function StyleReferences(props:Props){
 // A project change creates a fresh session so late responses cannot overwrite it.
 return <ReferenceSession key={`${props.product}:${props.projectId??''}`} {...props}/>;
}
function ReferenceSession({projectId,product,approvalId,onChanged}:Props){
 const [items,setItems]=useState<ReferenceItem[]>([]),[selection,setSelection]=useState<Selection>({reference_ids:[],facets:['style','composition','palette','lighting']}),[selected,setSelected]=useState<string|null>(null);
 const [draft,setDraft]=useState<Analysis>(emptyAnalysis),[confirmed,setConfirmed]=useState(false),[name,setName]=useState(''),[file,setFile]=useState<File|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState(''),[run,setRun]=useState<AnalysisRun|null>(null),[deleteId,setDeleteId]=useState<string|null>(null);
 const fileInput=useRef<HTMLInputElement>(null);
 const controller=useRef<AbortController|null>(null),mounted=useRef(true),pendingKeys=useRef(new Map<string,string>());
 const path=projectId?`/${product==='photo'?'photo-projects':'projects'}/${projectId}/style-references`:null;
 const current=items.find(i=>i.id===selected);
 useEffect(()=>{mounted.current=true;const ctrl=new AbortController();controller.current=ctrl;
  Promise.all([api<ReferenceItem[]>('/style-references','GET',undefined,ctrl.signal),path?api<Selection>(path,'GET',undefined,ctrl.signal):Promise.resolve(null)]).then(([rows,chosen])=>{if(!mounted.current)return;setItems(rows);if(chosen)setSelection(chosen)}).catch(e=>{if(mounted.current&&!ctrl.signal.aborted)setError(errorText(e))});
  return ()=>{mounted.current=false;controller.current?.abort()};
 },[path]);
 function pick(item:ReferenceItem){setSelected(item.id);setDraft({...emptyAnalysis,...item.analysis});setConfirmed(item.confirmed);setDeleteId(null)}
 async function act(action:(signal:AbortSignal)=>Promise<void>){
  if(busy)return;controller.current?.abort();const ctrl=new AbortController();controller.current=ctrl;setBusy(true);setError('');setNotice('');setRun(null);
  try{await action(ctrl.signal)}catch(e){if(mounted.current)setError(errorText(e))}finally{if(mounted.current)setBusy(false)}
 }
 async function reload(signal:AbortSignal){const rows=await api<ReferenceItem[]>('/style-references','GET',undefined,signal);if(mounted.current)setItems(rows);return rows}
 async function upload(signal:AbortSignal){
  if(!file)throw new Error('请先选择文件。');const media=await prepareMedia(file,signal);const item=await api<ReferenceItem>('/style-references','POST',{name:name.trim()||file.name,...media},signal);
  await reload(signal);if(mounted.current){pick(item);setFile(null);if(fileInput.current)fileInput.current.value='';setName('');setNotice('素材已保存，可分析或手动填写。')}
 }
 async function analyze(signal:AbortSignal){
  if(!current||!projectId)throw new Error('请先选择项目和素材。');
  const scopeKey=`${current.id}:${current.version}`,key=pendingKeys.current.get(scopeKey)??crypto.randomUUID();pendingKeys.current.set(scopeKey,key);
  let task=await api<AnalysisRun>(`/style-references/${current.id}/analyze`,'POST',{base_version:current.version,idempotency_key:key,[product==='photo'?'photo_project_id':'project_id']:projectId,approval_id:approvalId||null},signal);
  if(mounted.current)setRun(task);
  while(!terminal(task.status)){
   await new Promise<void>((resolve,reject)=>{const done=()=>{signal.removeEventListener('abort',abort);resolve()},timer=setTimeout(done,800),abort=()=>{clearTimeout(timer);signal.removeEventListener('abort',abort);reject(new DOMException('已取消','AbortError'))};signal.addEventListener('abort',abort,{once:true});if(signal.aborted)abort()});
   task=await api<AnalysisRun>(`/runs/${task.id}`,'GET',undefined,signal);if(mounted.current)setRun(task);
  }
  pendingKeys.current.delete(scopeKey);
  if(task.status!=='succeeded')throw new Error(task.error?.message??`分析任务${statusLabel[task.status]??task.status}`);
  const rows=await reload(signal),updated=rows.find(i=>i.id===current.id);if(mounted.current&&updated){pick(updated);setNotice(task.mode==='fixture'?'离线分析只提供技术属性示例，未识别画面内容。请逐项核查后确认。':'分析完成，请核查并确认提取结果。')}
 }
 async function save(signal:AbortSignal){
  if(!current)return;const item=await api<ReferenceItem>(`/style-references/${current.id}`,'PATCH',{base_version:current.version,analysis:draft,confirmed},signal);await reload(signal);if(mounted.current){pick(item);setNotice('素材描述已保存。');onChanged?.()}
 }
 async function saveSelection(signal:AbortSignal){
  if(!path)throw new Error('请先选择项目。');await api(path,'POST',selection,signal);if(mounted.current){setNotice('已保存本项目选用的参考维度。');onChanged?.()}
 }
 async function remove(signal:AbortSignal){if(!deleteId)return;await api(`/style-references/${deleteId}`,'DELETE',undefined,signal);await reload(signal);if(mounted.current){setSelection(s=>({...s,reference_ids:s.reference_ids.filter(id=>id!==deleteId)}));setSelected(null);setDeleteId(null);setNotice('素材已删除。');onChanged?.()}}
 async function cancel(){controller.current?.abort();if(run&&!terminal(run.status)){try{const next=await api<AnalysisRun>(`/runs/${run.id}/cancel`,'POST',{});if(mounted.current)setRun(next)}catch(e){if(mounted.current)setError(errorText(e))}}}
 return <section aria-label="图片与视频参考素材"><div className="section-heading"><div><h2>图片与视频参考素材</h2><p className="photo-small-info">从参考画面提取可编辑描述，确认后按维度用于当前项目。</p></div></div>
 <p className="notice">图片会缩至最长边 1280 像素并转为 JPEG。视频最多 120 秒，仅上传 6 张抽帧，服务器不保存原视频。真实分析需要支持视觉输入的文字模型及项目费用批准；离线模式仅提供技术属性示例。</p>
 {error&&<p role="alert" className="notice">{error}</p>}{notice&&<p role="status" className="notice">{notice}</p>}
 <div className="card"><h3>添加素材</h3><Field label="素材名称"><input maxLength={120} value={name} disabled={busy} onChange={e=>setName(e.target.value)}/></Field><Field label="图片或视频" hint="图片 ≤20 MiB；视频 ≤100 MiB。"><input ref={fileInput} type="file" accept="image/*,video/*" disabled={busy} onChange={e=>setFile(e.target.files?.[0]??null)}/></Field><div className="actions"><button disabled={busy||!file} onClick={()=>void act(upload)}>处理并上传</button>{busy&&<button onClick={()=>void cancel()}>取消当前操作</button>}</div>{run&&<p role="status">分析：{statusLabel[run.status]??run.status}{run.mode==='fixture'?' · 离线技术属性示例':''}</p>}</div>
 <div className="card"><h3>素材库</h3>{!items.length&&<p>暂无素材。</p>}<div className="actions">{items.map(item=><button key={item.id} disabled={busy} aria-pressed={selected===item.id} onClick={()=>pick(item)}>{item.name} · {item.media_type==='video'?'视频抽帧':'图片'} · {item.confirmed?'已确认':'待确认'}</button>)}</div>
 {current&&<><h3>{current.name}</h3><div style={{display:'flex',gap:8,overflowX:'auto'}}>{current.frames.map((frame,i)=><figure key={i} style={{margin:0,flex:'0 0 160px'}}><img src={frame.url} alt={`${current.name}，第 ${i+1} 帧`} style={{width:'100%',height:110,objectFit:'contain'}}/><figcaption>{frame.at_seconds.toFixed(2)} 秒</figcaption></figure>)}</div><p><Tag>{current.confirmed?'已确认':'待确认'}</Tag> 版本 {current.version}</p><button disabled={busy||!projectId} onClick={()=>void act(analyze)}>分析素材</button>{!projectId&&<p className="muted">选择项目后可使用该项目的文字模型批准进行分析。</p>}
 <details open={!!current.analysis}><summary>编辑提取描述</summary>{(Object.entries(analysisLabels) as [keyof Analysis,string][]).map(([key,label])=><Field key={key} label={label}><textarea rows={key==='reference_prompt'?4:2} maxLength={4000} value={draft[key]} disabled={busy} onChange={e=>{setDraft(old=>({...old,[key]:e.target.value}));setConfirmed(false)}}/></Field>)}<label className="check"><input type="checkbox" checked={confirmed} disabled={busy} onChange={e=>setConfirmed(e.target.checked)}/>我已核查这些描述，确认可作为参考</label><button disabled={busy} onClick={()=>void act(save)}>保存描述与确认状态</button></details>
 {deleteId===current.id?<div className="notice"><p>删除此素材及其抽帧？项目将停止选用该素材。</p><button disabled={busy} onClick={()=>void act(remove)}>确认删除素材</button><button disabled={busy} onClick={()=>setDeleteId(null)}>保留素材</button></div>:<button className="text-danger" disabled={busy} onClick={()=>setDeleteId(current.id)}>删除素材</button>}</>}
 </div>
 <div className="card"><h3>当前项目选用</h3><p className="photo-small-info">最多 3 份已确认素材。选用仅影响之后的文字创作任务；直接输入的生图 Prompt 保持原文。</p>{items.map(item=><label className="check" key={item.id}><input type="checkbox" checked={selection.reference_ids.includes(item.id)} disabled={busy||!projectId||(!selection.reference_ids.includes(item.id)&&(!item.confirmed||selection.reference_ids.length>=3))} onChange={e=>setSelection(old=>({...old,reference_ids:e.target.checked?[...old.reference_ids,item.id]:old.reference_ids.filter(id=>id!==item.id)}))}/>{item.name}{!item.confirmed?'（待确认）':''}</label>)}<fieldset disabled={busy||!projectId}><legend>参考维度</legend>{(Object.entries(facetLabels) as [Facet,string][]).map(([key,label])=><label className="check" key={key}><input type="checkbox" checked={selection.facets.includes(key)} onChange={e=>setSelection(old=>({...old,facets:e.target.checked?[...old.facets,key]:old.facets.filter(f=>f!==key)}))}/>{label}</label>)}</fieldset><button disabled={busy||!projectId||!selection.reference_ids.length} onClick={()=>setSelection(old=>({...old,reference_ids:[]}))}>清空勾选</button><button disabled={busy||!projectId||(selection.reference_ids.length>0&&!selection.facets.length)} onClick={()=>void act(saveSelection)}>保存项目参考</button></div>
 </section>;
}

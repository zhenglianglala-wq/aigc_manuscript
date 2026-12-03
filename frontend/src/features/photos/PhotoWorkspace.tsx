import StyleReferences from '../style-references/StyleReferences';
import {StoragePanel} from '../../components/StoragePanel';
import {useEffect,useRef,useState} from 'react';
import {api,ApiError,download} from '../../api/client';
import {Empty,Field,Pretty,Tag} from '../../components/UI';
import {statusLabel,terminal} from '../../domain/types';
import type {ImageSettings,PhotoApproval,PhotoAsset,PhotoBrief,PhotoConstraintMode,PhotoProject,PhotoProposal,PhotoRevision,PhotoRun,PromptSettings} from './types';
import {photoConstraintLabels,photoKindLabel} from './types';
import {imageSubmissionPrompt,projectImagePrompt} from './submission';
import {useViewMotion} from '../../hooks/useViewMotion';
import {useWorkspacePreferences} from '../../components/WorkspacePreferences';
import {useWorkspaceCheckpoint,readWorkspaceState} from '../../hooks/useWorkspaceCheckpoint';
import type {WorkspaceState} from '../../domain/preferences';
import PreferencesPanel from '../profile/PreferencesPanel';
import {WorkStatus} from '../../components/WorkStatus';
import PhotoCreateForm from './PhotoCreateForm';
import PhotoProjectOverview,{CompositionStudy} from './PhotoProjectOverview';
import PhotoPromptEditor from './PhotoPromptEditor';
import PhotoSettings from './PhotoSettings';
import PromptQualityPanel from './PromptQualityPanel';
import PhotoFeedback from './PhotoFeedback';
import PhotoGenerationDialog from './PhotoGenerationDialog';
import type {ImageGenerationConfirmation} from './PhotoGenerationDialog';
type View='prompt'|'image'|'history'|'runs'|'settings';
type Confirm={title:string;body:string;action:()=>Promise<void>};
const imageExtension=(mime:string)=>mime==='image/svg+xml'?'svg':mime==='image/jpeg'?'jpg':mime==='image/webp'?'webp':'png';
const stageNames:{id:View;label:string}[]=[{id:'prompt',label:'① Prompt 编写'},{id:'image',label:'② 直接生成照片'},{id:'history',label:'照片历史'},{id:'runs',label:'照片运行记录'}];
const directDraftKey=(id:string,mode:PhotoConstraintMode)=>`studio:photo-direct${mode==='free'?'-free':''}:${id}`;
const imageModeFromUrl=():PhotoConstraintMode=>new URLSearchParams(location.search).get('photo_constraint')==='free'?'free':'project';
const imageRunBody=(request:ImageGenerationConfirmation,approvalId:string|null)=>({
 base_revision:request.base_revision,idempotency_key:request.idempotency_key,approval_id:approvalId,
 constraint_mode:request.constraint_mode,expected_submission_prompt:request.prompt_text,
 ...(request.prompt_source==='direct'?{direct_prompt:request.direct_prompt,confirm_direct_prompt:true}:{}),
});
export default function PhotoWorkspace(){
 const {preferences,savePreferences,saving:preferencesSaving}=useWorkspacePreferences();
 const [projectSearch,setProjectSearch]=useState('');
 const [projects,setProjects]=useState<PhotoProject[]>([]);
 const [selected,setSelected]=useState<string|null>(()=>new URLSearchParams(location.search).get('photo_project')||localStorage.getItem('studio:photo-selected'));
 const [project,setProject]=useState<PhotoProject|null>(null),[creating,setCreating]=useState(false),[view,setViewState]=useState<View>(()=>{const value=new URLSearchParams(location.search).get('photo_view');return ['prompt','image','history','runs','settings'].includes(value??'')?value as View:'prompt'});
 const [proposals,setProposals]=useState<PhotoProposal[]>([]),[assets,setAssets]=useState<PhotoAsset[]>([]),[runs,setRuns]=useState<PhotoRun[]>([]),[revisions,setRevisions]=useState<PhotoRevision[]>([]);
 const [promptSettings,setPromptSettings]=useState<PromptSettings|null>(null),[imageSettings,setImageSettings]=useState<ImageSettings|null>(null),[approvals,setApprovals]=useState<PhotoApproval[]>([]);
 const [creativeDirection,setCreativeDirection]=useState(preferences.photo_direction as string);
 const [promptApproval,setPromptApproval]=useState(''),[imageApproval,setImageApproval]=useState(''),[instruction,setInstruction]=useState('');
 const [loading,setLoading]=useState(true),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState(''),[disconnected,setDisconnected]=useState(false);
 const viewMotion=useViewMotion(`${selected}:${view}:${creating?'create':'project'}`,!loading);
 const [confirm,setConfirm]=useState<Confirm|null>(null),[previewId,setPreviewId]=useState<string|null>(null);
 const [generationRequest,setGenerationRequest]=useState<ImageGenerationConfirmation|null>(null),[generationAttempted,setGenerationAttempted]=useState(false),[generationError,setGenerationError]=useState('');
 const generationRequestRef=useRef<ImageGenerationConfirmation|null>(null),generationAttemptRef=useRef(false);
 const [constraintMode,setConstraintMode]=useState(imageModeFromUrl);
 const [imageInputMode,setImageInputMode]=useState<'project'|'direct'|null>(null);
 const [directPrompt,setDirectPrompt]=useState(()=>selected?localStorage.getItem(directDraftKey(selected,constraintMode))||'':'');
 const [directConfirmed,setDirectConfirmed]=useState(false);
 const promptSource=imageInputMode??(constraintMode==='project'&&project?.prompt?.confirmed?'project':'direct');
 const submissionText=project?imageSubmissionPrompt(project,constraintMode,promptSource==='direct'?directPrompt:undefined):'';
 const canGenerate=promptSource==='direct'?Boolean(directPrompt.trim()&&directConfirmed):Boolean(project?.prompt?.confirmed);
 const theme=preferences.theme;
 const restored=useRef(false);const [checkpointReady,setCheckpointReady]=useState(false);
 const checkpointError=useWorkspaceCheckpoint('photo',{project_id:creating?null:selected,conversation_id:null,view,side:'edit'},checkpointReady&&!loading&&(creating||project?.id===selected));
 const current=useRef(selected),epoch=useRef(0),lock=useRef(false),dialog=useRef<HTMLDialogElement>(null);current.current=selected;
 const setView=(next:View)=>{setViewState(next);const url=new URL(location.href);url.searchParams.set('photo_view',next);if(current.current)url.searchParams.set('photo_project',current.current);history.replaceState(null,'',url.pathname+url.search)};
 const running=runs.filter(r=>!terminal(r.status));const pending=proposals.filter(p=>p.status==='pending');
 const latestImageRun=runs.find(r=>r.kind==='photo_image'&&(r.constraint_mode??r.request?.constraint_mode??'project')===constraintMode);
 const visibleAssets=assets.filter(a=>(a.constraint_mode??'project')===constraintMode);
 const preview=visibleAssets.find(a=>a.id===previewId)??visibleAssets[0]??null;
 function changeConstraintMode(next:PhotoConstraintMode){
  if(next===constraintMode)return;
  setConstraintMode(next);setImageInputMode(null);setDirectConfirmed(false);setPreviewId(null);setError('');
  setDirectPrompt(selected?localStorage.getItem(directDraftKey(selected,next))||'':'');
  const url=new URL(location.href);
  url.searchParams.set('photo_constraint',next);
  history.replaceState(null,'',url.pathname+url.search);
 }
 function updateDirectPrompt(text:string){
  setDirectPrompt(text);setDirectConfirmed(false);
  if(selected)localStorage.setItem(directDraftKey(selected,constraintMode),text);
 }

 useEffect(()=>{if(!confirm)return;dialog.current?.showModal();return()=>dialog.current?.close()},[confirm]);
 const putProject=(p:PhotoProject)=>{setProjects(ps=>ps.some(x=>x.id===p.id)?ps.map(x=>x.id===p.id?p:x):[p,...ps]);if(current.current===p.id)setProject(p)};
 const choose=(id:string)=>{current.current=id;setSelected(id);setCreating(false);setView('prompt');setPreviewId(null);setPromptApproval('');setImageApproval('');setError('');setInstruction('');setImageInputMode(null);setDirectPrompt(localStorage.getItem(directDraftKey(id,constraintMode))||'');setDirectConfirmed(false);localStorage.setItem('studio:photo-selected',id);const url=new URL(location.href);url.searchParams.set('photo_project',id);history.replaceState(null,'',url.pathname+url.search)};
 const newProject=()=>{setCreativeDirection(preferences.photo_direction);current.current=null;setSelected(null);setProject(null);setCreating(true);setView('prompt');setProposals([]);setAssets([]);setRuns([]);setApprovals([]);setRevisions([]);setPromptApproval('');setImageApproval('');setError('');setImageInputMode(null);setDirectPrompt('');setDirectConfirmed(false);localStorage.removeItem('studio:photo-selected');const url=new URL(location.href);url.searchParams.delete('photo_project');history.replaceState(null,'',url.pathname+url.search)};
 async function perform(action:()=>Promise<void>,message?:string,target:string|null=selected){if(lock.current)return false;lock.current=true;setBusy(true);setError('');try{await action();if(message&&(target===null||current.current===target))setNotice(message);return true}catch(e){if(target===null||current.current===target)setError(e instanceof ApiError?`${e.message}${e.status===409?' 草稿已保留，请刷新项目并比较版本。':''}`:e instanceof Error?e.message:'操作失败');return false}finally{lock.current=false;setBusy(false)}}
 async function loadSettings(){const [p,i]=await Promise.all([api<PromptSettings>('/photo-settings/prompt'),api<ImageSettings>('/photo-settings/image')]);setPromptSettings(p);setImageSettings(i)}
 async function bootstrap(){setLoading(true);try{const [ps,p,i,state]=await Promise.all([api<PhotoProject[]>('/photo-projects'),api<PromptSettings>('/photo-settings/prompt'),api<ImageSettings>('/photo-settings/image'),readWorkspaceState('photo')]);setProjects(ps);setPromptSettings(p);setImageSettings(i);if(!restored.current){restored.current=true;const params=new URLSearchParams(location.search);const id=params.get('photo_project')||state.project_id||current.current;const target=ps.find(x=>x.id===id);if(target){choose(target.id);if(['prompt','image','history','runs','settings'].includes(params.get('photo_view')??''))setView(params.get('photo_view') as View);else if(state.project_id===target.id)setView(state.view as View)}else newProject();setCheckpointReady(true)}else if(!ps.length)newProject()}catch(e){setError(e instanceof Error?e.message:'无法加载照片工作台')}finally{setLoading(false)}}
 useEffect(()=>{void bootstrap()},[]);
 async function fetchProject(id:string,signal?:AbortSignal){return Promise.all([api<PhotoProject>(`/photo-projects/${id}`,'GET',undefined,signal),api<PhotoProposal[]>(`/photo-projects/${id}/proposals`,'GET',undefined,signal),api<PhotoAsset[]>(`/photo-projects/${id}/assets`,'GET',undefined,signal),api<PhotoRun[]>(`/photo-projects/${id}/runs`,'GET',undefined,signal),api<PhotoRevision[]>(`/photo-projects/${id}/revisions`,'GET',undefined,signal),api<PhotoApproval[]>(`/photo-approvals?photo_project_id=${id}`,'GET',undefined,signal)])}
 const acceptProject=([p,pr,as,rs,re,ap]:Awaited<ReturnType<typeof fetchProject>>)=>{putProject(p);if(current.current!==p.id)return;setProposals(pr);setAssets(as.slice().sort((a,b)=>b.created_at.localeCompare(a.created_at)));setRuns(rs.slice().sort((a,b)=>b.created_at.localeCompare(a.created_at)));setRevisions(re.slice().sort((a,b)=>b.version-a.version));setApprovals(ap)};
 async function refresh(id:string){const result=await fetchProject(id);if(current.current===id)acceptProject(result)}
 useEffect(()=>{if(!selected||!checkpointReady)return;const ctrl=new AbortController();const seq=++epoch.current;const id=selected;setLoading(true);setProject(null);setProposals([]);setAssets([]);setRuns([]);setRevisions([]);setApprovals([]);void fetchProject(id,ctrl.signal).then(data=>{if(!ctrl.signal.aborted&&epoch.current===seq&&current.current===id)acceptProject(data)}).catch(e=>{if(!ctrl.signal.aborted&&epoch.current===seq)setError(e.message)}).finally(()=>{if(!ctrl.signal.aborted&&epoch.current===seq)setLoading(false)});return()=>{ctrl.abort();epoch.current++}},[selected,checkpointReady]);
 useEffect(()=>{setDisconnected(false);if(!running.length)return;let stopped=false,failures=0;let timer:ReturnType<typeof setTimeout>;const id=selected,ids=running.map(r=>r.id);
  const poll=async()=>{const result=await Promise.allSettled(ids.map(rid=>api<PhotoRun>(`/runs/${rid}`)));if(stopped||current.current!==id)return;const missed=result.some(r=>r.status==='rejected');failures=missed?Math.min(failures+1,4):0;setDisconnected(missed);const updates=result.flatMap(r=>r.status==='fulfilled'?[r.value]:[]);setRuns(old=>old.map(r=>updates.find(u=>u.id===r.id)??r));for(const r of updates){const before=running.find(x=>x.id===r.id);if(before&&terminal(r.status)){if(r.status==='succeeded')setNotice(r.kind==='photo_prompt'?'照片 Prompt 候选已生成，请查看并应用。':r.kind==='photo_image_recovery'?'图片结果已恢复保存，未重新生成。':'图片任务已完成，请查看预览与历史。');else if(r.status==='failed')setError(r.error?.message??'照片任务失败，正式内容保留。');if(r.status==='succeeded'){if(r.result?.asset_id)setPreviewId(r.result.asset_id);void refresh(r.photo_project_id).catch(e=>setError(e.message));}}}
   if(missed||updates.some(r=>!terminal(r.status)))timer=setTimeout(poll,failures?Math.min(700*2**failures,8000):700);
  };timer=setTimeout(poll,250);return()=>{stopped=true;clearTimeout(timer)}
 },[running.map(r=>r.id).join(','),selected]);
 async function startPrompt(){
  if(!project||running.length)return;
  const p=project;
  await perform(async()=>{
   const run=await api<PhotoRun>(`/photo-projects/${p.id}/prompt-runs`,'POST',{
    base_revision:p.current_revision,idempotency_key:crypto.randomUUID(),approval_id:promptApproval||null,
    instruction,creative_direction:creativeDirection,
   });
   await recordRun(p.id,run);
  },'扩写任务已提交，结果先进入候选。',p.id);
 }
 async function recordRun(projectId:string,run:PhotoRun){
  if(current.current!==projectId)return;
  setRuns(old=>[run,...old.filter(r=>r.id!==run.id)]);
  if(run.result?.asset_id)setPreviewId(run.result.asset_id);
  if(terminal(run.status))await refresh(projectId);
 }
 const imageBinding=(config:ImageSettings)=>({base_url:config.base_url,model:config.model,size:config.size,response_format:config.response_format,estimated_price_per_image:config.estimated_price_per_image});
 const closeGeneration=()=>{if(lock.current)return;generationRequestRef.current=null;generationAttemptRef.current=false;setGenerationRequest(null);setGenerationAttempted(false);setGenerationError('')};
 function requestImage(){
  if(!project||!imageSettings||busy||running.length||generationRequestRef.current)return;
  if(!canGenerate)return;
  const request:ImageGenerationConfirmation={
   project_id:project.id,base_revision:project.current_revision,constraint_mode:constraintMode,
   prompt_source:promptSource,prompt_text:submissionText,...(promptSource==='direct'?{direct_prompt:directPrompt}:{}),
   settings:{...imageSettings},approval_id:approved('image').find(a=>a.id===imageApproval)?.id??null,idempotency_key:crypto.randomUUID(),
  };
  if(imageSettings.mode==='fixture'){
   void perform(async()=>{
    const run=await api<PhotoRun>(`/photo-projects/${request.project_id}/image-runs`,'POST',imageRunBody(request,null));
    await recordRun(request.project_id,run);
   },'图片任务已提交，一次生成一张。',request.project_id);
   return;
  }
  generationRequestRef.current=request;generationAttemptRef.current=false;setGenerationAttempted(false);setGenerationError('');setGenerationRequest(request);setError('');
 }
 async function approveAndGenerate(acceptUnknown:boolean){
  const request=generationRequestRef.current;if(!request||generationAttemptRef.current||lock.current)return;
  if(request.settings.estimated_price_per_image===null&&!request.approval_id&&!acceptUnknown)return;
  generationAttemptRef.current=true;setGenerationAttempted(true);setGenerationError('');
  await perform(async()=>{
   try{
    const [liveSettings,liveProject]=await Promise.all([api<ImageSettings>('/photo-settings/image'),api<PhotoProject>(`/photo-projects/${request.project_id}`)]);
    if(JSON.stringify(imageBinding(liveSettings))!==JSON.stringify(imageBinding(request.settings))||liveSettings.mode!==request.settings.mode)throw new ApiError(409,'IMAGE_CONFIRMATION_STALE','图片配置已改变，请关闭并重新确认本次生成。');
    if(liveProject.current_revision!==request.base_revision)throw new ApiError(409,'PHOTO_CONFIRMATION_STALE','项目版本已改变，本次未提交生成。请刷新比较后重新确认。');
    if(!liveSettings.key_present||!liveSettings.paid_calls_enabled)throw new ApiError(403,'IMAGE_NOT_ENABLED','图片密钥或付费开关未启用，本次未提交生成。');
    let approvalId=request.approval_id;
    if(approvalId){const liveApprovals=await api<PhotoApproval[]>(`/photo-approvals?photo_project_id=${request.project_id}`);const ap=liveApprovals.find(a=>a.id===approvalId);if(!ap||ap.status!=='active'||ap.purpose!=='image'||ap.calls_used>=ap.max_calls||Date.parse(ap.expires_at)<=Date.now()||Object.entries(imageBinding(liveSettings)).some(([key,value])=>ap.model_binding[key]!==value)||liveSettings.estimated_price_per_image===null&&!ap.accept_unknown_cost)throw new ApiError(403,'PHOTO_APPROVAL_STALE','已选批准已失效，本次未提交生成。请重新确认一次图片调用。');}
    else{const price=liveSettings.estimated_price_per_image;const ap=await api<PhotoApproval>('/photo-approvals','POST',{photo_project_id:request.project_id,purpose:'image',expected_model_binding:imageBinding(request.settings),max_calls:1,accept_unknown_cost:price===null?acceptUnknown:false,budget:price!==null&&price>0?price:null,expires_in_minutes:60});approvalId=ap.id;if(current.current===request.project_id)setApprovals(old=>[ap,...old.filter(a=>a.id!==ap.id)]);if(Object.entries(imageBinding(request.settings)).some(([key,value])=>ap.model_binding[key]!==value))throw new ApiError(409,'APPROVAL_CONFIG_CHANGED','批准创建时图片配置已改变，本次未提交生成。请关闭并重新确认。');}
    const run=await api<PhotoRun>(`/photo-projects/${request.project_id}/image-runs`,'POST',imageRunBody(request,approvalId));
    if(current.current===request.project_id)setView('image');
    await recordRun(request.project_id,run);
    generationRequestRef.current=null;setGenerationRequest(null);setGenerationError('');setNotice('图片任务已提交，正在生成 1 张。不会自动再次生成。');
   }catch(e){setGenerationError(e instanceof Error?e.message:'提交失败');throw e;}
  },undefined,request.project_id);
 }
 async function recoverImage(original:PhotoRun){
  if(original.kind!=='photo_image'||!['failed','interrupted'].includes(original.status)||!original.image_receipt?.available)return;
  const id=original.photo_project_id;
  await perform(async()=>{const recovered=await api<PhotoRun>(`/photo-projects/${id}/runs/${original.id}/recover-image`,'POST',{idempotency_key:crypto.randomUUID()});if(current.current===id){setRuns(old=>[recovered,...old.filter(r=>r.id!==recovered.id)]);if(terminal(recovered.status))await refresh(id)}},'正在恢复已有图片结果，仅重新下载，不重新生成。',id);
 }
 async function apply(pr:PhotoProposal){if(!project)return;const p=project;await perform(async()=>{const result=await api<PhotoProject>(`/photo-proposals/${pr.id}/apply`,'POST',{base_revision:p.current_revision});putProject(result);await refresh(p.id)},'照片 Prompt 已应用，检查编辑后再确认。',p.id)}
 async function savePrompt(changes:Record<string,unknown>,base:number){if(!project)return null;const p=project;let revision:number|null=null;await perform(async()=>{const result=await api<PhotoProject>(`/photo-projects/${p.id}/prompt`,'PATCH',{base_revision:base,changes});revision=result.current_revision;putProject(result);await refresh(p.id)},'照片 Prompt 已保存，请重新确认。',p.id);return revision}
 async function removeProject(id:string){await api(`/photo-projects/${id}`,'DELETE');localStorage.removeItem(`studio:photo-prompt:${id}`);localStorage.removeItem(directDraftKey(id,'project'));localStorage.removeItem(directDraftKey(id,'free'));const remaining=projects.filter(p=>p.id!==id);setProjects(remaining);if(current.current===id){if(remaining.length)choose(remaining[0].id);else newProject()}}
 const confirmation=(title:string,body:string,action:()=>Promise<void>)=>setConfirm({title,body,action});
 const approved=(purpose:'prompt'|'image')=>approvals.filter(a=>{
  const config=purpose==='image'?imageSettings:promptSettings;if(!config||a.photo_project_id!==selected||a.purpose!==purpose||a.status!=='active'||a.calls_used>=a.max_calls||Date.parse(a.expires_at)<=Date.now())return false;
  const fields=purpose==='image'?['base_url','model','size','response_format','estimated_price_per_image']:['base_url','model','input_price_per_million','output_price_per_million','max_output_tokens'];
  if(fields.some(key=>a.model_binding[key]!==config[key as keyof typeof config]))return false;
  if(purpose==='image'){const price=imageSettings!.estimated_price_per_image;if(price===null&&!a.accept_unknown_cost)return false;if(price!==null&&a.budget!==null&&a.spent+price>a.budget)return false;}
  return true;
 });
 const approvalPicker=(purpose:'prompt'|'image')=><Field label={purpose==='prompt'?'照片 Prompt 本次批准':'图片本次批准'}><select value={approved(purpose).some(a=>a.id===(purpose==='prompt'?promptApproval:imageApproval))?(purpose==='prompt'?promptApproval:imageApproval):''} onChange={e=>purpose==='prompt'?setPromptApproval(e.target.value):setImageApproval(e.target.value)}><option value="">{purpose==='image'?'点击生成时确认本次费用':'未选择批准（真实调用将被拦截）'}</option>{approved(purpose).map(a=><option key={a.id} value={a.id}>{a.calls_used}/{a.max_calls} 次 · 到期 {new Date(a.expires_at).toLocaleTimeString('zh-CN')}</option>)}</select>{purpose==='prompt'&&<button onClick={()=>setView('settings')}>管理照片费用批准</button>}</Field>;
 const cost=(r:PhotoRun)=>r.usage.cost_status==='recovery_no_generation'?'0（未重新生成）':r.usage.cost_status==='unknown'?'未知':`${r.usage.cost_status==='estimated'?'估算 ':''}${r.usage.cost??'未知'}`;
 return <div className="app-shell photo-workspace" data-testid="photo-workspace"><a className="skip-link" href="#photo-main">跳到照片工作区</a><aside className="sidebar"><div className="brand"><span className="brand-mark" aria-hidden="true">映</span><div><strong>映序 · 照片</strong><small>从简介到照片</small></div></div><button className="new-project" onClick={newProject} disabled={busy}>＋ 创建照片项目</button><div className="sidebar-label">照片项目 <span>{projects.length}</span></div><label className="project-search"><span>查找照片项目</span><input type="search" value={projectSearch} onChange={e=>setProjectSearch(e.target.value)} placeholder="搜索项目名称…"/></label><nav className="project-list" aria-label="照片项目列表">{projects.filter(p=>p.title.toLocaleLowerCase().includes(projectSearch.trim().toLocaleLowerCase())).map(p=><button key={p.id} aria-current={selected===p.id&&!creating?'page':undefined} onClick={()=>choose(p.id)}><span className="project-icon" aria-hidden="true">▧</span><span><strong>{p.title}</strong><small>{p.brief.aspect_ratio} · {p.prompt?.confirmed?'Prompt 已确认':p.prompt?'Prompt 待确认':'等待扩写'}</small></span></button>)}{!projects.length&&!loading&&<p className="muted">先创建一个照片想法。</p>}{!!projects.length&&projectSearch.trim()&&!projects.some(p=>p.title.toLocaleLowerCase().includes(projectSearch.trim().toLocaleLowerCase()))&&<p className="empty-inline">没有匹配的项目</p>}</nav><div className="sidebar-bottom"><button onClick={()=>setView('settings')}>⚙ 照片模型与批准</button><span className="local-state"><span className="status-dot"/>照片与视频项目独立</span></div></aside>
 <div className="workspace"><header className="toolbar glass"><div className="toolbar-title"><strong>{creating?'新照片':project?.title??'照片工作台'}</strong>{project&&<span>Prompt 版本 {project.current_revision}</span>}</div><div className="toolbar-actions"><button onClick={()=>void savePreferences({theme:theme==='light'?'dark':'light'})} aria-label={theme==='light'?'切换深色主题':'切换浅色主题'}>{theme==='light'?'☾':'☀'}</button><button disabled={busy||loading} onClick={()=>void perform(async()=>{await loadSettings();if(selected)await refresh(selected);else await bootstrap()},'照片工作台已刷新。')}>刷新照片</button>{project&&<button onClick={()=>setView('history')}>照片版本</button>}</div></header>
 {checkpointError&&<div className="banner error" role="alert">工作位置保存失败：{checkpointError}</div>}{error&&<div className="banner error" role="alert"><span>{error}</span><button onClick={()=>setError('')} aria-label="关闭照片错误提示">×</button></div>}{notice&&<div className="banner" role="status"><span>{notice}</span><button onClick={()=>setNotice('')} aria-label="关闭照片状态提示">×</button></div>}
 {project&&!creating&&view!=='settings'&&<nav className="photo-stages" aria-label="照片创作阶段">{stageNames.map(v=><button key={v.id} aria-current={view===v.id?'page':undefined} className={view===v.id?'active':''} onClick={()=>setView(v.id)}>{v.label}</button>)}</nav>}
 {running.length>0&&<div className="run-progress" role="status">{disconnected&&<p className="notice">暂时无法读取照片任务进度，正在重新连接，不会重复提交生成。</p>}{running.map(r=><div key={r.id}><span className="progress-dot"/><span>{photoKindLabel[r.kind]} · {statusLabel[r.status]??r.status}</span><button disabled={busy} onClick={()=>void perform(async()=>{const updated=await api<PhotoRun>(`/runs/${r.id}/cancel`,'POST',{});if(current.current===r.photo_project_id)setRuns(old=>old.map(x=>x.id===r.id?updated:x))},'已请求取消；上游已消耗费用不会归零。')}>取消照片任务</button></div>)}</div>}
 <main ref={viewMotion} id="photo-main" tabIndex={-1} className="main-content photo-main">{project&&!creating&&view!=='settings'&&<WorkStatus runs={runs} pending={pending.length} onRuns={()=>setView('runs')} onHistory={()=>setView('history')}/>}
 {view==='settings'&&promptSettings&&imageSettings?<><PhotoSettings key={`${promptSettings.mode}:${promptSettings.model}:${imageSettings.mode}:${imageSettings.model}:${imageSettings.size}`} promptSettings={promptSettings} imageSettings={imageSettings} approvals={approvals} projectId={selected} busy={busy} onText={patch=>perform(async()=>{await api('/settings/model','PATCH',patch);await loadSettings()},'文字设置已保存，共用于视频与照片；未调用模型。',null)} onImage={patch=>perform(async()=>{setImageSettings(await api<ImageSettings>('/photo-settings/image','PATCH',patch))},'图片设置已保存，未调用图片接口。',null)} onApprove={(purpose,max_calls,accept_unknown_cost,budget)=>perform(async()=>{if(!selected)throw new Error('请先选择照片项目。');await api('/photo-approvals','POST',{photo_project_id:selected,purpose,max_calls,accept_unknown_cost,budget,expires_in_minutes:60});const ap=await api<PhotoApproval[]>(`/photo-approvals?photo_project_id=${selected}`);if(current.current===selected)setApprovals(ap)},'照片批准已记录，尚未发起调用。')} onRevoke={id=>void perform(async()=>{await api(`/photo-approvals/${id}`,'DELETE');if(selected)setApprovals(await api<PhotoApproval[]>(`/photo-approvals?photo_project_id=${selected}`));if(id===promptApproval)setPromptApproval('');if(id===imageApproval)setImageApproval('')},'照片批准已撤销。')}/><PreferencesPanel preferences={preferences} busy={preferencesSaving} onSave={savePreferences}/><StoragePanel/></>:creating?<PhotoCreateForm busy={busy} onCreate={(title,brief)=>perform(async()=>{const p=await api<PhotoProject>('/photo-projects','POST',{...(title.trim()?{title:title.trim()}:{}),brief});putProject(p);choose(p.id)},'照片项目已创建，下一步丰富 Prompt。',null)}/>:loading?<Empty title="正在同步照片项目">Prompt、历史图片与任务正在加载。</Empty>:!project?<Empty title="先描述你想拍的照片">创建照片项目后，可编写 Prompt，也可直接输入已有 Prompt 生成图片。<br/><button className="primary" onClick={newProject}>创建照片项目</button></Empty>:<>
 {view==='prompt'&&<section><details className="card"><summary>图片与视频风格参考</summary><StyleReferences projectId={project.id} product="photo" approvalId={promptApproval||null}/></details><PhotoProjectOverview project={project} assets={assets} pending={pending.length} onGenerate={()=>setView('image')} onHistory={()=>setView('history')}/><div className="photo-writing-grid"><article className="brief-card"><h2>照片简介</h2><p>{project.brief.description}</p><div className="brief-meta"><span>{project.brief.style}</span><span>{project.brief.aspect_ratio}</span></div>{project.brief.must_include.length>0&&<small>必须出现：{project.brief.must_include.join('；')}</small>}{project.brief.must_avoid.length>0&&<p className="photo-small-info">避免出现：{project.brief.must_avoid.join('；')}</p>}<div className="photo-brief-guidance"><h3>让描述更准确</h3><ul><li>先写清主体、数量和所在位置。</li><li>补充必要的接触关系与光线。</li><li>保留你的风格，避免无关细节。</li></ul></div></article>
 <div className="card"><div className="section-heading"><h2>丰富照片 Prompt</h2><Tag tone={promptSettings?.mode==='fixture'?'warning':''}>{promptSettings?.mode==='fixture'?'示例文字 · 无外部调用':'文字模型'}</Tag></div><Field label="Prompt 优化方向"><select value={creativeDirection} onChange={e=>setCreativeDirection(e.target.value)}><option value="faithful">忠实还原 · 最少补充</option><option value="cinematic">电影叙事 · 构图与光线</option><option value="commercial">商业画面 · 材质与视觉层级</option></select></Field><p className="photo-small-info">保留明确主体与约束；补充选择单独标记，结果仍先进入候选。方向选择本身不调用模型。</p><Field label="照片 Prompt 扩写要求"><textarea rows={3} maxLength={6000} value={instruction} onChange={e=>setInstruction(e.target.value)} placeholder="保持主体身份，补充环境、镜头、自然光与构图细节。"/></Field>{promptSettings?.mode!=='fixture'&&approvalPicker('prompt')}<button className="primary" disabled={busy||running.length>0} onClick={()=>void startPrompt()}>丰富照片 Prompt</button><p className="photo-small-info" style={{marginTop:14}}>此按钮只生成文字候选，不生成图片。应用候选后可逐项编辑。</p></div></div>
 {pending.map(pr=><PhotoProposalCard key={pr.id} proposal={pr} current={project} busy={busy} onApply={()=>void apply(pr)} onDismiss={()=>void perform(async()=>{await api(`/photo-proposals/${pr.id}/dismiss`,'POST',{});await refresh(project.id)},'照片候选已放弃。')}/>)}
 <PromptQualityPanel key={project.id} project={project}/>{project.prompt?.assumptions?.length?<article className="card"><h3>生成时的补充建议</h3><p className="photo-small-info">这些记录最初方案的补充选择，并非原始事实；后续人工修改请以下方当前字段为准。</p><ul>{project.prompt.assumptions.map((a,i)=><li key={i}>{a}</li>)}</ul></article>:null}
 {project.prompt&&<PhotoPromptEditor key={project.id} project={project} busy={busy||running.length>0} onSave={(changes,base)=>savePrompt(changes as Record<string,unknown>,base)} onConfirm={()=>void perform(async()=>{const p=await api<PhotoProject>(`/photo-projects/${project.id}/prompt/confirm`,'POST',{base_revision:project.current_revision});putProject(p);await refresh(p.id)},'照片 Prompt 已确认，可以单独选择生成图片。')} onCopy={()=>void perform(()=>navigator.clipboard.writeText(projectImagePrompt(project)),'照片 Prompt 已复制。')} onExport={format=>void perform(()=>download(`/photo-projects/${project.id}/exports?format=${format}`,`照片-Prompt-${project.current_revision}.${format==='markdown'?'md':'json'}`),'已导出当前照片 Prompt。')}/>}
 {project.prompt?.confirmed&&<div className="actions"><button className="primary" onClick={()=>setView('image')}>前往直接生成照片</button></div>}
 </section>}
 {view==='image'&&<section>
  <div className="photo-stage-heading">
   <div><h1>生成图片</h1><p className="intro">选择生图方式，再确认要发送的 Prompt。</p></div>
  </div>
  <div className="segmented photo-constraint-switch" role="group" aria-label="生图方式">
   {(['project','free'] as const).map(mode=><button key={mode} className={constraintMode===mode?'active':''}
    aria-pressed={constraintMode===mode} onClick={()=>changeConstraintMode(mode)}>{photoConstraintLabels[mode]}</button>)}
  </div>
  <p className="photo-small-info">{constraintMode==='project'?'检查项目必含、必避内容，并将禁止项发给图片模型。':'使用选中的 Prompt 内容，项目必含和必避词不参与检查或提交。'}</p>
  <div className="photo-generator">
   <div>{preview?<><PhotoPreview asset={preview}/><div className="actions">
    <button onClick={()=>void perform(()=>download(preview.download_url.replace(/^\/api/,''),`照片-${preview.id}.${imageExtension(preview.mime_type)}`),'图片已下载。')}>下载当前图片</button>
    <button onClick={()=>setView('history')}>查看照片历史</button>
   </div></>:<div className="photo-image-placeholder"><CompositionStudy/><h2>这里显示生成结果</h2><p>当前没有图片。</p></div>}</div>
   <aside className="card" aria-label="图片生成控制">
    <h2>本次生成</h2>
    <div className="photo-config-meta">
     <Tag tone={imageSettings?.mode==='fixture'?'warning':''}>{imageSettings?.mode==='fixture'?'占位图，非 AI 照片':'真实图片接口'}</Tag>
     <Tag tone={canGenerate?'success':'warning'}>{promptSource==='direct'?(directConfirmed?'直接 Prompt 已确认':'直接输入 Prompt'):project.prompt?.confirmed?`确认版本 ${project.current_revision}`:'项目 Prompt 未确认'}</Tag>
    </div>
    <p className="photo-small-info">模型：{imageSettings?.model||'未设置'}<br/>尺寸：{imageSettings?.size??'未设置'}<br/>费用：{imageSettings?.mode==='fixture'?'0（离线）':imageSettings?.estimated_price_per_image==null?'未知':`估算 ${imageSettings.estimated_price_per_image} / 张`}</p>
    {constraintMode==='project'&&project.brief.aspect_ratio!=='1:1'&&imageSettings?.size==='1024x1024'&&<p className="notice">简介画幅为 {project.brief.aspect_ratio}，图片配置为方形，请按需调整图片尺寸。</p>}
    <Field label="图片 Prompt 来源"><select value={promptSource} onChange={e=>{setImageInputMode(e.target.value as 'project'|'direct');setDirectConfirmed(false)}}>
     <option value="project">{constraintMode==='free'?'使用已确认项目 Prompt 正文':'使用已确认项目 Prompt'}</option><option value="direct">直接输入 Prompt</option>
    </select></Field>
    {promptSource==='direct'&&<>
     <Field label="直接输入的图片 Prompt" hint="最多 16000 字符。"><textarea rows={7} maxLength={16000} value={directPrompt} onChange={e=>updateDirectPrompt(e.target.value)}/></Field>
     <button disabled={busy||!!directPrompt} onClick={()=>updateDirectPrompt(project.brief.description)}>使用照片简介</button>
     <label className="check"><input type="checkbox" checked={directConfirmed} onChange={e=>setDirectConfirmed(e.target.checked)}/>我确认使用这段直接输入的 Prompt</label>
    </>}
    {imageSettings?.mode!=='fixture'&&approvalPicker('image')}
    <button className="primary" disabled={busy||running.length>0||!canGenerate} onClick={requestImage}>{imageSettings?.mode==='fixture'?'生成离线占位图':'生成一张照片'}</button>
    <button style={{marginTop:10}} onClick={()=>setView('settings')}>配置图片模型</button>
    {latestImageRun&&['failed','interrupted'].includes(latestImageRun.status)&&<div className="notice"><p>{latestImageRun.error?.message??'上一图片任务未完成。'}</p><button onClick={()=>setView('runs')}>查看失败任务与下载恢复</button></div>}
    {promptSource==='project'&&!project.prompt?.confirmed&&<p className="notice">项目 Prompt 尚未确认。可以直接输入，或前往编写页确认项目 Prompt。</p>}
    <details><summary>将发送的照片 Prompt</summary><p className="prompt-text">{(promptSource==='direct'?directPrompt.trim():project.prompt)&&submissionText||'尚无可提交的 Prompt'}</p></details>
   </aside>
  </div>
  <PromptQualityPanel key={`${project.id}:${constraintMode}:${promptSource}`} project={project} constraintMode={constraintMode}
   text={promptSource==='direct'?directPrompt:constraintMode==='free'?project.prompt?.compiled_prompt??'':undefined}/>
 </section>}
 {view==='history'&&<section><div className="section-heading"><div><div className="eyebrow">图片与 Prompt 版本分别保留</div><h1>照片历史</h1></div><button className="text-danger" disabled={busy} onClick={()=>confirmation('删除这个照片项目？','Prompt、版本、图片资产与任务将删除，关联本机草稿也会清除。已有备份不会自动改变。',()=>removeProject(project.id))}>删除照片项目</button></div>{!assets.length?<p className="empty-inline">暂无图片。生成后在这里保存预览、Prompt 版本与模型参数。</p>:<div className="photo-history">{assets.map(a=><article className="card" key={a.id}><PhotoPreview asset={a} compact/><div className="actions"><button onClick={()=>{changeConstraintMode(a.constraint_mode??'project');setPreviewId(a.id);setView('image')}}>查看这张图片</button><button onClick={()=>void perform(()=>download(a.download_url.replace(/^\/api/,''),`照片-${a.id}.${imageExtension(a.mime_type)}`),'历史图片已下载。')}>下载历史图片</button></div><details><summary>生成时使用的 Prompt 与参数</summary><p className="prompt-text">{a.prompt_text}</p><Pretty value={a.settings_snapshot}/></details><PhotoFeedback asset={a}/></article>)}</div>}<h2 style={{marginTop:35}}>Prompt 版本</h2>{revisions.map(r=><article className="card" key={r.version}><div className="section-heading"><h3>版本 {r.version}</h3>{r.version===project.current_revision?<Tag>当前版本</Tag>:<button disabled={busy} onClick={()=>confirmation(`恢复照片 Prompt 版本 ${r.version}？`,'恢复会创建新版本，并需要重新确认 Prompt。已有图片及其生成参数保持历史记录。',async()=>{const p=await api<PhotoProject>(`/photo-projects/${project.id}/revisions/${r.version}/restore`,'POST',{base_revision:project.current_revision});putProject(p);await refresh(p.id)})}>恢复照片版本</button>}</div><p className="photo-small-info">{r.source} · {new Date(r.created_at).toLocaleString('zh-CN')}</p><p className="prompt-text">{r.prompt?.compiled_prompt??'项目初始化，尚无 Prompt'}</p></article>)}</section>}
 {view==='runs'&&<section><div className="eyebrow">文字与图片调用分别记录</div><h1>照片运行记录</h1>{!runs.length&&<p className="empty-inline">还没有运行任务。</p>}{runs.map(r=><article className="card photo-task-card" key={r.id}><div className="section-heading"><h2>{photoKindLabel[r.kind]}</h2><Tag tone={r.status==='failed'?'warning':''}>{statusLabel[r.status]??r.status}</Tag></div><p className="photo-small-info">{r.mode==='fixture'?(r.kind==='photo_image'?'占位图，非 AI 照片':'示例文字'):'真实模型'} · 项目版本 {r.base_revision} · {new Date(r.created_at).toLocaleString('zh-CN')}</p><div className="metrics"><span>输入 Token <strong>{r.usage.input_tokens??'未知'}</strong></span><span>输出 Token <strong>{r.usage.output_tokens??'未知'}</strong></span><span>费用 <strong>{cost(r)}</strong></span></div><p className="photo-small-info">耗时：{r.elapsed_seconds==null?'未知':`${r.elapsed_seconds} 秒`}</p>{r.error&&<p className="notice">{r.error.message}</p>}{r.kind==='photo_image'&&['failed','interrupted'].includes(r.status)&&r.image_receipt?.available&&<div className="actions"><button disabled={busy||running.length>0} onClick={()=>void recoverImage(r)}>重新下载结果（不重新生成）</button><p className="photo-small-info">已有结果凭据，仅下载并保存已生成图片，不发起新的生成调用。链接失效会明确报错，不自动重新生成。</p></div>}{r.kind==='photo_image_recovery'&&<p className="photo-small-info">此任务只恢复下载，新增生成费用为 0；网络传输成本取决于服务商。原生成任务的用量记录保留。</p>}<details><summary>执行步骤、用量与结果</summary><Pretty value={{steps:r.steps,usage:r.usage,result:r.result,error:r.error}}/></details></article>)}</section>}
 </>}
 </main></div>
 {generationRequest&&<PhotoGenerationDialog request={generationRequest} busy={busy} attempted={generationAttempted} error={generationError} onCancel={closeGeneration} onApprove={accepted=>void approveAndGenerate(accepted)}/>}
 {confirm&&<dialog ref={dialog} onCancel={()=>setConfirm(null)} aria-labelledby="photo-confirm-title"><h2 id="photo-confirm-title">{confirm.title}</h2><p>{confirm.body}</p><div className="actions"><button autoFocus disabled={busy} onClick={()=>setConfirm(null)}>取消</button><button className="danger" disabled={busy} onClick={()=>void perform(confirm.action,'照片操作已完成。').then(ok=>{if(ok)setConfirm(null)})}>确认</button></div></dialog>}
 </div>;
}
function PhotoProposalCard({proposal,current,busy,onApply,onDismiss}:{proposal:PhotoProposal;current:PhotoProject;busy:boolean;onApply:()=>void;onDismiss:()=>void}){
 const stale=proposal.base_revision!==current.current_revision;
 return <article className="proposal-card" data-testid="photo-proposal"><div className="section-heading"><h2>照片 Prompt 候选 · {({faithful:'忠实还原',cinematic:'电影叙事',commercial:'商业画面'} as Record<string,string>)[proposal.creative_direction??'faithful']}</h2><Tag tone="warning">{stale?'基础版本已变化':'待应用'}</Tag></div><p className="photo-small-info">基于照片版本 {proposal.base_revision}，尚未替换正式 Prompt。{proposal.prompt.generation_mode==='fixture'?' 此候选为示例文字。':''}</p><p className="prompt-text">{proposal.prompt.compiled_prompt}</p><details><summary>查看照片 Prompt 修改对比</summary><div className="photo-proposal-compare"><section><h3>当前已保存</h3><pre>{current.prompt?.compiled_prompt??'尚无 Prompt'}</pre></section><section><h3>候选内容</h3><pre>{proposal.prompt.compiled_prompt}</pre></section></div><Pretty value={proposal.diff}/></details><div className="actions"><button className="primary" disabled={busy||stale} onClick={onApply}>应用照片候选</button><button disabled={busy} onClick={onDismiss}>放弃照片候选</button></div>{stale&&<p className="notice">请根据当前版本重新扩写。旧候选不会覆盖新修改。</p>}</article>;
}
function PhotoPreview({asset,compact=false}:{asset:PhotoAsset;compact?:boolean}){
 const [failed,setFailed]=useState(false);useEffect(()=>setFailed(false),[asset.id]);
 return <figure style={{margin:0}}>{failed?<p className="notice">图片预览读取失败，可刷新项目后重试。</p>:<img className="photo-image-preview" src={asset.preview_url} alt={asset.mode==='fixture'?'离线占位图，非 AI 照片':`生成照片：${asset.prompt_text.slice(0,120)}`} onError={()=>setFailed(true)}/>}<figcaption className="photo-generated-caption"><Tag tone={asset.mode==='fixture'?'warning':'success'}>{asset.mode==='fixture'?'离线占位图，非 AI 照片':'模型生成图片'}</Tag><p style={{margin:'10px 0 0'}}>{photoConstraintLabels[asset.constraint_mode??'project']} · {asset.size} · {asset.model} · {asset.prompt_source==='direct'?`直接输入 Prompt · 项目版本 ${asset.source_project_revision??'未知'}`:`使用项目 Prompt 版本 ${asset.prompt_revision??'未知'}`}{!compact&&` · ${new Date(asset.created_at).toLocaleString('zh-CN')}`}</p></figcaption></figure>;
}

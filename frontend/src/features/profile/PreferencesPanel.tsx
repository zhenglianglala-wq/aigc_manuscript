import {useEffect,useRef,useState} from 'react';
import {Field,Tag} from '../../components/UI';
import type {WorkspacePreferences} from '../../domain/preferences';
import '../chat/session-history.css';

type PreferencesPanelProps={preferences:WorkspacePreferences;busy:boolean;onSave:(preferences:WorkspacePreferences)=>Promise<boolean>};
const copyPreferences=(value:WorkspacePreferences):WorkspacePreferences=>({theme:value.theme,reduce_motion:value.reduce_motion,solid_material:value.solid_material,photo_style:value.photo_style,photo_aspect_ratio:value.photo_aspect_ratio,photo_direction:value.photo_direction,video_performance_mode:value.video_performance_mode});
const signature=(value:WorkspacePreferences)=>JSON.stringify(copyPreferences(value));
export function PreferencesPanel({preferences,busy,onSave}:PreferencesPanelProps){
 const [draft,setDraft]=useState(()=>copyPreferences(preferences)),[baseline,setBaseline]=useState(()=>copyPreferences(preferences));
 const [submitting,setSubmitting]=useState(false),[incomingChanged,setIncomingChanged]=useState(false),[feedback,setFeedback]=useState<{text:string;error:boolean}|null>(null);
 const draftRef=useRef(draft),baselineRef=useRef(baseline),inFlight=useRef(false);
 const incomingSignature=signature(preferences),dirty=signature(draft)!==signature(baseline),disabled=busy||submitting;
 useEffect(()=>{
  const next=copyPreferences(preferences);if(signature(next)===signature(baselineRef.current)){setIncomingChanged(false);return;}
  if(signature(draftRef.current)===signature(baselineRef.current)||signature(next)===signature(draftRef.current)){draftRef.current=next;baselineRef.current=next;setDraft(next);setBaseline(next);setIncomingChanged(false);}
  else setIncomingChanged(true);
 },[incomingSignature]);
 const update=<K extends keyof WorkspacePreferences>(key:K,value:WorkspacePreferences[K])=>{const next={...draftRef.current,[key]:value};draftRef.current=next;setDraft(next);setFeedback(null)};
 const restore=()=>{const saved=copyPreferences(preferences);draftRef.current=saved;baselineRef.current=saved;setDraft(saved);setBaseline(saved);setIncomingChanged(false);setFeedback({text:'已恢复本机服务保存的偏好。',error:false})};
 async function save(){
  if(disabled||inFlight.current||!dirty||!draftRef.current.photo_style.trim())return;const submitted=copyPreferences(draftRef.current);inFlight.current=true;setSubmitting(true);setFeedback(null);
  try{if(await onSave(submitted)){baselineRef.current=submitted;setBaseline(submitted);setIncomingChanged(false);setFeedback({text:'偏好已保存到本机服务，重启后仍可读取。',error:false});}else setFeedback({text:'保存未完成，当前编辑已保留。',error:true});}
  catch(error){setFeedback({text:error instanceof Error?error.message:'保存失败，当前编辑已保留。',error:true});}
  finally{inFlight.current=false;setSubmitting(false);}
 }
 return <section className="preferences-panel" aria-labelledby="workspace-preferences-title"><header className="preferences-panel__heading"><div><div className="eyebrow">工作台偏好</div><h2 id="workspace-preferences-title">外观与创作默认项</h2></div><Tag tone={dirty?'':'success'}>{dirty?'有未保存编辑':'本机服务已保存'}</Tag></header><p className="preferences-panel__intro">偏好由本机服务持久保存，重启后可读取。保存不会调用模型。</p>
  <form onSubmit={e=>{e.preventDefault();void save()}}><fieldset className="preferences-panel__section" disabled={disabled}><legend>界面外观</legend><Field label="界面主题" hint="保存后应用到工作台。"><select value={draft.theme} onChange={e=>update('theme',e.target.value as WorkspacePreferences['theme'])}><option value="light">浅色</option><option value="dark">深色</option></select></Field><label className="check"><input type="checkbox" checked={draft.reduce_motion} onChange={e=>update('reduce_motion',e.target.checked)}/>减少动态效果</label><label className="check"><input type="checkbox" checked={draft.solid_material} onChange={e=>update('solid_material',e.target.checked)}/>使用实色材质</label><p className="preferences-panel__help">减少透明度或动效时，保留焦点、选中状态与操作反馈。</p></fieldset>
   <fieldset className="preferences-panel__section" disabled={disabled}><legend>照片默认项</legend><Field label="默认照片风格"><input required minLength={1} maxLength={200} value={draft.photo_style} onChange={e=>update('photo_style',e.target.value)} placeholder="例如：自然纪实摄影"/></Field><div className="preferences-panel__grid"><Field label="默认照片画幅"><select value={draft.photo_aspect_ratio} onChange={e=>update('photo_aspect_ratio',e.target.value as WorkspacePreferences['photo_aspect_ratio'])}><option value="1:1">1:1 · 方形</option><option value="3:2">3:2 · 横向</option><option value="2:3">2:3 · 纵向</option></select></Field><Field label="默认照片方向"><select value={draft.photo_direction} onChange={e=>update('photo_direction',e.target.value as WorkspacePreferences['photo_direction'])}><option value="faithful">忠实原意</option><option value="cinematic">电影叙事</option><option value="commercial">商业视觉</option></select></Field></div></fieldset>
   <fieldset className="preferences-panel__section" disabled={disabled}><legend>视频表演默认项</legend><Field label="默认视频表演模式"><select value={draft.video_performance_mode} onChange={e=>update('video_performance_mode',e.target.value as WorkspacePreferences['video_performance_mode'])}><option value="standard">标准表演</option><option value="emotional_micro">情绪与细微表演</option></select></Field><p className="preferences-panel__help">作为后续创作的默认选择，已有项目与草稿按其保存的设定执行。</p></fieldset>
   {incomingChanged&&<p className="session-history__notice">服务中保存的偏好有更新，当前编辑未被覆盖。可恢复已保存值，或保存当前表单。</p>}<footer className="preferences-panel__footer"><div className="session-history__actions"><button className="primary" type="submit" disabled={disabled||!dirty||!draft.photo_style.trim()}>{submitting?'正在保存…':'保存工作台偏好'}</button><button type="button" disabled={disabled||(!dirty&&!incomingChanged)} onClick={restore}>恢复已保存偏好</button></div><p className="preferences-panel__help">保存默认项不会重写已有 Prompt，也不会自动发起生成。</p></footer>
  </form>{feedback&&<p className={`session-history__feedback ${feedback.error?'is-error':''}`} role={feedback.error?'alert':'status'}>{feedback.text}</p>}
 </section>;
}
export default PreferencesPanel;

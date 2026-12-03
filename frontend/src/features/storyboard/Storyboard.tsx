import {useEffect,useState} from 'react';
import type {Beat,Project,Shot} from '../../domain/types';
import {timecode} from '../../domain/types';
import {Detail,Empty,Field,Tag} from '../../components/UI';
import {PolishedPrompts} from './PolishedPrompts';
import type {CopyPrompt} from './PolishedPrompts';
export const editableBeatFields=['visual','action','camera','dialogue','sound','continuity'] as const;
const labels:Record<string,string>={visual:'画面',action:'动作',camera:'镜头',dialogue:'对白 / 旁白',sound:'声音',continuity:'衔接说明'};
export function BeatEditor({beat,project,onSave,busy}:{beat:Beat;project:Project;onSave:(second:number,changes:Record<string,string>,base:number)=>Promise<number|null>;busy:boolean}){
 const key=`studio:beat:${project.id}:${beat.start_second}`;
 const [draft,setDraft]=useState<{base:number;values:Record<string,string>}>(()=>{try{const cached=localStorage.getItem(key);if(cached)return JSON.parse(cached)}catch{}return {base:project.current_revision,values:Object.fromEntries(editableBeatFields.map(f=>[f,beat[f]]))}});
 useEffect(()=>{if(!localStorage.getItem(key))setDraft({base:project.current_revision,values:Object.fromEntries(editableBeatFields.map(f=>[f,beat[f]]))})},[project.current_revision,beat,key]);
 const dirty=editableBeatFields.some(f=>draft.values[f]!==beat[f]);
 return <form className="beat-editor" onSubmit={async e=>{e.preventDefault();const submitted=draft;const revision=await onSave(beat.start_second,submitted.values,submitted.base);if(revision===null)return;const raw=localStorage.getItem(key);if(raw&&raw!==JSON.stringify(submitted)){const latest=JSON.parse(raw) as {base:number;values:Record<string,string>};const kept={...latest,base:revision};localStorage.setItem(key,JSON.stringify(kept));setDraft(kept)}else localStorage.removeItem(key)}}><div className="section-heading"><h3>{timecode(beat.start_second)}–{timecode(beat.end_second)}</h3>{dirty&&<Tag>未保存草稿</Tag>}</div>{draft.base!==project.current_revision&&dirty&&<p className="notice">项目版本已变化，草稿保留。保存可能出现冲突，请与当前内容比较。</p>}
 {editableBeatFields.map(f=><Field key={f} label={labels[f]}><textarea rows={f==='visual'?3:2} value={draft.values[f]??''} onChange={e=>{const next={...draft,values:{...draft.values,[f]:e.target.value}};setDraft(next);localStorage.setItem(key,JSON.stringify(next))}}/></Field>)}
 <div className="actions"><button className="primary" disabled={busy||!dirty} type="submit">{busy?'正在保存…':'保存这一秒'}</button>{dirty&&<button type="button" onClick={()=>{localStorage.removeItem(key);setDraft({base:project.current_revision,values:Object.fromEntries(editableBeatFields.map(f=>[f,beat[f]]))})}}>恢复当前内容</button>}</div><details><summary>这一秒的 Prompt</summary><p className="prompt-text">{beat.prompt}</p></details></form>
}
type StoryboardProps={
 project:Project;
 selected:string|null;
 onSelect:(shot:Shot)=>void;
 onGenerate:()=>void;
 onPolish:(shot:Shot)=>void;
 onCopy:CopyPrompt;
 polishUnavailable?:string;
 busy:boolean;
};
export function Storyboard({project,selected,onSelect,onGenerate,onPolish,onCopy,polishUnavailable,busy}:StoryboardProps){
 if(!project.document.shots.length)return <Empty title="把故事变成连续画面">确认故事后，生成分镜与逐秒剧本。<br/><button className="primary" disabled={!project.document.story?.confirmed||busy} onClick={onGenerate}>生成分镜</button></Empty>;
 return <section>
  <div className="section-heading"><div><div className="eyebrow">连续分镜 · 精细到每一秒</div><h1>让画面自然发生</h1></div><Tag>{project.brief.duration_seconds} 秒 · {project.document.shots.length} 个分镜</Tag></div>
  <div className="timeline-strip" aria-label="分镜时间轴">
   {project.document.shots.map((shot,i)=><button key={shot.id} aria-pressed={selected===shot.id} className={selected===shot.id?'active':''} onClick={()=>onSelect(shot)}><span>镜头 {i+1}</span><small>{timecode(shot.start_second)}—{timecode(shot.end_second)}</small></button>)}
  </div>
  <div className="shot-list">
   {project.document.shots.map((shot,i)=>{
    const active=selected===shot.id;
    const polish=project.document.prompt_polishes?.[shot.id];
    return <article key={shot.id} className={`shot-card ${active?'selected':''}`}>
     <button className="shot-select" onClick={()=>onSelect(shot)} aria-label={`编辑镜头 ${i+1}`}><span className="shot-number">{String(i+1).padStart(2,'0')}</span><span><strong>镜头 {i+1}</strong><small>{timecode(shot.start_second)}—{timecode(shot.end_second)}</small></span><span aria-hidden="true">↗</span></button>
     <p>{project.document.beats.find(b=>b.start_second===shot.start_second)?.visual}</p>
     <p className="muted">{shot.continuity}</p>
     {active&&<div className="shot-polish-action">
      <button type="button" className={polish?'':'primary'} disabled={busy||Boolean(polishUnavailable)} onClick={()=>onPolish(shot)}>{polish?'重新润色图片与视频 Prompt':'润色图片与视频 Prompt'}</button>
      <p className="muted">{polishUnavailable??'润色使用该分镜已保存的六字段和故事设定。'}</p>
     </div>}
     {polish&&<Detail title="已应用的图片与视频 Prompt" open={active}><PolishedPrompts polish={polish} onCopy={onCopy}/></Detail>}
     <Detail title="规则编译的分镜 Prompt"><p className="prompt-text">{shot.prompt}</p></Detail>
    </article>;
   })}
  </div>
 </section>;
}

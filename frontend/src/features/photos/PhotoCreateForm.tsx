import {useState} from 'react';
import {Field} from '../../components/UI';
import type {PhotoBrief} from './types';
import './photo-create.css';
import {useWorkspacePreferences} from '../../components/WorkspacePreferences';

type PhotoCreateDraft={title:string;description:string;style:string;aspect_ratio:PhotoBrief['aspect_ratio'];must:string;avoid:string};
const draftKey='studio:photo-create';
const defaults:PhotoCreateDraft={title:'',description:'',style:'写实摄影',aspect_ratio:'1:1',must:'',avoid:''};
const examples=[
 {id:'portrait',title:'人像日常',tag:'人物 · 情绪',description:'雨后的咖啡馆窗边，一位穿深绿毛衣的女孩抱着橘猫。午后的侧光落在木桌上，保留自然的神态和安静的生活气息。',mark:'01'},
 {id:'still-life',title:'产品静物',tag:'材质 · 细节',description:'一只透明玻璃香水瓶放在浅色石台上，瓶身带有细小水珠。柔和侧光透过玻璃，在台面留下清楚的折射光影，构图简洁，突出材质。',mark:'02'},
 {id:'landscape',title:'自然风景',tag:'空间 · 光线',description:'清晨薄雾中的湖畔，一艘小木船停在岸边。远处山脊层层淡去，低角度晨光轻轻照亮水面，画面开阔、平静，保留真实自然的色彩。',mark:'03'},
] as const;
function readDraft():PhotoCreateDraft{
 try{
  const raw=localStorage.getItem(draftKey);if(!raw)return {...defaults};
  const saved=JSON.parse(raw);if(!saved||typeof saved!=='object')return {...defaults};
  return {...defaults,...Object.fromEntries(Object.keys(defaults).filter(key=>typeof saved[key]==='string').map(key=>[key,saved[key]])),aspect_ratio:['1:1','3:2','2:3'].includes(saved.aspect_ratio)?saved.aspect_ratio:defaults.aspect_ratio};
 }catch{return {...defaults};}
}
export default function PhotoCreateForm({busy,onCreate}:{busy:boolean;onCreate:(title:string,brief:PhotoBrief)=>Promise<boolean>}){
 const {preferences}=useWorkspacePreferences();
 const [draft,setDraft]=useState<PhotoCreateDraft>(()=>{const saved=localStorage.getItem(draftKey);return saved?readDraft():{...defaults,style:preferences.photo_style,aspect_ratio:preferences.photo_aspect_ratio}});
 const update=<K extends keyof PhotoCreateDraft>(field:K,value:PhotoCreateDraft[K])=>setDraft(current=>{const next={...current,[field]:value};localStorage.setItem(draftKey,JSON.stringify(next));return next});
 const useExample=(description:string)=>setDraft(current=>{if(current.description.length>0)return current;const next={...current,description};localStorage.setItem(draftKey,JSON.stringify(next));return next});
 const hasDescription=draft.description.length>0;
 const selectedExample=examples.find(example=>example.description===draft.description);
 return <section className="photo-create" aria-labelledby="photo-create-heading">
  <header className="photo-create__hero"><div><div className="eyebrow">照片创作 · 新建项目</div><h1 id="photo-create-heading">把一个想法，变成一张照片。</h1><p>先记录你想看到的画面，再丰富 Prompt，或直接使用已有 Prompt 生成图片。</p></div><div className="photo-create__hero-note"><span className="photo-create__note-icon" aria-hidden="true">✦</span><span>想法先保存<br/><strong>生成由你单独发起</strong></span></div></header>
  <div className="photo-create__layout">
   <div className="photo-create__editor">
    <section className="photo-create__examples" aria-labelledby="photo-examples-title"><div className="photo-create__section-title"><h2 id="photo-examples-title">找一个灵感起点</h2><span>只填入简介</span></div><div className="photo-create__example-grid">{examples.map(example=><button className={`photo-create__example ${selectedExample?.id===example.id?'is-selected':''}`} type="button" key={example.id} disabled={busy||hasDescription} onClick={()=>useExample(example.description)} aria-label={`使用${example.title}示例`}><span className="photo-create__example-number" aria-hidden="true">{example.mark}</span><strong>{example.title}</strong><small>{example.tag}</small><span className="photo-create__example-arrow" aria-hidden="true">↗</span></button>)}</div><p className="photo-create__example-help" role="status">{selectedExample?`已填入「${selectedExample.title}」示例，你可以自由修改。`:hasDescription?'已保留你的简介。如需试用示例，请先清空简介。':'点击示例填入一段场景描述，也可以直接写下自己的想法。'}</p></section>
    <form className="photo-create__form" onSubmit={async e=>{e.preventDefault();const {description,style,aspect_ratio}=draft;if(await onCreate(draft.title,{description,style,aspect_ratio,must_include:draft.must.split('\n').map(x=>x.trim()).filter(Boolean),must_avoid:draft.avoid.split('\n').map(x=>x.trim()).filter(Boolean)}))localStorage.removeItem(draftKey)}}>
     <div className="photo-create__section-title"><h2>描述你的画面</h2><span>一句话也可以</span></div>
     <Field label="照片简短介绍" hint="描述主体、场景或想表达的情绪；1–6000 字符。"><textarea disabled={busy} required rows={7} minLength={1} maxLength={6000} value={draft.description} onChange={e=>update('description',e.target.value)} placeholder="谁在什么地方？正在做什么？画面给你怎样的感觉？"/></Field><div className="photo-create__draft-meta"><span>草稿自动保存在本机浏览器</span><span>{draft.description.length} / 6000</span></div>
     <div className="form-grid"><Field label="照片画幅"><select disabled={busy} value={draft.aspect_ratio} onChange={e=>update('aspect_ratio',e.target.value as PhotoBrief['aspect_ratio'])}><option>1:1</option><option>3:2</option><option>2:3</option></select></Field><Field label="照片风格"><input disabled={busy} required maxLength={200} value={draft.style} onChange={e=>update('style',e.target.value)}/></Field></div>
     <details><summary>更多照片设定</summary><div className="detail-body"><Field label="照片项目名称"><input disabled={busy} maxLength={120} value={draft.title} onChange={e=>update('title',e.target.value)} placeholder="给这次创作起个名字"/></Field><Field label="照片中必须出现" hint="每行一项"><textarea disabled={busy} rows={3} value={draft.must} onChange={e=>update('must',e.target.value)}/></Field><Field label="照片中避免出现" hint="每行一项"><textarea disabled={busy} rows={3} value={draft.avoid} onChange={e=>update('avoid',e.target.value)}/></Field></div></details>
     <footer className="photo-create__submit"><button className="primary" disabled={busy}>{busy?'正在创建…':'创建照片项目'}</button><p>创建项目不会调用模型。<br/>Prompt 扩写与图片生成分别操作。</p></footer>
    </form>
   </div>
   <aside className="photo-create__companion" aria-label="照片创作结构参考">
    <section className="photo-create__outline"><div className="photo-create__section-title"><h2>你的画面草图</h2><span>结构示意</span></div><div className="photo-create__composition"><div className="photo-create__frame" style={{aspectRatio:draft.aspect_ratio.replace(':',' / '),width:draft.aspect_ratio==='3:2'?'237px':draft.aspect_ratio==='2:3'?'105px':'158px'}} role="img" aria-label={`${draft.aspect_ratio}画幅与三分构图参考示意`}><div className="photo-create__grid" aria-hidden="true">{Array.from({length:9},(_,i)=><span key={i}/>)}</div><span className="photo-create__frame-caption" aria-hidden="true">主体</span><i className="photo-create__frame-point" aria-hidden="true"/></div><span className="photo-create__frame-ratio">{draft.aspect_ratio}</span></div><p className="photo-create__diagram-note">仅作画幅与构图参考</p><dl className="photo-create__brief-preview"><div><dt>画面想法</dt><dd className={draft.description?'':'is-placeholder'}>{draft.description||'你的简介会显示在这里，先确定最重要的主体与场景。'}</dd></div><div><dt>视觉风格</dt><dd>{draft.style||'待填写'}</dd></div><div><dt>画面比例</dt><dd>{draft.aspect_ratio} · {draft.aspect_ratio==='1:1'?'方形':draft.aspect_ratio==='3:2'?'横向':'纵向'}</dd></div></dl></section>
    <section className="photo-create__writing-guide"><div className="photo-create__section-title"><h2>让 Prompt 更具体</h2><span>创作提示</span></div><ol><li><span>01</span><div><strong>主体与动作</strong><p>谁或什么是画面中心？保留最有辨识度的细节。</p></div></li><li><span>02</span><div><strong>场景与构图</strong><p>交代地点、前后景与留白，让画面有清楚的层次。</p></div></li><li><span>03</span><div><strong>光线与质感</strong><p>描述光的方向与软硬，以及你希望看到的材质。</p></div></li></ol><div className="photo-create__guide-footer"><span aria-hidden="true">↗</span><p>创建后可逐项编辑 Prompt；已有完整 Prompt 也可以直接生图。</p></div></section>
   </aside>
  </div>
 </section>;
}

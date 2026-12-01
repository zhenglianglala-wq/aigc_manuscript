import type {PhotoAsset,PhotoProject} from './types';

export function CompositionStudy(){
 return <div className="composition-study"><div className="study-grid" aria-hidden="true"><span className="study-orbit"/><span className="study-block"/><span className="study-ball"/><span className="study-horizon"/></div><div className="study-caption"><span>画面构思</span><span>布局示意 · 非生成照片</span></div></div>;
}

export default function PhotoProjectOverview({project,assets,pending,onGenerate,onHistory}:{project:PhotoProject;assets:PhotoAsset[];pending:number;onGenerate:()=>void;onHistory:()=>void}){
 const photos=assets.filter(a=>a.mode!=='fixture');
 const placeholders=assets.length-photos.length;
 const latest=photos[0];
 const steps=[{title:'描述想法',detail:'主体与场景',done:true},{title:'确认 Prompt',detail:project.prompt?.confirmed?'已确认':project.prompt?'待确认':'等待扩写',done:!!project.prompt?.confirmed},{title:'生成照片',detail:photos.length?`${photos.length} 张照片`:placeholders?`${placeholders} 张占位图`:'独立生成',done:photos.length>0}];
 return <section className="photo-overview" aria-label="照片项目概览"><div className="photo-overview-copy"><div className="studio-kicker"><span/> PHOTO STUDIO <span className="overview-version">V{project.current_revision}</span></div><h1>让画面，<br/>先在文字里成形。</h1><p>从主体、空间到光线，把一个想法整理成可编辑、可追溯的生成 Prompt。</p><ol className="studio-steps">{steps.map((step,i)=><li key={step.title} className={step.done?'is-done':''}><span className="studio-step-index">{step.done?'✓':`0${i+1}`}</span><div><strong>{step.title}</strong><small>{step.detail}</small></div></li>)}</ol></div><div className="photo-overview-visual">{latest?<figure><img src={latest.preview_url} alt="当前项目最近生成的照片"/><figcaption><span>最近作品</span><button onClick={onHistory}>查看照片历史 ↗</button></figcaption></figure>:<CompositionStudy/>}<div className="overview-visual-footer"><span>{project.brief.style} <span aria-hidden="true">/</span> {project.brief.aspect_ratio}</span><button onClick={onGenerate}>进入图片生成 ↗</button></div></div><div className="studio-facts"><div><span>当前内容</span><strong>{project.prompt?.confirmed?'已确认 Prompt':project.prompt?'Prompt 待确认':'等待编写 Prompt'}</strong></div><div><span>创作候选</span><strong>{pending} <small>项待处理</small></strong></div><div><span>项目照片</span><button onClick={onHistory}>{photos.length} <small>张照片{placeholders?` · ${placeholders} 张占位图`:''} ↗</small></button></div></div></section>;
}

import {Tag} from '../../components/UI';
import type {PromptPolish} from '../../domain/types';

export type CopyPrompt = (text:string, label:string)=>void;

export function PolishedPrompts({polish,onCopy}:{polish:PromptPolish;onCopy?:CopyPrompt}){
 const prompts = [
  {label:'图片 Prompt',text:polish.image_prompt},
  {label:'视频 Prompt',text:polish.video_prompt},
 ];
 return <div className="polished-prompts">
  <Tag tone={polish.mode==='fixture'?'warning':''}>{polish.mode==='fixture'?'离线示例':polish.model??'模型润色'}</Tag>
  {prompts.map(({label,text})=><section key={label}>
   <div className="section-heading">
    <h3>{label}</h3>
    {onCopy&&<button type="button" onClick={()=>onCopy(text,label)}>复制{label}</button>}
   </div>
   <p className="prompt-text">{text}</p>
  </section>)}
 </div>;
}

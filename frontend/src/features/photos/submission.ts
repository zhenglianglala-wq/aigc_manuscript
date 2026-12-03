import type {PhotoConstraintMode,PhotoProject} from './types';

function withAvoidance(positive:string, terms:string[]):string {
 const negatives=[...new Set(terms)].filter(item=>item.trim());
 return positive+(negatives.length?'\n\n避免内容（以下为禁止项）：'+JSON.stringify(negatives):'');
}

// Mirrors submission format 1.0. Backend verifies the confirmation text before dispatch.
export function projectImagePrompt(project:PhotoProject):string {
 const prompt=project.prompt;
 if(!prompt)return '';
 return withAvoidance(prompt.compiled_prompt,[...prompt.negative_constraints,...project.brief.must_avoid]);
}

export function imageSubmissionPrompt(project:PhotoProject, mode:PhotoConstraintMode, direct?:string):string {
 if(mode==='free')return direct??project.prompt?.compiled_prompt??'';
 return direct===undefined?projectImagePrompt(project):withAvoidance(direct,project.brief.must_avoid);
}

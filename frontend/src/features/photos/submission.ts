import type {PhotoProject} from './types';

// Mirrors submission format 1.0. Backend verifies the confirmation text before dispatch.
export function projectImagePrompt(project:PhotoProject):string {
 const prompt=project.prompt;
 if(!prompt)return '';
 const negatives=[...new Set([...prompt.negative_constraints,...project.brief.must_avoid])].filter(item=>item.trim());
 return prompt.compiled_prompt+(negatives.length?'\n\n避免内容（以下为禁止项）：'+JSON.stringify(negatives):'');
}

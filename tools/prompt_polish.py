"""Build and validate the two submission prompts for one saved shot."""

from backend.schemas import PolishedPrompts
from backend.storage import fingerprint
from backend.store import DomainError
from tools.video_motion import motion_suffix


BEAT_FIELDS = ('start_second', 'end_second', 'visual', 'action', 'camera', 'dialogue',
               'sound', 'continuity', 'character_ids', 'scene_id')
BRIEF_FIELDS = ('style', 'aspect_ratio', 'language', 'must_include', 'must_avoid', 'prompt_profile')


def polish_source(document, brief, shot_id):
    shot = next((item for item in document['shots'] if item['id'] == shot_id), None)
    if not shot:
        raise DomainError('INVALID_REFERENCE', '分镜不属于当前时间轴', 422)
    story = document['story']
    seconds = set(shot['beat_seconds'])
    beats = [beat for beat in document['beats'] if beat['start_second'] in seconds]
    characters = {identifier for beat in beats for identifier in beat['character_ids']}
    scenes = {beat['scene_id'] for beat in beats}
    return {
        'shot': {field: shot[field] for field in ('id', 'start_second', 'end_second')},
        'story': {
            'title': story['title'], 'synopsis': story['synopsis'],
            'characters': [item for item in story['characters'] if item['id'] in characters],
            'scenes': [item for item in story['scenes'] if item['id'] in scenes],
        },
        'brief': {field: brief[field] for field in BRIEF_FIELDS if field in brief},
        'beats': [{field: beat[field] for field in BEAT_FIELDS} for beat in beats],
    }


def prune_polished_prompts(document, brief):
    if 'prompt_polishes' not in document:
        return
    applied = document.pop('prompt_polishes')
    current = {
        shot['id']: applied[shot['id']]
        for shot in document['shots']
        if shot['id'] in applied and applied[shot['id']]['source_fingerprint'] == fingerprint(
            polish_source(document, brief, shot['id'])
        )
    }
    if current:
        document['prompt_polishes'] = current


def assemble_polished_prompts(output, source, mode, model):
    try:
        prompts = PolishedPrompts.model_validate(output).model_dump()
    except ValueError as exc:
        raise DomainError('MODEL_OUTPUT_INVALID', '润色结果须包含有效的图片 Prompt 和视频 Prompt', 422) from exc
    if prompts['image_prompt'] == prompts['video_prompt']:
        raise DomainError('MODEL_OUTPUT_INVALID', '图片 Prompt 和视频 Prompt 必须分别撰写', 422)
    exclusions = source['brief'].get('must_avoid', [])
    if any(term in prompt for prompt in prompts.values() for term in exclusions):
        raise DomainError('MODEL_OUTPUT_INVALID', '润色正文包含项目禁止项，请重新生成', 422)
    prompts['video_prompt'] += motion_suffix(source['brief'])
    if exclusions:
        avoid_line = '\n\n避免内容：' + '、'.join(exclusions) + '。'
        prompts = {key: prompt + avoid_line for key, prompt in prompts.items()}
    return {**prompts, 'mode': mode, 'model': model, 'source_fingerprint': fingerprint(source)}

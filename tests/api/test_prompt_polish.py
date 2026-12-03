import csv
import io
import json
from copy import deepcopy
from uuid import uuid4

import httpx
import pytest

from tests.api.test_workflows import apply, project, run, terminal
from tools.prompt_polish import polish_source
from tools.video_motion import motion_suffix


def two_shot_project(client, **brief_changes):
    source = project(client, '冬夜，邮差打开站台上的信箱。', duration=6)
    if brief_changes:
        updated = client.patch(f"/api/projects/{source['id']}", json={
            'base_revision': source['current_revision'],
            'brief': {**source['brief'], **brief_changes},
        })
        assert updated.status_code == 200, updated.text
        source = updated.json()
    source = apply(client, source, run(client, source))
    confirmed = client.post(
        f"/api/projects/{source['id']}/story/confirm",
        json={'base_revision': source['current_revision']},
    )
    assert confirmed.status_code == 200, confirmed.text
    source = confirmed.json()
    source = apply(client, source, run(client, source, 'timeline'))
    assert len(source['document']['shots']) == 2
    return source


def edit_second(client, source, second, **changes):
    response = client.patch(
        f"/api/projects/{source['id']}/beats/{second}",
        json={'base_revision': source['current_revision'], 'changes': changes},
    )
    assert response.status_code == 200, response.text
    return response.json()


def text_transport(client, monkeypatch, source, response_body, *, max_calls=2):
    requests = []
    original_client = httpx.AsyncClient

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json={
            'choices': [{'message': {'content': json.dumps(response_body, ensure_ascii=False)}}],
            'usage': {'prompt_tokens': 71, 'completion_tokens': 22},
        })

    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kwargs: original_client(
        transport=httpx.MockTransport(respond), **kwargs,
    ))
    monkeypatch.setenv('LLM_API_KEY', 'mock-key-not-a-secret')
    monkeypatch.setenv('PAID_CALLS_ENABLED', 'true')
    settings = client.patch('/api/settings/model', json={
        'mode': 'openai-compatible',
        'base_url': 'https://invalid.example/v1',
        'model': 'mock-text-polish',
        'input_price_per_million': 0,
        'output_price_per_million': 0,
    })
    assert settings.status_code == 200, settings.text
    approved = client.post('/api/approvals', json={
        'project_id': source['id'], 'max_calls': max_calls,
    })
    assert approved.status_code == 201, approved.text
    return approved.json()['id'], requests


def test_polish_sends_compact_shot_changes_and_applies_both_prompts(client, monkeypatch):
    source = two_shot_project(client)
    start = {'visual': '首秒的旧站台灯', 'action': '首秒扣住信箱门', 'camera': '首秒齐腰机位',
             'dialogue': '首秒说还没到站', 'sound': '首秒的风声掠过', 'continuity': '首秒保持左手扶门'}
    end = {'visual': '尾秒看见绿色信封', 'action': '尾秒打开信箱门', 'camera': '尾秒稳在近景',
           'dialogue': '尾秒说找到了', 'sound': '尾秒的金属门轻响', 'continuity': '尾秒切前留半拍'}
    source = edit_second(client, source, 0, **start)
    source = edit_second(client, source, 1, **start)
    source = edit_second(client, source, 2, **{**start, 'continuity': ''})
    source = edit_second(client, source, 4, **end)
    source = edit_second(client, source, 5, visual='第六秒属于另一个镜头的唯一标记')
    shot_id = source['document']['shots'][0]['id']
    prompts = {
        'image_prompt': '旧站台灯照亮信箱门边的邮差，齐腰机位凝住手扶门沿的一刻。',
        'video_prompt': '镜头从齐腰机位推进到近景。风声里邮差说“还没到站”，手扶门沿打开信箱，金属门轻响。绿色信封显露时他说“找到了”，画面停留半拍。',
    }
    approval_id, requests = text_transport(client, monkeypatch, source, prompts, max_calls=1)
    endpoint = f"/api/projects/{source['id']}"
    body = {
        'kind': 'prompt_polish', 'shot_id': shot_id,
        'base_revision': source['current_revision'], 'idempotency_key': 'polish-first-shot',
        'approval_id': approval_id,
    }
    response = client.post(f'{endpoint}/runs', json=body)
    assert response.status_code == 202, response.text
    polished = terminal(client, response.json())
    assert polished['status'] == 'succeeded', polished
    assert polished['usage']['input_tokens'] == 71
    assert len(requests) == 1
    assert requests[0].url.path == '/v1/chat/completions'
    provider_body = json.loads(requests[0].content)
    assert provider_body['response_format'] == {'type': 'json_object'}
    model_input = json.loads(provider_body['messages'][-1]['content'])
    model_source = model_input['source']
    assert set(model_input) == {'task', 'source'}
    assert '一条连续运镜轨迹' in provider_body['messages'][0]['content']
    assert model_source['duration_seconds'] == 5
    selected_beats = {beat['second']: beat for beat in model_source['beats']}
    assert {field: selected_beats[0][field] for field in start} == start
    for field in ('visual', 'camera', 'continuity', 'character_ids', 'scene_id'):
        assert field not in selected_beats[1]
    for field in ('action', 'dialogue', 'sound'):
        assert selected_beats[1][field] == start[field] == selected_beats[2][field]
    assert selected_beats[2]['continuity'] == ''
    assert {field: selected_beats[4][field] for field in end} == end
    assert set(model_source['story']) == {'characters', 'scenes'}
    assert model_source['story']['characters'][0]['description'] == source['document']['story']['characters'][0]['description']
    assert '第六秒属于另一个镜头的唯一标记' not in json.dumps(model_source, ensure_ascii=False)
    full = polish_source(source['document'], source['brief'], shot_id)
    assert len(json.dumps(model_source, ensure_ascii=False).encode()) < len(json.dumps(full, ensure_ascii=False).encode())

    assert client.get(endpoint).json() == source
    proposal = next(item for item in client.get(f'{endpoint}/proposals').json()
                    if item['id'] == polished['proposal_id'])
    assert proposal['status'] == 'pending'
    assert proposal['diff']['polished_shot_id'] == shot_id
    assert proposal['document']['story'] == source['document']['story']
    assert proposal['document']['beats'] == source['document']['beats']
    assert proposal['document']['shots'] == source['document']['shots']
    saved_prompts = proposal['document']['prompt_polishes'][shot_id]
    assert saved_prompts['image_prompt'] == prompts['image_prompt']
    assert saved_prompts['video_prompt'] == prompts['video_prompt'] + motion_suffix(source['brief'], compact=True)
    assert '原生 24 fps' in saved_prompts['video_prompt']
    assert saved_prompts['mode'] == 'openai-compatible'
    assert saved_prompts['model'] == 'mock-text-polish'
    assert saved_prompts['source_fingerprint']

    applied = apply(client, source, polished)
    assert client.get(endpoint).json() == applied
    exported = client.get(f'{endpoint}/exports?format=json')
    assert exported.status_code == 200, exported.text
    assert exported.json()['project']['document']['prompt_polishes'][shot_id] == saved_prompts
    markdown = client.get(f'{endpoint}/exports?format=markdown')
    assert markdown.status_code == 200, markdown.text
    assert all(value in markdown.text for value in prompts.values())
    spreadsheet = client.get(f'{endpoint}/exports?format=csv')
    assert spreadsheet.status_code == 200, spreadsheet.text
    rows = list(csv.DictReader(io.StringIO(spreadsheet.content.decode('utf-8-sig'))))
    assert len(rows) == 6
    assert all({key: row[key] for key in prompts} == {key: saved_prompts[key] for key in prompts} for row in rows[:5])
    assert all(rows[5][key] == '' for key in prompts)

    replay = client.post(f'{endpoint}/runs', json=body)
    assert replay.status_code == 202 and replay.json()['id'] == polished['id']
    assert len(requests) == 1


def test_editing_only_one_shot_invalidates_that_polish_and_restore_recovers_it(client):
    source = two_shot_project(client)
    first, second = [shot['id'] for shot in source['document']['shots']]
    for shot_id in (first, second):
        source = apply(client, source, run(client, source, 'prompt_polish', shot_id=shot_id))
    original = source['document']['prompt_polishes']
    assert set(original) == {first, second}
    assert all(result['mode'] == 'fixture' for result in original.values())

    edited = edit_second(client, source, 5, sound='第六秒更新的车轮声')
    assert edited['document']['prompt_polishes'] == {first: original[first]}
    endpoint = f"/api/projects/{source['id']}"
    exported = client.get(f'{endpoint}/exports?format=json')
    assert exported.status_code == 200, exported.text
    assert exported.json()['project']['document']['prompt_polishes'] == {first: original[first]}

    restored = client.post(
        f"{endpoint}/revisions/{source['current_revision']}/restore",
        json={'base_revision': edited['current_revision']},
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()['document']['prompt_polishes'] == original

    changed_story = client.patch(f'{endpoint}/story', json={
        'base_revision': restored.json()['current_revision'],
        'changes': {'synopsis': '日出后，邮差走进空无一人的站台。'},
    })
    assert changed_story.status_code == 200, changed_story.text
    assert not changed_story.json()['document'].get('prompt_polishes')


@pytest.mark.parametrize('model_output', [
    {'image_prompt': '只有图片内容'},
    {'image_prompt': '同一段文字', 'video_prompt': '同一段文字'},
    {'image_prompt': '邮差站在商标旁', 'video_prompt': '镜头向信箱推进'},
])
def test_invalid_polish_stops_without_saving_a_candidate(client, monkeypatch, model_output):
    source = two_shot_project(client, must_avoid=['商标'])
    shot_id = source['document']['shots'][0]['id']
    approval_id, requests = text_transport(client, monkeypatch, source, model_output)
    endpoint = f"/api/projects/{source['id']}"
    before = client.get(f'{endpoint}/proposals').json()

    result = run(client, source, 'prompt_polish', shot_id=shot_id, approval_id=approval_id)
    assert result['status'] == 'failed', result
    assert result['proposal_id'] is None
    assert len(requests) == 1
    assert client.get(endpoint).json() == source
    assert client.get(f'{endpoint}/proposals').json() == before


def test_polish_preserves_locked_exclusions_in_both_submission_prompts(client, monkeypatch):
    source = two_shot_project(client, must_avoid=['屏幕文字', '商标'])
    shot_id = source['document']['shots'][0]['id']
    proposed = {'image_prompt': '近处是旧站台的信箱', 'video_prompt': '镜头逐渐推向站台信箱'}
    approval_id, requests = text_transport(client, monkeypatch, source, proposed)

    result = run(client, source, 'prompt_polish', shot_id=shot_id, approval_id=approval_id)
    applied = apply(client, source, result)
    assert len(requests) == 1
    saved = applied['document']['prompt_polishes'][shot_id]
    for key, initial in proposed.items():
        assert saved[key].startswith(initial)
        assert all(term in saved[key].removeprefix(initial) for term in source['brief']['must_avoid'])


def test_rewrite_provider_cannot_replace_saved_polished_prompts(client, monkeypatch):
    source = two_shot_project(client)
    shot_id = source['document']['shots'][0]['id']
    source = apply(client, source, run(client, source, 'prompt_polish', shot_id=shot_id))
    original = source['document']['prompt_polishes'][shot_id]
    provider_response = deepcopy(source['document'])
    provider_response['prompt_polishes'][shot_id]['image_prompt'] = '重写模型试图写入的图片描述'
    approval_id, requests = text_transport(client, monkeypatch, source, provider_response)

    generated = run(client, source, 'rewrite', start_second=0, end_second=1,
                    instruction='保持选定秒的画面设置', approval_id=approval_id)
    assert generated['status'] == 'succeeded', generated
    assert len(requests) == 1
    applied = apply(client, source, generated)
    assert applied['document']['prompt_polishes'][shot_id] == original


def test_unknown_shot_is_rejected_before_creating_a_run(client):
    source = two_shot_project(client)
    endpoint = f"/api/projects/{source['id']}"
    before = client.get(f'{endpoint}/runs').json()
    response = client.post(f'{endpoint}/runs', json={
        'kind': 'prompt_polish', 'shot_id': 'shot-unknown',
        'base_revision': source['current_revision'], 'idempotency_key': str(uuid4()),
    })
    assert 400 <= response.status_code < 500, response.text
    assert client.get(f'{endpoint}/runs').json() == before

"""Local reference media contracts: isolated files and fixture/mock models only."""
import base64
import io
import time
from uuid import uuid4

import pytest
from PIL import Image


def image_url(size=(64, 32), color=(220, 40, 20)):
    output = io.BytesIO()
    Image.new('RGB', size, color).save(output, format='JPEG')
    return 'data:image/jpeg;base64,' + base64.b64encode(output.getvalue()).decode()


@pytest.fixture
def references(tmp_path):
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient
    from backend.store import Store, DomainError
    from backend.style_references import register_style_reference_routes
    config = {'mode': 'fixture'}
    app = FastAPI()
    store = Store(tmp_path / 'references')
    app.state.store = store
    tasks = set()
    @app.exception_handler(DomainError)
    async def domain_error(request, error):
        return JSONResponse(status_code=error.status, content={'error': {'code': error.code}})
    @app.get('/api/runs/{run_id}')
    def get_run(run_id: str):
        return store.get('run', run_id)
    @app.get('/api/runs/{run_id}/context')
    def get_context(run_id: str):
        return store.get('context', store.get('run', run_id)['context_id'])
    register_style_reference_routes(app, store, tasks, lambda: config.copy())
    with TestClient(app) as client:
        yield client, config
    store.conn.close()


def upload(c, **fields):
    body = {'name': '参考图', 'media_type': 'image', 'duration_seconds': None,
            'frames': [{'at_seconds': 0, 'data_url': image_url()}], **fields}
    return c.post('/api/style-references', json=body)


def terminal(c, r):
    deadline = time.monotonic() + 5
    while r['status'] not in ('succeeded', 'failed', 'cancelled', 'interrupted'):
        assert time.monotonic() < deadline
        time.sleep(.01)
        r = c.get('/api/runs/' + r['id']).json()
    return r


def analyze(c, item, **fields):
    return c.post(f"/api/style-references/{item['id']}/analyze", json={
        'base_version': item['version'], 'idempotency_key': str(uuid4()), **fields,
    })


def test_upload_read_analysis_confirm_and_delete(references):
    c, _ = references
    response = upload(c, frames=[{'at_seconds': 0, 'data_url': image_url((1600, 800))}])
    assert response.status_code == 201, response.text
    item = response.json()
    assert item['analysis'] is None and item['confirmed'] is False and item['version'] == 1
    assert item['frames'][0]['width'] == 1280
    preview = c.get(item['frames'][0]['url'])
    assert preview.status_code == 200
    with Image.open(io.BytesIO(preview.content)) as image:
        assert image.size == (1280, 640) and not image.getexif()
    assert c.get('/api/style-references').json()[0]['id'] == item['id']
    assert c.get('/api/style-references/' + item['id']).json() == item
    response = analyze(c, item)
    assert response.status_code == 202, response.text
    run = terminal(c, response.json())
    assert run['status'] == 'succeeded', run
    item = c.get('/api/style-references/' + item['id']).json()
    assert item['confirmed'] is False and '离线' in item['analysis']['style']
    assert '1280' in item['analysis']['composition']
    confirmed = c.patch('/api/style-references/' + item['id'], json={
        'base_version': item['version'], 'analysis': item['analysis'], 'confirmed': True,
    })
    assert confirmed.status_code == 200 and confirmed.json()['confirmed'] is True
    stale = c.patch('/api/style-references/' + item['id'], json={
        'base_version': 1, 'analysis': item['analysis'], 'confirmed': True,
    })
    assert stale.status_code == 409
    assert c.delete('/api/style-references/' + item['id']).status_code == 200
    assert not (c.app.state.store.path / 'style-references' / item['id']).exists()
    assert c.get('/api/style-references/' + item['id']).status_code == 404
    deleted_run = c.get('/api/runs/' + run['id']).json()
    assert deleted_run['result'] is None
    assert c.get('/api/runs/' + run['id'] + '/context').json()['valid'] is False


@pytest.mark.parametrize('fields', [
    {'frames': []},
    {'frames': [{'at_seconds': 0, 'data_url': image_url()}] * 7},
    {'frames': [{'at_seconds': 0, 'data_url': 'data:image/jpeg;base64,bm90LWltYWdl'}]},
    {'frames': [{'at_seconds': -1, 'data_url': image_url()}]},
    {'media_type': 'video', 'duration_seconds': None},
    {'media_type': 'video', 'duration_seconds': 121},
    {'frames': [{'at_seconds': 0, 'data_url': image_url((4001, 4000))}]},
    {'media_type': 'video', 'duration_seconds': 1,
     'frames': [{'at_seconds': 2, 'data_url': image_url()}]},
])
def test_invalid_uploads_leave_no_records_or_files(references, fields):
    c, _ = references
    response = upload(c, **fields)
    assert response.status_code == 422, response.text
    assert c.get('/api/style-references').json() == []
    assert not list((c.app.state.store.path / 'style-references').glob('*'))


def test_request_stream_hard_limit(references):
    c, _ = references
    response = c.post('/api/style-references', content=b' ' * (18 * 1024 * 1024 + 1),
                      headers={'Content-Type': 'application/json'})
    assert response.status_code == 413


def test_analysis_idempotency_and_scope_validation(references):
    c, _ = references
    item = upload(c).json()
    body = {'base_version': 1, 'idempotency_key': 'same'}
    url = '/api/style-references/' + item['id'] + '/analyze'
    first = c.post(url, json=body)
    second = c.post(url, json=body)
    assert first.status_code == second.status_code == 202
    assert first.json()['id'] == second.json()['id']
    assert c.post(url, json={**body, 'base_version': 2}).status_code == 409
    assert analyze(c, item, project_id='missing', photo_project_id='missing').status_code == 422
    assert analyze(c, item, project_id='missing').status_code == 404


def test_stale_analysis_result_does_not_overwrite_edit(references, monkeypatch):
    c, config = references
    from backend import style_references
    import asyncio

    started = __import__('threading').Event()
    async def fake_complete(*args, **kwargs):
        started.set()
        await asyncio.sleep(.15)
        return {field: '迟到结果' for field in style_references.Analysis.model_fields}

    monkeypatch.setattr(style_references, 'complete', fake_complete)
    monkeypatch.setattr(style_references, 'preflight', lambda *args: None)
    config.update(mode='openai-compatible')
    item = upload(c).json()
    response = analyze(c, item)
    assert response.status_code == 202
    assert started.wait(2)
    manual = {field: '人工修改' for field in style_references.Analysis.model_fields}
    assert c.patch('/api/style-references/' + item['id'], json={
        'base_version': 1, 'analysis': manual, 'confirmed': True,
    }).status_code == 200
    run = terminal(c, response.json())
    assert run['status'] == 'cancelled'
    assert c.get('/api/style-references/' + item['id']).json()['analysis'] == manual


def test_real_analysis_passes_images_without_persisting_base64(references, monkeypatch):
    c, config = references
    from backend import style_references
    calls = []
    async def fake_complete(*args, **kwargs):
        calls.append(kwargs)
        return {field: '经用户确认前的分析' for field in style_references.Analysis.model_fields}
    monkeypatch.setattr(style_references, 'complete', fake_complete)
    monkeypatch.setattr(style_references, 'preflight', lambda *args: None)
    config.update(mode='openai-compatible')
    item = upload(c).json()
    response = analyze(c, item)
    assert response.status_code == 202
    run = terminal(c, response.json())
    assert run['status'] == 'succeeded', run
    assert calls[0]['image_urls'][0].startswith('data:image/jpeg;base64,')
    rows = c.app.state.store.conn.execute('SELECT value FROM entities').fetchall()
    assert all('data:image/' not in row[0] for row in rows)


def test_archived_analysis_replay_keeps_original_task(references):
    c, _ = references
    from backend.storage import maintain, StoragePolicy
    item = upload(c).json()
    body = {'base_version': item['version'], 'idempotency_key': 'archived-replay'}
    url = f"/api/style-references/{item['id']}/analyze"
    original = terminal(c, c.post(url, json=body).json())
    maintain(c.app.state.store, StoragePolicy(full_contexts=0))
    replay = c.post(url, json=body)
    assert replay.status_code == 202, replay.text
    assert replay.json()['id'] == original['id'] and replay.json()['archived'] is True
    assert len(c.app.state.store.list('run')) == 1


@pytest.mark.parametrize('operation', ['delete', 'edit', 'reanalyze'])
def test_reference_invalidation_cascades_through_chat_and_memories(references, operation):
    c, _ = references
    from backend.store import now
    from context.assembly import assemble
    item = upload(c).json()
    store = c.app.state.store
    with store.tx():
        store.put('project', {'id': 'p', 'current_revision': 1})
        store.put('conversation', {'id': 'conversation', 'project_id': 'p'})
        store.put('context', {'id': 'consumer-context', 'project_id': 'p',
                  'style_reference_ids': [item['id']], 'style_references_snapshot': [{'reference_prompt': '旧风格'}],
                  'message_ids': [], 'memory_ids': [], 'messages': [], 'memories': [],
                  'summary': {'text': ''}, 'valid': True, 'created_at': now()})
        store.put('run', {'id': 'consumer', 'project_id': 'p', 'kind': 'chat',
                  'context_id': 'consumer-context', 'status': 'succeeded', 'request': {},
                  'style_references_snapshot': [{'reference_prompt': '旧风格'}], 'created_at': now()})
        store.put('message', {'id': 'derived', 'project_id': 'p', 'conversation_id': 'conversation',
                  'role': 'assistant', 'run_id': 'consumer', 'content': '旧风格', 'created_at': now()})
        store.put('memory', {'id': 'memory', 'project_id': 'p', 'scope': 'project',
                  'content': '旧风格', 'status': 'confirmed', 'version': 1, 'source_message_ids': ['derived']})
        store.put('context', {'id': 'descendant', 'project_id': 'p', 'message_ids': ['derived'],
                  'memory_ids': ['memory'], 'messages': [], 'memories': [], 'summary': {'text': '旧风格'},
                  'valid': True, 'created_at': now()})
        store.put('run', {'id': 'child-run', 'project_id': 'p', 'kind': 'expand',
                  'context_id': 'descendant', 'status': 'succeeded', 'request': {}, 'created_at': now()})
        store.put('proposal', {'id': 'pending', 'project_id': 'p', 'run_id': 'child-run',
                  'status': 'pending', 'document': {'story': '旧风格'}, 'diff': {}})
    if operation == 'delete':
        assert c.delete('/api/style-references/' + item['id']).status_code == 200
    elif operation == 'edit':
        from backend.style_references import Analysis
        assert c.patch('/api/style-references/' + item['id'], json={
            'base_version': 1, 'analysis': {key: '新版风格' for key in Analysis.model_fields},
            'confirmed': True,
        }).status_code == 200
    else:
        response = analyze(c, item)
        assert response.status_code == 202
        assert terminal(c, response.json())['status'] == 'succeeded'
    assert store.get('context', 'consumer-context')['valid'] is False
    assert 'style_references_snapshot' not in store.get('run', 'consumer')
    assert store.get('message', 'derived')['source_redacted'] is True
    assert store.get('memory', 'memory')['status'] == 'deleted'
    assert store.get('proposal', 'pending')['status'] == 'dismissed'
    assert store.get('context', 'descendant')['valid'] is False
    assert assemble(store, store.project('p'), 'conversation')['messages'] == []


def test_upload_storage_failure_removes_partial_files(references, monkeypatch):
    c, _ = references
    from backend.store import DomainError
    store = c.app.state.store
    original = store.put
    def fail_reference(kind, value):
        if kind == 'style_reference':
            raise DomainError('STORAGE_LIMIT', '测试回滚', 507)
        return original(kind, value)
    monkeypatch.setattr(store, 'put', fail_reference)
    assert upload(c).status_code == 507
    assert store.list('style_reference') == []
    assert not list((store.path / 'style-references').glob('*'))


def test_real_analysis_without_approval_does_not_launch(references):
    c, config = references
    config.update(mode='openai-compatible', key_present=True, paid_calls_enabled=True,
                  model='test-model', base_url='https://example.test/v1')
    item = upload(c).json()
    assert analyze(c, item).status_code == 422
    assert c.app.state.store.list('run') == []


def test_analysis_respects_shared_four_run_limit(references):
    c, _ = references
    item = upload(c).json()
    with c.app.state.store.tx():
        for index in range(4):
            c.app.state.store.put('run', {'id': f'active-{index}', 'status': 'running'})
    assert analyze(c, item).status_code == 429
    assert len(c.app.state.store.list('run')) == 4


def test_video_frames_and_image_zero_duration(references):
    c, _ = references
    image = upload(c, duration_seconds=0)
    assert image.status_code == 201
    video = upload(c, media_type='video', duration_seconds=10,
                   frames=[{'at_seconds': time, 'data_url': image_url()} for time in (0, 9)])
    assert video.status_code == 201, video.text
    item = video.json()
    assert item['sampling_method'] == 'browser_keyframes'
    assert item['original_video_retained'] is False
    assert len(item['frames']) == 2
    assert [p.suffix for p in (c.app.state.store.path / 'style-references' / item['id']).iterdir()] == ['.jpg', '.jpg']


def test_registered_app_reference_integration(client):
    response = upload(client)
    assert response.status_code == 201, response.text
    item = response.json()
    response = analyze(client, item)
    assert response.status_code == 202, response.text
    run = terminal(client, response.json())
    assert run['status'] == 'succeeded', run
    snapshot = client.get(f"/api/runs/{run['id']}/context").json()
    assert snapshot['style_reference_ids'] == [item['id']] and snapshot['valid'] is True
    assert client.get('/api/style-references/' + item['id']).json()['confirmed'] is False

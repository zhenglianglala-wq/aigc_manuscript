from hashlib import sha256

from backend.store import now, uid
from tests.api.test_workflows import chat, conversation, project, run


def messages(client, session):
    return client.get(f"/api/conversations/{session['id']}/messages").json()


def test_source_deletion_repairs_reply_and_preserves_unrelated_audit_input(client):
    p = project(client)
    session = conversation(client, p)
    first = chat(client, session, '人物穿蓝色外套。')
    second = chat(client, session, '背景音乐用钢琴。')
    items = messages(client, session)
    deleted = next(m for m in items if m['role'] == 'user' and m['run_id'] == first['id'])
    response = next(m for m in items if m['role'] == 'assistant' and m['run_id'] == second['id'])
    store = client.app.state.store
    with store.tx():
        response['content'] = '人物穿蓝色外套，伴随钢琴音乐走进车站。'
        store.put('message', response)

    assert client.delete(f"/api/messages/{deleted['id']}").status_code == 200
    repaired = next(m for m in messages(client, session) if m['id'] == response['id'])
    assert '背景音乐用钢琴' in repaired['content']
    assert '蓝色外套' not in repaired['content']
    assert repaired['source_repair']['method'] == 'independent_sources'
    removed_hash = sha256(deleted['content'].encode()).hexdigest()
    assert store.get('content', removed_hash, False) is None
    context = client.get(f"/api/runs/{second['id']}/context").json()
    assert context['valid'] is False
    assert [m['content'] for m in context['messages']] == ['背景音乐用钢琴。']
    run = client.get(f"/api/runs/{second['id']}").json()
    assert run['request']['content'] == '背景音乐用钢琴。'
    assert run['result']['reply'] == repaired['content']
    final = chat(client, session, '继续讨论镜头。')
    new_context = client.get(f"/api/runs/{final['id']}/context").json()
    assert any(m['content'] == '背景音乐用钢琴。' for m in new_context['messages'])
    assert all('蓝色外套' not in m['content'] for m in new_context['messages'])

    independent = next(m for m in items if m['role'] == 'user' and m['run_id'] == second['id'])
    assert client.delete(f"/api/messages/{independent['id']}").status_code == 200
    repaired_again = next(m for m in messages(client, session) if m['id'] == response['id'])
    assert repaired_again['source_repair']['method'] == 'unverifiable'
    assert '钢琴' not in repaired_again['content']
    assert client.get(f"/api/runs/{second['id']}").json()['result'] == {'redacted': True}
    assert client.get(f"/api/runs/{second['id']}/context").json()['messages'] == []


def test_edit_keeps_unchanged_clause_and_removes_replaced_text(client):
    p = project(client)
    session = conversation(client, p)
    first = chat(client, session, '人物穿蓝色外套，背景音乐用钢琴。')
    items = messages(client, session)
    source = next(m for m in items if m['role'] == 'user')
    reply_id = next(m['id'] for m in items if m['role'] == 'assistant')
    updated = client.patch(f"/api/messages/{source['id']}", json={
        'base_version': 1, 'content': '人物穿绿色外套，背景音乐用钢琴。'
    })
    assert updated.status_code == 200
    repaired = next(m for m in messages(client, session) if m['id'] == reply_id)
    assert '背景音乐用钢琴' in repaired['content']
    assert '蓝色外套' not in repaired['content']
    context = client.get(f"/api/runs/{first['id']}/context").json()
    assert context['valid'] is False
    assert context['messages'][0]['content'].strip('。') == '背景音乐用钢琴'
    assert client.get(f"/api/runs/{first['id']}").json()['request']['content'] == '背景音乐用钢琴'


def test_edit_does_not_present_dependent_clause_as_independent(client):
    p = project(client)
    session = conversation(client, p)
    chat(client, session, '如果进入车站，背景音乐用钢琴。')
    source = next(item for item in messages(client, session) if item['role'] == 'user')
    assert client.patch(f"/api/messages/{source['id']}", json={
        'base_version': 1, 'content': '如果进入博物馆，背景音乐用钢琴。',
    }).status_code == 200
    reply = next(item for item in messages(client, session) if item['role'] == 'assistant')
    assert reply['source_repair']['method'] == 'unverifiable'
    assert '钢琴' not in reply['content']


def test_deleting_assistant_reply_removes_run_copy_without_touching_inputs(client):
    p = project(client)
    session = conversation(client, p)
    generated = chat(client, session, '背景音乐用钢琴。')
    reply = next(item for item in messages(client, session) if item['role'] == 'assistant')

    assert client.delete(f"/api/messages/{reply['id']}").status_code == 200
    run_url = f"/api/runs/{generated['id']}"
    audit = client.get(run_url).json()
    assert audit['result'] == {'redacted': True}
    assert audit['request']['content'] == '背景音乐用钢琴。'
    assert client.get(f'{run_url}/context').json()['valid'] is True


def test_withdrawing_summary_fragment_keeps_other_fragment_reference(client):
    p = project(client)
    session = conversation(client, p)
    store = client.app.state.store
    contents = ['人物穿蓝色外套。', '背景音乐用钢琴。'] + [f'镜头设定{i}。' for i in range(12)]
    sources = [{'id': uid(), 'project_id': p['id'], 'conversation_id': session['id'],
                'role': 'user', 'content': content, 'references': [], 'created_at': now(), 'run_id': None}
               for content in contents]
    with store.tx():
        for source in sources:
            store.put('message', source)
    generated = chat(client, session, '继续讨论。')
    context_url = f"/api/runs/{generated['id']}/context"
    before = client.get(context_url).json()['summary']
    removed, retained = (item['id'] for item in sources[:2])
    assert before['source_message_ids'][:2] == [removed, retained]

    assert client.delete(f'/api/messages/{removed}').status_code == 200
    context = client.get(context_url).json()
    after = context['summary']
    assert context['source_revised'] is True
    assert removed in context['message_ids'] and removed not in after['source_message_ids']
    assert '蓝色外套' not in after['text'] and '背景音乐用钢琴' in after['text']
    assert before['fragment_refs'][1] == after['fragment_refs'][0]


def test_repaired_memory_retains_independent_clause_for_confirmation(client):
    p = project(client)
    session = conversation(client, p)
    chat(client, session, '人物穿蓝色外套。')
    chat(client, session, '背景音乐用钢琴。')
    first, second = (item['id'] for item in messages(client, session) if item['role'] == 'user')
    response = client.post('/api/memories', json={
        'scope': 'project', 'project_id': p['id'], 'content': '人物穿蓝色外套，背景音乐用钢琴。',
        'source_message_ids': [first, second],
    })
    assert response.status_code == 201, response.text
    memory = response.json()
    url = f"/api/memories/{memory['id']}/confirm"
    assert client.post(url, json={'expected_version': memory['version']}).status_code == 200
    generated = run(client, p)

    assert client.delete(f'/api/messages/{first}').status_code == 200
    listed = client.get(f"/api/memories?project_id={p['id']}").json()
    repaired = next(item for item in listed if item['id'] == memory['id'])
    assert repaired['status'] == 'inactive'
    assert repaired['source_message_ids'] == [second]
    assert repaired['content'] == '背景音乐用钢琴'
    context = client.get(f"/api/runs/{generated['id']}/context").json()
    assert [item['content'] for item in context['memories']] == ['背景音乐用钢琴']
    assert client.post(url, json={'expected_version': repaired['version']}).status_code == 200

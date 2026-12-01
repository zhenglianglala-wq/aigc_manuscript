"""Deletion consumers and re-confirmation controls for the memory fixes."""
import json

import pytest

from test_retest_memory_edges import confirm, make, pair
from test_workflows import chat, conversation, project, run


@pytest.mark.parametrize('operation', ['message', 'conversation', 'project'])
def test_source_deletion_disables_cross_project_pending_candidate(client, operation):
    origin = project(client)
    c = conversation(client, origin)
    chat(client, c, content='跨项目传播的唯一来源正文')
    source = next(m for m in client.get(f"/api/conversations/{c['id']}/messages").json()
                  if m['role'] == 'user')
    memory = confirm(client, make(client, source['content'], source_message_ids=[source['id']]))
    target = project(client)
    generated = run(client, target)
    assert generated['proposal_id']
    urls = {'message': f"/api/messages/{source['id']}",
            'conversation': f"/api/conversations/{c['id']}",
            'project': f"/api/projects/{origin['id']}"}
    assert client.delete(urls[operation]).status_code == 200
    reread = client.get(f"/api/runs/{generated['id']}").json()
    assert reread['source_redacted'] is True
    assert reread['result'] == {'redacted': True}
    proposal = next(p for p in client.get(f"/api/projects/{target['id']}/proposals").json()
                    if p['id'] == generated['proposal_id'])
    assert proposal['status'] == 'dismissed' and proposal['source_redacted'] is True
    response = client.post(f"/api/proposals/{proposal['id']}/apply", json={'base_revision': 1})
    assert response.status_code == 409
    assert client.get(f"/api/projects/{target['id']}").json()['current_revision'] == 1
    assert memory['id'] not in {m['id'] for m in client.get('/api/memories').json()}


def test_source_deletion_redacts_memory_assistant_memory_chain(client):
    origin = project(client)
    c = conversation(client, origin)
    chat(client, c, content='原始摄影偏好正文')
    source = next(m for m in client.get(f"/api/conversations/{c['id']}/messages").json()
                  if m['role'] == 'user')
    confirm(client, make(client, source['content'], source_message_ids=[source['id']]))
    middle = project(client)
    middle_c = conversation(client, middle, context_policy='project_memory')
    reply_run = chat(client, middle_c, content='讨论当前拍摄方案')
    reply = next(m for m in client.get(f"/api/conversations/{middle_c['id']}/messages").json()
                 if m.get('run_id') == reply_run['id'] and m['role'] == 'assistant')
    derived_memory = confirm(client, make(client, '从下游回复提取的偏好', source_message_ids=[reply['id']]))
    target = project(client)
    target_run = run(client, target)
    assert client.delete(f"/api/messages/{source['id']}").status_code == 200
    ctx = client.get(f"/api/runs/{target_run['id']}/context").json()
    assert ctx['valid'] is False and ctx['memories'] == []
    assert derived_memory['content'] not in json.dumps(ctx, ensure_ascii=False)
    messages = client.get(f"/api/conversations/{middle_c['id']}/messages").json()
    assert next(m for m in messages if m['id'] == reply['id'])['source_redacted'] is True
    assert derived_memory['id'] not in {m['id'] for m in client.get('/api/memories').json()}


def test_full_bucket_can_confirm_its_already_reserved_candidate(client):
    memories = [make(client, f'满桶候选 {i}') for i in range(20)]
    for memory in memories:
        confirm(client, memory)
    current = client.get('/api/memories').json()
    assert len(current) == 20 and all(m['status'] == 'confirmed' for m in current)
    response = client.post(f"/api/memories/{current[0]['id']}/confirm", json={
        'expected_version': current[0]['version'],
    })
    assert response.status_code == 200, response.text


@pytest.mark.parametrize('field', ['old_version', 'new_version'])
def test_partially_unversioned_proposal_requires_new_analysis(client, field):
    _, _, proposal = pair(client)
    store = client.app.state.store
    with store.tx():
        legacy = store.get('evolution', proposal['id'])
        legacy.pop(field)
        store.put('evolution', legacy)
    result = client.post(f"/api/memories/evolutions/{proposal['id']}/apply")
    assert result.status_code == 409 and result.json()['error']['code'] == 'EVOLUTION_STALE'

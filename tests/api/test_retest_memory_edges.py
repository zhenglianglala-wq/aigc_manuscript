"""Independent memory retest. Synthetic data, temporary SQLite, no external calls.

Run: PYTHON_DOTENV_DISABLED=1 .venv/bin/python -m pytest tests/api/test_retest_memory_edges.py -q
"""
import json

import pytest

from test_workflows import chat, conversation, project, run


def make(client, content, **fields):
    response = client.post('/api/memories', json={
        'scope': 'user', 'content': content, 'memory_type': 'core',
        'keywords': ['画幅'], **fields,
    })
    assert response.status_code == 201, response.text
    return response.json()


def confirm(client, memory):
    response = client.post(f"/api/memories/{memory['id']}/confirm", json={
        'expected_version': memory['version'],
    })
    assert response.status_code == 200, response.text
    return response.json()


def pair(client):
    old = confirm(client, make(client, '过去主投竖屏悬疑短片'))
    new = confirm(client, make(client, '现在主投横屏悬疑短片'))
    proposal = next(e for e in client.get('/api/memories/evolutions').json()
                    if e['memory_id'] == old['id'] and e['superseded_by'] == new['id'])
    return old, new, proposal


@pytest.mark.parametrize('side', [0, 1], ids=['old', 'new'])
def test_retest_edited_then_reconfirmed_side_rejects_original_proposal(client, side):
    old, new, proposal = pair(client)
    memory = (old, new)[side]
    edited = client.patch(f"/api/memories/{memory['id']}", json={
        'expected_version': memory['version'], 'content': '重新确认的方形画幅',
    })
    assert edited.status_code == 200, edited.text
    confirmed = confirm(client, edited.json())
    assert confirmed['status'] == 'confirmed'
    result = client.post(f"/api/memories/evolutions/{proposal['id']}/apply")
    assert result.status_code == 409 and result.json()['error']['code'] == 'EVOLUTION_STALE'


@pytest.mark.parametrize('side', [0, 1], ids=['old', 'new'])
def test_retest_deleted_side_rejects_proposal(client, side):
    old, new, proposal = pair(client)
    assert client.delete(f"/api/memories/{(old, new)[side]['id']}").status_code == 200
    result = client.post(f"/api/memories/evolutions/{proposal['id']}/apply")
    assert result.status_code == 409 and result.json()['error']['code'] == 'EVOLUTION_STALE'


def test_retest_editing_superseded_memory_redacts_existing_context(client):
    p = project(client)
    old, new, proposal = pair(client)
    assert client.post(f"/api/memories/evolutions/{proposal['id']}/apply").status_code == 200
    generated = run(client, p, 'expand')
    url = f"/api/runs/{generated['id']}/context"
    before = client.get(url).json()
    assert next(m for m in before['memories'] if m['id'] == new['id'])['previous'] == old['content']
    stored_old = next(m for m in client.get('/api/memories').json() if m['id'] == old['id'])
    changed = client.patch(f"/api/memories/{old['id']}", json={
        'expected_version': stored_old['version'], 'content': '已编辑待确认的旧记忆',
    })
    assert changed.status_code == 200, changed.text
    after = client.get(url).json()
    assert after['valid'] is False and old['content'] not in json.dumps(after, ensure_ascii=False)
    later = run(client, p, 'expand')
    later_context = client.get(f"/api/runs/{later['id']}/context").json()
    assert old['id'] not in later_context['memory_ids']
    assert all(not m.get('previous') for m in later_context['memories'])


@pytest.mark.parametrize('operation', ['message', 'conversation', 'project'])
def test_retest_deleting_source_invalidates_cross_project_memory_context(client, operation):
    source_project = project(client, '来源项目')
    c = conversation(client, source_project)
    text = '永久唯一的跨项目蓝绿色风格偏好'
    chat(client, c, content=text)
    source = next(m for m in client.get(f"/api/conversations/{c['id']}/messages").json()
                  if m['role'] == 'user')
    memory = confirm(client, make(client, text, source_message_ids=[source['id']]))
    target_project = project(client, '另一个独立项目')
    generated = run(client, target_project, 'expand')
    context_url = f"/api/runs/{generated['id']}/context"
    assert memory['id'] in client.get(context_url).json()['memory_ids']
    urls = {
        'message': f"/api/messages/{source['id']}",
        'conversation': f"/api/conversations/{c['id']}",
        'project': f"/api/projects/{source_project['id']}",
    }
    assert client.delete(urls[operation]).status_code == 200
    after = client.get(context_url).json()
    assert after['valid'] is False and text not in json.dumps(after, ensure_ascii=False), (
        'Memory provenance did not invalidate a cross-project consumer snapshot', after,
    )


def test_retest_confirming_inactive_memory_counts_candidate_capacity(client):
    old = confirm(client, make(client, '待重新启用的原始记忆'))
    inactive = client.patch(f"/api/memories/{old['id']}", json={
        'expected_version': old['version'], 'status': 'inactive',
    })
    assert inactive.status_code == 200, inactive.text
    for i in range(20):
        make(client, f'占据核心容量的候选 {i}')
    result = client.post(f"/api/memories/{old['id']}/confirm", json={
        'expected_version': inactive.json()['version'],
    })
    active = [m for m in client.get('/api/memories').json()
              if m['memory_type'] == 'core' and m['status'] in ('candidate', 'confirmed')]
    assert result.status_code == 409 and len(active) == 20, (
        'Reconfirmation exceeded candidate+confirmed capacity', result.status_code, len(active),
    )


@pytest.mark.parametrize('side', [0, 1], ids=['old', 'new'])
def test_retest_legacy_unversioned_proposal_rejects_edit_reconfirm(client, side):
    old, new, proposal = pair(client)
    # Reproduce an on-disk pending proposal created before version fields existed.
    store = client.app.state.store
    with store.tx():
        legacy = store.get('evolution', proposal['id'])
        legacy.pop('old_version')
        legacy.pop('new_version')
        store.put('evolution', legacy)
    memory = (old, new)[side]
    edited = client.patch(f"/api/memories/{memory['id']}", json={
        'expected_version': memory['version'], 'content': '后来另行确认的方形画幅',
    })
    assert edited.status_code == 200, edited.text
    confirm(client, edited.json())
    result = client.post(f"/api/memories/evolutions/{proposal['id']}/apply")
    assert result.status_code == 409 and result.json()['error']['code'] == 'EVOLUTION_STALE', (
        'Legacy proposal bypassed the edit/version guard', result.status_code, result.json(),
    )

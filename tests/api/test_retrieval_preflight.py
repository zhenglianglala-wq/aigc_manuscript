import pytest
from uuid import uuid4

from tests.api.test_workflows import conversation, project


@pytest.mark.parametrize('action', ['stale', 'unapproved_chat'])
def test_rejected_requests_do_not_prepare_episode_search(client, monkeypatch, action):
    from backend import main

    calls = []

    async def no_retrieval(*args):
        calls.append(args)
        return [], {}

    monkeypatch.setattr(main, 'prepare_retrieval', no_retrieval)
    p = project(client)
    if action == 'stale':
        path = f"/api/projects/{p['id']}/runs"
        body = {'kind': 'expand', 'base_revision': p['current_revision'] + 1}
        expected = 'REVISION_CONFLICT'
    else:
        c = conversation(client, p, 'project_memory')
        path = f"/api/conversations/{c['id']}/messages"
        body = {'content': '请继续'}
        monkeypatch.setenv('LLM_MODE', 'openai-compatible')
        expected = 'CALLS_DISABLED'
    response = client.post(path, json={**body, 'idempotency_key': str(uuid4())})
    assert response.json()['error']['code'] == expected
    assert calls == []

"""Invalidated provenance cannot be applied as a new official artifact."""
import pytest

from test_workflows import apply, project, run


def confirmed_memory(client, content):
    response = client.post('/api/memories', json={
        'scope': 'user', 'content': content, 'memory_type': 'core',
        'keywords': ['画幅'],
    })
    assert response.status_code == 201, response.text
    memory = response.json()
    response = client.post(f"/api/memories/{memory['id']}/confirm", json={
        'expected_version': memory['version'],
    })
    assert response.status_code == 200, response.text
    return response.json()


def invalidate_memory(client, memory, operation):
    if operation == 'delete':
        response = client.delete(f"/api/memories/{memory['id']}")
    elif operation in ('edit', 'inactive'):
        changes = {'content': '现在选择方形画幅'} if operation == 'edit' else {'status': 'inactive'}
        response = client.patch(f"/api/memories/{memory['id']}", json={
            'expected_version': memory['version'], **changes,
        })
    else:
        replacement = confirmed_memory(client, '现在选择横屏画幅')
        evolution = next(e for e in client.get('/api/memories/evolutions').json()
                         if e['memory_id'] == memory['id'] and e['superseded_by'] == replacement['id'])
        response = client.post(f"/api/memories/evolutions/{evolution['id']}/apply")
    assert response.status_code == 200, response.text


@pytest.mark.parametrize('operation', ['delete', 'edit', 'inactive', 'evolution'])
def test_invalidated_memory_dismisses_pending_candidate(client, operation):
    p = project(client)
    memory = confirmed_memory(client, '过去选择竖屏画幅')
    generated = run(client, p)
    assert generated['status'] == 'succeeded' and generated['proposal_id']

    invalidate_memory(client, memory, operation)

    context = client.get(f"/api/runs/{generated['id']}/context").json()
    assert context['valid'] is False
    candidate = next(c for c in client.get(f"/api/projects/{p['id']}/proposals").json()
                     if c['id'] == generated['proposal_id'])
    assert candidate['status'] == 'dismissed'
    assert candidate['source_invalidated'] is True
    assert candidate['document'] == {'story': None, 'beats': [], 'shots': []}
    assert candidate['diff'] == {'redacted': True}
    assert candidate['issues'] == []
    response = client.post(f"/api/proposals/{candidate['id']}/apply", json={'base_revision': 1})
    assert response.status_code == 409
    assert client.get(f"/api/runs/{generated['id']}").json()['status'] == 'succeeded'
    assert client.get(f"/api/projects/{p['id']}").json()['current_revision'] == 1


def test_invalidating_memory_retains_applied_official_version(client):
    p = project(client)
    memory = confirmed_memory(client, '过去选择竖屏画幅')
    generated = run(client, p)
    applied = apply(client, p, generated)
    revisions = client.get(f"/api/projects/{p['id']}/revisions").json()

    invalidate_memory(client, memory, 'delete')

    assert client.get(f"/api/projects/{p['id']}").json() == applied
    assert client.get(f"/api/projects/{p['id']}/revisions").json() == revisions
    candidate = next(c for c in client.get(f"/api/projects/{p['id']}/proposals").json()
                     if c['id'] == generated['proposal_id'])
    assert candidate['status'] == 'applied'

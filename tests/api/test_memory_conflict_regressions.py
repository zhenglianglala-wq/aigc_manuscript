"""Black-box checks for conflicting and revoked memory authority."""

from uuid import uuid4

import pytest

from test_memory_resolution import create_confirmed
from test_workflows import project, run


def submit(client, p, **request):
    return client.post(f"/api/projects/{p['id']}/runs", json={
        'kind': 'expand', 'base_revision': p['current_revision'],
        'idempotency_key': str(uuid4()), **request,
    })


def change_brief(client, p, **changes):
    response = client.patch(f"/api/projects/{p['id']}", json={
        'base_revision': p['current_revision'], 'brief': {**p['brief'], **changes},
    })
    assert response.status_code == 200, response.text
    return response.json()


def assert_conflict(response):
    assert response.status_code == 409, response.text
    assert response.json()['error']['code'] == 'MEMORY_CONFLICT'


@pytest.mark.parametrize('case', ['negative-label', 'required-label', 'replacement-redline', 'multiple-terms'])
def test_explicit_literal_conflicts_survive_context_projection(client, case):
    p = project(client)
    if case == 'negative-label':
        create_confirmed(client, scope='user', memory_type='negative',
                         content='把这些画面排除在外。', keywords=['血腥'])
        p = change_brief(client, p, must_include=['血腥画面'])
    elif case == 'required-label':
        create_confirmed(client, scope='project', project_id=p['id'], memory_type='core',
                         content='必须使用闪回', keywords=['闪回'])
        p = change_brief(client, p, must_avoid=['闪回'])
    elif case == 'multiple-terms':
        create_confirmed(client, scope='user', memory_type='negative',
                         content='不要出现血腥和烟雾画面。')
        p = change_brief(client, p, must_include=['烟雾'])
    else:
        first = create_confirmed(client, scope='user', memory_type='negative', content='不要红色')
        new = client.post('/api/memories', json={
            'scope': 'project', 'project_id': p['id'], 'memory_type': 'negative',
            'content': '不要黄色', 'overrides_memory_ids': [first['id']],
        })
        assert new.status_code == 201, new.text
        response = client.post(f"/api/memories/{new.json()['id']}/confirm", json={
            'expected_version': 1, 'confirm_negative_override': True,
        })
        assert response.status_code == 200, response.text
        p = change_brief(client, p, must_include=['黄色'])
    assert_conflict(submit(client, p))
    assert client.get(f"/api/projects/{p['id']}/runs").json() == []


def test_same_scope_and_topic_never_sends_both_preferences(client):
    p = project(client)
    shared = {'scope': 'project', 'project_id': p['id']}
    first = create_confirmed(client, **shared, content='本项目必须明确结局', conflict_key='Ending', priority=90)
    second = create_confirmed(client, **shared, content='本项目必须开放结局', conflict_key='ｅｎｄｉｎｇ', priority=20)
    generated = run(client, p)
    context = client.get(f"/api/runs/{generated['id']}/context").json()
    assert [m['id'] for m in context['memories']] == [first['id']]
    assert second['id'] in context['memory_resolution']['overridden_memory_ids']


def test_confirmation_of_new_required_policy_dismisses_affected_pending_candidate(client):
    affected = project(client)
    independent = project(client, description='另一个项目')
    old = run(client, affected)
    other = run(client, independent)
    create_confirmed(client, scope='project', project_id=affected['id'], content='普通偏好')
    assert client.get(f"/api/projects/{affected['id']}/proposals").json()[0]['status'] == 'pending'
    create_confirmed(client, scope='project', project_id=affected['id'],
                     memory_type='negative', content='不要出现烟雾。')
    assert client.get(f"/api/runs/{old['id']}/context").json()['valid'] is False
    response = client.post(f"/api/proposals/{old['proposal_id']}/apply", json={'base_revision': 1})
    assert response.status_code == 409, response.text
    assert client.get(f"/api/runs/{other['id']}/context").json()['valid'] is True


def test_deleted_override_target_does_not_disable_unrelated_generation(client):
    p = project(client)
    first = create_confirmed(client, scope='user', memory_type='negative', content='不要红色')
    response = client.post('/api/memories', json={
        'scope': 'project', 'project_id': p['id'], 'content': '本项目允许红色',
        'overrides_memory_ids': [first['id']],
    })
    assert response.status_code == 201, response.text
    override_id = response.json()['id']
    response = client.post(f"/api/memories/{override_id}/confirm", json={
        'expected_version': 1, 'confirm_negative_override': True,
    })
    assert response.status_code == 200
    assert client.delete(f"/api/memories/{first['id']}").status_code == 200
    generated = run(client, p)
    context = client.get(f"/api/runs/{generated['id']}/context").json()
    assert [item['id'] for item in context['memories']] == []
    assert context['memory_resolution']['stale_exception_ids'] == [override_id]


def test_new_generation_instruction_cannot_explicitly_override_negative(client):
    p = project(client)
    create_confirmed(client, scope='user', memory_type='negative', content='不要出现血腥画面。')
    assert_conflict(submit(client, p, instruction='请展示血腥细节'))
    generated = run(client, p, instruction='请保留动作和声音，不用展示血腥')
    assert generated['status'] == 'succeeded'

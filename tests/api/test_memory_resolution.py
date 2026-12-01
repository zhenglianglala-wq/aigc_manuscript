"""API contracts for explicit user-approved project memory exceptions."""
from test_workflows import project, run


def test_api_priority_metadata_and_required_budget(client):
    p = project(client)
    for index in range(4):
        response = client.post('/api/memories', json={
            'scope': 'project', 'project_id': p['id'], 'content': str(index) * 2000,
            'memory_type': 'core', 'priority': 80, 'pinned': True, 'required': True,
        })
        assert response.status_code == 201, response.text
        memory = response.json()
        assert client.post(f"/api/memories/{memory['id']}/confirm", json={'expected_version': 1}).status_code == 200
    response = client.post(f"/api/projects/{p['id']}/runs", json={
        'kind': 'expand', 'base_revision': 1, 'idempotency_key': 'required-overflow',
    })
    assert response.status_code == 409 and response.json()['error']['code'] == 'MEMORY_BUDGET_EXCEEDED'


def test_api_negative_override_requires_explicit_confirmation(client):
    p = project(client)
    target = client.post('/api/memories', json={
        'scope': 'user', 'content': '不要红色', 'memory_type': 'negative', 'keywords': ['红色'],
    }).json()
    assert client.post(f"/api/memories/{target['id']}/confirm", json={'expected_version': 1}).status_code == 200
    target = next(m for m in client.get('/api/memories').json() if m['id'] == target['id'])
    response = client.post('/api/memories', json={
        'scope': 'project', 'project_id': p['id'], 'content': '本项目允许红色', 'memory_type': 'negative',
        'overrides_memory_ids': [target['id']],
    })
    assert response.status_code == 201, response.text
    exception = response.json()
    url = f"/api/memories/{exception['id']}/confirm"
    blocked = client.post(url, json={'expected_version': exception['version']})
    assert blocked.status_code == 409 and blocked.json()['error']['code'] == 'MEMORY_CONFLICT'
    assert client.post(url, json={
        'expected_version': exception['version'], 'confirm_negative_override': True,
    }).status_code == 200
    generated = run(client, p)
    context = client.get(f"/api/runs/{generated['id']}/context").json()
    assert [m['id'] for m in context['memories']] == [exception['id']]
    assert target['id'] in context['overridden_memory_ids']
    assert next(m for m in client.get('/api/memories').json() if m['id'] == target['id']) == target


def create_confirmed(client, **fields):
    response=client.post('/api/memories',json=fields)
    assert response.status_code==201,response.text
    memory=response.json()
    response=client.post(f"/api/memories/{memory['id']}/confirm",json={'expected_version':memory['version']})
    assert response.status_code==200,response.text
    return response.json()


def test_user_ending_preference_project_exception_and_negative_redline(client):
    p=project(client)
    user_preference=create_confirmed(client,scope='user',content='喜欢开放式结局',conflict_key='结局形式')
    negative=create_confirmed(client,scope='user',content='不要出现血腥画面',memory_type='negative')
    local=create_confirmed(client,scope='project',project_id=p['id'],content='本项目需要明确结局',conflict_key='结局形式')
    generated=run(client,p)
    context=client.get(f"/api/runs/{generated['id']}/context").json()
    assert {m['id'] for m in context['memories']}=={local['id'],negative['id']}
    assert context['overridden_memory_ids']==[user_preference['id']]
    response=client.patch(f"/api/projects/{p['id']}",json={'base_revision':1,'brief':{**p['brief'],'must_include':['血腥']}})
    assert response.status_code==200,response.text
    p=response.json()
    blocked=client.post(f"/api/projects/{p['id']}/runs",json={'kind':'expand','base_revision':p['current_revision'],'idempotency_key':'blood-redline'})
    assert blocked.status_code==409 and blocked.json()['error']['code']=='MEMORY_CONFLICT'
    assert next(m for m in client.get('/api/memories').json() if m['id']==negative['id'])==negative


def test_editing_shadowed_negative_target_invalidates_pending_project_candidate(client):
    p=project(client)
    negative=create_confirmed(client,scope='user',content='不要出现血腥画面',memory_type='negative',keywords=['血腥'])
    response=client.post('/api/memories',json={'scope':'project','project_id':p['id'],'content':'本项目允许血腥画面',
                                             'overrides_memory_ids':[negative['id']]})
    assert response.status_code==201,response.text
    local=response.json()
    response=client.post(f"/api/memories/{local['id']}/confirm",json={'expected_version':local['version'],'confirm_negative_override':True})
    assert response.status_code==200,response.text
    generated=run(client,p)
    context=client.get(f"/api/runs/{generated['id']}/context").json()
    assert negative['id'] not in context['memory_ids'] and negative['id'] in context['overridden_memory_ids']
    response=client.patch(f"/api/memories/{negative['id']}",json={'expected_version':negative['version'],'content':'不要出现血腥和残肢画面'})
    assert response.status_code==200,response.text
    assert client.get(f"/api/runs/{generated['id']}/context").json()['valid'] is False
    candidate=next(c for c in client.get(f"/api/projects/{p['id']}/proposals").json() if c['id']==generated['proposal_id'])
    assert candidate['status']=='dismissed' and candidate['source_invalidated'] is True
    assert client.post(f"/api/proposals/{candidate['id']}/apply",json={'base_revision':1}).status_code==409


def test_semantic_focus_revision_change_during_chat_preparation_is_rejected(client,monkeypatch):
    p=project(client,description='旧悬疑故事')
    c=client.post(f"/api/projects/{p['id']}/conversations",json={'context_policy':'project_memory'}).json()
    calls=[]
    async def concurrent_project_edit(store,project_id,focus):
        calls.append(focus)
        with store.tx():
            current=store.project(project_id)
            store.write_revision(current,current['document'],'concurrent-test-edit',brief={**current['brief'],'description':'新科幻故事'})
        return [],{'status':'ready','method':'synthetic-controlled-concurrency'}
    monkeypatch.setattr('backend.main.prepare_retrieval',concurrent_project_edit)
    response=client.post(f"/api/conversations/{c['id']}/messages",json={'content':'讨论当前故事','idempotency_key':'semantic-focus-race'})
    assert calls==['旧悬疑故事 讨论当前故事']
    assert response.status_code==409,response.text
    assert response.json()['error']['code'] in ('RETRIEVAL_STALE','REVISION_CONFLICT')
    assert client.get(f"/api/conversations/{c['id']}/messages").json()==[]
    assert client.get(f"/api/projects/{p['id']}/runs").json()==[]

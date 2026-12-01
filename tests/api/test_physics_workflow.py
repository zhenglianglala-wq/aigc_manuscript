from test_workflows import project,terminal
from agents import fixture


def test_video_physics_snapshot_is_local_and_replay_adds_no_call(client,monkeypatch):
    p=project(client,'小球碰撞木板后反弹')
    calls=[]
    async def capture(store,run,settings,approval,payload):
        calls.append(payload)
        return fixture.expand(payload['brief'])
    monkeypatch.setattr('workflows.runner.complete',capture)
    monkeypatch.setenv('LLM_API_KEY','local-simulated-key')
    monkeypatch.setenv('PAID_CALLS_ENABLED','true')
    assert client.patch('/api/settings/model',json={'mode':'openai-compatible','base_url':'https://invalid.example/v1','model':'mock-text'}).status_code==200
    ap=client.post('/api/approvals',json={'project_id':p['id'],'max_calls':1,'accept_unknown_cost':True}).json()
    body={'kind':'expand','base_revision':1,'idempotency_key':'physics','approval_id':ap['id']}
    response=client.post(f"/api/projects/{p['id']}/runs",json=body)
    assert response.status_code==202,response.text
    run=terminal(client,response.json())
    assert run['status']=='succeeded' and len(calls)==1
    snapshot=run['physics_guidance_snapshot']
    assert snapshot==calls[0]['physics_guidance']
    assert snapshot['medium']=='video' and snapshot['verification_status']=='not_visually_verified'
    repeat=client.post(f"/api/projects/{p['id']}/runs",json=body)
    assert repeat.status_code==202 and repeat.json()['id']==run['id'] and len(calls)==1
    assert client.get(f"/api/projects/{p['id']}").json()==p

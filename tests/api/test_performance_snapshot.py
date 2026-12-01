from test_workflows import project,terminal


def test_emotional_mode_is_frozen_without_extra_calls_or_rewriting_the_request(client):
    p=project(client,'久未见面的亲人坐在桌前')
    p=client.patch(f"/api/projects/{p['id']}",json={'base_revision':p['current_revision'],'brief':{**p['brief'],'performance_mode':'emotional_micro'}}).json()
    body={'kind':'expand','base_revision':p['current_revision'],'idempotency_key':'micro-performance-snapshot'}
    r=client.post(f"/api/projects/{p['id']}/runs",json=body)
    assert r.status_code==202,r.text
    run=terminal(client,r.json())
    assert run['status']=='succeeded' and run['performance_guidance_snapshot']['enabled']
    assert run['request']==body or all(run['request'][key]==value for key,value in body.items())
    again=client.post(f"/api/projects/{p['id']}/runs",json=body)
    assert again.json()['id']==run['id']
    assert client.get(f"/api/projects/{p['id']}").json()==p

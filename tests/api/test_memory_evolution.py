"""Memory evolution: rule proposals on confirm, model analysis runs, apply/dismiss gates."""
import time
from uuid import uuid4
from test_workflows import project, run

def make(client,**body):
    r=client.post('/api/memories',json={'scope':'user',**body})
    assert r.status_code==201,r.text
    return r.json()

def confirm(client,m):
    r=client.post(f"/api/memories/{m['id']}/confirm",json={'expected_version':m['version']})
    assert r.status_code==200,r.text
    return r.json()

def pending(client):
    return [e for e in client.get('/api/memories/evolutions').json() if e['status']=='pending']

def test_rule_proposal_apply_and_supersession_chain(client):
    p=project(client)
    a=confirm(client,make(client,content='主投竖屏悬疑短片',memory_type='core',keywords=['悬疑']))
    assert pending(client)==[]
    b=confirm(client,make(client,content='改主投横屏悬疑短片',memory_type='core',keywords=['悬疑']))
    evs=pending(client)
    assert len(evs)==1 and evs[0]['memory_id']==a['id'] and evs[0]['superseded_by']==b['id'] and evs[0]['source']=='rule'
    assert client.post(f"/api/memories/evolutions/{evs[0]['id']}/apply",json={}).status_code==200
    mems={m['id']:m for m in client.get('/api/memories').json()}
    assert mems[a['id']]['status']=='inactive' and mems[a['id']]['supersededBy']==b['id']
    assert mems[b['id']]['status']=='confirmed'
    assert client.post(f"/api/memories/evolutions/{evs[0]['id']}/apply",json={}).status_code==409
    # Injection: old excluded, new carries its previous content (temporal presentation).
    r=run(client,p,'expand')
    ctx=client.get(f"/api/runs/{r['id']}/context").json()
    entries={m['id']:m for m in ctx['memories']}
    assert a['id'] not in entries and b['id'] in entries
    assert entries[b['id']]['previous']=='主投竖屏悬疑短片'

def test_containment_rule_and_dismiss_keeps_memory(client):
    p=project(client)
    a=confirm(client,make(client,content='用自然光效',memory_type='preference'))
    b=confirm(client,make(client,content='白天外景用自然光效，夜戏低调暗色',memory_type='preference'))
    evs=pending(client)
    assert len(evs)==1 and evs[0]['memory_id']==a['id']
    assert '包含' in evs[0]['reason']
    assert client.post(f"/api/memories/evolutions/{evs[0]['id']}/dismiss",json={}).status_code==200
    assert client.post(f"/api/memories/evolutions/{evs[0]['id']}/apply",json={}).status_code==409
    mems={m['id']:m for m in client.get('/api/memories').json()}
    assert mems[a['id']]['status']=='confirmed' and not mems[a['id']].get('supersededBy')

def test_evolve_run_dedupes_pending_and_recreates_after_dismiss(client):
    p=project(client)
    a=confirm(client,make(client,content='主投竖屏',memory_type='core',keywords=['画幅']))
    b=confirm(client,make(client,content='改主投横屏',memory_type='core',keywords=['画幅']))
    r=run(client,p,'memory_evolve')
    assert r['status']=='succeeded',r
    assert r['result']['target']==b['id']
    assert r['result']['created_proposals']==[]
    assert r['result']['skipped']==[{'old_id':a['id'],'reason':'pending_exists'}]
    evs=pending(client)
    assert client.post(f"/api/memories/evolutions/{evs[0]['id']}/dismiss",json={}).status_code==200
    r2=run(client,p,'memory_evolve')
    created=r2['result']['created_proposals']
    assert len(created)==1 and created[0]['memory_id']==a['id'] and created[0]['superseded_by']==b['id']
    assert client.post(f"/api/memories/evolutions/{created[0]['id']}/apply",json={}).status_code==200

def test_evolve_without_confirmed_memory_rejected(client):
    p=project(client)
    res=client.post(f"/api/projects/{p['id']}/runs",json={'kind':'memory_evolve','base_revision':p['current_revision'],'idempotency_key':str(uuid4())})
    assert res.status_code==409 and res.json()['error']['code']=='MEMORY_EVOLVE_EMPTY'

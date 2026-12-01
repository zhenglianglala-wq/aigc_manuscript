"""Owner UI persistence and explicit conversation-context boundaries, fixture only."""
import time
from uuid import uuid4
from backend.workspace_state import PREFERENCE_DEFAULTS


def project(client,text='独立故事'):
    r=client.post('/api/projects',json={'brief':{'description':text,'duration_seconds':5}})
    assert r.status_code==201,r.text
    return r.json()

def conversation(client,p,**fields):
    r=client.post(f"/api/projects/{p['id']}/conversations",json={'title':'讨论',**fields})
    assert r.status_code==201,r.text
    return r.json()

def chat(client,c,**fields):
    body={'content':'本轮仅讨论叙事','idempotency_key':str(uuid4()),**fields}
    r=client.post(f"/api/conversations/{c['id']}/messages",json=body)
    assert r.status_code==202,r.text
    deadline=time.monotonic()+3;run=r.json()
    while run['status'] not in ('succeeded','failed','cancelled','interrupted'):
        assert time.monotonic()<deadline,run
        time.sleep(.01);run=client.get(f"/api/runs/{run['id']}").json()
    assert run['status']=='succeeded',run
    return run,body


def test_preferences_defaults_partial_and_restart(tmp_path,monkeypatch):
    from backend.main import create_app
    from fastapi.testclient import TestClient
    monkeypatch.setenv('LLM_MODE','fixture')
    path=tmp_path/'persistent'
    with TestClient(create_app(data_dir=path)) as c:
        assert c.get('/api/preferences').json()==PREFERENCE_DEFAULTS
        r=c.patch('/api/preferences',json={'theme':'dark','photo_style':'水彩','photo_direction':'cinematic','video_performance_mode':'emotional_micro','reduce_motion':True})
        assert r.status_code==200,r.text
        saved=r.json();assert c.patch('/api/preferences',json={'theme':None}).json()==saved
        assert c.patch('/api/preferences',json={'photo_style':'x'*201}).status_code==422
        assert c.patch('/api/preferences',json={'LLM_API_KEY':'not-a-setting'}).status_code==422
    with TestClient(create_app(data_dir=path)) as c:
        assert c.get('/api/preferences').json()==saved
        assert c.get('/api/projects').json()==[]
        assert c.get('/api/photo-projects').json()==[]


def test_workspace_product_scope_null_and_deleted_cleanup(client):
    p=project(client);other=project(client,'另一个故事');c=conversation(client,p);foreign=conversation(client,other)
    photo=client.post('/api/photo-projects',json={'brief':{'description':'雨中屋檐'}}).json()
    default=client.get('/api/workspace-state/video').json()
    assert default['project_id'] is None and default['side']=='edit'
    r=client.patch('/api/workspace-state/video',json={'project_id':p['id'],'conversation_id':c['id'],'view':'story','side':'chat'})
    assert r.status_code==200,r.text
    assert client.get('/api/workspace-state/video').json()==r.json()
    assert client.patch('/api/workspace-state/video',json={'conversation_id':foreign['id']}).status_code==422
    assert client.patch('/api/workspace-state/photo',json={'project_id':p['id']}).status_code==422
    assert client.patch('/api/workspace-state/video',json={'project_id':photo['id']}).status_code==422
    assert client.patch('/api/workspace-state/photo',json={'project_id':photo['id'],'conversation_id':c['id']}).status_code==422
    assert client.patch('/api/workspace-state/photo',json={'project_id':photo['id']}).status_code==200
    store=client.app.state.store
    assert store.conn.execute("SELECT project_id FROM entities WHERE kind='workspace_state' AND id='photo'").fetchone()[0] is None
    assert client.delete(f"/api/conversations/{c['id']}").status_code==200
    assert client.get('/api/workspace-state/video').json()['conversation_id'] is None
    assert client.delete(f"/api/projects/{p['id']}").status_code==200
    cleaned=client.get('/api/workspace-state/video').json();assert cleaned['project_id'] is None and cleaned['conversation_id'] is None
    cleared=client.patch('/api/workspace-state/photo',json={'project_id':None}).json()
    assert cleared['project_id'] is None


def test_new_isolated_opt_in_memory_and_no_other_conversation_text(client):
    p=project(client);a=conversation(client,p);b=conversation(client,p,context_policy='project_memory')
    assert a['context_policy']=='isolated' and a['message_count']==0
    first,_=chat(client,a,content='仅甲会话拥有的内容')
    m=client.post('/api/memories',json={'scope':'project','project_id':p['id'],'content':'共享绿衣偏好'}).json()
    client.post(f"/api/memories/{m['id']}/confirm",json={'expected_version':m['version']})
    isolated,_=chat(client,a)
    ctx=client.get(f"/api/runs/{isolated['id']}/context").json()
    assert ctx['context_policy']=='isolated' and ctx['memory_ids']==[] and ctx['memories']==[]
    shared,_=chat(client,b)
    ctx=client.get(f"/api/runs/{shared['id']}/context").json()
    assert m['id'] in ctx['memory_ids'] and '仅甲会话拥有的内容' not in str(ctx)
    msgs=client.get(f"/api/conversations/{a['id']}/messages").json()
    bad=client.post(f"/api/conversations/{b['id']}/messages",json={'content':'引用其他会话','idempotency_key':'bad-ref','references':[{'type':'message','id':msgs[0]['id']}]})
    assert bad.status_code==422
    rows=client.get(f"/api/projects/{p['id']}/conversations").json()
    assert all('messages' not in row and 'content' not in row for row in rows)
    assert next(row for row in rows if row['id']==a['id'])['message_count']==4
    assert all(row['active_run_count']==0 for row in rows)
    updated=client.patch(f"/api/conversations/{b['id']}",json={'title':'独立改名','context_policy':'isolated'}).json()
    assert updated['title']=='独立改名' and updated['context_policy']=='isolated'
    again,_=chat(client,b);assert client.get(f"/api/runs/{again['id']}/context").json()['memory_ids']==[]


def test_preferences_do_not_change_existing_brief_or_chat_idempotency(client):
    p=project(client);c=conversation(client,p);r,body=chat(client,c,idempotency_key='stable-chat')
    original_request=r['request']
    client.patch('/api/preferences',json={'video_performance_mode':'emotional_micro','theme':'dark'})
    repeated=client.post(f"/api/conversations/{c['id']}/messages",json=body).json()
    assert repeated['id']==r['id'] and repeated['request']==original_request
    assert client.get(f"/api/projects/{p['id']}").json()['brief']['performance_mode']=='standard'
    another,_=chat(client,c)
    assert client.get(f"/api/runs/{another['id']}/context").json()['preferences_snapshot']['theme']=='dark'


def test_legacy_conversation_policy_migrates_without_task_resume(tmp_path):
    from backend.store import Store
    store=Store(tmp_path)
    with store.tx():
        store.put('project',{'id':'p'})
        store.put('conversation',{'id':'old','project_id':'p','title':'旧会话','created_at':'2026-10-01T00:00:00+00:00'})
        store.put('run',{'id':'old-paid','project_id':'p','status':'running'})
    store.conn.close();reopened=Store(tmp_path)
    assert reopened.get('conversation','old')['context_policy']=='project_memory'
    assert reopened.get('conversation','old')['legacy_context_policy'] is True
    assert reopened.get('run','old-paid')['status']=='interrupted'
    reopened.conn.close()


def test_navigation_backup_accepts_photo_and_stale_bookmarks(client):
    import sqlite3
    from scripts.backup import validate
    p=project(client);c=conversation(client,p)
    ph=client.post('/api/photo-projects',json={'brief':{'description':'照片备份导航'}}).json()
    client.patch('/api/workspace-state/video',json={'project_id':p['id'],'conversation_id':c['id']})
    client.patch('/api/workspace-state/photo',json={'project_id':ph['id']})
    store=client.app.state.store;backup=store.path/'navigation-backup.sqlite3'
    with store.lock,sqlite3.connect(backup) as target:store.conn.backup(target)
    validate(backup)
    # Deleted navigation targets must not prevent backing up remaining projects.
    client.delete(f"/api/projects/{p['id']}")
    client.delete(f"/api/photo-projects/{ph['id']}")
    with store.lock,sqlite3.connect(backup) as target:store.conn.backup(target)
    validate(backup)
    assert client.get('/api/workspace-state/photo').json()['project_id'] is None


def test_backup_rejects_navigation_cross_product(client):
    import sqlite3
    import pytest
    from scripts.backup import validate
    p=project(client);store=client.app.state.store
    with store.tx():store.put('workspace_state',{'id':'photo','product':'photo','project_id':p['id'],'conversation_id':None,'view':'prompt','side':'edit'})
    backup=store.path/'bad-navigation.sqlite3'
    with store.lock,sqlite3.connect(backup) as target:store.conn.backup(target)
    with pytest.raises(ValueError,match='another product'):validate(backup)


def test_workspace_view_allowlists_and_legacy_invalid_view_cleanup(client):
    for product,views in [('video',('story','timeline','checks','memory','history','runs','references','settings')),('photo',('prompt','image','history','runs','settings'))]:
        for view in views:
            response=client.patch(f'/api/workspace-state/{product}',json={'view':view})
            assert response.status_code==200,response.text
            assert response.json()['view']==view
    assert client.patch('/api/workspace-state/video',json={'view':'image'}).status_code==422
    assert client.patch('/api/workspace-state/photo',json={'view':'timeline'}).status_code==422
    store=client.app.state.store
    with store.tx():store.put('workspace_state',{'id':'video','product':'video','project_id':None,'conversation_id':None,'view':'retired-view','side':'edit'})
    assert client.get('/api/workspace-state/video').json()['view']=='story'


def test_project_profile_and_performance_changes_preserve_story_and_actions(client):
    p=project(client)
    for kind in ('expand','timeline'):
        response=client.post(f"/api/projects/{p['id']}/runs",json={'kind':kind,'base_revision':p['current_revision'],'idempotency_key':str(uuid4())})
        assert response.status_code==202,response.text
        run=response.json();deadline=time.monotonic()+3
        while run['status'] not in ('succeeded','failed'):
            assert time.monotonic()<deadline
            time.sleep(.01);run=client.get(f"/api/runs/{run['id']}").json()
        assert run['status']=='succeeded',run
        p=client.post(f"/api/proposals/{run['proposal_id']}/apply",json={'base_revision':p['current_revision']}).json()
        if kind=='expand':p=client.post(f"/api/projects/{p['id']}/story/confirm",json={'base_revision':p['current_revision']}).json()
    original=p['document'];facts=lambda doc:[{k:v for k,v in b.items() if k!='prompt'} for b in doc['beats']]
    response=client.patch(f"/api/projects/{p['id']}",json={'base_revision':p['current_revision'],'brief':{**p['brief'],'performance_mode':'emotional_micro'}})
    assert response.status_code==200,response.text
    p=response.json()
    assert p['document']['story']==original['story'] and facts(p['document'])==facts(original)
    assert p['document']['shots'][0]['prompt']!=original['shots'][0]['prompt']
    before=p['document']
    response=client.patch(f"/api/projects/{p['id']}",json={'base_revision':p['current_revision'],'brief':{**p['brief'],'prompt_profile':'motion_first_image_to_video'}})
    assert response.status_code==200,response.text
    p=response.json()
    assert p['document']['story']==original['story'] and facts(p['document'])==facts(original)
    assert p['document']['shots'][0]['profile']=='motion_first_image_to_video'
    assert p['document']['beats'][0]['prompt']!=before['beats'][0]['prompt']

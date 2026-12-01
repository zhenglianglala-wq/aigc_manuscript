from tests.api.test_workflows import project,conversation,chat


def test_edit_updates_fragment_and_preserves_unrelated_sources(client):
    p=project(client);c=conversation(client,p)
    first=chat(client,c,'蓝色外套')
    chat(client,c,'红色围巾')
    s=client.app.state.store
    users=[m for m in s.list('message',p['id']) if m['role']=='user']
    before=s.get('conversation_summary',c['id'])
    untouched=next(f for f in before['fragments'] if f['message_id']==users[1]['id'])
    response=client.patch(f"/api/messages/{users[0]['id']}",json={'base_version':1,'content':'绿色外套'})
    assert response.status_code==200,response.text
    assert response.json()['version']==2
    after=s.get('conversation_summary',c['id'])
    assert next(f for f in after['fragments'] if f['message_id']==users[1]['id'])==untouched
    changed=next(f for f in after['fragments'] if f['message_id']==users[0]['id'])
    from backend.content_store import read_slice
    assert read_slice(s,changed)=='绿色外套'
    assert after['version']>before['version']
    assert client.get(f"/api/runs/{first['id']}/context").json()['valid'] is False
    conflict=client.patch(f"/api/messages/{users[0]['id']}",json={'base_version':1,'content':'过期改动'})
    assert conflict.status_code==409
    assert s.get('message',users[0]['id'])['content']=='绿色外套'


def test_delete_removes_only_affected_summary_fragment(client):
    p=project(client);c=conversation(client,p)
    chat(client,c,'第一个事实');chat(client,c,'第二个事实')
    s=client.app.state.store;users=[m for m in s.list('message',p['id']) if m['role']=='user']
    assert client.delete(f"/api/messages/{users[0]['id']}").status_code==200
    cache=s.get('conversation_summary',c['id'])
    assert users[0]['id'] not in [f['message_id'] for f in cache['fragments']]
    assert users[1]['id'] in [f['message_id'] for f in cache['fragments']]
    response=client.get(f"/api/conversations/{c['id']}/summary")
    assert response.status_code==200,response.text
    assert response.json()['method']=='incremental-extractive'

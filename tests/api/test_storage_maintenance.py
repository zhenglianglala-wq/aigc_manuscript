from datetime import datetime,timedelta,timezone
from uuid import uuid4
from tests.api.test_workflows import project,conversation,chat,run


def test_context_compaction_preserves_provenance_and_idempotency(client):
    p=project(client);c=conversation(client,p,'project_memory');r=chat(client,c,'请用蓝色雨伞')
    store=client.app.state.store
    old=(datetime.now(timezone.utc)-timedelta(days=40)).isoformat()
    with store.tx():
        ctx=store.get('context',r['context_id']);ctx['created_at']=old;store.put('context',ctx)
        saved=store.get('run',r['id']);request=saved['request'];saved['created_at']=old;store.put('run',saved)
    response=client.post('/api/storage/maintenance')
    assert response.status_code==200,response.text
    ctx=client.get(f"/api/runs/{r['id']}/context").json()
    assert ctx['archived'] and ctx['messages']==[] and ctx['message_ids']
    replay=client.post(f"/api/conversations/{c['id']}/messages",json=request['message_body'])
    assert replay.status_code==202 and replay.json()['id']==r['id']
    source=ctx['message_ids'][0]
    assert client.delete(f'/api/messages/{source}').status_code==200
    assert not client.get(f"/api/runs/{r['id']}/context").json()['valid']


def test_recent_count_and_running_context_protection(client):
    from backend.storage import maintain,StoragePolicy
    s=client.app.state.store;p=project(client)
    with s.tx():
        for n in range(8):
            cid=f'ctx-{n}';s.put('context',{'id':cid,'project_id':p['id'],'created_at':f'2026-01-0{n+1}T00:00:00+00:00','messages':[{'content':'x'*1000}],'memories':[],'message_ids':[],'memory_ids':[],'summary':{'text':'xxx','source_message_ids':[]},'valid':True})
        s.put('run',{'id':'active','project_id':p['id'],'context_id':'ctx-0','status':'running','created_at':'2026-01-01T00:00:00+00:00','request':{}})
    maintain(s,policy=StoragePolicy(context_days=99999,full_contexts=2))
    assert sum(not x.get('archived',False) for x in s.list('context'))==3
    assert s.get('context','ctx-0')['messages']


def test_backups_rotated_and_stats(client):
    for _ in range(7):
        response=client.post('/api/backups');assert response.status_code==201,response.text
    s=client.app.state.store
    assert len(s.list('backup'))==5
    assert len(list((s.path/'backups').glob('*.sqlite3')))==5
    stats=client.get('/api/storage').json()
    assert stats['policy']['backup_count']==5
    assert stats['total_bytes']>0 and stats['database']['limit_bytes']>0


def test_total_quota_blocks_growth_but_cleanup_works(client,monkeypatch):
    p=project(client)
    monkeypatch.setenv('STORAGE_TOTAL_MAX_BYTES','1')
    response=client.post(f"/api/projects/{p['id']}/runs",json={'kind':'expand','base_revision':1,'idempotency_key':str(uuid4())})
    assert response.status_code==507,response.text
    assert response.json()['error']['code']=='STORAGE_LIMIT'
    assert client.delete(f"/api/projects/{p['id']}").status_code==200
    assert client.post('/api/storage/maintenance').status_code==200


def test_persistent_quota_rejects_first_overflowing_transaction(client,monkeypatch):
    from backend.storage import managed_bytes
    s=client.app.state.store
    limit=managed_bytes(s)+256
    monkeypatch.setenv('STORAGE_TOTAL_MAX_BYTES',str(limit))
    response=client.post('/api/projects',json={'brief':{'description':'x'*6000,'duration_seconds':5}})
    assert response.status_code==507,response.text
    assert client.get('/api/projects').json()==[]
    assert managed_bytes(s)<=limit


def test_manual_backup_is_not_rotated_or_removed_as_orphan(client):
    s=client.app.state.store
    folder=s.path/'backups';folder.mkdir(exist_ok=True)
    manual=folder/'my-manual-archive.zip';manual.write_bytes(b'user-managed-file')
    response=client.post('/api/storage/maintenance')
    assert response.status_code==200,response.text
    assert manual.read_bytes()==b'user-managed-file'

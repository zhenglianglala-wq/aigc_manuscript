"""API integration uses deterministic vectors; model quality has a separate real test."""
import json
from tests.api.test_workflows import project,run,conversation,chat
from tests.api.test_memory_types import make_memory,confirm


def test_api_semantic_selection_reaches_context_and_excludes_updated_source(client,monkeypatch):
    from memory import semantic
    monkeypatch.setenv('EMBEDDING_MODE','fastembed')
    async def vector(text,**kwargs):
        return {'vector':[1.,0.] if text.startswith('雨') else [0.,1.],'model':'fastembed:synthetic','dimension':2,'provider':'fastembed','resource':'local_cpu','paid':False}
    monkeypatch.setenv('EMBEDDING_MODEL','synthetic')
    monkeypatch.setattr(semantic,'embed_text',vector)
    p=project(client,description='雨夜公路');a=confirm(client,make_memory(client,memory_type='episode',content='雨后街灯',keywords=['无关标签']))
    b=confirm(client,make_memory(client,memory_type='episode',content='海边阳光',keywords=['雨夜']))
    r=run(client,p);ctx=client.get(f"/api/runs/{r['id']}/context").json()
    assert a['id'] in ctx['memory_ids'] and b['id'] not in ctx['memory_ids']
    retrieval=ctx['memory_resolution']['episode_retrieval']
    assert retrieval['method']=='cosine' and retrieval['matched'][0]['version']==a['version']
    response=client.patch(f"/api/memories/{a['id']}",json={'expected_version':a['version'],'content':'海浪礁石'})
    assert response.status_code==200
    assert not client.get(f"/api/runs/{r['id']}/context").json()['valid']
    assert client.get('/api/memories/semantic/status').json()['pending']>=0
    assert client.post('/api/memories/semantic/reindex').status_code==200


def test_isolated_conversation_never_calls_embeddings(client,monkeypatch):
    from backend import main
    async def forbidden(*args,**kwargs):raise AssertionError('isolated conversation must not embed global memories')
    p=project(client);c=conversation(client,p)
    confirm(client,make_memory(client,memory_type='episode',content='已确认旧事'))
    monkeypatch.setattr(main,'prepare_retrieval',forbidden)
    assert chat(client,c)['status']=='succeeded'

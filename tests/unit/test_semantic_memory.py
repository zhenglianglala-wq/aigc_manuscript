"""Synthetic vector tests validate isolation/lifecycle, not model quality."""
import asyncio
import math
import pytest
from backend.store import Store, DomainError
from memory import semantic
from tools import embeddings

@pytest.fixture
def store(tmp_path,monkeypatch):
 monkeypatch.setenv('EMBEDDING_MODE','fastembed')
 s=Store(tmp_path)
 with s.tx():
  for pid in ('p','other'):s.put('project',{'id':pid,'owner_id':'local-owner','brief':{'description':'下雨的街头'}})
 yield s
 s.conn.close()

def memory(store,id,**changes):
 value={'id':id,'owner_id':'local-owner','scope':'project','project_id':'p','status':'confirmed','memory_type':'episode','content':'雨夜路面倒影','version':1,**changes}
 with store.tx():store.put('memory',value)
 return value

async def fake_embedding(text,**kwargs):
 return {'vector':[1.,0.] if '雨' in text else [0.,1.],'model':'synthetic/test','dimension':2,'provider':'test','resource':'local_cpu','paid':False}

def test_empty_and_disabled_never_call_embedding(store,monkeypatch):
 async def fail(*args,**kwargs):raise AssertionError('must not invoke model')
 monkeypatch.setattr(semantic,'embed_text',fail)
 selected,meta=asyncio.run(semantic.prepare_retrieval(store,'p','rain'))
 assert selected==[] and meta['status']=='empty'
 memory(store,'a');monkeypatch.setenv('EMBEDDING_MODE','disabled')
 selected,meta=asyncio.run(semantic.prepare_retrieval(store,'p','rain'))
 assert selected==[] and meta['status']=='skipped'

def test_semantic_isolation_lifecycle_and_version(store,monkeypatch):
 monkeypatch.setattr(semantic,'embed_text',fake_embedding)
 a=memory(store,'a');memory(store,'user',scope='user',project_id=None)
 memory(store,'foreign',project_id='other');memory(store,'owner',owner_id='someone-else')
 memory(store,'candidate',status='candidate');memory(store,'preference',memory_type='preference')
 selected,meta=asyncio.run(semantic.prepare_retrieval(store,'p','下雨的街头'))
 assert {m['id'] for m in selected}=={'a','user'}
 assert meta['model']=='synthetic/test' and all(m['semantic_score']>.99 for m in selected)
 frozen=asyncio.run(semantic.prepare_query(store,'p','下雨的街头'))
 with store.tx():
  a.update(version=2,content='晴天山峰');store.put('memory',a)
 selected,_=semantic.retrieve_episodes(store,'p','下雨的街头',prepared_query=frozen)
 assert 'a' not in {m['id'] for m in selected}
 with store.tx():
  user=store.get('memory','user');user['status']='deleted';store.put('memory',user)
 selected,_=semantic.retrieve_episodes(store,'p','下雨的街头',prepared_query=frozen)
 assert selected==[]

def test_one_index_per_memory_and_limit_five(store,monkeypatch):
 monkeypatch.setattr(semantic,'embed_text',fake_embedding)
 for i in range(8):memory(store,str(i))
 selected,_=asyncio.run(semantic.prepare_retrieval(store,'p','下雨的街头'))
 assert len(selected)==5 and len(store.list('memory_embedding'))==8
 a=store.get('memory','0')
 with store.tx():a['version']=2;store.put('memory',a)
 asyncio.run(semantic.index_memory(store,a))
 assert len(store.list('memory_embedding'))==8
 assert store.get('memory_embedding','0')['memory_version']==2

def test_vector_validation_and_remote_endpoints(monkeypatch):
 for vector in ([0.,0.],[math.nan,1.],[math.inf,1.],[],['x']):
  with pytest.raises(DomainError):embeddings.validate_vector(vector)
 for url in ('https://api.example.com','http://192.168.1.2:11434','http://127.0.0.1:11434/?key=secret'):
  with pytest.raises(DomainError):embeddings.local_url(url)
 assert embeddings.local_url('http://localhost:11434')=='http://127.0.0.1:11434'

def test_query_cache_bounded_and_content_keyed(monkeypatch,tmp_path):
 calls=[]
 async def provider(text,config,query):calls.append(text);return [1.,2.]
 monkeypatch.setattr(embeddings,'_embed_provider',provider)
 config={'provider':'ollama','model':'test','base_url':'http://127.0.0.1:11434','cache_dir':str(tmp_path)}
 async def run():
  await embeddings.embed_text('a',config=config,query=True)
  await embeddings.embed_text('a',config=config,query=True)
  for i in range(140):await embeddings.embed_text(str(i),config=config,query=True)
 asyncio.run(run())
 assert calls.count('a')==1 and len(embeddings._query_cache)<=128


def test_valid_maximum_brief_and_message_fit_embedding_input(monkeypatch,tmp_path):
 async def provider(text,config,query):return [1.,2.]
 monkeypatch.setattr(embeddings,'_embed_provider',provider)
 config={'provider':'ollama','model':'boundary','base_url':'http://127.0.0.1:11434','cache_dir':str(tmp_path)}
 result=asyncio.run(embeddings.embed_text('简'*6000+' '+'话'*6000,config=config,query=True))
 assert result['dimension']==2
 with pytest.raises(DomainError):asyncio.run(embeddings.embed_text('x'*16001,config=config,query=True))


def test_retrieval_rejects_episode_confirmed_during_query(store, monkeypatch):
    memory(store, 'one')

    async def embed(text, *, config, query):
        if query:
            memory(store, 'newly-confirmed')
        return {'vector': [1., 0.], 'dimension': 2, 'model': 'fastembed:BAAI/bge-small-zh-v1.5'}

    monkeypatch.setattr(semantic, 'embed_text', embed)
    with pytest.raises(DomainError) as raised:
        asyncio.run(semantic.prepare_retrieval(store, 'p', '下雨的街头'))
    assert raised.value.code == 'RETRIEVAL_STALE'


def test_final_launch_rejects_different_episode_snapshot(store, monkeypatch):
    memory(store, 'one')
    monkeypatch.setattr(semantic, 'embed_text', fake_embedding)
    _, metadata = asyncio.run(semantic.prepare_retrieval(store, 'p', '下雨的街头'))
    memory(store, 'newly-confirmed')
    with store.tx(), pytest.raises(DomainError) as raised:
        semantic.assert_retrieval_current(store, 'p', metadata)
    assert raised.value.code == 'RETRIEVAL_STALE'


def mock_ollama(monkeypatch):
    import httpx

    monkeypatch.setenv('EMBEDDING_MODE', 'ollama')
    monkeypatch.setenv('EMBEDDING_MODEL', 'test-model')
    state = {'digest': 'a' * 64, 'remote': False, 'embed_calls': []}
    original_client = httpx.AsyncClient

    def respond(request):
        import json
        if request.url.path == '/api/tags':
            model = {'model': 'test-model:latest', 'digest': state['digest']}
            if state['remote']:
                model.update(remote_model='provider-model', remote_host='https://ollama.com')
            return httpx.Response(200, json={'models': [model]})
        assert request.url.path == '/api/embed'
        value = json.loads(request.content)['input']
        state['embed_calls'].append(value)
        if value == '下雨的街头':
            vector = [1., 0.]
        elif state['digest'] == 'a' * 64:
            vector = [1., 0.] if value == '旧关联' else [0., 1.]
        else:
            vector = [1., 0.] if value == '新关联' else [0., 1.]
        if state.get('change_during_embed'):
            state['digest'] = 'b' * 64
        return httpx.Response(200, json={'embeddings': [vector]})

    monkeypatch.setattr(embeddings.httpx, 'AsyncClient',
                        lambda **kw: original_client(transport=httpx.MockTransport(respond), **kw))
    return state


def test_ollama_tag_update_does_not_reuse_old_vectors_or_cached_query(store, monkeypatch):
    backend = mock_ollama(monkeypatch)
    memory(store, 'old', content='旧关联')
    memory(store, 'new', content='新关联')
    first, before = asyncio.run(semantic.prepare_retrieval(store, 'p', '下雨的街头'))
    assert [row['id'] for row in first] == ['old']
    backend['digest'] = 'b' * 64
    second, after = asyncio.run(semantic.prepare_retrieval(store, 'p', '下雨的街头'))
    assert [row['id'] for row in second] == ['new']
    assert before['model'] != after['model']
    assert backend['embed_calls'].count('下雨的街头') == 2


def test_ollama_cloud_proxy_is_rejected_before_sending_episode_text(store, monkeypatch):
    backend = mock_ollama(monkeypatch)
    backend['remote'] = True
    memory(store, 'one', content='本地私有创作记录')
    with pytest.raises(DomainError) as raised:
        asyncio.run(semantic.prepare_retrieval(store, 'p', '下雨的街头'))
    assert raised.value.code == 'SEMANTIC_UNAVAILABLE'
    assert backend['embed_calls'] == []
    assert store.list('memory_embedding') == []


def test_ollama_model_change_during_embed_does_not_publish_vector(store, monkeypatch):
    backend = mock_ollama(monkeypatch)
    backend['change_during_embed'] = True
    memory(store, 'one', content='旧关联')
    with pytest.raises(DomainError) as raised:
        asyncio.run(semantic.prepare_retrieval(store, 'p', '另一条查询'))
    assert raised.value.code == 'SEMANTIC_UNAVAILABLE'
    assert store.list('memory_embedding') == []

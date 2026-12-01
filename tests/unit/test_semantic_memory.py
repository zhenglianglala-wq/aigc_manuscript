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

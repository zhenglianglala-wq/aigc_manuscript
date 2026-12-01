"""Opt-in real local ONNX retrieval; the model cache is runtime data, not Git."""
import asyncio
from pathlib import Path
import pytest
import os
from backend.store import Store
from tools import embeddings
from memory import semantic

pytestmark=pytest.mark.skipif(os.environ.get('AIGC_REAL_EMBEDDING_TEST')!='1',reason='Opt-in local CPU model download')

def test_real_chinese_semantics_without_keyword_match(tmp_path,monkeypatch):
    monkeypatch.setenv('EMBEDDING_MODE','fastembed')
    monkeypatch.setenv('EMBEDDING_MIN_SCORE','.55')
    root=Path(__file__).resolve().parents[2]
    config={'provider':'fastembed','model':'BAAI/bge-small-zh-v1.5','base_url':None,'cache_dir':str(root/'data'/'embedding-models')}
    monkeypatch.setattr(semantic,'configured',lambda store:config)
    store=Store(tmp_path)
    with store.tx():
        store.put('project',{'id':'p','owner_id':'local-owner','brief':{'description':'夜晚下雨的城市路面有反光'}})
        for identifier,content,keywords in [('rain','雨后的街道映出霓虹灯光，人物撑着伞站在路边。',['非匹配标签']),('beach','晴朗海边沙滩上晒太阳，蓝天白云。',['下雨'])]:
            store.put('memory',{'id':identifier,'owner_id':'local-owner','project_id':'p','scope':'project','memory_type':'episode','status':'confirmed','content':content,'version':1,'keywords':keywords})
    selected,metadata=asyncio.run(semantic.prepare_retrieval(store,'p','夜晚下雨的城市路面有反光'))
    assert [m['id'] for m in selected]==['rain'],[(m['id'],m['semantic_score']) for m in selected]
    assert metadata['dimension']==512 and metadata['paid'] is False
    assert len(store.list('memory_embedding'))==2
    store.close()


@pytest.mark.skipif(not os.environ.get('AIGC_TEST_POSTGRES_URL'),reason='Isolated PostgreSQL required')
def test_real_pgvector_and_chinese_model_together(tmp_path,monkeypatch):
    import psycopg
    from psycopg import sql
    from uuid import uuid4
    from backend.postgres_store import PostgresStore
    root=Path(__file__).resolve().parents[2]
    config={'provider':'fastembed','model':'BAAI/bge-small-zh-v1.5','base_url':None,'cache_dir':str(root/'data'/'embedding-models')}
    monkeypatch.setenv('EMBEDDING_MODE','fastembed');monkeypatch.setenv('EMBEDDING_MIN_SCORE','.55')
    monkeypatch.setattr(semantic,'configured',lambda store:config)
    schema='semantic_'+uuid4().hex[:16];url=os.environ['AIGC_TEST_POSTGRES_URL'];store=PostgresStore(tmp_path,url,schema=schema)
    try:
        with store.tx():
            store.put('project',{'id':'p','owner_id':'local-owner','brief':{'description':'夜晚下雨的城市路面有反光'}})
            for identifier,content in [('rain','雨后的街道映出霓虹灯光，人物撑着伞站在路边。'),('beach','晴朗海边沙滩上晒太阳，蓝天白云。')]:
                store.put('memory',{'id':identifier,'owner_id':'local-owner','project_id':'p','scope':'project','memory_type':'episode','status':'confirmed','content':content,'version':1})
        selected,metadata=asyncio.run(semantic.prepare_retrieval(store,'p','夜晚下雨的城市路面有反光'))
        assert [m['id'] for m in selected]==['rain']
        assert metadata['dimension']==512 and metadata['method']=='cosine'
        assert store.get_embedding('rain')['memory_version']==1
        with store.tx():
            memory=store.get('memory','rain');memory.update(content='晴天的白色云朵',version=2);store.put('memory',memory)
        assert store.get_embedding('rain') is None
    finally:
        store.close()
        with psycopg.connect(url,autocommit=True) as conn:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))

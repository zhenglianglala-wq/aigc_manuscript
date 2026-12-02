"""Real PostgreSQL tests. Set TEST_POSTGRES_URL to an isolated test database.

Each test owns a random dedicated schema and drops only that schema afterward.
No production schema or user container is enumerated, replaced, or stopped.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
import pytest

from backend.postgres_store import PostgresStore
from backend.store import Store, DomainError
from backend.content_store import collect_content
from scripts.backup import validate

URL = os.environ.get('TEST_POSTGRES_URL')
pytestmark = pytest.mark.skipif(not URL, reason='TEST_POSTGRES_URL is required for actual PostgreSQL integration')


@pytest.fixture
def pg(tmp_path):
    schema='codex_pg_'+uuid4().hex
    store=PostgresStore(tmp_path/'pg',URL,schema=schema)
    yield store
    store.close()
    with psycopg.connect(URL,autocommit=True) as connection:
        connection.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))


def project_and_conversation(store):
    with store.tx():
        store.put('project',{'id':'p','owner_id':'local-owner','current_revision':1})
        store.put('revision',{'id':'p:1','project_id':'p','version':1})
        store.put('conversation',{'id':'c','project_id':'p','context_policy':'isolated'})


def test_real_pg_content_codec_summary_and_atomic_rollback(pg,tmp_path):
    project_and_conversation(pg)
    text='只存一份的中文正文'*100
    with pg.tx():
        pg.put('message',{'id':'m','project_id':'p','conversation_id':'c','role':'user','content':text})
        for index in range(10):
            pg.put('context',{'id':str(index),'project_id':'p','messages':[{'id':'m','role':'user','content':text[:120]}],'memories':[],'summary':{'text':''},'valid':True})
    assert pg.get('message','m')['content']==text
    assert pg.get('context','0')['messages'][0]['content']==text[:120]
    assert len(pg.list('content'))==1
    assert pg.get('conversation_summary','c')['fragments'][0]['message_id']=='m'
    assert pg.message_positions(['m'])['m']>0
    assert pg.summaries_with_source('m')[0]['id']=='c'
    with pytest.raises(RuntimeError):
        with pg.tx():
            pg.put('message',{'id':'rolled-back','project_id':'p','conversation_id':'c','role':'user','content':'事务必须回滚'})
            raise RuntimeError('expected rollback')
    assert pg.get('message','rolled-back',False) is None
    assert len(pg.list('content'))==1
    with pg.tx():
        pg.put('excluded_source',{'id':'m','reason':'source_deleted'})
        pg.delete('message','m')
    assert pg.get('conversation_summary','c')['fragments']==[]
    snapshot=tmp_path/'snapshot.sqlite3';pg.export_sqlite(snapshot);validate(snapshot)
    assert pg.database_stats()['backend']=='postgresql'
    with pytest.raises(DomainError,match='') as exc:
        pg.conn.execute('PRAGMA page_count')
    assert exc.value.code=='DATABASE_DIALECT'


def test_two_instances_serialize_read_modify_write_transactions(pg):
    peer=PostgresStore(pg.path,URL,schema=pg.schema,initialize=False)
    try:
        with pg.tx():pg.put('counter',{'id':'count','value':0})
        def increment(store):
            for _ in range(8):
                with store.tx():
                    item=store.get('counter','count');item['value']+=1;store.put('counter',item)
        with ThreadPoolExecutor(max_workers=2) as executor:
            list(executor.map(increment,[pg,peer]))
        assert pg.get('counter','count')['value']==16
    finally:peer.close()


def test_runtime_single_scheduler_and_explicit_recovery(pg):
    with pg.tx():pg.put('run',{'id':'orphan','status':'running','request':{}})
    peer=PostgresStore(pg.path,URL,schema=pg.schema)
    try:
        assert peer.get('run','orphan')['status']=='running'
        pg.acquire_runtime()
        with pytest.raises(DomainError) as caught:peer.acquire_runtime()
        assert caught.value.code=='RUNTIME_ALREADY_ACTIVE'
        assert pg.recover_interrupted_runs()==1
        assert peer.get('run','orphan')['status']=='interrupted'
        pg.release_runtime();peer.acquire_runtime();peer.release_runtime()
    finally:peer.close()


def test_database_quota_rejects_large_payload_before_toast_allocation(pg):
    before=pg.persistent_bytes();old_limit=pg.max_database_bytes
    pg.max_database_bytes=pg._live_bytes()+1024
    try:
        with pytest.raises(DomainError) as caught:
            with pg.tx():pg.put('message',{'id':'too-large','content':'X'*200000})
        assert caught.value.code=='STORAGE_LIMIT'
        assert pg.get('message','too-large',False) is None
        assert pg.persistent_bytes()==before
    finally:pg.max_database_bytes=old_limit


def test_pgvector_filters_model_dimension_owner_and_project(pg):
    def entry(id,vector,**fields):
        return {'id':id,'owner_id':'local-owner','scope':'project','project_id':'p',
                'memory_version':1,'content_hash':'hash','model':'test:model','dimension':len(vector),
                'vector':vector,'updated_at':'2026-12-01',**fields}
    with pg.tx():
        pg.upsert_embedding(entry('match',[1.,0.]))
        pg.upsert_embedding(entry('wrong-owner',[1.,0.],owner_id='someone-else'))
        pg.upsert_embedding(entry('wrong-project',[1.,0.],project_id='other'))
        pg.upsert_embedding(entry('wrong-model',[1.,0.],model='other:model'))
        pg.upsert_embedding(entry('wrong-dimension',[1.,0.,0.]))
        pg.upsert_embedding(entry('user-match',[.9,.1],scope='user',project_id=None))
    rows=pg.search_embeddings([1.,0.],'test:model',2,'local-owner','p')
    assert [r['id'] for r in rows]==['match','user-match']
    assert rows[0]['score']==pytest.approx(1.)
    assert pg.get_embedding('match')['memory_version']==1
    with pg.tx():pg.delete_embedding('match')
    assert pg.get_embedding('match') is None


def test_newer_schema_is_not_silently_downgraded(pg):
    with pg.tx():pg.conn.execute('UPDATE schema_version SET version=99')
    with pytest.raises(DomainError) as caught:PostgresStore(pg.path,URL,schema=pg.schema)
    assert caught.value.code=='DATABASE_SCHEMA_NEWER'
    assert pg.conn.execute('SELECT version FROM schema_version').fetchone()[0]==99


def test_readonly_sqlite_migration_preserves_source_and_rejects_nonempty(pg,tmp_path):
    from scripts.migrate_postgres import migrate,digest_rows,rows_from_sqlite
    source=Store(tmp_path/'source')
    with source.tx():
        source.put('project',{'id':'source-project'})
        source.put('conversation',{'id':'source-session','project_id':'source-project','context_policy':'isolated'})
        source.put('message',{'id':'source-message','project_id':'source-project','conversation_id':'source-session','role':'user','content':'迁移时保留原文'})
    path=source.db_path;source.close();before=digest_rows(rows_from_sqlite(path))
    # A fresh target with initialized owner records is intentionally nonempty.
    with pytest.raises(DomainError) as caught:migrate(path,URL,tmp_path/'source',schema=pg.schema,confirm=True)
    assert caught.value.code=='MIGRATION_TARGET_NOT_EMPTY'
    with pg.tx():pg.conn.execute('DELETE FROM entities')
    result=migrate(path,URL,tmp_path/'source',schema=pg.schema,confirm=True)
    assert result['status']=='migrated' and result['source_unchanged']
    assert pg.get('message','source-message')['content']=='迁移时保留原文'
    assert digest_rows(rows_from_sqlite(path))==before


def test_native_dump_restore_roundtrip_and_refuse_overwrite(pg,tmp_path):
    container=os.environ.get('TEST_POSTGRES_CONTAINER')
    if not container:pytest.skip('TEST_POSTGRES_CONTAINER is required for pg_dump/pg_restore client integration')
    from scripts.postgres_backup import backup,restore
    project_and_conversation(pg)
    with pg.tx():
        pg.put('message',{'id':'backup-message','project_id':'p','conversation_id':'c','role':'user','content':'native backup'})
        pg.upsert_embedding({'id':'native-vector','owner_id':'local-owner','scope':'project','project_id':'p',
                             'memory_version':1,'content_hash':'native-hash','model':'native-model','dimension':2,
                             'vector':[1.,0.],'updated_at':'2026-12-01'})
    destination=tmp_path/'native.dump'
    metadata=backup(URL,destination,tmp_path/'backup-client',schema=pg.schema,container=container)
    assert metadata['entities']>0
    with pytest.raises(ValueError,match='not empty'):
        restore(URL,destination,tmp_path/'restore-client',schema=pg.schema,container=container,confirm=True)
    with pg.tx():pg.conn.execute('DELETE FROM entities');pg.conn.execute('DELETE FROM memory_embeddings')
    result=restore(URL,destination,tmp_path/'restore-client',schema=pg.schema,container=container,confirm=True)
    assert result['restored']
    assert pg.get('message','backup-message')['content']=='native backup'
    assert pg.get_embedding('native-vector')['content_hash']=='native-hash'
    assert pg.search_embeddings([1.,0.],'native-model',2,'local-owner','p')[0]['score']==pytest.approx(1.)


def test_runtime_connection_loss_stops_old_scheduler_writes(pg):
    pg.acquire_runtime()
    pid=pg._runtime_connection.info.backend_pid
    with psycopg.connect(URL,autocommit=True) as connection:
        connection.execute('SELECT pg_terminate_backend(%s)',(pid,))
    peer=PostgresStore(pg.path,URL,schema=pg.schema,initialize=False)
    try:
        peer.acquire_runtime()
        with pytest.raises(DomainError) as caught:
            with pg.tx():pg.put('counter',{'id':'must-not-write','value':1})
        assert caught.value.code=='RUNTIME_LOCK_LOST'
        assert peer.get('counter','must-not-write',False) is None
    finally:peer.close()


def test_runtime_owner_loss_during_transaction_rolls_back(pg):
    pg.acquire_runtime()
    owner_pid = pg._runtime_connection.info.backend_pid
    with psycopg.connect(URL, autocommit=True) as admin:
        with pytest.raises(DomainError) as failure:
            with pg.tx():
                pg.put('probe', {'id': 'uncommitted'})
                assert admin.execute('SELECT pg_terminate_backend(%s, 5000)', (owner_pid,)).fetchone()[0]
    assert failure.value.code == 'RUNTIME_LOCK_LOST'
    assert pg.get('probe', 'uncommitted', False) is None


def test_batch_updates_do_not_rescan_database_for_each_entity(pg, monkeypatch):
    original = pg._live_bytes
    calls = 0

    def measured():
        nonlocal calls
        calls += 1
        return original()

    monkeypatch.setattr(pg, '_live_bytes', measured)
    with pg.tx():
        for index in range(30):
            pg.put('probe', {'id': str(index), 'value': '写入测试' * 100})
    assert len(pg.list('probe')) == 30
    assert calls <= 4

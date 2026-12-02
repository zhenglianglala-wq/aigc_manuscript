"""Real PG API parity, configured only against an isolated integration database."""
import os
from uuid import uuid4
import pytest

pytestmark=pytest.mark.skipif(not os.environ.get('AIGC_TEST_POSTGRES_URL'),reason='Isolated PostgreSQL URL required')


def test_pg_workflow_context_edit_and_portable_media_backup(tmp_path,monkeypatch):
    from backend.postgres_store import PostgresStore
    import psycopg
    from psycopg import sql
    schema='integration_'+uuid4().hex[:16]
    url=os.environ['AIGC_TEST_POSTGRES_URL']
    monkeypatch.setenv('STORE_BACKEND','postgresql');monkeypatch.setenv('DATABASE_URL',url);monkeypatch.setenv('POSTGRES_SCHEMA',schema)
    monkeypatch.setenv('LLM_MODE','fixture');monkeypatch.setenv('IMAGE_MODE','fixture')
    monkeypatch.setenv('PAID_CALLS_ENABLED','false');monkeypatch.setenv('LLM_API_KEY','')
    monkeypatch.setenv('EMBEDDING_MODE','disabled')
    from backend.main import create_app
    from fastapi.testclient import TestClient
    from tests.api.test_workflows import project,run,apply,conversation,chat
    from tests.api.test_style_selection import reference
    try:
        with TestClient(create_app(tmp_path)) as client:
            assert client.get('/health').json()['database']=='postgresql'
            p=project(client);p=apply(client,p,run(client,p))
            c=conversation(client,p);record=chat(client,c,'人物穿蓝色外套，背景音乐用钢琴。')
            messages=client.get(f"/api/conversations/{c['id']}/messages").json();m=next(m for m in messages if m['role']=='user')
            assert client.patch(f"/api/messages/{m['id']}",json={'base_version':1,'content':'人物穿绿色外套，背景音乐用钢琴。'}).status_code==200
            context_url = f"/api/runs/{record['id']}/context"
            revised = client.get(context_url).json()
            assert not revised['valid'] and revised['source_revised']
            assert [m['content'] for m in revised['messages']] == ['背景音乐用钢琴。']
            assert client.get(f"/api/conversations/{c['id']}/summary").json()['version']>1
            reference(client)
            response=client.post('/api/backups');assert response.status_code==201,response.text
            backup=client.get(f"/api/backups/{response.json()['id']}/download");assert backup.status_code==200 and backup.content[:2]==b'PK'
            assert client.post('/api/storage/maintenance?reclaim=true').status_code==200
            assert client.get('/api/storage').json()['backend']=='postgresql'
        with TestClient(create_app(tmp_path)) as client:
            assert client.get(f"/api/projects/{p['id']}").json()['current_revision']==p['current_revision']
            assert client.get(context_url).json() == revised
    finally:
        with psycopg.connect(url,autocommit=True) as conn:conn.execute(sql.SQL('DROP SCHEMA IF EXISTS {} CASCADE').format(sql.Identifier(schema)))

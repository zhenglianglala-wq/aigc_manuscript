"""Fault injection against real, isolated PostgreSQL restore targets."""
import json
import os
from uuid import uuid4

import psycopg
from psycopg import sql
import pytest

from backend.postgres_store import PostgresStore
from scripts import postgres_backup

URL = os.environ.get('TEST_POSTGRES_URL')
CONTAINER = os.environ.get('TEST_POSTGRES_CONTAINER')
pytestmark = pytest.mark.skipif(
    not (URL and CONTAINER), reason='isolated PostgreSQL and its client tools required'
)


@pytest.fixture
def native_backup(tmp_path):
    schema = 'audit_recovery_' + uuid4().hex
    store = PostgresStore(tmp_path / 'pg', URL, schema=schema)
    path = tmp_path / 'workspace.dump'
    try:
        with store.tx():
            store.put('project', {'id': 'original-project', 'title': '复原原稿\t第一行\n第二行'})
        postgres_backup.backup(URL, path, tmp_path / 'pg', schema=schema, container=CONTAINER)
        with store.tx():
            store.conn.execute('DELETE FROM entities')
        yield store, path
    finally:
        store.close()
        with psycopg.connect(URL, autocommit=True) as conn:
            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))


def test_interrupt_at_final_validation_never_publishes_rows(native_backup, monkeypatch, tmp_path):
    store, path = native_backup
    def interrupted(_):
        raise KeyboardInterrupt
    with monkeypatch.context() as patch:
        patch.setattr(postgres_backup, 'validate', interrupted)
        with pytest.raises(KeyboardInterrupt):
            postgres_backup.restore(URL, path, tmp_path, schema=store.schema, container=CONTAINER, confirm=True)
    assert store.conn.execute('SELECT count(*) FROM entities').fetchone()[0] == 0
    postgres_backup.restore(URL, path, tmp_path, schema=store.schema, container=CONTAINER, confirm=True)
    assert store.project('original-project')['title'] == '复原原稿\t第一行\n第二行'


def test_corrupt_manifest_is_rejected_by_validate(native_backup):
    _, path = native_backup
    manifest = postgres_backup.manifest_path(path)
    metadata = json.loads(manifest.read_text())
    del metadata['entity_digest']
    manifest.write_text(json.dumps(metadata))
    with pytest.raises(ValueError):
        postgres_backup.inspect_archive(path)


def test_dump_remains_coherent_while_workspace_accepts_writes(native_backup, monkeypatch, tmp_path):
    store, _ = native_backup
    with store.tx():
        store.put('profile', {'id': 'owner'})
        store.put('project', {'id': 'original-project', 'title': 'before snapshot'})
    destination = tmp_path / 'online.dump'
    original = postgres_backup.run_client

    def write_during_dump(*args, **kwargs):
        with store.tx():
            store.put('project', {'id': 'original-project', 'title': 'after snapshot'})
        return original(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(postgres_backup, 'run_client', write_during_dump)
        postgres_backup.backup(URL, destination, tmp_path, schema=store.schema, container=CONTAINER)
    restored_schema = 'audit_rehearsal_' + uuid4().hex
    try:
        postgres_backup.restore(URL, destination, tmp_path, schema=restored_schema, container=CONTAINER, confirm=True)
        restored = PostgresStore(tmp_path / 'rehearsal', URL, schema=restored_schema)
        try:
            assert restored.project('original-project')['title'] == 'before snapshot'
            with restored.tx():
                restored.put('project', {'id': 'new-project'})
        finally:
            restored.close()
        assert store.project('original-project')['title'] == 'after snapshot'
    finally:
        with psycopg.connect(URL, autocommit=True) as conn:
            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(restored_schema)))


def make_portable_workspace(data_dir):
    from backend.store import Store
    store = Store(data_dir)
    with store.tx():
        store.put('photo_project', {'id': 'photo-project'})
        store.put('photo_asset', {
            'id': 'photo-file', 'photo_project_id': 'photo-project', 'filename': 'photo.svg',
        })
    store.close()
    return store.db_path


def test_preflight_fails_when_source_media_is_missing(native_backup, tmp_path):
    from scripts.migrate_postgres import migrate
    store, _ = native_backup
    source_dir = tmp_path / 'broken-source'
    source = make_portable_workspace(source_dir)
    with pytest.raises(ValueError, match='Photo files missing'):
        migrate(source, URL, source_dir, schema=store.schema)
    assert store.conn.execute('SELECT count(*) FROM entities').fetchone()[0] == 0


def test_portable_zip_is_sufficient_to_restore_postgres(native_backup, tmp_path):
    from scripts.migrate_postgres import migrate
    from scripts.photo_backup import write_bundle
    from backend.store import DomainError
    store, _ = native_backup
    source_dir = tmp_path / 'portable-source'
    source = make_portable_workspace(source_dir)
    media = source_dir / 'photo-assets' / 'photo.svg'
    media.parent.mkdir()
    media.write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg"/>')
    archive = tmp_path / 'workspace.zip'
    write_bundle(source, source_dir, archive)
    source.unlink()
    saved_bytes = media.read_bytes()
    media.unlink()
    restored_dir = tmp_path / 'recovery'

    preview = migrate(archive, URL, restored_dir, schema=store.schema)
    assert preview['status'] == 'validated'
    assert not restored_dir.exists()
    migrate(archive, URL, restored_dir, schema=store.schema, confirm=True)
    assert store.get('photo_asset', 'photo-file')['filename'] == 'photo.svg'
    assert (restored_dir / 'photo-assets' / 'photo.svg').read_bytes() == saved_bytes
    with pytest.raises(DomainError, match=''):
        migrate(archive, URL, restored_dir, schema=store.schema, confirm=True)
    assert (restored_dir / 'photo-assets' / 'photo.svg').read_bytes() == saved_bytes


def test_portable_restore_rolls_back_database_on_conflicting_existing_media(native_backup, tmp_path):
    from scripts.migrate_postgres import migrate
    from scripts.photo_backup import write_bundle

    store, _ = native_backup
    old_dir = tmp_path / 'source'
    source = make_portable_workspace(old_dir)
    media = old_dir / 'photo-assets' / 'photo.svg'
    media.parent.mkdir()
    expected = b'<svg xmlns="http://www.w3.org/2000/svg"><title>source</title></svg>'
    media.write_bytes(expected)
    archive = tmp_path / 'complete.zip'
    write_bundle(source, old_dir, archive)

    restored_dir = tmp_path / 'restore'
    restored = restored_dir / 'photo-assets' / 'photo.svg'
    restored.parent.mkdir(parents=True)
    restored.write_bytes(b'other data')
    with pytest.raises(ValueError, match='already contains a different file'):
        migrate(archive, URL, restored_dir, schema=store.schema, confirm=True)
    assert store.conn.execute('SELECT count(*) FROM entities').fetchone()[0] == 0
    assert restored.read_bytes() == b'other data'

    # This models a previously completed file copy with no committed DB rows.
    restored.write_bytes(expected)
    assert migrate(archive, URL, restored_dir, schema=store.schema, confirm=True)['status'] == 'migrated'
    assert restored.read_bytes() == expected
    assert store.get('photo_asset', 'photo-file')['filename'] == 'photo.svg'

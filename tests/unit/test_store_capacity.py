"""Capacity boundaries use real SQLite pages, not mocked usage figures."""
import sqlite3
import pytest
from backend.store import DomainError, Store


def test_quota_full_is_atomic_and_deletion_still_works(tmp_path):
    store = Store(tmp_path, max_database_bytes=128 * 1024)
    with pytest.raises(DomainError) as raised:
        with store.tx():
            store.put('context', {'id': 'small', 'text': 'keep atomic'})
            store.put('context', {'id': 'large', 'text': 'x' * 200_000})
    assert raised.value.code == 'STORAGE_LIMIT'
    assert raised.value.status == 507
    assert store.get('context', 'small', False) is None
    with store.tx():
        store.put('context', {'id': 'ok', 'text': 'x' * 40_000})
    with store.tx():
        store.delete('context', 'ok')
    assert store.conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    store.conn.close()


def test_capacity_preflight_and_invalid_configuration(tmp_path, monkeypatch):
    store = Store(tmp_path / 'valid', max_database_bytes=128 * 1024)
    with pytest.raises(DomainError, match='') as raised:
        store.check_capacity(200_000)
    assert raised.value.code == 'STORAGE_LIMIT'
    store.conn.close()
    for value in ('0', '-1', 'oops', '1.5'):
        monkeypatch.setenv('STORAGE_DATABASE_MAX_BYTES', value)
        with pytest.raises(ValueError):
            Store(tmp_path / 'invalid')


def test_existing_oversized_database_can_shrink_but_not_grow(tmp_path):
    store = Store(tmp_path, max_database_bytes=1024 * 1024)
    with store.tx():
        store.put('context', {'id': 'big', 'text': 'x' * 240_000})
    store.conn.close()
    store = Store(tmp_path, max_database_bytes=128 * 1024)
    assert len(store.get('context', 'big')['text']) == 240_000
    with pytest.raises(DomainError) as raised:
        with store.tx():
            store.put('context', {'id': 'new', 'text': 'x' * 50_000})
    assert raised.value.code == 'STORAGE_LIMIT'
    with store.tx():
        store.delete('context', 'big')
    assert not store.get('context', 'new', False)
    store.check_capacity(1000)
    store.conn.close()


def test_reclaim_returns_free_pages_to_disk(tmp_path):
    store = Store(tmp_path, max_database_bytes=2 * 1024 * 1024)
    with store.tx():
        for i in range(8):
            store.put('context', {'id': str(i), 'text': 'x' * 100_000})
    store.conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    large = store.db_path.stat().st_size
    with store.tx():
        for i in range(8):
            store.delete('context', str(i))
    result = store.reclaim()
    assert result['after_bytes'] < large / 2
    assert result['before_bytes'] >= result['after_bytes']
    assert store.get('profile', 'owner')['id'] == 'owner'
    with store.tx():
        with pytest.raises(DomainError) as raised:
            store.reclaim()
        assert raised.value.code == 'STORAGE_BUSY'
    assert store.conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    store.conn.close()


def test_sqlite_busy_has_stable_retryable_error(tmp_path):
    store = Store(tmp_path)
    store.conn.execute('PRAGMA busy_timeout=1')
    other = sqlite3.connect(store.db_path)
    other.execute('BEGIN IMMEDIATE')
    try:
        with pytest.raises(DomainError) as raised:
            with store.tx():
                store.put('context', {'id': 'blocked'})
        assert raised.value.code == 'STORAGE_BUSY'
        assert raised.value.status == 503
        assert raised.value.retryable
    finally:
        other.rollback()
        other.close()
        store.conn.close()

"""Startup backfill of memory_type for legacy records must not look like a content edit."""
from backend.store import Store

def test_legacy_memory_backfill_keeps_version_and_time(tmp_path):
    legacy = {'id': 'm1', 'owner_id': 'local-owner', 'scope': 'user', 'project_id': None, 'content': '旧记忆', 'status': 'confirmed', 'version': 3, 'source_message_ids': [], 'source_revision': None, 'created_at': '2026-01-01T00:00:00+00:00', 'updated_at': '2026-01-02T00:00:00+00:00'}
    s = Store(tmp_path)
    with s.tx():
        s.put('memory', legacy)
    s.conn.close()
    s2 = Store(tmp_path)
    m = s2.get('memory', 'm1')
    assert m['memory_type'] == 'preference'
    assert m['version'] == 3 and m['updated_at'] == '2026-01-02T00:00:00+00:00' and m['content'] == '旧记忆'
    s2.conn.close()

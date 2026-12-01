"""Source-level summary updates reuse immutable text and preserve other fragments."""
import json

import pytest

from backend.store import Store


@pytest.fixture
def summary_store(tmp_path):
    store = Store(tmp_path)
    with store.tx():
        store.put('conversation', {'id': 'c', 'project_id': 'p', 'created_at': '2026-01-01'})
    yield store
    store.conn.close()


def put_message(store, identifier, content, **fields):
    message = {'id': identifier, 'conversation_id': 'c', 'project_id': 'p',
               'role': 'user', 'content': content, **fields}
    store.put('message', message)
    return message


def test_late_backfill_is_bounded_and_reuses_complete_source(summary_store):
    from context.summaries import ensure_summary
    store = summary_store
    with store.tx():
        for index in range(45):
            put_message(store, str(index), f'完整来源{index}' + '内容' * 100)
        summary = ensure_summary(store, 'c', 'p')
    assert len(summary['fragments']) == 32
    assert [f['message_id'] for f in summary['fragments']] == [str(i) for i in range(13, 45)]
    assert len(summary['last_changed_message_ids']) <= 8 and summary['source_limit'] == 32
    fragment = summary['fragments'][0]
    assert fragment['start'] == 0 and fragment['end'] == 120
    assert fragment['source_version'] == fragment['content_ref']
    raw = json.loads(store.conn.execute("SELECT value FROM entities WHERE kind='message' AND id='13'").fetchone()[0])
    assert raw['content_ref'] == fragment['content_ref']
    assert store.get('content', fragment['content_ref'])['text'].startswith('完整来源13')


def test_only_changed_fragment_gets_new_version(summary_store, monkeypatch):
    from context.summaries import ensure_summary, message_changed
    store = summary_store
    with store.tx():
        for index in range(3):
            put_message(store, str(index), f'来源{index}')
        before = ensure_summary(store, 'c', 'p')
        changed = put_message(store, '1', '仅改这一条来源')
        message_changed(store, changed)
    after = store.get('conversation_summary', 'c')
    assert after['version'] == before['version'] + 1
    assert after['last_changed_message_ids'] == ['1']
    assert after['fragments'][0] == before['fragments'][0]
    assert after['fragments'][2] == before['fragments'][2]
    assert after['fragments'][1]['content_ref'] != before['fragments'][1]['content_ref']
    original_list = store.list
    def no_message_scan(kind, *args, **kwargs):
        assert kind != 'message', 'Incremental update must not scan every message'
        return original_list(kind, *args, **kwargs)
    monkeypatch.setattr(store, 'list', no_message_scan)
    with store.tx():
        duplicate = put_message(store, '1', '仅改这一条来源', run_id='new-run')
        message_changed(store, duplicate)
        assert ensure_summary(store, 'c', 'p') == after


def test_delete_and_exclude_only_remove_source_and_backfill_window(summary_store):
    from context.summaries import ensure_summary, source_excluded, message_deleted
    store = summary_store
    with store.tx():
        for index in range(35):
            put_message(store, str(index), f'来源{index}')
        before = ensure_summary(store, 'c', 'p')
        store.put('excluded_source', {'id': '10', 'reason': 'source_deleted'})
        source_excluded(store, '10')
        excluded = store.get('conversation_summary', 'c')
    assert len(excluded['fragments']) == 32
    assert '10' not in [f['message_id'] for f in excluded['fragments']]
    assert '2' in [f['message_id'] for f in excluded['fragments']]
    assert next(f for f in before['fragments'] if f['message_id'] == '11') == next(
        f for f in excluded['fragments'] if f['message_id'] == '11')
    with store.tx():
        store.delete('message', '11')
        message_deleted(store, '11')
    deleted = store.get('conversation_summary', 'c')
    assert len(deleted['fragments']) == 32
    assert {'10', '11'}.isdisjoint(f['message_id'] for f in deleted['fragments'])
    assert '1' in [f['message_id'] for f in deleted['fragments']]


def test_render_keeps_old_source_order_and_character_budget(summary_store):
    from context.summaries import ensure_summary, render_summary
    store = summary_store
    with store.tx():
        messages = [put_message(store, str(index), f'来源{index}' + '甲' * 150) for index in range(40)]
        ensure_summary(store, 'c', 'p')
        rendered = render_summary(store, 'c', messages[-30:], budget=1000)
    assert rendered['method'] == 'incremental-extractive'
    assert rendered['source_message_ids'][0] == '20'
    assert 0 < len(rendered['text']) <= 1000
    assert rendered['version'] >= 1 and len(rendered['updated_source_ids']) <= 8


def test_rewriting_message_outside_window_does_not_evict_recent_sources(summary_store):
    from context.summaries import ensure_summary, message_changed
    store = summary_store
    with store.tx():
        for index in range(40):
            put_message(store, str(index), f'来源{index}')
        before = ensure_summary(store, 'c', 'p')
        old = put_message(store, '0', '窗口之外的修改')
        message_changed(store, old)
    assert store.get('conversation_summary', 'c') == before


def test_excluded_message_rewrite_stays_excluded(summary_store):
    from context.summaries import ensure_summary, message_changed
    store = summary_store
    with store.tx():
        put_message(store, 'excluded', '排除内容')
        store.put('excluded_source', {'id': 'excluded', 'reason': 'memory_deleted'})
        before = ensure_summary(store, 'c', 'p')
        message = put_message(store, 'excluded', '编辑过的排除内容')
        message_changed(store, message)
    assert store.get('conversation_summary', 'c') == before
    assert before['fragments'] == []


@pytest.mark.parametrize('budget', [0, 1, 5, 6, 7, 127, 2400])
def test_render_fragment_refs_reconstruct_exact_budgeted_text(summary_store, budget):
    from backend.content_store import read_slice
    from context.summaries import ensure_summary, render_summary
    store = summary_store
    with store.tx():
        messages = [put_message(store, str(index), '数据' * 80) for index in range(3)]
        ensure_summary(store, 'c', 'p')
        rendered = render_summary(store, 'c', messages, budget)
    refs = rendered['fragment_refs']
    assert '\n'.join(ref['prefix'] + read_slice(store, ref) for ref in refs) == rendered['text']
    assert len(rendered['text']) <= budget
    assert len(refs) == len(rendered['source_message_ids'])
    if 0 < budget <= 6:
        assert refs[0]['start'] == refs[0]['end'] == 0


def test_changing_unrendered_source_tail_still_updates_source_version(summary_store):
    from context.summaries import ensure_summary, message_changed, render_summary
    store = summary_store
    with store.tx():
        message = put_message(store, 'tail', '首' * 120 + '旧尾部')
        before = ensure_summary(store, 'c', 'p')
        old_render = render_summary(store, 'c', [message])
        message = put_message(store, 'tail', '首' * 120 + '新尾部')
        message_changed(store, message)
        after = store.get('conversation_summary', 'c')
        new_render = render_summary(store, 'c', [message])
    assert before['fragments'][0]['source_version'] != after['fragments'][0]['source_version']
    assert after['version'] == before['version'] + 1
    assert old_render['text'] == new_render['text']
    assert old_render['fragment_refs'] != new_render['fragment_refs']

"""Backups reject broken task provenance before replacing local data."""
import pytest
from backend.store import Store
from scripts.backup import validate


def records(store):
    with store.tx():
        for project_id in ('p', 'other'):
            store.put('project', {'id': project_id})
            store.put('photo_project', {'id': 'photo-' + project_id})
        store.put('revision', {'id': 'p:1', 'project_id': 'p', 'version': 1})
        store.put('photo_revision', {'id': 'photo-p:1', 'photo_project_id': 'photo-p', 'version': 1})
        store.put('context', {'id': 'c', 'project_id': 'p'})
        store.put('context', {'id': 'pc', 'photo_project_id': 'photo-p'})
        store.put('run', {'id': 'r', 'project_id': 'p', 'status': 'succeeded', 'context_id': 'c', 'base_revision': 1, 'proposal_id': 'proposal', 'conversation_id': 'deleted-conversation'})
        store.put('run', {'id': 'pr', 'photo_project_id': 'photo-p', 'kind': 'photo_prompt', 'status': 'succeeded', 'context_id': 'pc', 'base_revision': 1, 'proposal_id': 'photo-proposal'})
        store.put('proposal', {'id': 'proposal', 'project_id': 'p', 'run_id': 'r'})
        store.put('photo_proposal', {'id': 'photo-proposal', 'photo_project_id': 'photo-p', 'run_id': 'pr'})
        store.put('photo_asset', {'id': 'asset', 'photo_project_id': 'photo-p', 'run_id': 'pr', 'recovery_run_id': 'pr'})


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path)
    records(store)
    yield store
    store.conn.close()


def test_valid_provenance_and_legacy_optional_fields(store):
    with store.tx():
        store.put('run', {'id': 'legacy', 'project_id': 'p', 'status': 'failed'})
    validate(store.db_path)


@pytest.mark.parametrize(('kind', 'identifier', 'field', 'value'), [
    ('run', 'r', 'context_id', 'missing'),
    ('run', 'pr', 'context_id', 'missing'),
    ('run', 'r', 'proposal_id', 'missing'),
    ('run', 'pr', 'proposal_id', 'missing'),
    ('run', 'r', 'base_revision', 99),
    ('run', 'pr', 'base_revision', 99),
    ('proposal', 'proposal', 'run_id', 'missing'),
    ('photo_proposal', 'photo-proposal', 'run_id', 'missing'),
    ('photo_asset', 'asset', 'run_id', 'missing'),
    ('photo_asset', 'asset', 'recovery_run_id', 'missing'),
])
def test_rejects_missing_provenance(store, kind, identifier, field, value):
    with store.tx():
        record = store.get(kind, identifier)
        record[field] = value
        store.put(kind, record)
    with pytest.raises(ValueError, match='reference'):
        validate(store.db_path)


@pytest.mark.parametrize(('kind', 'identifier', 'field'), [
    ('context', 'c', 'project_id'),
    ('context', 'pc', 'photo_project_id'),
    ('proposal', 'proposal', 'project_id'),
    ('photo_proposal', 'photo-proposal', 'photo_project_id'),
    ('photo_asset', 'asset', 'photo_project_id'),
])
def test_rejects_cross_project_provenance(store, kind, identifier, field):
    with store.tx():
        record = store.get(kind, identifier)
        record[field] = 'other' if field == 'project_id' else 'photo-other'
        store.put(kind, record)
    with pytest.raises(ValueError, match='reference'):
        validate(store.db_path)


def raw_record(store, kind, record):
    """Write persisted representation, bypassing the transparent content codec."""
    import json
    with store.tx():
        store.conn.execute(
            'INSERT OR REPLACE INTO entities(kind,id,project_id,value) VALUES(?,?,?,?)',
            (kind, record['id'], record.get('project_id'), json.dumps(record, ensure_ascii=False)),
        )


def content_record(store, text='蓝色雨伞与雨夜'):
    import hashlib
    record = {'id': hashlib.sha256(text.encode('utf-8')).hexdigest(), 'text': text}
    raw_record(store, 'content', record)
    return record


def test_normalized_content_and_nested_ranges_are_valid(store):
    blob = content_record(store)
    raw_record(store, 'memory', {'id': 'normalized', 'content_ref': blob['id']})
    raw_record(store, 'context', {'id': 'normalized-context', 'source_refs': {
        'messages': [{'source_id': 'old-message', 'version': 1, 'content_ref': blob['id'], 'start': 0, 'end': 3}],
        'memories': [{'content_ref': blob['id'], 'start': 0, 'end': 3,
                      'previous_ref': {'content_ref': blob['id'], 'start': 3, 'end': len(blob['text'])}}],
        'summary': {'content_ref': blob['id'], 'start': 3, 'end': len(blob['text'])},
    }})
    validate(store.db_path)


@pytest.mark.parametrize('value', ['missing', '', None, 1])
def test_rejects_missing_or_invalid_content_reference(store, value):
    raw_record(store, 'memory', {'id': 'broken-content', 'content_ref': value})
    with pytest.raises(ValueError, match='content reference'):
        validate(store.db_path)


@pytest.mark.parametrize('text', ['wrong text', None, 7])
def test_rejects_content_digest_mismatch_or_non_text_blob(store, text):
    blob = content_record(store)
    blob['text'] = text
    raw_record(store, 'content', blob)
    with pytest.raises(ValueError, match='content'):
        validate(store.db_path)


@pytest.mark.parametrize(('start', 'end'), [(-1, 2), (3, 2), (0, 999), (0.5, 2), (True, 2), (0, False), (None, 2)])
def test_rejects_invalid_nested_context_range(store, start, end):
    blob = content_record(store)
    raw_record(store, 'context', {'id': 'broken-range', 'source_refs': {
        'memories': [{'content_ref': blob['id'], 'start': 0, 'end': 1,
                      'previous_ref': {'content_ref': blob['id'], 'start': start, 'end': end}}],
    }})
    with pytest.raises(ValueError, match='range'):
        validate(store.db_path)


def test_rejects_nested_context_missing_content_and_range(store):
    raw_record(store, 'context', {'id': 'broken-nested', 'source_refs': {
        'summary': {'content_ref': 'missing', 'start': 0, 'end': 1},
    }})
    with pytest.raises(ValueError, match='content reference'):
        validate(store.db_path)
    blob = content_record(store)
    raw_record(store, 'context', {'id': 'broken-nested', 'source_refs': {'summary': {'content_ref': blob['id']}}})
    with pytest.raises(ValueError, match='range'):
        validate(store.db_path)


def request_reference_record(store, path):
    blob = content_record(store, '不可改写任务状态的正文')
    return {'id': 'normalized-request', 'project_id': 'p', 'status': 'succeeded',
            'request': {'content': '', 'nested': [{'instruction': '', 'metadata': 'fixed'}]},
            'metadata': {'content': ''},
            'request_refs': [{'path': path, 'content_ref': blob['id'], 'start': 0, 'end': len(blob['text'])}]}


@pytest.mark.parametrize('path', [
    None, [], ['request'], ['request', 'missing', 'content'], ['metadata', 'content'],
    ['request', 'nested', 0, 'metadata'], ['request', 'nested', -1, 'instruction'],
    ['request', 'nested', 1, 'instruction'], ['request', 'nested', True, 'instruction'],
    ['request', 'nested', '0', 'instruction'], ['request', 'content', 'instruction'],
    ['request', 'nested'], ['status', 'content'],
])
def test_rejects_request_reference_path_outside_existing_text_fields(store, path):
    raw_record(store, 'run', request_reference_record(store, path))
    with pytest.raises(ValueError, match='request reference path'):
        validate(store.db_path)


@pytest.mark.parametrize('path', [['request', 'content'], ['request', 'nested', 0, 'instruction']])
def test_nested_request_reference_paths_are_valid(store, path):
    raw_record(store, 'run', request_reference_record(store, path))
    validate(store.db_path)


def test_rejects_request_reference_to_non_string_field(store):
    record = request_reference_record(store, ['request', 'content'])
    record['request']['content'] = 9
    raw_record(store, 'run', record)
    with pytest.raises(ValueError, match='request reference path'):
        validate(store.db_path)


def test_rejects_non_list_request_reference_collection(store):
    record = request_reference_record(store, ['request', 'content'])
    record['request_refs'] = {'wrong': record['request_refs'][0]}
    raw_record(store, 'run', record)
    with pytest.raises(ValueError, match='request reference path'):
        validate(store.db_path)


@pytest.mark.parametrize('refs', [
    None, [], 1,
    {'messages': None}, {'messages': {}}, {'messages': [None]}, {'messages': [{}]},
    {'messages': [{'content_ref': 'REF'}]},
    {'memories': {}}, {'memories': ['body']},
    {'memories': [{'content_ref': 'REF', 'start': 0, 'end': 1, 'previous_ref': {}}]},
    {'memories': [{'content_ref': 'REF', 'start': 0, 'end': 1, 'previous_ref': None}]},
    {'summary': {'parts': []}}, {'summary': 'inline body'}, {'style': ['inline body']},
    {'summary_fragments': None}, {'summary_fragments': {}}, {'summary_fragments': [None]},
    {'summary_fragments': [{}]},
    {'summary_fragments': [{'content_ref': 'REF', 'start': 0, 'end': 1, 'prefix': 7}]},
])
def test_rejects_malformed_context_source_reference_shapes(store, refs):
    blob = content_record(store)
    def substitute(value):
        if isinstance(value, dict):
            return {key: substitute(item) for key, item in value.items()}
        if isinstance(value, list):
            return [substitute(item) for item in value]
        return blob['id'] if value == 'REF' else value
    raw_record(store, 'context', {'id': 'bad-reference-shape', 'source_refs': substitute(refs)})
    with pytest.raises(ValueError, match='context|content'):
        validate(store.db_path)


def test_optional_and_fragment_context_reference_shapes_are_valid(store):
    blob = content_record(store)
    raw_record(store, 'context', {'id': 'fragment-shape', 'source_refs': {
        'messages': [], 'memories': [], 'summary': None, 'style': {},
        'summary_fragments': [{'content_ref': blob['id'], 'start': 0, 'end': 3},
                              {'content_ref': blob['id'], 'start': 3, 'end': 4, 'prefix': 'user: '}],
    }})
    raw_record(store, 'context', {'id': 'legacy-inline', 'messages': [], 'memories': [], 'summary': {'text': 'old inline text'}})
    validate(store.db_path)

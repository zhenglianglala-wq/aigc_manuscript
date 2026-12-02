"""Memory priorities and explicit project exceptions, without semantic/model calls."""
from copy import deepcopy

import pytest

from backend.store import Store, DomainError


@pytest.fixture
def memory_store(tmp_path):
    store = Store(tmp_path)
    yield store
    store.conn.close()


def put_memory(store, identifier, content='内容', **fields):
    item = {'id': identifier, 'scope': 'user', 'project_id': None, 'memory_type': 'preference',
            'status': 'confirmed', 'version': 1, 'content': content, 'keywords': [],
            'source_message_ids': [], 'priority': 50, 'pinned': False, 'required': False,
            'overrides_memory_ids': [], 'created_at': '2026-01-01', **fields}
    store.put('memory', item)
    return item


def project(**brief):
    return {'id': 'p', 'brief': {'must_include': [], 'must_avoid': [], **brief}}


def test_required_negative_and_core_cannot_be_silently_dropped(memory_store):
    from memory.resolution import select_memories
    with memory_store.tx():
        put_memory(memory_store, 'core', '甲' * 2000, memory_type='core')
        put_memory(memory_store, 'negative', '乙' * 2000, memory_type='negative')
        put_memory(memory_store, 'pinned', '丙' * 2000, pinned=True)
        put_memory(memory_store, 'required', '丁', required=True)
        with pytest.raises(DomainError) as error:
            select_memories(memory_store, project())
    assert error.value.code == 'MEMORY_BUDGET_EXCEEDED' and error.value.status == 409
    assert '6001' in error.value.message and '6000' in error.value.message


def test_optional_project_priority_newest_and_metadata(memory_store):
    from memory.resolution import select_memories
    with memory_store.tx():
        put_memory(memory_store, 'user', '用户', priority=100)
        put_memory(memory_store, 'project-low', '项目低', scope='project', project_id='p', priority=20)
        put_memory(memory_store, 'project-high', '项目高', scope='project', project_id='p', priority=80)
        put_memory(memory_store, 'project-new', '项目新', scope='project', project_id='p', priority=80, created_at='2026-12-01')
        selected, _, metadata = select_memories(memory_store, project())
    assert [m['id'] for m in selected] == ['project-new', 'project-high', 'project-low', 'user']
    assert all({'scope', 'project_id', 'source_version', 'selection_reason'} <= set(m) for m in selected)
    assert metadata['budget'] == 6000


def test_explicit_preference_override_leaves_user_memory_untouched(memory_store):
    from memory.resolution import select_memories, validate_memory_policy
    with memory_store.tx():
        original = put_memory(memory_store, 'user', '喜欢横屏')
        exception = put_memory(memory_store, 'exception', '本项目使用竖屏', scope='project', project_id='p', overrides_memory_ids=['user'])
        exception.update(validate_memory_policy(memory_store, exception))
        memory_store.put('memory', exception)
        selected, _, metadata = select_memories(memory_store, project())
    assert [m['id'] for m in selected] == ['exception']
    assert metadata['overridden_memory_ids'] == ['user']
    assert selected[0]['override_target_versions'] == {'user': 1}
    assert memory_store.get('memory', 'user') == original


def test_negative_exception_requires_separate_confirmation_and_frozen_version(memory_store):
    from memory.resolution import select_memories, validate_memory_policy
    with memory_store.tx():
        target = put_memory(memory_store, 'negative', '禁止红色', memory_type='negative', keywords=['红色'])
        exception = put_memory(memory_store, 'exception', '本项目允许红色', memory_type='negative',
                               scope='project', project_id='p', status='candidate', overrides_memory_ids=['negative'])
        exception.update(validate_memory_policy(memory_store, exception))
        with pytest.raises(DomainError) as error:
            validate_memory_policy(memory_store, exception, for_confirmation=True)
        assert error.value.code == 'MEMORY_CONFLICT'
        fields = validate_memory_policy(memory_store, exception, confirm_negative_override=True, for_confirmation=True)
        exception.update(fields, status='confirmed')
        memory_store.put('memory', exception)
        selected, _, _ = select_memories(memory_store, project(must_include=['红色']))
        assert [m['id'] for m in selected] == ['exception']
        target.update(version=2)
        memory_store.put('memory', target)
        with pytest.raises(DomainError) as stale:
            select_memories(memory_store, project())
        assert stale.value.code == 'MEMORY_CONFLICT'


@pytest.mark.parametrize('fields', [
    {'scope': 'user', 'project_id': None},
    {'memory_type': 'core'},
    {'overrides_memory_ids': ['missing']},
])
def test_invalid_override_relationships_block(memory_store, fields):
    from memory.resolution import validate_memory_policy
    with memory_store.tx():
        put_memory(memory_store, 'target', '用户偏好')
        exception = put_memory(memory_store, 'exception', '项目例外', scope='project', project_id='p',
                               overrides_memory_ids=['target'], **fields) if 'scope' not in fields and 'overrides_memory_ids' not in fields else {
            'id': 'exception', 'scope': 'project', 'project_id': 'p', 'memory_type': 'preference',
            'overrides_memory_ids': ['target'], **fields}
        with pytest.raises(DomainError) as error:
            validate_memory_policy(memory_store, exception)
        assert error.value.code == 'MEMORY_CONFLICT'


def test_no_implicit_project_override_of_negative(memory_store):
    from memory.resolution import select_memories
    with memory_store.tx():
        put_memory(memory_store, 'negative', '不要血腥', memory_type='negative', keywords=['血腥'])
        put_memory(memory_store, 'project', '本项目采用血腥', scope='project', project_id='p')
        with pytest.raises(DomainError) as error:
            select_memories(memory_store, project(must_include=['血腥画面']))
        assert error.value.code == 'MEMORY_CONFLICT'


def test_previous_text_uses_only_leftover_budget(memory_store):
    from memory.resolution import select_memories
    with memory_store.tx():
        put_memory(memory_store, 'old', '旧偏好' * 100, status='inactive', supersededBy='new')
        put_memory(memory_store, 'new', '甲' * 2000)
        put_memory(memory_store, 'core', '乙' * 2000, memory_type='core')
        put_memory(memory_store, 'negative', '丙' * 2000, memory_type='negative')
        selected, previous, _ = select_memories(memory_store, project())
    assert sum(len(m['content']) + len(m.get('previous', '')) for m in selected) == 6000
    assert previous == [] and all('previous' not in m for m in selected)


def test_semantic_selection_rechecks_version_and_never_falls_back_to_keywords(memory_store):
    from memory.resolution import select_memories
    with memory_store.tx():
        episode = put_memory(memory_store, 'episode', '旧事', memory_type='episode', keywords=['相关'])
        pinned = put_memory(memory_store, 'pinned-episode', '必带事件', memory_type='episode', pinned=True)
        selected, _, metadata = select_memories(memory_store, project(), focus='相关')
        assert [m['id'] for m in selected] == [pinned['id']]
        assert metadata['episode_retrieval']['status'] == 'not_prepared'
        stale = deepcopy(episode)
        stale['version'] = 0
        selected, _, metadata = select_memories(memory_store, project(), episode_selection=[stale], episode_metadata={'status': 'ready'})
        assert [m['id'] for m in selected] == [pinned['id']]
        assert metadata['episode_retrieval']['stale_selection_count'] == 1


def test_declared_key_makes_project_preference_specific_without_touching_user(memory_store):
    from memory.resolution import select_memories
    with memory_store.tx():
        original = put_memory(memory_store, 'user', '喜欢开放式结局', conflict_key='结局形式')
        put_memory(memory_store, 'project', '本项目需要明确结局', conflict_key='结局形式', scope='project', project_id='p')
        selected, _, metadata = select_memories(memory_store, project())
    assert [m['id'] for m in selected] == ['project']
    assert selected[0]['override_basis'] == 'project_conflict_key'
    assert selected[0]['override_target_versions'] == {'user': 1}
    assert metadata['overridden_memory_ids'] == ['user']
    assert memory_store.get('memory', 'user') == original


def test_unselected_optional_exception_does_not_hide_user_preference(memory_store):
    from memory.resolution import select_memories
    with memory_store.tx():
        put_memory(memory_store, 'core', '甲' * 2000, memory_type='core')
        put_memory(memory_store, 'negative', '乙' * 2000, memory_type='negative')
        put_memory(memory_store, 'fixed', '丙' * 1998, required=True)
        put_memory(memory_store, 'user', '短', conflict_key='结局形式')
        put_memory(memory_store, 'project', '长长长', conflict_key='结局形式', scope='project', project_id='p')
        selected, _, metadata = select_memories(memory_store, project())
    assert 'user' in [m['id'] for m in selected] and 'project' not in [m['id'] for m in selected]
    assert metadata['overridden_memory_ids'] == []


def test_preference_key_cannot_override_negative_and_literal_detection_is_narrow(memory_store):
    from memory.resolution import select_memories
    with memory_store.tx():
        put_memory(memory_store, 'negative', '不要出现血腥画面', memory_type='negative', conflict_key='画面尺度')
        put_memory(memory_store, 'project', '采用写实战斗', scope='project', project_id='p', conflict_key='画面尺度')
        selected, _, metadata = select_memories(memory_store, project())
        assert {m['id'] for m in selected} == {'negative', 'project'}
        assert metadata['overridden_memory_ids'] == []
        with pytest.raises(DomainError) as error:
            select_memories(memory_store, project(must_include=['血腥']))
        assert error.value.code == 'MEMORY_CONFLICT'
        put_memory(memory_store, 'project', '本项目需要血腥画面', scope='project', project_id='p')
        with pytest.raises(DomainError) as error:
            select_memories(memory_store, project())
        assert error.value.code == 'MEMORY_CONFLICT'


def test_project_preference_can_request_separate_confirmed_negative_exception(memory_store):
    from memory.resolution import select_memories, validate_memory_policy
    with memory_store.tx():
        put_memory(memory_store, 'negative', '不要出现血腥画面', memory_type='negative', keywords=['血腥'])
        exception = put_memory(memory_store, 'project', '本项目允许血腥画面', scope='project', project_id='p', overrides_memory_ids=['negative'], status='candidate')
        exception.update(validate_memory_policy(memory_store, exception))
        with pytest.raises(DomainError):
            validate_memory_policy(memory_store, exception, for_confirmation=True)
        exception.update(validate_memory_policy(memory_store, exception, for_confirmation=True, confirm_negative_override=True))
        exception['status'] = 'confirmed'
        memory_store.put('memory', exception)
        selected, _, metadata = select_memories(memory_store, project(must_include=['血腥']))
    assert [m['id'] for m in selected] == ['project']
    assert selected[0]['negative_override_confirmed'] is True
    assert metadata['overridden_memory_ids'] == ['negative']


def test_extraction_does_not_persist_candidate_from_rewritten_source(memory_store):
    from memory.lifecycle import extract_candidates

    source = {'id': 'm', 'role': 'user', 'content': '喜欢红色', 'project_id': 'p', 'version': 1}
    suggestion = {'content': '喜欢红色', 'memory_type': 'preference', 'keywords': [], 'source_message_ids': ['m']}
    with memory_store.tx():
        memory_store.put('message', {**source, 'content': '喜欢蓝色', 'version': 2})
        created, skipped = extract_candidates(memory_store, project(), [source], 'project', [suggestion])
    assert created == []
    assert skipped == [{'reason': 'source_invalidated', 'cited_sources': 1}]


def test_cross_authority_evolution_does_not_retire_redline(memory_store):
    from memory.lifecycle import confirmed_conflicts, create_evolution_proposals

    with memory_store.tx():
        negative = put_memory(memory_store, 'never-red', '不要用红色', memory_type='negative')
        preference = put_memory(memory_store, 'red', '用红色')
        assert confirmed_conflicts(memory_store, preference) == []
        created, _ = create_evolution_proposals(memory_store, preference, [(negative, '矛盾')], 'model')
    assert created == []


def test_edited_evolution_pair_can_get_new_proposal(memory_store):
    from memory.lifecycle import create_evolution_proposals

    with memory_store.tx():
        old = put_memory(memory_store, 'old', '喜欢红色')
        new = put_memory(memory_store, 'new', '喜欢蓝色')
        original, _ = create_evolution_proposals(memory_store, new, [(old, '更新')], 'model')
        new.update(content='喜欢绿色', version=2)
        memory_store.put('memory', new)
        current, _ = create_evolution_proposals(memory_store, new, [(old, '再次更新')], 'model')
    assert len(current) == 1 and current[0]['new_version'] == 2
    assert memory_store.get('evolution', original[0]['id'])['status'] == 'dismissed'

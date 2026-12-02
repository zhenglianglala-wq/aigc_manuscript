"""Deterministic memory authority, explicit exceptions and bounded selection.

This module validates declared relationships and narrow literal contradictions.
It does not infer arbitrary natural-language compatibility or make model calls.
"""
import re
import unicodedata

from backend.store import DomainError

MEMORY_BUDGET = 6000


def _type(memory):
    return memory.get('memory_type', 'preference')


def _topic(value):
    return unicodedata.normalize('NFKC', value or '').strip().casefold()


def _conflict(message):
    raise DomainError('MEMORY_CONFLICT', message, 409)


def validate_memory_policy(store, memory, confirm_negative_override=False, for_confirmation=False):
    """Return server-owned policy fields for create/edit/confirm transactions.

    Create/edit freeze targets but grant no negative exception. Confirmation
    verifies those frozen versions and requires a fresh explicit negative flag.
    """
    identifiers = list(memory.get('overrides_memory_ids') or [])
    if len(identifiers) > 20 or len(set(identifiers)) != len(identifiers):
        _conflict('项目例外最多引用20个不同的用户记忆')
    targets = []
    for identifier in identifiers:
        target = store.get('memory', identifier, False)
        if (memory.get('scope') != 'project' or not memory.get('project_id')
                or _type(memory) not in ('preference', 'negative')
                or not target or target.get('scope') != 'user'
                or target.get('owner_id', 'local-owner') != memory.get('owner_id', 'local-owner')
                or target.get('status') != 'confirmed'
                or not (_type(target) == _type(memory) or (_type(target) == 'negative' and _type(memory) == 'preference'))
                or target['id'] == memory.get('id')):
            _conflict('项目偏好仅可引用已确认的用户偏好或回避项；项目回避项仅可引用已确认的用户回避项')
        targets.append(target)
    versions = {target['id']: target['version'] for target in targets}
    has_negative = any(_type(target) == 'negative' for target in targets)
    if for_confirmation:
        if identifiers and memory.get('override_target_versions') != versions:
            _conflict('例外引用的用户记忆版本已改变，请编辑并重新核对后确认')
        if has_negative and not confirm_negative_override:
            _conflict('覆盖用户回避项需要单独明确确认本项目例外')
    return {'priority': memory.get('priority', 50), 'pinned': memory.get('pinned', False),
            'required': memory.get('required', False), 'conflict_key': memory.get('conflict_key', '').strip(),
            'overrides_memory_ids': identifiers, 'override_target_versions': versions,
            'negative_override_confirmed': bool(for_confirmation and has_negative and confirm_negative_override)}


def _sort(memory):
    return (memory.get('scope') == 'project', memory.get('priority', 50),
            memory.get('updated_at') or memory.get('created_at') or '', memory['id'])


def _required(memory):
    return (_type(memory) in ('core', 'negative') or memory.get('pinned') or memory.get('required')
            or bool(memory.get('overrides_memory_ids')))


def _negative_terms(memory):
    terms = [word.strip() for word in memory.get('keywords', []) if word.strip()]
    for clause in re.split(r'[。；;！!\n]', memory.get('content', '').strip()):
        match = re.match(r'^(?:回避项?\s*[:：]\s*)?(?:不要|禁止|避免|不得|回避|不用|不允许|不应|不准)\s*(.+)$', clause.strip())
        if not match:
            continue
        # Parse explicit lists only. Broad instructions containing qualifiers
        # are retained as full phrases, avoiding accidental term expansion.
        parts = re.split(r'、|(?:与|和|或)(?=[\u4e00-\u9fff]{2,})', match[1])
        if re.search(r'但|不过|除非|如果|必要时', match[1]):
            continue
        for part in parts:
            term = re.sub(r'^(?:出现|使用|采用|包含|展示|加入|用)\s*', '', part.strip(' ，,：:'))
            for suffix in ('的画面', '画面', '细节', '内容'):
                if term.endswith(suffix) and len(term) > len(suffix):
                    term = term[:-len(suffix)].strip()
                    break
            if 1 < len(term) <= 100 and term not in ('画面', '内容', '细节'):
                terms.append(term)
    return list(dict.fromkeys(terms))


def _positive_request(text, term):
    if term not in text:
        return False
    for clause in re.split(r'[。；;，,！!\n]', text):
        if term not in clause:
            continue
        before = clause[:clause.index(term)]
        if re.search(r'不要|禁止|避免|不得|回避|拒绝|不用|不许|不使用|不采用|不包含|不展示|不需要|不允许', before):
            continue
        if clause.strip() == term or re.search(r'必须|使用|采用|需要|加入|包含|展示|保留|增加|允许', before):
            return True
    return False


def _check_literal_conflicts(project, selected, instruction):
    brief = project.get('brief', {})
    # Overrides already removed the old memory. A replacement negative can
    # itself introduce a new restriction and must still be checked.
    negatives = [m for m in selected if _type(m) == 'negative']
    for negative in negatives:
        for term in _negative_terms(negative):
            if any(term in text for text in brief.get('must_include', [])):
                _conflict(f"项目必须内容与回避记忆 {negative['id']} 的明确禁止词“{term}”冲突，请调整要求或确认项目例外")
            if _positive_request(instruction, term):
                _conflict(f"本次指令明确要求“{term}”，与回避记忆 {negative['id']} 冲突，请调整指令或确认项目例外")
            for memory in selected:
                is_positive_memory = _type(memory) in ('preference', 'core')
                if is_positive_memory and (memory.get('scope') == 'project' or _required(memory)) and _positive_request(memory['content'], term):
                    _conflict(f"记忆 {memory['id']} 明确要求“{term}”，与回避记忆 {negative['id']} 冲突，请确认项目例外")
    for memory in selected:
        if not _required(memory) or _type(memory) == 'negative':
            continue
        forbidden = brief.get('must_avoid', [])
        labeled_terms = [word for word in memory.get('keywords', []) if word and any(word in text for text in forbidden)]
        for word in dict.fromkeys([*forbidden, *labeled_terms]):
            if word and _positive_request(memory['content'], word):
                _conflict(f"项目禁止内容与必带记忆 {memory['id']} 的明确要求“{word}”冲突")


def select_memories(store, project, focus='', episode_selection=None, episode_metadata=None, budget=MEMORY_BUDGET, *, instruction=''):
    all_memories = store.list('memory')
    owner = project.get('owner_id', 'local-owner')
    confirmed = [memory for memory in all_memories if memory.get('status') == 'confirmed'
                 and memory.get('owner_id', 'local-owner') == owner
                 and (memory.get('scope') == 'user' or memory.get('project_id') == project['id'])]
    live = {memory['id']: memory for memory in confirmed}
    explicit_targets = {}
    stale_exceptions = set()
    for memory in confirmed:
        targets = memory.get('overrides_memory_ids')
        if not targets:
            continue
        if any(identifier not in live for identifier in targets):
            # A deleted or stopped target can no longer be amended or approved.
            # Suppress the obsolete exception and apply the remaining policy.
            stale_exceptions.add(memory['id'])
            continue
        fields = validate_memory_policy(store, memory, for_confirmation=True,
                                        confirm_negative_override=memory.get('negative_override_confirmed', False))
        explicit_targets[memory['id']] = fields['override_target_versions']
    shadowed = {identifier for targets in explicit_targets.values() for identifier in targets}
    candidates = [memory for memory in confirmed if memory['id'] not in shadowed | stale_exceptions]
    topics = {}
    memory_topic = {}
    for memory in sorted(candidates, key=_sort, reverse=True):
        key = _topic(memory.get('conflict_key'))
        if _type(memory) == 'preference' and key:
            topics.setdefault(key, []).append(memory)
            memory_topic[memory['id']] = key
    mandatory = [memory for memory in candidates if _required(memory) and memory['id'] not in memory_topic]
    for key, choices in topics.items():
        if not any(_required(memory) for memory in choices):
            continue
        winning_scope = choices[0]['scope']
        required_in_scope = [memory for memory in choices if memory['scope'] == winning_scope and _required(memory)]
        if len({(memory['content'], tuple(sorted(explicit_targets.get(memory['id'], {})))) for memory in required_in_scope}) > 1:
            _conflict(f"同一范围的主题“{key}”存在多个必带偏好，请保留一条或调整记忆规则")
        mandatory.append(required_in_scope[0] if required_in_scope else choices[0])
    mandatory.sort(key=_sort, reverse=True)
    required_characters = sum(len(memory['content']) for memory in mandatory)
    if required_characters > budget:
        raise DomainError('MEMORY_BUDGET_EXCEEDED', f'必带记忆正文共 {required_characters} 字符，超过记忆预算 {budget}；请调整记忆或预算', 409)
    retrieval = dict(episode_metadata or {'status': 'not_prepared' if any(_type(m) == 'episode' for m in confirmed) else 'not_needed'})
    episode_ids = []
    semantic_fields = {}
    selected_topics = set()
    stale = 0
    for result in episode_selection or []:
        memory = live.get(result.get('id'))
        if not memory or _type(memory) != 'episode' or memory['version'] != result.get('version'):
            stale += 1
            continue
        if memory['id'] not in episode_ids:
            episode_ids.append(memory['id'])
            semantic_fields[memory['id']] = {key: result[key] for key in ('semantic_score', 'semantic_version', 'content_hash') if key in result}
    if stale:
        retrieval['stale_selection_count'] = stale
    optional = sorted([memory for memory in candidates if _type(memory) == 'preference' and memory not in mandatory], key=_sort, reverse=True)
    optional += [live[identifier] for identifier in episode_ids[:5] if live[identifier] not in mandatory]
    selected = []
    selected_ids = set()
    used = 0
    applied_overrides = {}
    suppressed_topics = {}
    for memory in mandatory + optional:
        if memory['id'] in selected_ids or memory['id'] in shadowed:
            continue
        topic = memory_topic.get(memory['id'])
        if topic in selected_topics:
            continue
        if used + len(memory['content']) > budget:
            continue
        reason = ('required_core' if _type(memory) == 'core' else 'required_negative' if _type(memory) == 'negative'
                  else 'pinned' if memory.get('pinned') else 'required' if memory.get('required')
                  else 'explicit_project_override' if memory.get('overrides_memory_ids')
                  else 'project_conflict_key' if topic and memory['scope'] == 'project'
                  else 'semantic_episode' if _type(memory) == 'episode'
                  else 'project_priority' if memory.get('scope') == 'project' else 'user_priority')
        other_topic_choices = [item for item in topics.get(topic, []) if item['id'] != memory['id']]
        automatic = {item['id']: item['version'] for item in other_topic_choices if memory['scope'] == 'project' and item['scope'] == 'user'}
        same_scope = {item['id']: item['version'] for item in other_topic_choices if item['scope'] == memory['scope']}
        overrides = {**automatic, **explicit_targets.get(memory['id'], {})}
        entry = {key: memory.get(key) for key in ('id', 'content', 'version', 'scope', 'project_id')}
        entry.update(memory_type=_type(memory), source_version=memory['version'], priority=memory.get('priority', 50),
                     pinned=memory.get('pinned', False), required=memory in mandatory,
                     conflict_key=memory.get('conflict_key', ''), selection_reason=reason,
                     overrides_memory_ids=list(overrides), override_target_versions=overrides,
                     negative_override_confirmed=memory.get('negative_override_confirmed', False),
                     **semantic_fields.get(memory['id'], {}))
        if same_scope:
            entry['same_topic_superseded_versions'] = same_scope
            suppressed_topics[memory['id']] = same_scope
        if overrides:
            entry['override_basis'] = 'explicit_ids' if memory['id'] in explicit_targets else 'project_conflict_key'
            applied_overrides[memory['id']] = overrides
            shadowed.update(overrides)
        selected.append(entry)
        selected_ids.add(memory['id'])
        if topic:
            selected_topics.add(topic)
        used += len(memory['content'])
    original_selected = [{**live[entry['id']], 'required': entry['required']} for entry in selected]
    _check_literal_conflicts(project, original_selected, instruction)
    # Historical copies are optional annotations after all current bodies fit.
    # Never echo retired negative constraints or text containing an active ban.
    negative_terms = [term for memory in original_selected if _type(memory) == 'negative' for term in _negative_terms(memory)]
    previous_ids = []
    for entry in selected:
        if _type(entry) == 'negative' or entry.get('overrides_memory_ids'):
            continue
        previous = next((m for m in all_memories if m.get('status') == 'inactive' and m.get('supersededBy') == entry['id']
                         and m.get('scope') == entry['scope'] and m.get('project_id') == entry['project_id']
                         and m.get('owner_id', 'local-owner') == owner
                         and _type(m) != 'negative' and m.get('content')), None)
        if not previous or any(term in previous['content'] for term in negative_terms):
            continue
        text = previous['content'][:min(120, max(0, budget - used))]
        if text:
            entry.update(previous=text, previous_id=previous['id'])
            previous_ids.append(previous['id'])
            used += len(text)
    dependency_ids = {identifier for groups in (applied_overrides, suppressed_topics) for targets in groups.values() for identifier in targets}
    return selected, previous_ids, {'budget': budget, 'required_characters': required_characters,
                                   'selected_characters': used, 'overridden_memory_ids': sorted(dependency_ids),
                                   'overrides': applied_overrides, 'episode_retrieval': retrieval,
                                   'same_topic_suppression': suppressed_topics, 'stale_exception_ids': sorted(stale_exceptions),
                                   'conflict_detection': 'declared-overrides-and-literal-constraints'}

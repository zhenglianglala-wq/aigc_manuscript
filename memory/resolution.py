"""Deterministic memory authority, explicit exceptions and bounded selection.

This module validates declared relationships and narrow literal contradictions.
It does not infer arbitrary natural-language compatibility or make model calls.
"""
import re

from backend.store import DomainError

MEMORY_BUDGET = 6000


def _type(memory):
    return memory.get('memory_type', 'preference')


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
    if terms:
        return terms
    match = re.match(r'^(?:不要|禁止|避免|不得|回避)\s*([^。；;！!]+)', memory.get('content', '').strip())
    if not match:
        return []
    term = match[1].strip(' ，,：:')
    term = re.sub(r'^(?:出现|使用|采用|包含|展示|加入)\s*', '', term)
    for suffix in ('的画面', '画面', '细节', '内容'):
        if term.endswith(suffix) and len(term) > len(suffix):
            term = term[:-len(suffix)].strip()
            break
    return [term] if 1 < len(term) <= 100 and term not in ('画面', '内容', '细节') else []


def _positive_request(text, term):
    if term not in text:
        return False
    for clause in re.split(r'[。；;，,！!\n]', text):
        if term not in clause:
            continue
        before = clause[:clause.index(term)]
        if re.search(r'不要|禁止|避免|不得|回避|不使用|不采用|不包含|不展示|不需要', before):
            continue
        if clause.strip() == term or re.search(r'必须|使用|采用|需要|加入|包含|展示|保留|增加|允许', before):
            return True
    return False


def _check_literal_conflicts(project, selected, exception_ids):
    brief = project.get('brief', {})
    negatives = [m for m in selected if _type(m) == 'negative' and m['id'] not in exception_ids]
    for negative in negatives:
        for term in _negative_terms(negative):
            if any(term in text for text in brief.get('must_include', [])):
                _conflict(f"项目必须内容与回避记忆 {negative['id']} 的明确禁止词“{term}”冲突，请调整要求或确认项目例外")
            for memory in selected:
                if memory.get('scope') == 'project' and _type(memory) in ('preference', 'core') and _positive_request(memory['content'], term):
                    _conflict(f"项目记忆 {memory['id']} 明确要求“{term}”，与回避记忆 {negative['id']} 冲突，请确认项目例外")
    for memory in selected:
        if not _required(memory) or _type(memory) == 'negative':
            continue
        for word in memory.get('keywords', []):
            if word and any(word in text for text in brief.get('must_avoid', [])) and _positive_request(memory['content'], word):
                _conflict(f"项目禁止内容与必带记忆 {memory['id']} 的明确要求“{word}”冲突")


def select_memories(store, project, focus='', episode_selection=None, episode_metadata=None, budget=MEMORY_BUDGET):
    all_memories = store.list('memory')
    confirmed = [memory for memory in all_memories if memory.get('status') == 'confirmed'
                 and (memory.get('scope') == 'user' or memory.get('project_id') == project['id'])]
    live = {memory['id']: memory for memory in confirmed}
    explicit_targets = {}
    negative_exceptions = set()
    for memory in confirmed:
        if not memory.get('overrides_memory_ids'):
            continue
        fields = validate_memory_policy(store, memory, for_confirmation=True,
                                        confirm_negative_override=memory.get('negative_override_confirmed', False))
        explicit_targets[memory['id']] = fields['override_target_versions']
        if _type(memory) == 'negative':
            negative_exceptions.add(memory['id'])
    shadowed = {identifier for targets in explicit_targets.values() for identifier in targets}
    candidates = [memory for memory in confirmed if memory['id'] not in shadowed]
    automatic_targets = {}
    # A declared preference key is a scoped conflict declaration. It never
    # grants an exception to core facts or negative constraints.
    project_keys = {}
    for memory in sorted(candidates, key=_sort, reverse=True):
        key = memory.get('conflict_key', '').strip()
        if memory.get('scope') == 'project' and _type(memory) == 'preference' and key:
            project_keys.setdefault(key, memory)
    for memory in candidates:
        key = memory.get('conflict_key', '').strip()
        if memory.get('scope') == 'user' and _type(memory) == 'preference' and key in project_keys:
            winner = project_keys[key]['id']
            automatic_targets.setdefault(winner, {})[memory['id']] = memory['version']
    mandatory_auto = {winner for winner, targets in automatic_targets.items()
                      if any(_required(live[identifier]) for identifier in targets)}
    shadowed.update(identifier for winner in mandatory_auto for identifier in automatic_targets[winner])
    candidates = [memory for memory in candidates if memory['id'] not in shadowed]
    mandatory = sorted([memory for memory in candidates if _required(memory) or memory['id'] in mandatory_auto], key=_sort, reverse=True)
    required_characters = sum(len(memory['content']) for memory in mandatory)
    if required_characters > budget:
        raise DomainError('MEMORY_BUDGET_EXCEEDED', f'必带记忆正文共 {required_characters} 字符，超过记忆预算 {budget}；请调整记忆或预算', 409)
    retrieval = dict(episode_metadata or {'status': 'not_prepared' if any(_type(m) == 'episode' for m in confirmed) else 'not_needed'})
    episode_ids = []
    semantic_fields = {}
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
    for memory in mandatory + optional:
        if memory['id'] in selected_ids or memory['id'] in shadowed:
            continue
        if used + len(memory['content']) > budget:
            continue
        reason = ('required_core' if _type(memory) == 'core' else 'required_negative' if _type(memory) == 'negative'
                  else 'pinned' if memory.get('pinned') else 'required' if memory.get('required')
                  else 'explicit_project_override' if memory.get('overrides_memory_ids')
                  else 'project_conflict_key' if memory['id'] in mandatory_auto
                  else 'semantic_episode' if _type(memory) == 'episode'
                  else 'project_priority' if memory.get('scope') == 'project' else 'user_priority')
        overrides = {**automatic_targets.get(memory['id'], {}), **explicit_targets.get(memory['id'], {})}
        entry = {key: memory.get(key) for key in ('id', 'content', 'version', 'scope', 'project_id')}
        entry.update(memory_type=_type(memory), source_version=memory['version'], priority=memory.get('priority', 50),
                     pinned=memory.get('pinned', False), required=memory in mandatory,
                     conflict_key=memory.get('conflict_key', ''), selection_reason=reason,
                     overrides_memory_ids=list(overrides), override_target_versions=overrides,
                     negative_override_confirmed=memory.get('negative_override_confirmed', False),
                     **semantic_fields.get(memory['id'], {}))
        if overrides:
            entry['override_basis'] = 'explicit_ids' if memory['id'] in explicit_targets else 'project_conflict_key'
            applied_overrides[memory['id']] = overrides
            shadowed.update(overrides)
        selected.append(entry)
        selected_ids.add(memory['id'])
        used += len(memory['content'])
    _check_literal_conflicts(project, selected, negative_exceptions)
    # Historical copies are optional annotations after all current bodies fit.
    # Never echo retired negative constraints or text containing an active ban.
    negative_terms = [term for memory in selected if _type(memory) == 'negative' and memory['id'] not in negative_exceptions for term in _negative_terms(memory)]
    previous_ids = []
    for entry in selected:
        if _type(entry) == 'negative' or entry.get('overrides_memory_ids'):
            continue
        previous = next((m for m in all_memories if m.get('status') == 'inactive' and m.get('supersededBy') == entry['id']
                         and m.get('scope') == entry['scope'] and m.get('project_id') == entry['project_id']
                         and _type(m) != 'negative' and m.get('content')), None)
        if not previous or any(term in previous['content'] for term in negative_terms):
            continue
        text = previous['content'][:min(120, max(0, budget - used))]
        if text:
            entry.update(previous=text, previous_id=previous['id'])
            previous_ids.append(previous['id'])
            used += len(text)
    return selected, previous_ids, {'budget': budget, 'required_characters': required_characters,
                                   'selected_characters': used, 'overridden_memory_ids': sorted({identifier for targets in applied_overrides.values() for identifier in targets}),
                                   'overrides': applied_overrides, 'episode_retrieval': retrieval,
                                   'conflict_detection': 'declared-overrides-and-literal-constraints'}

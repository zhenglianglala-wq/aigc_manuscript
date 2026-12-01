"""Bounded extractive summaries updated by source writes, without model calls.

Functions run inside the caller's transaction. Immutable fragments address the
complete source text; changing one message never rewrites its peers' fragments.
"""
from backend.content_store import intern, read_slice, read_text
from backend.store import DomainError, now

SOURCE_LIMIT = 32
CHANGED_LIMIT = 8
FRAGMENT_CHARACTERS = 120


def _fragment(store, message):
    text = message.get('content')
    if text is None:
        text = read_text(store, message['content_ref']) if message.get('content_ref') else ''
    content_ref = intern(store, text)
    return {'message_id': message['id'], 'role': message.get('role', 'user'),
            'content_ref': content_ref, 'start': 0, 'end': min(FRAGMENT_CHARACTERS, len(text)),
            'source_version': content_ref}


def _latest_fragments(store, conversation_id, project_id, excluded_id=None):
    # Backfill only: read at most 32 source records, never hydrate the full chat.
    messages = store.recent_summary_messages(conversation_id, project_id,
                                             limit=SOURCE_LIMIT, excluded_id=excluded_id)
    return [_fragment(store, message) for message in messages]


def _save(store, current, conversation_id, project_id, fragments, changed_ids):
    if current and current['fragments'] == fragments:
        return current
    changed_ids = list(dict.fromkeys(changed_ids))[-CHANGED_LIMIT:]
    item = {'id': conversation_id, 'project_id': project_id,
            'version': current['version'] + 1 if current else 1,
            'fragments': fragments, 'source_limit': SOURCE_LIMIT,
            'last_changed_message_ids': changed_ids, 'updated_at': now()}
    store.put('conversation_summary', item)
    return item


def ensure_summary(store, conversation_id, project_id):
    current = store.get('conversation_summary', conversation_id, False)
    if current:
        if current['project_id'] != project_id:
            raise DomainError('INVALID_REFERENCE', '摘要不属于当前项目', 422)
        return current
    conversation = store.get('conversation', conversation_id, False)
    if conversation and conversation['project_id'] != project_id:
        raise DomainError('INVALID_REFERENCE', '会话不属于当前项目', 422)
    fragments = _latest_fragments(store, conversation_id, project_id)
    return _save(store, None, conversation_id, project_id, fragments,
                 [fragment['message_id'] for fragment in fragments])


def message_changed(store, message):
    conversation_id = message.get('conversation_id')
    if not conversation_id:
        return
    current = store.get('conversation_summary', conversation_id, False)
    if store.get('excluded_source', message['id'], False):
        if current:
            _remove_source(store, current, message['id'])
        return
    if current is None:
        # New sessions start with one fragment; legacy sessions are backfilled
        # once. Subsequent writes use only this source and the bounded cache.
        return ensure_summary(store, conversation_id, message['project_id'])
    fragment = _fragment(store, message)
    fragments = list(current['fragments'])
    for index, previous in enumerate(fragments):
        if previous['message_id'] == message['id']:
            if previous == fragment:
                return current
            fragments[index] = fragment
            return _save(store, current, conversation_id, message['project_id'], fragments, [message['id']])
    # Existing messages edited outside the window must retain their old place
    # in history. Look up ordering for at most 33 IDs, without scanning bodies.
    identifiers = [f['message_id'] for f in fragments] + [message['id']]
    positions = store.message_positions(identifiers)
    fragments.append(fragment)
    fragments.sort(key=lambda f: positions.get(f['message_id'], -1))
    fragments = fragments[-SOURCE_LIMIT:]
    return _save(store, current, conversation_id, message['project_id'], fragments, [message['id']])


def _summaries_for_source(store, message_id, conversation_id=None):
    if conversation_id:
        summary = store.get('conversation_summary', conversation_id, False)
        return [summary] if summary else []
    message = store.get('message', message_id, False)
    if message and message.get('conversation_id'):
        summary = store.get('conversation_summary', message['conversation_id'], False)
        return [summary] if summary else []
    # Deletion hooks can run after the message row was removed. Only inspect
    # fragment metadata; no source text or full message collection is loaded.
    return store.summaries_with_source(message_id)


def _remove_source(store, current, message_id):
    if not any(f['message_id'] == message_id for f in current['fragments']):
        return current
    fragments = _latest_fragments(store, current['id'], current['project_id'], excluded_id=message_id)
    old_ids = {f['message_id'] for f in current['fragments']}
    changed = [message_id] + [f['message_id'] for f in fragments if f['message_id'] not in old_ids]
    return _save(store, current, current['id'], current['project_id'], fragments, changed)


def source_excluded(store, message_id):
    for current in _summaries_for_source(store, message_id):
        _remove_source(store, current, message_id)


def message_deleted(store, message_id, conversation_id=None):
    for current in _summaries_for_source(store, message_id, conversation_id):
        _remove_source(store, current, message_id)


def render_summary(store, conversation_id, older_messages, budget=2400):
    if not isinstance(budget, int) or budget < 0:
        raise ValueError('summary budget must be a nonnegative integer')
    conversation = store.get('conversation', conversation_id)
    summary = ensure_summary(store, conversation_id, conversation['project_id'])
    fragments = {f['message_id']: f for f in summary['fragments']}
    parts = []
    source_ids = []
    references = []
    remaining = budget
    for message in older_messages[-20:]:
        fragment = fragments.get(message['id'])
        if not fragment or store.get('excluded_source', message['id'], False):
            continue
        available = remaining - (1 if parts else 0)
        if available <= 0:
            break
        prefix = fragment['role'] + ': '
        if available <= len(prefix):
            ref = {'content_ref': fragment['content_ref'], 'start': 0, 'end': 0,
                   'prefix': prefix[:available]}
        else:
            ref = {'content_ref': fragment['content_ref'], 'start': fragment['start'],
                   'end': min(fragment['end'], fragment['start'] + available - len(prefix)),
                   'prefix': prefix}
        part = ref['prefix'] + read_slice(store, ref)
        parts.append(part)
        source_ids.append(message['id'])
        references.append(ref)
        remaining = available - len(part)
    return {'text': '\n'.join(parts), 'source_message_ids': source_ids,
            'method': 'incremental-extractive', 'version': summary['version'],
            'updated_at': summary['updated_at'],
            'updated_source_ids': summary['last_changed_message_ids'], 'fragment_refs': references}

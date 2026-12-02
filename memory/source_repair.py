"""Revise material after a message changes, inside the caller's transaction."""
from collections import defaultdict, deque
from functools import cache
import re

from backend.content_store import read_slice, reference
from backend.store import now

_ACTIVE = {'queued', 'running', 'validating'}
_EMPTY_DOCUMENT = {'story': None, 'beats': [], 'shots': []}
_MIXED_REPLY_NOTICE = '部分来源已撤回，以下是仍有效的独立内容：'
_NO_REPLY_NOTICE = '原回复依赖已修改或删除的消息，暂无可核实的独立内容。'
_SENTENCE_BREAK = re.compile(r'[。！？；!?;\n]+|\.(?=\s|$)')
_COMMA_BREAK = re.compile(r'，|,(?!\d)')
_DEPENDENT_CLAUSE = re.compile(
    r'如果|要是|除非|只有|前提|否则|但是|不过|取消|撤回|不再|不要|不是|禁止|避免|'
    r'\b(?:if|unless|except|otherwise|but|not|never)\b', re.I,
)


def _editable_clauses(text):
    for statement in _SENTENCE_BREAK.split(text):
        # Commas inside conditional or negative statements cannot establish
        # that the trailing text is an independent instruction.
        parts = [statement] if _DEPENDENT_CLAUSE.search(statement) else _COMMA_BREAK.split(statement)
        yield from (part.strip() for part in parts if part.strip())


def _supported(text, evidence):
    evidence = set(evidence)
    return [part for part in dict.fromkeys(_editable_clauses(text)) if part in evidence]


def _message_references(record):
    return {ref['id'] for ref in record.get('references', []) if ref.get('type') == 'message'}


def _trace(contexts, runs, messages, memories, roots):
    message_consumers, memory_consumers, run_contexts = defaultdict(set), defaultdict(set), defaultdict(set)
    derived, source_memories = defaultdict(set), defaultdict(set)
    for context in contexts.values():
        for mid in context.get('message_ids', []):
            message_consumers[mid].add(context['id'])
        for ref in context.get('reference_ids', []):
            if isinstance(ref, dict) and ref.get('type') == 'message':
                message_consumers[ref['id']].add(context['id'])
        for key in ('memory_ids', 'previous_memory_ids', 'overridden_memory_ids'):
            for mid in context.get(key, []):
                memory_consumers[mid].add(context['id'])
    for run in runs.values():
        if run.get('context_id'):
            run_contexts[run['context_id']].add(run['id'])
    for message in messages.values():
        run_id = message.get('run_id')
        if message['role'] == 'assistant' and run_id:
            derived[run_id].add(message['id'])
        elif message['id'] in roots and run_id in runs:
            cid = runs[run_id].get('context_id')
            if cid:
                message_consumers[message['id']].add(cid)
    for memory in memories.values():
        for mid in memory.get('source_message_ids', []):
            source_memories[mid].add(memory['id'])

    queue = deque(('message', mid) for mid in roots)
    affected = defaultdict(set)
    while queue:
        kind, identifier = queue.popleft()
        if identifier in affected[kind]:
            continue
        affected[kind].add(identifier)
        if kind == 'message':
            queue.extend(('context', cid) for cid in message_consumers[identifier])
            queue.extend(('memory', mid) for mid in source_memories[identifier])
        elif kind == 'memory':
            queue.extend(('context', cid) for cid in memory_consumers[identifier])
        elif kind == 'context':
            queue.extend(('run', rid) for rid in run_contexts[identifier])
        else:
            queue.extend(('message', mid) for mid in derived[identifier])
    return affected


def _revise_snapshot(store, snapshot, affected, retained_message, memory_excerpts):
    messages = []
    for entry in snapshot.get('messages', []):
        identifier = entry.get('id')
        if identifier not in affected['message']:
            messages.append(entry)
            continue
        # Only retain edited text that was present in this frozen snapshot too.
        preserved = _supported(entry['content'], _editable_clauses(retained_message(identifier)))
        if preserved:
            messages.append({**entry, 'content': '。\n'.join(preserved) + '。'})

    memories = []
    for entry in snapshot.get('memories', []):
        if entry.get('id') in affected['memory']:
            preserved = _supported(entry['content'], memory_excerpts.get(entry['id'], ()))
            if not preserved:
                continue
            entry = {**entry, 'content': '。\n'.join(preserved), 'source_revised': True}
        if entry.get('previous_id') in affected['memory']:
            entry = {key: val for key, val in entry.items() if key not in ('previous', 'previous_id')}
        memories.append(entry)

    summary = snapshot.get('summary', {})
    summary_ids = summary.get('source_message_ids', [])
    if affected['message'].intersection(summary_ids):
        old_refs = summary.get('fragment_refs', [])
        # Older snapshots without positional attribution can still be rebuilt
        # from the unmodified sources that were selected for the old summary.
        refs, ids = [], []
        for index, identifier in enumerate(summary_ids):
            if len(summary_ids) == len(old_refs):
                ref = old_refs[index]
                if identifier in affected['message']:
                    retained = _supported(read_slice(store, ref), _editable_clauses(retained_message(identifier)))
                    if not retained:
                        continue
                    text = '。'.join(retained)
                    ref = {**reference(store, text), 'prefix': ref.get('prefix', '')}
            else:
                text = retained_message(identifier)[:120]
                if not text:
                    continue
                ref = {**reference(store, text, 'message', identifier), 'prefix': '用户：'}
            refs.append(ref)
            ids.append(identifier)
        summary = {**summary, 'text': '\n'.join(ref.get('prefix', '') + read_slice(store, ref) for ref in refs),
                   'source_message_ids': ids, 'fragment_refs': refs, 'method': 'source-revised'}

    snapshot.update(valid=False, source_revised=True, messages=messages, memories=memories,
                    summary=summary, invalidated_at=now(),
                    invalidated_message_ids=sorted(set(snapshot.get('invalidated_message_ids', [])) |
                                                   (affected['message'] & set(snapshot.get('message_ids', [])))))
    store.put('context', snapshot)


def _evidence(store, snapshot, retained_message):
    text = {}

    def add(identifier, excerpt):
        for statement in _supported(excerpt, _editable_clauses(retained_message(identifier))):
            if len(statement) <= 200:
                text.setdefault(statement, identifier)

    summary = snapshot.get('summary', {})
    for identifier, ref in zip(summary.get('source_message_ids', []), summary.get('fragment_refs', [])):
        add(identifier, read_slice(store, ref))
    for entry in snapshot.get('messages', []):
        add(entry.get('id'), entry['content'])
    return text


def _repair_reply(message, evidence):
    exact = _supported(message['content'], evidence)
    chosen = exact[:4] or list(evidence)[-4:]
    if not chosen:
        return _NO_REPLY_NOTICE, {'method': 'unverifiable', 'message_ids': []}
    method = 'verified_excerpts' if exact else 'independent_sources'
    return (
        _MIXED_REPLY_NOTICE + '\n' + '\n'.join(f'• {part}。' for part in chosen),
        {'method': method, 'message_ids': list(dict.fromkeys(evidence[part] for part in chosen))},
    )


def reconcile_message_changes(store, changes):
    """Scrub old versions and retain independent source excerpts.

    changes maps the original message ID to its replacement, or None on
    deletion. User input changes have already been applied in this transaction.
    """
    if not changes:
        return
    contexts = {c['id']: c for c in store.list('context', decode=False)}
    runs = {r['id']: r for r in store.list('run', decode=False)}
    messages = {m['id']: m for m in store.list('message', decode=False)}
    memories = {m['id']: m for m in store.list('memory', decode=False)}
    affected = _trace(contexts, runs, messages, memories, changes)
    excluded = {item['id'] for item in store.list('excluded_source')}

    @cache
    def retained_message(identifier):
        message = messages.get(identifier)
        if not message or message['role'] != 'user' or _message_references(message) & affected['message']:
            return ''
        if identifier in changes:
            replacement = changes[identifier]
            if replacement is None or identifier in excluded:
                return ''
            # The stored row is now the edited source. Its unchanged clauses
            # are calculated from the old and new texts supplied by the caller.
            old, new = replacement
            return '。\n'.join(_supported(old, _editable_clauses(new)))
        if identifier in excluded or identifier in affected['message']:
            return ''
        return store.get('message', identifier)['content']

    memory_repairs = {}
    for identifier in affected['memory']:
        memory = store.get('memory', identifier)
        if memory['status'] == 'deleted':
            continue
        sources = {}
        for mid in memory['source_message_ids']:
            for part in _editable_clauses(retained_message(mid)):
                sources.setdefault(part, mid)
        surviving = _supported(memory['content'], sources)
        memory_repairs[identifier] = (surviving, list(dict.fromkeys(sources[part] for part in surviving)))

    memory_excerpts = {identifier: excerpts for identifier, (excerpts, _) in memory_repairs.items()}
    evidence_by_context = {}
    for cid in affected['context']:
        snapshot = store.get('context', cid)
        if snapshot.get('archived'):
            snapshot.update(valid=False, invalidated_at=now())
            store.put('context', snapshot)
            continue
        _revise_snapshot(store, snapshot, affected, retained_message, memory_excerpts)
        evidence_by_context[cid] = _evidence(store, snapshot, retained_message)

    changed_requests = {messages[mid]['run_id']: mid for mid in changes if mid in messages
                        and messages[mid]['role'] == 'user' and messages[mid].get('run_id')}
    deleted_replies = {messages[mid]['run_id'] for mid in changes if mid in messages
                       and messages[mid]['role'] == 'assistant' and messages[mid].get('run_id')}
    repaired_replies = {}
    for identifier in affected['message'] - changes.keys():
        message = store.get('message', identifier)
        store.put('excluded_source', {'id': identifier, 'reason': 'derived_context_invalidated'})
        run = runs[message['run_id']]
        content, repair = _repair_reply(message, evidence_by_context.get(run.get('context_id'), {}))
        message.update(content=content, source_repair=repair, source_redacted=True, references=[],
                       version=message.get('version', 1) + 1, updated_at=now())
        store.put('message', message)
        if repair['message_ids']:
            repaired_replies[message.get('run_id')] = (content, repair)

    for rid in affected['run'] | changed_requests.keys() | deleted_replies:
        run = store.get('run', rid, False)
        if not run:
            continue
        if rid in changed_requests:
            request = run.get('request', {})
            evidence = tuple(_editable_clauses(retained_message(changed_requests[rid])))
            for key in ('content', 'instruction'):
                if isinstance(request.get(key), str):
                    request[key] = '。\n'.join(_supported(request[key], evidence))
            if 'message_body' in request:
                request['message_body'] = None
            request['source_redacted'] = True
        result = {'redacted': True}
        if rid in repaired_replies and rid not in deleted_replies and run['kind'] == 'chat':
            result.update(zip(('reply', 'source_repair'), repaired_replies[rid]))
        if run['status'] in _ACTIVE:
            run.update(status='cancelled', error={'code':'CONTEXT_INVALIDATED',
                       'message':'消息来源已修改或删除，请重新执行','retryable':False})
        elif run.get('error'):
            run['error']['message'] = '消息来源已修改或删除，旧输出已清理'
        run.update(result=result, source_redacted=True, updated_at=now())
        store.put('run', run)

    for proposal in store.list('proposal'):
        if proposal.get('run_id') not in affected['run']:
            continue
        evidence = evidence_by_context.get(runs[proposal['run_id']].get('context_id'), {})
        retained = [{'message_id': evidence[part], 'text': part} for part in list(evidence)[-4:]]
        status = 'applied' if proposal['status'] == 'applied' else 'dismissed'
        proposal.update(status=status, document=_EMPTY_DOCUMENT, diff={'redacted': True}, issues=[],
                        source_redacted=True, source_invalidated=True, invalidation_reason='message_source_changed',
                        retained_sources=retained, updated_at=now())
        store.put('proposal', proposal)

    for identifier, (surviving, source_ids) in memory_repairs.items():
        memory = store.get('memory', identifier)
        # A repaired memory must be re-confirmed before informing another task.
        # Store it inactive so a full candidate bucket cannot prevent removal.
        memory.update(content='。\n'.join(surviving), status='inactive' if surviving else 'deleted',
                      version=memory['version'] + 1, updated_at=now(),
                      source_message_ids=source_ids,
                      keywords=[], overrides_memory_ids=[], override_target_versions={},
                      negative_override_confirmed=False,
                      invalidation_reason='message_source_changed')
        store.put('memory', memory)

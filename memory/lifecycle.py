from backend.store import now,uid,DomainError

# Memory taxonomy (docs/memory-design.md): core/preference/negative are injected
# in full, episodes are filtered per task focus. Limits count candidate+confirmed
# per bucket (user-global, or per project); candidates occupy capacity too.
MEMORY_LIMITS={'core':20,'preference':20,'negative':20,'episode':100}
TYPE_LABELS={'core':'核心事实','preference':'创作偏好','episode':'创作事件','negative':'回避项'}

def type_of(m):
    return m.get('memory_type','preference')

def memory_bucket(m):
    return (m['scope'],m.get('project_id') if m['scope']=='project' else None)

def evolution_compatible(old, new):
    """An evolution may replace an item only within the same authority and type."""
    return (old['id'] != new['id'] and memory_bucket(old) == memory_bucket(new)
            and type_of(old) == type_of(new)
            and old.get('owner_id', 'local-owner') == new.get('owner_id', 'local-owner'))

def type_count(store,bucket,memory_type,statuses=('candidate','confirmed'),exclude_id=None):
    return sum(1 for m in store.list('memory') if m['id']!=exclude_id and m['status'] in statuses and memory_bucket(m)==bucket and type_of(m)==memory_type)

def check_memory_limit(store,bucket,memory_type,statuses=('candidate','confirmed'),exclude_id=None):
    limit=MEMORY_LIMITS[memory_type]
    if type_count(store,bucket,memory_type,statuses,exclude_id)>=limit:
        raise DomainError('MEMORY_LIMIT',f"{TYPE_LABELS[memory_type]}类记忆已达上限 {limit} 条，请先清理或停用不需要的记忆",409)

def scan_messages(store,project,limit=30):
    """Non-excluded messages with content, oldest first; extraction input window."""
    excluded={x['id'] for x in store.list('excluded_source')}
    msgs=[m for m in store.list('message',project['id']) if m['id'] not in excluded and m.get('content','').strip()]
    return msgs[-limit:]

def extract_candidates(store,project,scan,scope,proposals):
    """Create candidate memories from parsed extraction output. Skips are recorded,
    never fatal: capacity and duplicates must not discard a whole extraction batch.
    Sources are re-verified inside the commit transaction: a message deleted or
    excluded after scanning must not have its text restored by an in-flight run."""
    if scope not in ('project','user'):scope='project'
    project_id=project['id'] if scope=='project' else None
    bucket=(scope,project_id)
    excluded={x['id'] for x in store.list('excluded_source')}
    scanned = {message['id']: message for message in scan}
    def source_is_current(identifier):
        original = scanned.get(identifier)
        current = store.get('message', identifier, False)
        return (identifier not in excluded and original and current
                and current.get('version', 1) == original.get('version', 1)
                and current['content'] == original['content'])
    existing={m['content'].strip() for m in store.list('memory') if m['status'] in ('candidate','confirmed') and memory_bucket(m)==bucket}
    created=[];skipped=[];batch=set()
    for p in proposals:
        content=p['content'].strip()
        sources=p.get('source_message_ids') or []
        if any(not source_is_current(s) for s in sources):
            # Never echo invalidated source text back into results or memories.
            skipped.append({'reason':'source_invalidated','cited_sources':len(sources)});continue
        if content in existing or content in batch:skipped.append({'content':content[:60],'reason':'duplicate'});continue
        try:check_memory_limit(store,bucket,p['memory_type'])
        except DomainError:skipped.append({'content':content[:60],'reason':'capacity'});continue
        # Extraction can suggest content, never authority or project exceptions.
        mem={'id':uid(),'owner_id':'local-owner','scope':scope,'project_id':project_id,'content':content,'memory_type':p['memory_type'],'keywords':p['keywords'],'source_message_ids':p['source_message_ids'],'source_revision':None,'priority':50,'pinned':False,'required':False,'conflict_key':'','overrides_memory_ids':[],'override_target_versions':{},'negative_override_confirmed':False,'status':'candidate','version':1,'created_at':now(),'updated_at':now()}
        store.put('memory',mem);batch.add(content);created.append({'id':mem['id'],'content':content,'memory_type':p['memory_type'],'keywords':p['keywords']})
    return created,skipped

def rule_conflicts(new_mem,others):
    """Deterministic supersession suspects. Pure function over a memory list:
    containment applies to all injectable types; keyword overlap only to core,
    where two 'facts' sharing a keyword plausibly version the same statement.
    Episodes are events and coexist by design."""
    t=type_of(new_mem)
    if t=='episode':return []
    out=[]
    for m in others:
        if not evolution_compatible(m, new_mem):
            continue
        if m['content'] in new_mem['content'] or new_mem['content'] in m['content']:
            out.append((m,'内容互相包含，疑似同一记忆的细化或改写'));continue
        if t=='core':
            shared=[k for k in (new_mem.get('keywords') or []) if k in (m.get('keywords') or [])]
            if shared:out.append((m,'共享关键词 '+'、'.join(shared[:3])+'，请确认是否为同一事实的新版本'))
    return out

def confirmed_conflicts(store,new_mem):
    bucket=memory_bucket(new_mem)
    others=[m for m in store.list('memory') if m['id']!=new_mem['id'] and m['status']=='confirmed' and memory_bucket(m)==bucket]
    return rule_conflicts(new_mem,others)

def create_evolution_proposals(store,new_mem,pairs,source):
    """Pending retirement proposals. User applies them; nothing auto-retires.
    Both sides' versions are frozen so a later edit cannot be promoted by an
    in-flight proposal (A05)."""
    created=[];skipped=[]
    pending = [e for e in store.list('evolution') if e['status'] == 'pending']
    for old,reason in pairs:
        if not evolution_compatible(old, new_mem):
            skipped.append({'old_id':old['id'],'reason':'incompatible_authority'});continue
        matching = [e for e in pending if e['memory_id'] == old['id'] and e['superseded_by'] == new_mem['id']]
        if any(e.get('old_version') == old['version'] and e.get('new_version') == new_mem['version'] for e in matching):
            skipped.append({'old_id':old['id'],'reason':'pending_exists'});continue
        for obsolete in matching:
            obsolete.update(status='dismissed', decided_at=now(), invalidation_reason='memory_version_changed')
            store.put('evolution', obsolete)
        e={'id':uid(),'scope':new_mem['scope'],'project_id':new_mem.get('project_id') if new_mem['scope']=='project' else None,'memory_id':old['id'],'superseded_by':new_mem['id'],'old_version':old['version'],'new_version':new_mem['version'],'reason':str(reason)[:300],'source':source,'status':'pending','created_at':now()}
        store.put('evolution',e);pending.append(e);created.append(e)
    return created,skipped

def invalidate_pending_policy_contexts(store, memory):
    """A newly confirmed constraint or declared exception can stale live work."""
    if not (type_of(memory) in ('core', 'negative') or memory.get('required')
            or memory.get('pinned') or memory.get('conflict_key')
            or memory.get('overrides_memory_ids')):
        return
    project_id = memory.get('project_id') if memory['scope'] == 'project' else None
    pending = {p['run_id']: p for p in store.list('proposal', project_id)
               if p.get('run_id') and p['status'] == 'pending'}
    runs = {r['id']: r for r in store.active_runs()}
    for run_id in pending:
        run = store.get('run', run_id, False)
        if run:
            runs[run_id] = run
    for run in runs.values():
        if (not run.get('project_id') or (project_id and run['project_id'] != project_id)
                or run.get('kind') not in ('expand', 'timeline', 'rewrite', 'chat')):
            continue
        snapshot = store.get('context', run['context_id'], False)
        if (not snapshot or not snapshot['valid'] or snapshot.get('context_policy') == 'isolated'
                or memory['id'] in snapshot.get('memory_ids', [])):
            continue
        project = store.get('project', run['project_id'], False)
        if not project or project.get('owner_id', 'local-owner') != memory.get('owner_id', 'local-owner'):
            continue
        snapshot.update(valid=False, messages=[], memories=[],
                        summary={'text':'','source_message_ids':[],'method':'invalidated'}, invalidated_at=now())
        store.put('context', snapshot)
        if run['status'] in ('queued', 'running', 'validating'):
            run.update(status='cancelled', error={'code':'CONTEXT_INVALIDATED',
                       'message':'记忆规则已更新，请重新生成','retryable':False}, updated_at=now())
            store.put('run', run)
        proposal = pending.get(run['id'])
        if proposal:
            proposal.update(status='dismissed', document={'story':None,'beats':[],'shots':[]},
                            diff={'redacted':True}, issues=[], source_invalidated=True,
                            invalidation_reason='memory_policy_changed', updated_at=now())
            store.put('proposal', proposal)

def invalidate(store,message_ids=(),memory_ids=()):
    """Invalidate provenance descendants, not only the first cached snapshot.

    Assistant messages derived from deleted/edited preferences are excluded too:
    otherwise an echoed preference could re-enter through later chat history.
    Audit IDs remain, while affected context text is redacted.
    """
    mids=set(message_ids);memids=set(memory_ids);snapshots=store.list('context')
    runs=store.list('run');messages=store.list('message');memories=store.list('memory');affected=set()
    grew=True
    while grew:
        grew=False
        # A source message can feed a user memory used by another project.
        # Include that memory before walking consumers, and repeat when a
        # derived assistant message becomes a newly invalidated source.
        for mem in memories:
            if mids.intersection(mem['source_message_ids']) and mem['id'] not in memids:
                memids.add(mem['id']);grew=True
        for snap in snapshots:
            # previous_memory_ids are superseded-memory copies carried inside a
            # newer entry; deleting/editing the old memory invalidates the copy too.
            if mids.intersection(snap['message_ids']) or memids.intersection(snap['memory_ids']) or memids.intersection(snap.get('previous_memory_ids') or []) or memids.intersection(snap.get('overridden_memory_ids') or []):
                if snap['id'] not in affected:affected.add(snap['id']);grew=True
        run_ids={r['id'] for r in runs if r.get('context_id') in affected}
        for m in messages:
            if m['role']=='assistant' and m.get('run_id') in run_ids and m['id'] not in mids:
                mids.add(m['id']);grew=True
                store.put('excluded_source',{'id':m['id'],'reason':'derived_context_invalidated'})
    for snap in snapshots:
        if snap['id'] in affected:
            snap.pop('source_revised', None)
            snap.update(valid=False,messages=[],memories=[],summary={'text':'','source_message_ids':[],'method':'invalidated'},invalidated_at=now())
            store.put('context',snap)
    for run in runs:
        if run.get('context_id') in affected and run['status'] in ('queued','running','validating'):
            run.update(status='cancelled',error={'code':'CONTEXT_INVALIDATED','message':'上下文来源已删除或修改','retryable':False},updated_at=now());store.put('run',run)
    affected_runs={r['id'] for r in runs if r.get('context_id') in affected}
    for proposal in store.list('proposal'):
        # Completed generation does not authorize later application of a stale
        # source. Already applied revisions remain independent user artifacts.
        if proposal.get('run_id') in affected_runs and proposal['status']=='pending':
            proposal.update(status='dismissed',document={'story':None,'beats':[],'shots':[]},diff={'redacted':True},issues=[],source_invalidated=True,invalidation_reason='source_invalidated',updated_at=now())
            store.put('proposal',proposal)
    for mem in store.list('memory'):
        if mids.intersection(mem['source_message_ids']) and mem['status']!='deleted':
            mem.update(status='inactive',updated_at=now());store.put('memory',mem)
    return mids

def erase_source_outputs(store,message_ids):
    """Erase raw message-derived copies while preserving operational audit IDs.

    Applied project revisions are explicit, independent user artifacts and are
    retained. Pending/applied proposal copies and chat run payloads are redacted.
    """
    mids=set(message_ids)
    memids={m['id'] for m in store.list('memory') if mids.intersection(m['source_message_ids'])}
    contexts={c['id'] for c in store.list('context') if mids.intersection(c['message_ids']) or memids.intersection(c['memory_ids']) or memids.intersection(c.get('previous_memory_ids') or []) or memids.intersection(c.get('overridden_memory_ids') or [])}
    runs={r['id'] for r in store.list('run') if r.get('context_id') in contexts}
    runs.update(m['run_id'] for m in store.list('message') if m['id'] in mids and m.get('run_id'))
    for r in store.list('run'):
        if r['id'] not in runs:continue
        req=r.get('request',{})
        for field in ('content','instruction','message_body'):
            if field in req:req[field]=None if field=='message_body' else ''
        req['source_redacted']=True
        r.update(request=req,result={'redacted':True},source_redacted=True,updated_at=now())
        # Upstream validation errors could contain pieces of invalid generated text.
        if r.get('error'):r['error']['message']='来源消息已删除，相关输出已移除'
        store.put('run',r)
    for c in store.list('proposal'):
        if c.get('run_id') not in runs:continue
        c.update(status='dismissed',document={'story':None,'beats':[],'shots':[]},diff={'redacted':True},issues=[],source_redacted=True,invalidation_reason='source_deleted')
        store.put('proposal',c)
    for m in store.list('message'):
        if m['id'] in mids and m['role']=='assistant':
            m.update(content='[来源消息已删除，衍生回复已移除]',references=[],source_redacted=True);store.put('message',m)
    for m in store.list('memory'):
        if mids.intersection(m['source_message_ids']) and m['status']!='deleted':
            m.update(content='',status='deleted',version=m['version']+1,updated_at=now(),invalidation_reason='source_deleted');store.put('memory',m)

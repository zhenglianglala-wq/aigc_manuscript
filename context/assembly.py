from backend.store import now,uid,DomainError
from backend.workspace_state import read_preferences
from memory.lifecycle import type_of

# Injection tiers (docs/memory-design.md §5.4): core/preference/negative ride in
# full ahead of episodes; episodes are keyword-filtered against the task focus,
# newest 5, and count as matched when they carry no keywords at all.
TIER_ORDER=('core','preference','negative')
EPISODE_LIMIT=5

def render_memory_block(memories,has_context=True):
    """Deterministic system-prompt text for a context snapshot. Pure function."""
    labels={'core':'核心事实','preference':'创作偏好','negative':'回避项','episode':'相关近事'}
    if not memories:
        if not has_context:return ''
        return '【用户记忆：暂无已确认记忆；不要编造用户的既往偏好或历史，没有相关信息时明确回答“没有记录”。】'
    lines=[]
    for m in memories:
        prev=m.get('previous')
        text=f"- {labels.get(type_of(m),'创作偏好')}：{m['content']}"
        if prev:text+=f"（此前：{prev}；已按你的确认调整）"
        lines.append(text)
    return ('【关于用户的长期记忆（均来自本人确认；未提及的内容不要编造，记忆中没有的信息明确回答“没有记录”）】\n'
        +'\n'.join(lines)+'\n【记忆结束。与以上记忆冲突的历史信息一律以记忆为准。】')

def assemble(store,project,conversation_id=None,references=None,focus=''):
    policy='project_memory'  # Project-only workflows retain explicit project context.
    if conversation_id:
        c=store.get('conversation',conversation_id)
        if c['project_id']!=project['id']:raise DomainError('INVALID_REFERENCE','会话不属于当前项目',422)
        policy=c.get('context_policy','project_memory')
    for ref in references or []:
        if ref.get('type')=='message':
            m=store.get('message',ref['id'],False)
            if not m or not conversation_id or m['project_id']!=project['id'] or m['conversation_id']!=conversation_id:raise DomainError('INVALID_REFERENCE','消息引用必须属于当前会话',422)
    messages=[m for m in store.list('message',project['id']) if m.get('conversation_id')==conversation_id] if conversation_id else []
    excluded={x['id'] for x in store.list('excluded_source')}
    messages=[m for m in messages if m['id'] not in excluded]
    # Source-aware deterministic context budget. No model-generated summaries.
    recent=[];budget=12000
    for m in reversed(messages[-12:]):
        content=m['content'][:min(4000,budget)]
        if not content:break
        recent.append({'id':m['id'],'role':m['role'],'content':content});budget-=len(content)
    recent.reverse();ids={m['id'] for m in recent};older=[m for m in messages if m['id'] not in ids][-20:]
    parts=[];summary_ids=[];summary_budget=2400
    for m in older:
        part=(f"{m['role']}: {m['content'][:120]}")[:summary_budget]
        if not part:break
        parts.append(part);summary_ids.append(m['id']);summary_budget-=len(part)+1
    summary={'text':'\n'.join(parts),'source_message_ids':summary_ids,'method':'extractive'}
    confirmed=[m for m in store.list('memory') if m['status']=='confirmed' and (m['scope']=='user' or m['project_id']==project['id'])] if policy=='project_memory' else []
    tiers={t:[] for t in TIER_ORDER};episodes=[]
    for m in confirmed:
        t=type_of(m)
        if t in tiers:tiers[t].append(m)
        else:
            kws=m.get('keywords') or []
            # No keywords means conservative match: carrying it beats silently dropping it.
            if not kws or any(k in focus for k in kws):episodes.append(m)
    ordered=tiers['core']+tiers['preference']+tiers['negative']+episodes[-EPISODE_LIMIT:]
    previous_map={}
    for m in store.list('memory'):
        if m.get('supersededBy') and m['status']=='inactive' and m.get('content'):
            previous_map.setdefault(m['supersededBy'],(m['id'],m['content']))
    selected=[];previous_ids=[];mem_budget=6000
    for m in ordered:
        if len(m['content'])>mem_budget:continue
        entry={'id':m['id'],'content':m['content'],'version':m['version'],'memory_type':type_of(m)}
        if m['id'] in previous_map:
            old_id,old_content=previous_map[m['id']];entry['previous']=old_content[:120];entry['previous_id']=old_id;previous_ids.append(old_id)
        selected.append(entry);mem_budget-=len(m['content'])
    return {'id':uid(),'project_id':project['id'],'revision':project['current_revision'],'message_ids':[m['id'] for m in recent]+summary['source_message_ids'],'memory_ids':[m['id'] for m in selected],'previous_memory_ids':previous_ids,'reference_ids':references or [],'summary':summary,'messages':recent,'memories':selected,'valid':True,'created_at':now(),'conversation_id':conversation_id,'context_policy':policy,'preferences_snapshot':read_preferences(store),'budget_method':'characters','character_limit':20400}

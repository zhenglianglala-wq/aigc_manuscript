from backend.store import now,uid,DomainError
from backend.workspace_state import read_preferences
from memory.lifecycle import type_of
from memory.resolution import select_memories
from backend.style_selection import build_style_snapshot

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
        scope='当前项目' if m.get('scope')=='project' else '用户全局'
        text+=f"（来源范围：{scope}；项目：{m.get('project_id') or '全局'}；来源版本：{m.get('source_version',m.get('version','未标注'))}；选入依据：{m.get('selection_reason','已确认')}）"
        targets=m.get('override_target_versions') or {}
        if targets:
            versions='、'.join(f'{identifier}@{version}' for identifier,version in targets.items())
            text+=f"【项目例外，仅本项目覆盖用户记忆 {versions}；依据：{m.get('override_basis','explicit_ids')}；原用户记忆不变】"
        if m.get('negative_override_confirmed'):
            text+='【用户已单独确认此回避项的项目例外】'
        if prev:text+=f"（此前：{prev}；已按你的确认调整）"
        lines.append(text)
    return ('【关于用户的长期记忆（均来自本人确认；未提及的内容不要编造，记忆中没有的信息明确回答“没有记录”）】\n'
        +'\n'.join(lines)+'\n【记忆结束。与以上记忆冲突的历史信息以记忆为准。项目偏好用于当前项目的具体设定；只有同一冲突键的偏好或明确引用的用户记忆可按所列依据作为项目例外。未明确覆盖的用户偏好仍有效；回避项必须遵守，只有列明且用户单独确认的回避项例外有效。】')

def assemble_conversation_history(store, project_id, conversation_id):
    if conversation_id is None:
        return [], {'text': '', 'source_message_ids': [], 'method': 'incremental-extractive'}

    from backend.content_store import decode_entity
    from context.summaries import render_summary

    rows = store.recent_summary_messages(conversation_id, project_id, limit=32)
    messages = [decode_entity(store, 'message', row) for row in rows]
    recent = []
    budget = 12000
    for message in reversed(messages[-12:]):
        content = message['content'][:min(4000, budget)]
        if not content:
            break
        recent.append({'id': message['id'], 'role': message['role'], 'content': content})
        budget -= len(content)
    recent.reverse()
    recent_ids = {message['id'] for message in recent}
    older = [message for message in messages if message['id'] not in recent_ids][-20:]
    return recent, render_summary(store, conversation_id, older)


def assemble(store,project,conversation_id=None,references=None,focus='',episode_selection=None,episode_metadata=None,*,instruction='',revision_only=False):
    policy='isolated' if revision_only else 'project_memory'
    if conversation_id:
        c=store.get('conversation',conversation_id)
        if c['project_id']!=project['id']:raise DomainError('INVALID_REFERENCE','会话不属于当前项目',422)
        policy=c.get('context_policy','project_memory')
    for ref in references or []:
        if ref.get('type')=='message':
            m=store.get('message',ref['id'],False)
            if not m or not conversation_id or m['project_id']!=project['id'] or m['conversation_id']!=conversation_id:raise DomainError('INVALID_REFERENCE','消息引用必须属于当前会话',422)
    recent, summary = assemble_conversation_history(store, project['id'], conversation_id)
    if policy=='project_memory':
        selected,previous_ids,resolution=select_memories(store,project,focus,episode_selection,episode_metadata,instruction=instruction)
    else:
        selected=[];previous_ids=[]
        resolution={'budget':6000,'selected_characters':0,'required_characters':0,'overridden_memory_ids':[],
                    'episode_retrieval':{'status':'isolated'}}
    style_snapshot=[] if revision_only else build_style_snapshot(store,'video',project['id'])
    return {'memory_resolution':resolution,'overridden_memory_ids':resolution['overridden_memory_ids'],'style_reference_ids':[r['id'] for r in style_snapshot],'style_references_snapshot':style_snapshot,'id':uid(),'project_id':project['id'],'revision':project['current_revision'],'message_ids':[m['id'] for m in recent]+summary['source_message_ids'],'memory_ids':[m['id'] for m in selected],'previous_memory_ids':previous_ids,'reference_ids':references or [],'summary':summary,'messages':recent,'memories':selected,'valid':True,'created_at':now(),'conversation_id':conversation_id,'context_policy':policy,'preferences_snapshot':read_preferences(store),'budget_method':'characters','character_limit':20400}

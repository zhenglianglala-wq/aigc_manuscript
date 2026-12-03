import asyncio,time
from copy import deepcopy
from backend.store import now,uid,DomainError
from backend.schemas import Story,Beat
from agents import fixture
from tools.compiler import compile_document,check_document
from tools.model import complete
from tools.prompt_polish import assemble_polished_prompts, polish_source
from tools.video_motion import motion_suffix
from tools.physics_guidance import physics_guidance
from tools.performance_guidance import performance_guidance
from memory.lifecycle import scan_messages,extract_candidates,create_evolution_proposals,type_of,memory_bucket

# Memory maintenance runs (docs/memory-design.md §11). They read project messages
# and memories, call the model under the same approval gate, and only ever produce
# candidates / pending proposals — nothing injects or retires without the user.
MEMORY_KINDS=('memory_extract','memory_evolve')
MEMORY_TYPES=('core','preference','episode','negative')

def parse_extract_output(generated,scan):
    if not isinstance(generated,dict):raise DomainError('MODEL_OUTPUT_INVALID','模型输出必须为 JSON 对象',422)
    raw=generated.get('candidates')
    if not isinstance(raw,list):raise DomainError('MODEL_OUTPUT_INVALID','输出缺少 candidates 数组',422)
    out=[]
    for item in raw[:20]:
        if not isinstance(item,dict):raise DomainError('MODEL_OUTPUT_INVALID','提炼候选必须为对象',422)
        content=str(item.get('content') or '').strip();mt=item.get('memory_type')
        if not content or len(content)>2000 or mt not in MEMORY_TYPES:raise DomainError('MODEL_OUTPUT_INVALID',f'提炼候选字段无效：{str(content)[:40]}',422)
        kws=item.get('keywords') or []
        if not isinstance(kws,list) or len(kws)>8 or any(not isinstance(k,str) or not k.strip() or len(k)>30 for k in kws):raise DomainError('MODEL_OUTPUT_INVALID','提炼关键词无效',422)
        idxs=item.get('source_indexes') or []
        if not isinstance(idxs,list) or any(not isinstance(i,int) or isinstance(i,bool) or i<0 or i>=len(scan) for i in idxs):raise DomainError('MODEL_OUTPUT_INVALID','提炼来源索引无效',422)
        out.append({'memory_type':mt,'content':content,'keywords':[k.strip() for k in kws],'source_message_ids':[scan[i]['id'] for i in idxs][:5]})
    return out

def parse_evolve_output(generated,others):
    if not isinstance(generated,dict):raise DomainError('MODEL_OUTPUT_INVALID','模型输出必须为 JSON 对象',422)
    raw=generated.get('conflicts')
    if not isinstance(raw,list):raise DomainError('MODEL_OUTPUT_INVALID','输出缺少 conflicts 数组',422)
    ids={m['id'] for m in others};out=[]
    for item in raw[:10]:
        if not isinstance(item,dict):raise DomainError('MODEL_OUTPUT_INVALID','冲突必须为对象',422)
        old_id=str(item.get('old_id') or '');reason=str(item.get('reason') or '').strip()
        if old_id not in ids or not reason or len(reason)>300:raise DomainError('MODEL_OUTPUT_INVALID',f'冲突字段无效：{old_id[:40]}',422)
        out.append({'old_id':old_id,'reason':reason})
    return out

def evolve_scope(store,p):
    """Most recently confirmed applicable memory as target; peers in the same bucket."""
    applicable=[m for m in store.list('memory') if m['status']=='confirmed' and (m['scope']=='user' or m['project_id']==p['id'])]
    if not applicable:return None,[]
    target=max(applicable,key=lambda m:m['updated_at'])
    others=[m for m in applicable if m['id']!=target['id'] and memory_bucket(m)==memory_bucket(target)][:40]
    return target,others

def _repair_payload(payload,exc):
    payload['repair_instruction']='前一输出结构校验失败，请严格按原Schema与边界修复，只输出完整JSON。'
    payload['validation_error']=exc.message if isinstance(exc,DomainError) else 'Schema validation failed'

def _note_repair(store,run_id):
    with store.tx():
        r=store.get('run',run_id);r['steps'].append({'step':'repair_structure','status':'running','at':now(),'repair_number':1});store.put('run',r)

def _map_proposals(items,scan):
    """Fixture output carries source_indexes like raw model output; map to real ids."""
    out=[]
    for item in items:
        idxs=item.get('source_indexes') or []
        out.append({**item,'source_message_ids':[scan[i]['id'] for i in idxs if isinstance(i,int) and not isinstance(i,bool) and 0<=i<len(scan)][:5]})
    return out

async def memory_generate(store,p,run,run_id,ctx,brief,req,mode,settings):
    kind=run['kind'];scope=req.get('scope') or 'project'
    if kind=='memory_extract':
        scan=scan_messages(store,p)
        if mode=='fixture':return {'scan':scan,'proposals':_map_proposals(fixture.extract(scan)['candidates'],scan),'scope':scope}
        payload={'task':kind,'brief':brief,'request':{'instruction':req.get('instruction','')},'context':ctx,'scope':scope,'existing_memories':[{'content':m['content'],'memory_type':type_of(m)} for m in store.list('memory') if m['status'] in ('candidate','confirmed') and (m['scope']=='user' or m['project_id']==p['id'])][:30],'scan_messages':[{'index':i,'role':m['role'],'content':m['content'][:600]} for i,m in enumerate(scan)],'output_schema':'{"candidates":[{"memory_type":"core|preference|episode|negative","content":"一句话，<=2000字","keywords":["<=8个"],"source_indexes":[依据消息index]}]}','rules':'仅依据scan_messages提炼，没有依据输出空数组；不复制整条消息，概括为独立成立的一句话；keywords从原文取2至4个短词；negative仅当消息明确表达不要/回避；相似内容只保留一条；不确定宁缺毋滥'}
        for repair in range(2):
            try:
                generated=await complete(store,run,settings,req.get('approval_id'),payload)
                return {'scan':scan,'proposals':parse_extract_output(generated,scan),'scope':scope}
            except (DomainError,ValueError,KeyError,TypeError) as exc:
                if repair:raise
                _repair_payload(payload,exc);_note_repair(store,run_id)
    target,others=evolve_scope(store,p)
    if mode=='fixture':return {'target':target,'others':others,'conflicts':fixture.evolve(target,others)['conflicts']}
    payload={'task':kind,'brief':brief,'context':ctx,'target':None if target is None else {'id':target['id'],'content':target['content'],'memory_type':type_of(target),'keywords':target.get('keywords',[])},'others':[{'id':m['id'],'content':m['content'],'memory_type':type_of(m),'keywords':m.get('keywords',[])} for m in others],'output_schema':'{"conflicts":[{"old_id":"others中的id","reason":"简短中文理由，<=300字"}]}','rules':'仅当target与某条other描述同一事实/偏好且不能同时成立（更新、细化或矛盾）时输出冲突；可共存的补充或风格相似不算；无冲突输出空数组'}
    for repair in range(2):
        try:
            generated=await complete(store,run,settings,req.get('approval_id'),payload)
            return {'target':target,'others':others,'conflicts':parse_evolve_output(generated,others)}
        except (DomainError,ValueError,KeyError,TypeError) as exc:
            if repair:raise
            _repair_payload(payload,exc);_note_repair(store,run_id)

def memory_commit(store,p,run,outcome):
    kind=run['kind']
    if kind=='memory_extract':
        created,skipped=extract_candidates(store,p,outcome['scan'],outcome['scope'],outcome['proposals'])
        return {'created':created,'skipped':skipped,'scanned':len(outcome['scan'])}
    by_id={m['id']:m for m in outcome['others']}
    pairs=[(by_id[c['old_id']],c['reason']) for c in outcome['conflicts'] if c['old_id'] in by_id]
    created,skipped=create_evolution_proposals(store,outcome['target'],pairs,'model')
    return {'created_proposals':[{'id':e['id'],'memory_id':e['memory_id'],'superseded_by':e['superseded_by'],'reason':e['reason']} for e in created],'skipped':skipped,'target':outcome['target']['id']}

def validate_output(doc,brief):
    if doc.get('story'):doc['story']=Story.model_validate(doc['story']).model_dump()
    doc['beats']=[Beat.model_validate(b).model_dump() for b in doc.get('beats',[])]
    doc=compile_document(doc,brief)
    issues=check_document(doc,brief,bool(doc['beats']))
    structural=[x for x in issues['issues'] if x['code'] in ('TIME_COVERAGE','INVALID_REFERENCE','PROMPT_STALE','STORY_MISSING')]
    if structural:raise DomainError('MODEL_OUTPUT_INVALID',str(structural),422)
    return doc

def normalize_candidate(candidate,kind,doc,brief,req,mode):
    if not isinstance(candidate,dict):raise DomainError('MODEL_OUTPUT_INVALID','模型输出必须为 JSON 对象',422)
    candidate=deepcopy(candidate)
    # Only a prompt-polish task can supply these texts. The compiler retains
    # the previously applied prompts whose source facts still match.
    candidate.pop('prompt_polishes', None)
    if kind != 'expand' and doc.get('prompt_polishes'):
        candidate['prompt_polishes'] = doc['prompt_polishes']
    if kind=='expand':
        candidate['beats']=[];candidate['shots']=[]
        if not isinstance(candidate.get('story'),dict):raise DomainError('MODEL_OUTPUT_INVALID','输出缺少 story 对象',422)
        candidate['story']['confirmed']=False
    if kind in ('timeline','rewrite') and candidate.get('story')!=doc.get('story'):raise DomainError('LOCKED_STORY_CHANGED','时间轴任务不得修改已确认故事',422)
    if kind=='timeline' and len(candidate.get('beats',[]))!=brief['duration_seconds']:raise DomainError('MODEL_OUTPUT_INVALID','时间轴必须完整覆盖目标时长',422)
    if kind=='rewrite':
        new=candidate.get('beats',[]);old=doc['beats'];start=req['start_second'];end=req['end_second']
        if len(new)!=len(old):raise DomainError('RANGE_CHANGED','重写不得改变总时长',422)
        for i in range(len(old)):
            if not start<=i<end and new[i]!=old[i]:raise DomainError('RANGE_CHANGED','修改超出授权范围',422)
            for key in req.get('locked_fields',[]):
                if old[i][key]!=new[i][key]:raise DomainError('LOCKED_FIELD_CHANGED','锁定字段被改变',422)
    candidate=validate_output(candidate,brief);candidate['generation_mode']=mode
    return candidate

async def execute(store,run_id,settings):
    began=time.monotonic()
    try:
        await asyncio.sleep(0.03)
        with store.tx():
            run=store.get('run',run_id)
            if run['status']=='cancelled':return
            run.update(status='running',updated_at=now());run['steps'].append({'step':'load_context','status':'succeeded','at':now()});store.put('run',run)
            p=store.project(run['project_id']);revision=store.get('revision',f"{p['id']}:{run['base_revision']}");doc=deepcopy(revision['document']);brief=revision['brief'];ctx=store.get('context',run['context_id'])
        req=run['request'];kind=run['kind'];mode=settings['mode'];reply=None;outcome=None
        if kind in MEMORY_KINDS:
            outcome=await memory_generate(store,p,run,run_id,ctx,brief,req,mode,settings)
            with store.tx():
                current=store.get('run',run_id)
                if current['status']=='cancelled':return
                current['status']='validating';store.put('run',current)
        elif kind != 'prompt_polish':
            performance=performance_guidance(brief)
            with store.tx():
                current=store.get('run',run_id);current['performance_guidance_snapshot']=performance;store.put('run',current)
        if kind=='check':result=check_document(doc,brief,True);candidate=None
        elif kind in MEMORY_KINDS:candidate=None
        elif kind == 'prompt_polish':
            shot_id = req['shot_id']
            source = polish_source(doc, brief, shot_id)
            if mode == 'fixture':
                generated = fixture.polish_prompts(source)
            else:
                generated = await complete(store, run, settings, req.get('approval_id'), {
                    'task': kind,
                    'source': source,
                    'motion_requirements': motion_suffix(source['brief']).strip(),
                    'output_schema': {'image_prompt': 'string', 'video_prompt': 'string'},
                })
            with store.tx():
                current = store.get('run', run_id)
                if current['status'] == 'cancelled':
                    return
                current['status'] = 'validating'
                store.put('run', current)
            pair = assemble_polished_prompts(generated, source, mode, settings['model'] if mode != 'fixture' else None)
            candidate = doc
            candidate.setdefault('prompt_polishes', {})[shot_id] = pair
            result = {'shot_id': shot_id, 'valid': True, 'issues': []}
        else:
            if mode=='fixture':
                if kind=='expand':candidate=fixture.expand(brief,req.get('instruction',''))
                elif kind=='timeline':candidate=fixture.timeline(brief,doc)
                elif kind=='rewrite':candidate=fixture.rewrite(brief,doc,req['start_second'],req['end_second'],req.get('instruction',''),req.get('locked_fields',[]))
                else:candidate=None;reply=fixture.chat(req['content'],brief)
            else:
                payload={'performance_guidance':performance,'task':kind,'brief':brief,'document':{key: value for key, value in doc.items() if key != 'prompt_polishes'},'request':req,'context':ctx,'output_schema':'chat: {reply:string}; expand: {story:{title,synopsis,assumptions,characters:[{id,name,description}],scenes:[{id,name,description}],confirmed:false},beats:[]}; timeline/rewrite: {story:unchanged,beats:[{start_second,end_second,visual,action,camera,dialogue,sound,prompt,character_ids,scene_id,continuity}]}','required_seconds':brief['duration_seconds']}
                if kind in ('expand','timeline','rewrite'):
                    payload['physics_guidance']=physics_guidance(brief,'video',req.get('instruction',''),doc)
                    with store.tx():
                        current=store.get('run',run_id)
                        # Request equality is the video's idempotency contract.
                        current['physics_guidance_snapshot']=payload['physics_guidance']
                        store.put('run',current)
                for repair in range(2):
                    try:
                        generated=await complete(store,run,settings,req.get('approval_id'),payload)
                        if kind=='chat':
                            candidate=None;reply=generated.get('reply') if isinstance(generated,dict) else None
                            if not isinstance(reply,str) or not reply.strip():raise DomainError('MODEL_OUTPUT_INVALID','聊天回复缺少 reply 字符串',502)
                        else:candidate=normalize_candidate(generated,kind,doc,brief,req,mode)
                        break
                    except (DomainError,ValueError,KeyError,TypeError) as exc:
                        retryable_output=not isinstance(exc,DomainError) or exc.code in ('MODEL_OUTPUT_INVALID','LOCKED_STORY_CHANGED','RANGE_CHANGED','LOCKED_FIELD_CHANGED')
                        if repair or not retryable_output:raise
                        payload['repair_instruction']='前一输出结构校验失败，请严格按原 Schema 与边界修复。只输出完整 JSON。'
                        payload['validation_error']=exc.message if isinstance(exc,DomainError) else 'Schema validation failed'
                        with store.tx():
                            r=store.get('run',run_id);r['steps'].append({'step':'repair_structure','status':'running','at':now(),'repair_number':1});store.put('run',r)
            with store.tx():
                current=store.get('run',run_id)
                if current['status']=='cancelled':return
                current['status']='validating';store.put('run',current)
            if candidate is not None:
                candidate=normalize_candidate(candidate,kind,doc,brief,req,mode)
                checks=check_document(candidate,brief,bool(candidate['beats']));result=checks
            else:result={'reply':reply}
        with store.tx():
            current=store.get('run',run_id)
            if current['status']=='cancelled':return
            if not store.get('context',run['context_id'])['valid']:raise DomainError('CONTEXT_INVALIDATED','上下文已失效',409)
            proposal_id=None
            if candidate is not None:
                proposal_id=uid();old=revision['document']
                changed=[b['start_second'] for i,b in enumerate(candidate['beats']) if i>=len(old.get('beats',[])) or b!=old['beats'][i]]
                diff = {'story_changed':candidate.get('story')!=old.get('story'),'changed_seconds':changed}
                if kind == 'prompt_polish':
                    diff['polished_shot_id'] = req['shot_id']
                store.put('proposal',{'id':proposal_id,'project_id':p['id'],'base_revision':run['base_revision'],'kind':kind,'status':'pending','document':candidate,'diff':diff,'issues':result['issues'],'created_at':now(),'run_id':run_id})
            if outcome is not None:result=memory_commit(store,p,run,outcome)
            if run.get('conversation_id'):
                content=reply or ('已生成修改候选，请查看差异后应用。' if proposal_id else '检查完成。')
                store.put('message',{'id':uid(),'project_id':p['id'],'conversation_id':run['conversation_id'],'role':'assistant','content':content,'references':[],'created_at':now(),'run_id':run_id})
            for step in current['steps']:
                if step['step']=='repair_structure' and step['status']=='running':step['status']='succeeded'
            current.update(status='succeeded',proposal_id=proposal_id,result=result,elapsed_seconds=round(time.monotonic()-began,3),updated_at=now());current['steps'].append({'step':'validate_and_save','status':'succeeded','at':now()});store.put('run',current)
    except asyncio.CancelledError:raise
    except Exception as exc:
        with store.tx():
            run=store.get('run',run_id,False)
            if run and run['status']!='cancelled':
                error=exc if isinstance(exc,DomainError) else DomainError('OUTPUT_VALIDATION_FAILED','输出校验失败，未覆盖正式版本',422)
                for step in run['steps']:
                    if step['step']=='repair_structure' and step['status']=='running':step['status']='failed'
                run.update(status='failed',error={'code':error.code,'message':error.message,'retryable':error.retryable},elapsed_seconds=round(time.monotonic()-began,3),updated_at=now());store.put('run',run)

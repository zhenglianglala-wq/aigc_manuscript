"""Immutable, content-addressed source versions and reference-only contexts.

Offsets use Python Unicode character indexes (the context budget unit). Public
Store reads reconstruct the exact selected bytes as text without mutating sources.
"""
from copy import deepcopy
import hashlib,json
from backend.store import DomainError,dumps


def intern(store,text):
    key=hashlib.sha256(text.encode('utf-8')).hexdigest()
    if not store.get('content',key,False):store.put('content',{'id':key,'text':text})
    return key


def read_text(store,key):
    blob=store.get('content',key,False)
    if not blob or not isinstance(blob.get('text'),str):raise DomainError('CONTENT_MISSING','来源正文版本缺失，请恢复完整备份',409)
    text=blob['text']
    if hashlib.sha256(text.encode('utf-8')).hexdigest()!=key:raise DomainError('CONTENT_INVALID','来源正文版本校验失败，请检查备份',409)
    return text


def read_slice(store,ref):
    text=read_text(store,ref['content_ref']);start=ref['start'];end=ref['end']
    if type(start) is not int or type(end) is not int or not 0<=start<=end<=len(text):raise DomainError('CONTENT_INVALID','来源截取范围无效',409)
    return text[start:end]


def reference(store,text,kind=None,identifier=None,version=None):
    # Prefer the complete source version to storing the selected prefix again.
    source=store.get(kind,identifier,False) if kind and identifier else None
    original=source.get('content','') if source else ''
    if source and (version is None or source.get('version')==version) and original.startswith(text):
        full=original
    else:full=text  # Legacy snapshots can contain an older, already replaced source.
    return {'content_ref':intern(store,full),'start':0,'end':len(text)}


def encode_entity(store,kind,value):
    if kind not in ('message','memory','context','run'):return value
    item=deepcopy(value)
    if kind in ('message','memory'):
        text=item.pop('content','')
        if text:item['content_ref']=intern(store,text)
        else:item.pop('content_ref',None);item['content']=''
        return item
    if kind=='run':
        refs=[]
        # Requests are immutable inputs too: chat content/instruction/message_body
        # share the same immutable source version instead of three text copies.
        def walk(obj,path):
            if isinstance(obj,dict):
                for key,text in list(obj.items()):
                    if key in ('content','instruction','direct_prompt','submission_prompt_text') and isinstance(text,str) and text:
                        refs.append({'path':path+[key],**reference(store,text)});obj[key]=''
                    elif isinstance(text,(dict,list)):walk(text,path+[key])
            elif isinstance(obj,list):
                for index,child in enumerate(obj):walk(child,path+[index])
        walk(item.get('request',{}),['request'])
        item.pop('request_refs',None)
        if refs:item['request_refs']=refs
        return item
    refs={'messages':[],'memories':[],'summary':None,'style':None}
    if (item.get('valid', True) or item.get('source_revised')) and not item.get('archived'):
        for message in item.get('messages',[]):
            entry={k:v for k,v in message.items() if k!='content'}
            entry.update(reference(store,message.get('content',''),'message',message.get('id')))
            refs['messages'].append(entry)
        for memory in item.get('memories',[]):
            entry={k:v for k,v in memory.items() if k not in ('content','previous')}
            entry.update(reference(store,memory.get('content',''),'memory',memory.get('id'),memory.get('version')))
            if memory.get('previous'):
                entry['previous_ref']=reference(store,memory['previous'],'memory',memory.get('previous_id'))
            refs['memories'].append(entry)
        summary=item.get('summary',{}).get('text','')
        fragments=item.get('summary',{}).get('fragment_refs')
        if fragments is not None:refs['summary_fragments']=fragments
        elif summary:refs['summary']=reference(store,summary)
        style=item.get('style_references_snapshot')
        if style:refs['style']=reference(store,dumps(style))
    item['messages']=[];item['memories']=[]
    item['summary']={**item.get('summary',{}),'text':''}
    item['summary'].pop('fragment_refs',None)
    item.pop('style_references_snapshot',None)
    item['source_refs']=refs;item['content_storage_version']=1
    return item


def decode_entity(store,kind,value):
    if kind not in ('message','memory','context','run'):return value
    item=deepcopy(value)
    if kind in ('message','memory'):
        key=item.pop('content_ref',None)
        if key:item['content']=read_text(store,key)
        return item
    if kind=='run':
        for ref in item.pop('request_refs',[]):
            obj=item
            for part in ref['path'][:-1]:obj=obj[part]
            obj[ref['path'][-1]]=read_slice(store,ref)
        return item
    refs=item.get('source_refs')
    if refs is None:return item  # Startup migration reads legacy records first.
    item['messages']=[{**{k:v for k,v in ref.items() if k not in ('content_ref','start','end')},'content':read_slice(store,ref)} for ref in refs.get('messages',[])]
    item['memories']=[]
    for ref in refs.get('memories',[]):
        entry={k:v for k,v in ref.items() if k not in ('content_ref','start','end','previous_ref')}
        entry['content']=read_slice(store,ref)
        if ref.get('previous_ref'):entry['previous']=read_slice(store,ref['previous_ref'])
        item['memories'].append(entry)
    if refs.get('summary'):item['summary']['text']=read_slice(store,refs['summary'])
    if 'summary_fragments' in refs:
        item['summary']['text']='\n'.join(ref.get('prefix','')+read_slice(store,ref) for ref in refs['summary_fragments'])
        item['summary']['fragment_refs']=deepcopy(refs['summary_fragments'])
    if refs.get('style'):item['style_references_snapshot']=json.loads(read_slice(store,refs['style']))
    return item


def collect_content(store):
    """Mark/sweep inside a caller-owned transaction; no dangling refs at commit."""
    used=set()
    def visit(obj):
        if isinstance(obj,dict):
            if obj.get('content_ref'):used.add(obj['content_ref'])
            for value in obj.values():visit(value)
        elif isinstance(obj,list):
            for value in obj:visit(value)
    for row in store.conn.execute("SELECT value FROM entities WHERE kind!='content'"):
        visit(json.loads(row[0]))
    deleted=0
    for row in store.conn.execute("SELECT id FROM entities WHERE kind='content'").fetchall():
        if row[0] not in used:store.delete('content',row[0]);deleted+=1
    return deleted


def migrate_content(store):
    """Idempotent transactional upgrade of legacy inline records."""
    for kind in ('message','memory','context','run'):
        for row in store.conn.execute('SELECT value FROM entities WHERE kind=?',(kind,)).fetchall():
            raw=json.loads(row[0])
            if kind in ('message','memory') and raw.get('content_ref'):continue
            if kind=='context' and raw.get('content_storage_version')==1:continue
            if kind=='run' and raw.get('request_refs'):continue
            store.put(kind,decode_entity(store,kind,raw))

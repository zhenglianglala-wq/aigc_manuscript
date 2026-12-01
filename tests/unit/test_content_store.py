import json
from backend.store import Store


def test_context_references_original_once_and_reconstructs_exact_slices(tmp_path):
    s=Store(tmp_path)
    text='去重正文不能复印'*1000
    with s.tx():
        s.put('message',{'id':'m','project_id':'p','content':text,'role':'user'})
        s.put('memory',{'id':'mem','project_id':'p','content':'始终使用蓝色','version':3})
        for n in range(10):
            s.put('context',{'id':str(n),'project_id':'p','messages':[{'id':'m','role':'user','content':text[:4000]}],'memories':[{'id':'mem','version':3,'content':'始终使用蓝色','memory_type':'core'}],'message_ids':['m'],'memory_ids':['mem'],'summary':{'text':'','source_message_ids':[],'method':'extractive'},'valid':True})
    raw=[json.loads(row[0]) for row in s.conn.execute("SELECT value FROM entities WHERE kind='context'")]
    assert all('去重正文' not in json.dumps(c,ensure_ascii=False) for c in raw)
    assert all(c['source_refs']['messages'][0]['end']==4000 for c in raw)
    assert s.get('context','0')['messages'][0]['content']==text[:4000]
    assert s.get('context','0')['memories'][0]['content']=='始终使用蓝色'
    assert len(s.list('content'))==2
    s.conn.close()


def test_immutable_version_reconstruction_and_gc(tmp_path):
    from backend.content_store import collect_content
    s=Store(tmp_path)
    with s.tx():
        s.put('memory',{'id':'m','content':'旧版本蓝色','version':1})
        s.put('context',{'id':'c','messages':[],'memories':[{'id':'m','version':1,'content':'旧版本蓝色'}],'summary':{'text':''},'valid':True})
        s.put('memory',{'id':'m','content':'新版本红色','version':2})
        collect_content(s)
    assert s.get('context','c')['memories'][0]['content']=='旧版本蓝色'
    assert len(s.list('content'))==2
    with s.tx():
        c=s.get('context','c');c.update(valid=False,messages=[],memories=[],summary={'text':''});s.put('context',c)
        collect_content(s)
    assert len(s.list('content'))==1
    assert s.get('memory','m')['content']=='新版本红色'
    s.conn.close()


def test_restart_migrates_legacy_inline_sources_without_schema_change(tmp_path):
    s=Store(tmp_path)
    with s.tx():
        source={'id':'m','role':'user','content':'历史原文','project_id':'p'}
        context={'id':'c','project_id':'p','message_ids':['m'],'memory_ids':[],'messages':[{'id':'m','role':'user','content':'历史原文'[:3]}],'memories':[],'summary':{'text':''},'valid':True}
        s.conn.execute('PRAGMA user_version=1')
        for kind,item in [('message',source),('context',context)]:
            s.conn.execute('INSERT INTO entities(kind,id,project_id,value) VALUES(?,?,?,?)',(kind,item['id'],'p',json.dumps(item,ensure_ascii=False)))
    s.conn.close();s=Store(tmp_path)
    assert s.get('context','c')['messages'][0]['content']=='历史原'
    raw=s.conn.execute("SELECT value FROM entities WHERE kind='context' AND id='c'").fetchone()[0]
    assert '历史原' not in raw
    assert s.conn.execute('PRAGMA user_version').fetchone()[0]==2
    s.conn.close()


def test_nearly_full_legacy_migration_has_bounded_scratch_space(tmp_path):
    import sqlite3
    from backend.store import dumps
    db=sqlite3.connect(tmp_path/'studio.sqlite3')
    db.execute('CREATE TABLE entities(kind TEXT,id TEXT,project_id TEXT,value TEXT,PRIMARY KEY(kind,id))')
    db.execute('PRAGMA user_version=1')
    text='x'*60000
    for kind,item in [('profile',{'id':'owner'}),('message',{'id':'m','role':'user','content':text}),('context',{'id':'c','messages':[{'id':'m','role':'user','content':text}],'memories':[],'summary':{'text':''},'valid':True})]:
        db.execute('INSERT INTO entities VALUES(?,?,?,?)',(kind,item['id'],None,dumps(item)))
    db.commit();size=db.execute('PRAGMA page_count').fetchone()[0]*4096;db.close()
    s=Store(tmp_path,max_database_bytes=size+8192)
    assert s.get('context','c')['messages'][0]['content']==text
    assert s.db_path.stat().st_size<=size+8192
    assert s.conn.execute('PRAGMA user_version').fetchone()[0]==2
    s.conn.close()

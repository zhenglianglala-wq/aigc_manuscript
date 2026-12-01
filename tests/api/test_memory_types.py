"""Memory taxonomy, capacity buckets, and tiered injection (docs/memory-design.md)."""
from test_workflows import project, run

def make_memory(client,scope='user',p=None,memory_type='preference',content='测试记忆',**fields):
    body={'scope':scope,'content':content,'memory_type':memory_type,**fields}
    if scope=='project':
        assert p is not None
        body['project_id']=p['id']
    res=client.post('/api/memories',json=body)
    assert res.status_code==201,res.text
    return res.json()

def confirm(client,m):
    res=client.post(f"/api/memories/{m['id']}/confirm",json={'expected_version':m['version']})
    assert res.status_code==200,res.text
    return res.json()

def test_memory_type_roundtrip_and_default(client):
    p=project(client)
    neg=make_memory(client,memory_type='negative',content='不出现血腥画面',keywords=['血腥','闪回'])
    assert neg['memory_type']=='negative' and neg['keywords']==['血腥','闪回']
    dft=make_memory(client,content='没写类型')
    assert dft['memory_type']=='preference' and dft['keywords']==[]
    proj=make_memory(client,scope='project',p=p,memory_type='episode',content='邮差项目用了冷色调',keywords=['邮差'])
    assert proj['scope']=='project'
    res=client.patch(f"/api/memories/{neg['id']}",json={'expected_version':neg['version'],'memory_type':'episode','keywords':['夜戏']})
    assert res.status_code==200,res.text
    assert res.json()['memory_type']=='episode' and res.json()['keywords']==['夜戏']
    assert res.json()['status']=='candidate'
    assert client.patch(f"/api/memories/{neg['id']}",json={'expected_version':neg['version'],'content':'过期版本'}).status_code==409
    assert client.post('/api/memories',json={'scope':'user','content':'x','keywords':['','ok']}).status_code==422
    assert client.post('/api/memories',json={'scope':'user','content':'x','memory_type':'unknown'}).status_code==422

def test_capacity_limits_per_type_and_bucket(client):
    p=project(client)
    for i in range(20):
        make_memory(client,memory_type='core',content=f'核心事实{i}')
    full=client.post('/api/memories',json={'scope':'user','content':'第21条核心','memory_type':'core'})
    assert full.status_code==409 and '上限' in full.json()['error']['message']
    make_memory(client,memory_type='negative',content='其他类型不受挤占')
    make_memory(client,scope='project',p=p,memory_type='core',content='项目桶独立计数')
    for i in range(99):
        make_memory(client,memory_type='episode',content=f'事件{i}')
    make_memory(client,memory_type='episode',content='事件第100条')
    assert client.post('/api/memories',json={'scope':'user','content':'事件第101条','memory_type':'episode'}).status_code==409

def test_injection_order_episode_filter_and_redlines(client):
    p=project(client,description="雨夜邮差穿过城市送信")
    core=confirm(client,make_memory(client,memory_type='core',content='核心：主攻竖屏悬疑短片'))
    pref=confirm(client,make_memory(client,memory_type='preference',content='偏好：自然光效'))
    neg=confirm(client,make_memory(client,memory_type='negative',content='回避：不用闪回手法'))
    hit=confirm(client,make_memory(client,memory_type='episode',content='事件：邮差项目冷色调获好评',keywords=['邮差']))
    miss=confirm(client,make_memory(client,memory_type='episode',content='事件：太空题材复盘',keywords=['太空']))
    nokw=confirm(client,make_memory(client,memory_type='episode',content='事件：上次配音风格偏冷'))
    make_memory(client,memory_type='core',content='候选：尚未确认不得注入')
    off=confirm(client,make_memory(client,memory_type='preference',content='停用：过时偏好'))
    res=client.patch(f"/api/memories/{off['id']}",json={'expected_version':off['version'],'status':'inactive'})
    assert res.status_code==200,res.text
    r=run(client,p)
    ctx=client.get(f"/api/runs/{r['id']}/context").json()
    contents=[m['content'] for m in ctx['memories']]
    assert contents==['核心：主攻竖屏悬疑短片','偏好：自然光效','回避：不用闪回手法','事件：邮差项目冷色调获好评','事件：上次配音风格偏冷']
    assert {m['memory_type'] for m in ctx['memories']} <= {'core','preference','negative','episode'}
    joined=str(ctx['memories'])
    assert '尚未确认' not in joined and '过时偏好' not in joined
    assert ctx['memory_ids']==[m['id'] for m in ctx['memories']]
    assert core['id']==ctx['memory_ids'][0]

def test_budget_sacrifices_episodes_before_core(client):
    p=project(client)
    big='长'*1900  # 1901 chars, within the 2000-char content limit
    c1=confirm(client,make_memory(client,memory_type='core',content='一'+big))
    c2=confirm(client,make_memory(client,memory_type='core',content='二'+big))
    c3=confirm(client,make_memory(client,memory_type='core',content='三'+big))
    c4=confirm(client,make_memory(client,memory_type='core',content='四'+big))
    pref=confirm(client,make_memory(client,memory_type='preference',content='偏好：紧凑节奏'))
    r=run(client,p)
    ctx=client.get(f"/api/runs/{r['id']}/context").json()
    ids=[m['id'] for m in ctx['memories']]
    assert c1['id'] in ids and c2['id'] in ids and c3['id'] in ids and pref['id'] in ids
    assert c4['id'] not in ids

def test_episode_limit_five(client):
    p=project(client,description="雨夜邮差穿过城市送信")
    for i in range(6):
        confirm(client,make_memory(client,memory_type='episode',content=f'事件{i}',keywords=['邮差']))
    r=run(client,p)
    ctx=client.get(f"/api/runs/{r['id']}/context").json()
    eps=[m for m in ctx['memories'] if m['memory_type']=='episode']
    assert len(eps)==5 and eps[0]['content']=='事件1' and eps[-1]['content']=='事件5'

"""AI extraction runs: candidates only, provenance recorded, nothing injected pre-confirm."""
import json
from uuid import uuid4
import httpx
from tools import model as model_mod
from test_workflows import project, run, conversation, chat

def test_real_mode_extract_gated_by_approval_and_parses_output(client,monkeypatch):
    p=project(client)
    c=conversation(client,p)
    chat(client,c,content='保持平稳运镜')
    assert client.patch('/api/settings/model',json={'mode':'openai-compatible','base_url':'http://127.0.0.1:9','model':'simulated','max_output_tokens':512}).status_code==200
    captured=[]
    original=httpx.AsyncClient
    def handler(req):
        captured.append(json.loads(req.read()))
        return httpx.Response(200,json={'choices':[{'message':{'content':'{"candidates":[{"memory_type":"preference","content":"保持平稳运镜","keywords":[],"source_indexes":[0]}]}'}}],'usage':{'prompt_tokens':10,'completion_tokens':5}})
    monkeypatch.setattr(model_mod.httpx,'AsyncClient',lambda **kw: original(transport=httpx.MockTransport(handler),**kw))
    monkeypatch.setenv('LLM_API_KEY','test-placeholder-never-a-real-secret')
    monkeypatch.setenv('PAID_CALLS_ENABLED','true')
    denied=client.post(f"/api/projects/{p['id']}/runs",json={'kind':'memory_extract','base_revision':p['current_revision'],'idempotency_key':str(uuid4())})
    assert denied.status_code==403 and denied.json()['error']['code']=='APPROVAL_REQUIRED' and not captured
    ap=client.post('/api/approvals',json={'project_id':p['id'],'max_calls':1,'accept_unknown_cost':True})
    assert ap.status_code==201,ap.text
    r=run(client,p,'memory_extract',approval_id=ap.json()['id'])
    assert r['status']=='succeeded',r
    assert len(captured)==1
    system=captured[0]['messages'][0]['content']
    assert '记忆提炼员' in system and '没有记录' in system
    scan_payload=json.loads(captured[0]['messages'][1]['content'])
    contents=[m['content'] for m in scan_payload['scan_messages']]
    assert '保持平稳运镜' in contents and {m['role'] for m in scan_payload['scan_messages']}=={'user','assistant'}
    created=r['result']['created']
    assert len(created)==1 and created[0]['content']=='保持平稳运镜'
    mems=client.get(f"/api/memories?project_id={p['id']}").json()
    assert mems[0]['status']=='candidate' and mems[0]['source_message_ids']

def test_extract_creates_candidates_with_provenance(client):
    p=project(client)
    c=conversation(client,p,context_policy='project_memory')
    chat(client,c,content='我不想用快速晃动镜头，保持平稳运镜')
    chat(client,c,content='主角全程穿米色风衣')
    assert client.get(f"/api/memories?project_id={p['id']}").json()==[]
    r=run(client,p,'memory_extract',scope='project')
    assert r['status']=='succeeded',r
    result=r['result']
    assert result['scanned']>=2 and len(result['created'])==2 and result['skipped']==[]
    mems={m['id']:m for m in client.get(f"/api/memories?project_id={p['id']}").json()}
    for created in result['created']:
        m=mems[created['id']]
        assert m['status']=='candidate' and m['memory_type']=='preference'
        assert m['source_message_ids'],'提炼候选必须记录来源消息'
    # Candidates never inject before confirm.
    e=run(client,p,'expand')
    ctx=client.get(f"/api/runs/{e['id']}/context").json()
    assert ctx['memories']==[]

def test_extract_skips_duplicates_and_capacity_without_failing(client):
    p=project(client)
    c=conversation(client,p)
    chat(client,c,content='我不想用快速晃动镜头，保持平稳运镜')
    chat(client,c,content='片尾要有明确收束动作')
    client.post('/api/memories',json={'scope':'project','project_id':p['id'],'content':'我不想用快速晃动镜头，保持平稳运镜'})
    for i in range(19):
        res=client.post('/api/memories',json={'scope':'project','project_id':p['id'],'content':f'偏好{i}','memory_type':'preference'})
        assert res.status_code==201,res.text
    r=run(client,p,'memory_extract',scope='project')
    assert r['status']=='succeeded',r
    assert r['result']['created']==[]
    reasons={s['reason'] for s in r['result']['skipped']}
    assert reasons=={'duplicate','capacity'}

def test_extract_idempotency_and_user_scope(client):
    p=project(client)
    c=conversation(client,p)
    chat(client,c,content='每一秒都要有具体动作')
    body={'kind':'memory_extract','base_revision':p['current_revision'],'idempotency_key':'extract-key-1','scope':'user'}
    first=client.post(f"/api/projects/{p['id']}/runs",json=body)
    assert first.status_code==202
    second=client.post(f"/api/projects/{p['id']}/runs",json=dict(body))
    assert second.status_code==202 and second.json()['id']==first.json()['id']
    r=terminal_run(client,first.json()['id'])
    assert r['status']=='succeeded'
    mems=client.get('/api/memories').json()
    assert [m for m in mems if m['scope']=='user' and m['status']=='candidate']

def terminal_run(client,run_id):
    import time
    deadline=time.monotonic()+5
    while True:
        r=client.get(f"/api/runs/{run_id}").json()
        if r['status'] in ('succeeded','failed','cancelled','interrupted'):return r
        assert time.monotonic()<deadline,r
        time.sleep(.01)

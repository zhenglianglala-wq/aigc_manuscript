"""Actual text protocol serialization with a socket-free mock transport."""
import asyncio,json
import httpx
from tests.unit.test_model_gate import prepared
from tools import model


def test_visual_input_uses_approved_multimodal_messages(tmp_path,monkeypatch):
    captured=[]
    def handler(request):
        captured.append(json.loads(request.read()))
        return httpx.Response(200,json={'choices':[{'message':{'content':'{"style":"可见画风"}'}}],'usage':{'prompt_tokens':10,'completion_tokens':5}})
    store,run,settings=prepared(tmp_path,monkeypatch,handler)
    url='data:image/jpeg;base64,bW9jay1pbWFnZQ=='
    result=asyncio.run(model.complete(store,run,settings,'approval',{'task':'reference_analysis'},image_urls=[url]))
    assert result['style']=='可见画风'
    content=captured[0]['messages'][1]['content']
    assert content[0]['type']=='text' and content[1]=={'type':'image_url','image_url':{'url':url,'detail':'low'}}
    assert store.get('approval','approval')['calls_used']==1
    assert 'base64' not in json.dumps(store.list('run'))
    store.close() if hasattr(store,'close') else store.conn.close()

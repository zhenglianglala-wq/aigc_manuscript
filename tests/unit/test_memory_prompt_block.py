"""Memory block rendering and system-prompt injection; simulated HTTP only."""
import asyncio
import json
from datetime import datetime, timedelta, timezone
import httpx
from backend.store import Store
from context.assembly import render_memory_block
from tools import model

def test_render_memory_block_labels_and_abstain():
    block = render_memory_block([
        {'content': '主攻竖屏悬疑', 'memory_type': 'core'},
        {'content': '不用闪回手法', 'memory_type': 'negative'},
        {'content': '未分类条目'},
    ])
    assert '没有记录' in block
    assert '核心事实：主攻竖屏悬疑' in block
    assert '回避项：不用闪回手法' in block
    assert '创作偏好：未分类条目' in block
    assert '以记忆为准' in block

def test_render_memory_block_guard_without_memories():
    guard = render_memory_block([])
    assert '暂无已确认记忆' in guard and '没有记录' in guard
    assert render_memory_block([], has_context=False) == ''

def prepared(tmp_path, monkeypatch, handler):
    monkeypatch.setenv("LLM_API_KEY", "test-placeholder-never-a-real-secret")
    monkeypatch.setenv("PAID_CALLS_ENABLED", "true")
    original = httpx.AsyncClient
    monkeypatch.setattr(model.httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(handler), **kw))
    store = Store(tmp_path)
    r = {"id": "run", "project_id": "p", "kind": "chat", "status": "running", "steps": [], "usage": {"input_tokens": None, "output_tokens": None, "cost": None, "cost_status": "unknown"}}
    a = {"id": "approval", "project_id": "p", "status": "active", "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(), "calls_used": 0, "max_calls": 5, "accept_unknown_cost": True, "budget": None, "spent": 0}
    with store.tx():
        store.put("run", r)
        store.put("approval", a)
    settings = {"model": "simulated", "base_url": "https://invalid.example", "max_output_tokens": 100, "temperature": .7, "input_price_per_million": None, "output_price_per_million": None, "price_date": None}
    return store, r, settings

def test_complete_injects_block_only_with_context(tmp_path, monkeypatch):
    captured = []
    def handler(req):
        captured.append(json.loads(req.read()))
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"reply":"ok"}'}}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}})
    store, r, settings = prepared(tmp_path, monkeypatch, handler)
    payload = {"task": "chat", "context": {"memories": [{"id": "m1", "content": "主攻竖屏悬疑", "version": 1, "memory_type": "core"}]}}
    assert asyncio.run(model.complete(store, r, settings, "approval", payload))["reply"] == "ok"
    system = captured[0]["messages"][0]["content"]
    assert "主攻竖屏悬疑" in system and "核心事实" in system
    assert "没有记录" in system and "以记忆为准" in system
    captured.clear()
    # Photo payloads carry no context: no memory block, no guard line.
    assert asyncio.run(model.complete(store, r, settings, "approval", {"task": "photo_prompt"}))["reply"] == "ok"
    system = captured[0]["messages"][0]["content"]
    assert "没有记录" not in system and "【用户记忆" not in system
    captured.clear()
    # Creation tasks with zero confirmed memories still carry the abstain guard.
    assert asyncio.run(model.complete(store, r, settings, "approval", {"task": "chat", "context": {"memories": []}}))["reply"] == "ok"
    assert "暂无已确认记忆" in captured[0]["messages"][0]["content"]
    store.conn.close()

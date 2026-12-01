"""Independent audit reproductions; failures record unsatisfied user contracts.

Run: .venv/bin/python -m pytest tests/api/test_audit_backend_state.py -q
All inputs are synthetic and the shared client fixture uses temporary SQLite.
"""
import asyncio
import json
import threading
from uuid import uuid4

from test_workflows import chat, conversation, project, run, terminal


def memory(client, content, memory_type="core", **fields):
    response = client.post("/api/memories", json={
        "scope": "user", "content": content, "memory_type": memory_type,
        "keywords": ["画幅"], **fields,
    })
    assert response.status_code == 201, response.text
    return response.json()


def confirm(client, item):
    response = client.post(f"/api/memories/{item['id']}/confirm", json={
        "expected_version": item["version"],
    })
    assert response.status_code == 200, response.text
    return response.json()


def replacement_pair(client):
    old = confirm(client, memory(client, "原先使用竖屏构图"))
    new = confirm(client, memory(client, "现在使用横屏构图"))
    proposal = next(item for item in client.get("/api/memories/evolutions").json()
                    if item["memory_id"] == old["id"] and item["superseded_by"] == new["id"])
    return old, new, proposal


def test_audit_deleting_superseded_memory_invalidates_context_copy(client):
    """Deleted content must disappear from previous fields in audit snapshots."""
    p = project(client)
    old, new, proposal = replacement_pair(client)
    assert client.post(f"/api/memories/evolutions/{proposal['id']}/apply").status_code == 200
    generated = run(client, p, "expand")
    context_url = f"/api/runs/{generated['id']}/context"
    before = client.get(context_url).json()
    assert next(m for m in before["memories"] if m["id"] == new["id"])["previous"] == old["content"]

    assert client.delete(f"/api/memories/{old['id']}").status_code == 200
    after = client.get(context_url).json()
    assert not after["valid"] and old["content"] not in json.dumps(after, ensure_ascii=False), (
        "Deletion left old plaintext in a valid context snapshot", after["valid"], after["memories"])


def test_audit_stale_evolution_cannot_inject_unconfirmed_edited_memory(client):
    """A pending proposal must not promote subsequently edited candidate text."""
    p = project(client)
    old, new, proposal = replacement_pair(client)
    secret = "未经确认的新内容不允许进入模型上下文"
    edited = client.patch(f"/api/memories/{old['id']}", json={
        "expected_version": old["version"], "content": secret,
    })
    assert edited.status_code == 200 and edited.json()["status"] == "candidate"
    applied = client.post(f"/api/memories/evolutions/{proposal['id']}/apply")
    generated = run(client, p, "expand")
    context = client.get(f"/api/runs/{generated['id']}/context").json()
    assert applied.status_code == 409 and secret not in json.dumps(context, ensure_ascii=False), (
        "Stale proposal accepted edited candidate and injected its unconfirmed content",
        applied.status_code, context["memories"])


def test_audit_changing_memory_type_respects_candidate_capacity(client):
    """Editing types cannot bypass the same candidate+confirmed bucket limit."""
    for index in range(20):
        memory(client, f"核心事实 {index}")
    episode = memory(client, "待转为核心的事件", memory_type="episode")
    changed = client.patch(f"/api/memories/{episode['id']}", json={
        "expected_version": episode["version"], "memory_type": "core",
    })
    items = client.get("/api/memories").json()
    occupied = [m for m in items if m["memory_type"] == "core" and m["status"] in ("candidate", "confirmed")]
    assert changed.status_code == 409 and len(occupied) == 20, (
        "Changing memory type overfilled a full core bucket", changed.status_code, len(occupied))


def test_audit_deleting_message_during_extraction_cannot_restore_text(client, monkeypatch):
    """Pause the fixture after reading sources, delete them, then allow commit."""
    from workflows import runner
    p = project(client)
    c = conversation(client, p)
    text = "画面始终保持平稳运镜，不要快速摇晃"
    chat(client, c, content=text)
    source = next(m for m in client.get(f"/api/conversations/{c['id']}/messages").json()
                  if m["role"] == "user")
    scanned = threading.Event()
    resume = threading.Event()
    original = runner.memory_generate

    async def paused(*args, **kwargs):
        output = await original(*args, **kwargs)
        scanned.set()
        for _ in range(500):
            if resume.is_set():
                return output
            await asyncio.sleep(.01)
        raise AssertionError("audit extraction pause exceeded 5 seconds")

    monkeypatch.setattr(runner, "memory_generate", paused)
    response = client.post(f"/api/projects/{p['id']}/runs", json={
        "kind": "memory_extract", "base_revision": p["current_revision"],
        "idempotency_key": str(uuid4()), "scope": "user",
    })
    assert response.status_code == 202, response.text
    try:
        assert scanned.wait(3), "fixture did not scan source"
        assert client.delete(f"/api/messages/{source['id']}").status_code == 200
    finally:
        resume.set()
    completed = terminal(client, response.json())
    memories = client.get("/api/memories").json()
    restored = [m for m in memories if source["id"] in m["source_message_ids"]]
    assert not restored and text not in json.dumps(completed, ensure_ascii=False), (
        "An in-flight extraction restored deleted source plaintext", completed["status"],
        [m["content"] for m in restored], completed["result"])


def test_audit_source_deleted_before_scan_does_not_reappear(client):
    """Control: the same source deletion is safe when it precedes scanning."""
    p = project(client)
    c = conversation(client, p)
    chat(client, c, content="始终保持平稳运镜")
    source = next(m for m in client.get(f"/api/conversations/{c['id']}/messages").json()
                  if m["role"] == "user")
    assert client.delete(f"/api/messages/{source['id']}").status_code == 200
    extracted = run(client, p, "memory_extract", scope="user")
    assert extracted["status"] == "succeeded"
    assert extracted["result"]["created"] == []
    assert client.get("/api/memories").json() == []


def test_audit_new_replacement_edited_after_proposal_is_rejected(client):
    """Control: candidate status on the replacement side is already guarded."""
    old, new, proposal = replacement_pair(client)
    edited = client.patch(f"/api/memories/{new['id']}", json={
        "expected_version": new["version"], "content": "改用方形画幅",
    })
    assert edited.status_code == 200 and edited.json()["status"] == "candidate"
    response = client.post(f"/api/memories/evolutions/{proposal['id']}/apply")
    assert response.status_code == 409 and response.json()["error"]["code"] == "EVOLUTION_STALE"
    current = next(m for m in client.get("/api/memories").json() if m["id"] == old["id"])
    assert current["status"] == "confirmed"

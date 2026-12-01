"""Adversarial photo contracts; isolated SQLite and fixture/mocked providers.

These assertions describe the required behavior and intentionally fail while the
audited defects remain. No paid provider is contacted.
"""
import time
from concurrent.futures import ThreadPoolExecutor
import asyncio
import base64
import io
import threading

import httpx
import pytest
from PIL import Image


def _photo(client, **brief):
    response = client.post("/api/photo-projects", json={"brief": {
        "description": "窗边白色陶瓷杯", **brief,
    }})
    assert response.status_code == 201, response.text
    return response.json()


def _prompt(client, photo, key="audit-photo-prompt"):
    response = client.post(f"/api/photo-projects/{photo['id']}/prompt-runs", json={
        "base_revision": photo["current_revision"], "idempotency_key": key,
    })
    assert response.status_code == 202, response.text
    run = response.json()
    deadline = time.monotonic() + 5
    while run["status"] not in {"succeeded", "failed", "cancelled", "interrupted"}:
        assert time.monotonic() < deadline, run
        time.sleep(.01)
        run = client.get(f"/api/runs/{run['id']}").json()
    assert run["status"] == "succeeded", run
    applied = client.post(f"/api/photo-proposals/{run['proposal_id']}/apply", json={
        "base_revision": photo["current_revision"],
    })
    assert applied.status_code == 200, applied.text
    return applied.json()


def test_audit_photo_accepted_constraints_remain_editable(client):
    """A valid save must not create a prompt which the next edit cannot parse."""
    photo = _prompt(client, _photo(client, must_avoid=["水印"]))
    endpoint = f"/api/photo-projects/{photo['id']}/prompt"
    response = client.patch(endpoint, json={
        "base_revision": photo["current_revision"],
        "changes": {"negative_constraints": [f"禁止元素{i}" for i in range(30)]},
    })
    assert response.status_code == 200, response.text
    saved = response.json()
    # Simulate a user editing only the lighting on the saved prompt.
    # TestClient propagates the uncaught ValidationError behind the HTTP 500.
    revised = client.patch(endpoint, json={
        "base_revision": saved["current_revision"],
        "changes": {"lighting": "清晨柔光"},
    })
    assert revised.status_code == 200, revised.text
    assert revised.json()["prompt"]["lighting"] == "清晨柔光"


def test_audit_photo_concurrent_duplicate_image_and_delete_are_atomic(client):
    """Sixteen simultaneous retransmissions create one asset, then delete cleanly."""
    photo = _photo(client)
    endpoint = f"/api/photo-projects/{photo['id']}/image-runs"
    body = {
        "base_revision": photo["current_revision"],
        "idempotency_key": "sixteen-concurrent-deliveries",
        "direct_prompt": "窗边白色陶瓷杯",
        "confirm_direct_prompt": True,
    }
    with ThreadPoolExecutor(max_workers=16) as executor:
        replies = list(executor.map(lambda _: client.post(endpoint, json=body), range(16)))
    assert [r.status_code for r in replies] == [202] * 16
    assert len({r.json()["id"] for r in replies}) == 1
    run = replies[0].json()
    deadline = time.monotonic() + 5
    while run["status"] not in {"succeeded", "failed", "cancelled", "interrupted"}:
        assert time.monotonic() < deadline, run
        time.sleep(.01)
        run = client.get(f"/api/runs/{run['id']}").json()
    assert run["status"] == "succeeded", run
    assets = client.get(f"/api/photo-projects/{photo['id']}/assets").json()
    assert len(assets) == 1
    assert client.get(assets[0]["download_url"]).status_code == 200
    deleted = client.delete(f"/api/photo-projects/{photo['id']}")
    assert deleted.status_code == 200, deleted.text
    assert client.get(assets[0]["download_url"]).status_code == 404
    assert client.get(f"/api/runs/{run['id']}").status_code == 404
    assert client.get("/health").status_code == 200


@pytest.mark.parametrize("action", ["cancel", "delete"])
def test_audit_photo_inflight_cancel_or_delete_allows_next_task(client, monkeypatch, action):
    """Operate while a real local task awaits a simulated provider response.

    A barrier fixes the ordering, so this covers the inflight path rather than
    hoping the 30 ms fixture delay happens to overlap the user's action.
    """
    original_client = httpx.AsyncClient
    started, released, provider_finished = threading.Event(), threading.Event(), threading.Event()
    calls = []
    image_buffer = io.BytesIO()
    Image.new("RGB", (2, 2), (32, 128, 224)).save(image_buffer, format="PNG")
    encoded = base64.b64encode(image_buffer.getvalue()).decode()

    async def handler(request):
        calls.append(request)
        if len(calls) == 1:
            started.set()
            try:
                while not released.is_set():
                    await asyncio.sleep(.005)
            finally:
                provider_finished.set()
        return httpx.Response(200, json={"data": [{"b64_json": encoded}]})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original_client(
        transport=httpx.MockTransport(handler), **kwargs,
    ))
    monkeypatch.setenv("IMAGE_API_KEY", "audit-simulated-key")
    monkeypatch.setenv("PAID_IMAGE_CALLS_ENABLED", "true")
    cfg = client.patch("/api/photo-settings/image", json={
        "mode": "openai-compatible", "base_url": "https://audit.invalid/v1",
        "model": "audit-simulated-image", "response_format": "b64_json",
    })
    assert cfg.status_code == 200, cfg.text

    def start(photo, key):
        approval = client.post("/api/photo-approvals", json={
            "photo_project_id": photo["id"], "purpose": "image",
            "max_calls": 1, "accept_unknown_cost": True,
        })
        assert approval.status_code == 201, approval.text
        response = client.post(f"/api/photo-projects/{photo['id']}/image-runs", json={
            "base_revision": photo["current_revision"], "idempotency_key": key,
            "approval_id": approval.json()["id"], "direct_prompt": "窗边白色陶瓷杯",
            "confirm_direct_prompt": True,
        })
        assert response.status_code == 202, response.text
        return response.json()

    photo = _photo(client)
    first = start(photo, "blocked-provider")
    try:
        assert started.wait(2), "Provider barrier was never reached"
        assert client.get(f"/api/runs/{first['id']}").json()["status"] == "running"
        if action == "cancel":
            response = client.post(f"/api/runs/{first['id']}/cancel", json={})
            assert response.status_code == 200 and response.json()["status"] == "cancelled"
            next_photo = photo
        else:
            response = client.delete(f"/api/photo-projects/{photo['id']}")
            assert response.status_code == 200, response.text
            assert client.get(f"/api/runs/{first['id']}").status_code == 404
            next_photo = _photo(client)
        # A second independent task must finish while the first is still stalled.
        second = start(next_photo, "next-independent-task")
        deadline = time.monotonic() + 5
        while second["status"] not in {"succeeded", "failed", "cancelled", "interrupted"}:
            assert time.monotonic() < deadline, second
            time.sleep(.01)
            second = client.get(f"/api/runs/{second['id']}").json()
        assert second["status"] == "succeeded", second
        released.set()
        assert provider_finished.wait(2), "The first provider coroutine did not release"
        deadline = time.monotonic() + 2
        while client.app.state.tasks:
            assert time.monotonic() < deadline, "Inflight task leaked after provider release"
            time.sleep(.01)
        if action == "cancel":
            assert client.get(f"/api/runs/{first['id']}").json()["status"] == "cancelled"
        else:
            assert client.get(f"/api/photo-projects/{photo['id']}").status_code == 404
            assert client.get(f"/api/runs/{first['id']}").status_code == 404
        assets = client.get(f"/api/photo-projects/{next_photo['id']}/assets").json()
        assert len(assets) == 1 and assets[0]["run_id"] == second["id"]
        assert len(calls) == 2, "Cancellation/deletion must not cause automatic generation retries"
        assert client.get("/health").status_code == 200
    finally:
        released.set()

"""Independent edge retest: temporary SQLite, fixtures and MockTransport only."""
import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from test_photos import approval, done, generated_prompt, image_run, image_transport, new_photo, png_bytes
from test_aliyun_images import URL, aliyun_config, mock_dns


def _idle(client):
    deadline = time.monotonic() + 3
    while client.app.state.tasks:
        assert time.monotonic() < deadline, "background task did not finish"
        time.sleep(.01)


def _direct(client, photo, key, **extra):
    response = image_run(client, photo, idempotency_key=key,
                         direct_prompt="窗边白色陶瓷杯", confirm_direct_prompt=True, **extra)
    assert response.status_code == 202, response.text
    return response.json()


def test_retest_maximum_merged_constraints_survive_second_edit_and_restore(client):
    photo = generated_prompt(client, new_photo(client))
    brief = {**photo["brief"], "must_avoid": [f"简介禁项{i}" for i in range(30)]}
    photo = client.patch(f"/api/photo-projects/{photo['id']}", json={
        "base_revision": photo["current_revision"], "brief": brief,
    }).json()
    photo = generated_prompt(client, photo)
    endpoint = f"/api/photo-projects/{photo['id']}/prompt"
    edited = client.patch(endpoint, json={"base_revision": photo["current_revision"],
        "changes": {"negative_constraints": [f"手动禁项{i}" for i in range(30)]}})
    assert edited.status_code == 200, edited.text
    saved = edited.json()
    assert len(saved["prompt"]["negative_constraints"]) == 60
    rejected = client.patch(endpoint, json={"base_revision": saved["current_revision"],
        "changes": {"negative_constraints": [f"超限{i}" for i in range(31)]}})
    assert rejected.status_code == 422
    assert client.get(f"/api/photo-projects/{photo['id']}").json() == saved
    second = client.patch(endpoint, json={"base_revision": saved["current_revision"],
        "changes": {"lighting": "窗边柔光"}})
    assert second.status_code == 200, second.text
    restored = client.post(f"/api/photo-projects/{photo['id']}/revisions/{saved['current_revision']}/restore",
        json={"base_revision": second.json()["current_revision"]})
    assert restored.status_code == 200, restored.text
    restored = restored.json()
    assert len(restored["prompt"]["negative_constraints"]) == 60
    exported = client.get(f"/api/photo-projects/{photo['id']}/exports").json()
    assert all(term in exported["submission_prompt_text"] for term in restored["prompt"]["negative_constraints"])


def test_retest_editor_full_payload_keeps_merged_constraints_editable(client):
    """Mirror PhotoPromptEditor: every save includes all displayed negative terms."""
    photo = new_photo(client)
    brief = {**photo["brief"], "must_avoid": ["简介禁项"]}
    photo = client.patch(f"/api/photo-projects/{photo['id']}", json={"base_revision": 1, "brief": brief}).json()
    photo = generated_prompt(client, photo)
    endpoint = f"/api/photo-projects/{photo['id']}/prompt"
    response = client.patch(endpoint, json={"base_revision": photo["current_revision"],
        "changes": {"negative_constraints": [f"手动禁项{i}" for i in range(30)]}})
    assert response.status_code == 200, response.text
    photo = response.json()
    assert len(photo["prompt"]["negative_constraints"]) == 31
    fields = ("subject", "environment", "composition", "lighting", "camera", "style", "color", "mood", "details", "negative_constraints")
    changes = {field: photo["prompt"][field] for field in fields}
    changes["lighting"] = "窗边柔光"
    response = client.patch(endpoint, json={"base_revision": photo["current_revision"], "changes": changes})
    assert response.status_code == 200, response.text
    assert response.json()["prompt"]["lighting"] == "窗边柔光"


@pytest.mark.parametrize("action", ["cancel", "delete"])
def test_retest_text_invalid_late_result_does_not_start_repair(client, monkeypatch, action):
    photo = new_photo(client)
    entered, release = threading.Event(), threading.Event()
    calls = []

    async def handler(request):
        calls.append(request)
        entered.set()
        while not release.is_set():
            await asyncio.sleep(.005)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setenv("LLM_API_KEY", "mock-retest-key")
    monkeypatch.setenv("PAID_CALLS_ENABLED", "true")
    assert client.patch("/api/settings/model", json={"mode": "openai-compatible",
        "base_url": "https://retest.invalid/v1", "model": "retest"}).status_code == 200
    ap = client.post("/api/photo-approvals", json={"photo_project_id": photo["id"],
        "purpose": "prompt", "max_calls": 3, "accept_unknown_cost": True}).json()
    run = client.post(f"/api/photo-projects/{photo['id']}/prompt-runs", json={
        "base_revision": 1, "idempotency_key": "late-invalid-text", "approval_id": ap["id"]}).json()
    try:
        assert entered.wait(2)
        if action == "cancel":
            assert client.post(f"/api/runs/{run['id']}/cancel", json={}).json()["status"] == "cancelled"
        else:
            assert client.delete(f"/api/photo-projects/{photo['id']}").status_code == 200
        release.set()
        _idle(client)
        assert len(calls) == 1, "Cancelled/deleted text task issued a repair request"
        if action == "cancel":
            assert client.get(f"/api/runs/{run['id']}").json()["status"] == "cancelled"
            assert client.get(f"/api/photo-projects/{photo['id']}/proposals").json() == []
            assert client.get(f"/api/photo-approvals?photo_project_id={photo['id']}").json()[0]["calls_used"] == 1
        else:
            assert client.get(f"/api/runs/{run['id']}").status_code == 404
        assert client.get("/health").status_code == 200
    finally:
        release.set()


def test_retest_asset_database_failure_removes_file_and_next_run_succeeds(client, monkeypatch):
    photo = new_photo(client)
    store = client.app.state.store
    original = store.put
    fail = True

    def fail_once(kind, value):
        nonlocal fail
        if kind == "photo_asset" and fail:
            fail = False
            raise OSError("simulated database write failure")
        return original(kind, value)

    monkeypatch.setattr(store, "put", fail_once)
    first = done(client, _direct(client, photo, "db-fails"))
    assert first["status"] == "failed" and first["error"]["code"] == "PHOTO_OUTPUT_INVALID"
    assert list((store.path / "photo-assets").glob("*")) == []
    assert client.get(f"/api/photo-projects/{photo['id']}/assets").json() == []
    assert client.get(f"/api/photo-projects/{photo['id']}").json() == photo
    second = done(client, _direct(client, photo, "db-recovers"))
    assert second["status"] == "succeeded", second
    assert len(client.get(f"/api/photo-projects/{photo['id']}/assets").json()) == 1


def test_retest_failed_recovery_new_key_concurrently_reuses_one_download(client, monkeypatch):
    photo = new_photo(client)
    calls = []
    downloads = 0

    async def handler(request):
        nonlocal downloads
        calls.append(request)
        if request.method == "POST":
            return httpx.Response(200, json={"data": [{"url": URL}]})
        downloads += 1
        if downloads <= 2:
            return httpx.Response(503)
        await asyncio.sleep(.05)
        return httpx.Response(200, content=png_bytes(), headers={"Content-Type": "image/png"})

    image_transport(monkeypatch, handler)
    mock_dns(monkeypatch)
    aliyun_config(client)
    ap = approval(client, photo)
    original = done(client, _direct(client, photo, "generation", approval_id=ap["id"]))
    assert original["status"] == "failed"
    endpoint = f"/api/photo-projects/{photo['id']}/runs/{original['id']}/recover-image"
    first = client.post(endpoint, json={"idempotency_key": "first-recovery"})
    failed = done(client, first.json())
    assert failed["status"] == "failed"
    replay = client.post(endpoint, json={"idempotency_key": "first-recovery"})
    assert replay.json()["id"] == failed["id"]
    with ThreadPoolExecutor(max_workers=8) as pool:
        responses = list(pool.map(lambda i: client.post(endpoint, json={"idempotency_key": f"retry-{i}"}), range(8)))
    assert [response.status_code for response in responses] == [202] * 8
    assert len({response.json()["id"] for response in responses}) == 1
    recovered = done(client, responses[0].json())
    assert recovered["status"] == "succeeded", recovered
    assert [request.method for request in calls] == ["POST", "GET", "GET", "GET"]
    assets = client.get(f"/api/photo-projects/{photo['id']}/assets").json()
    assert len(assets) == 1 and assets[0]["run_id"] == original["id"]
    assert assets[0]["recovery_run_id"] == recovered["id"]
    assert client.get(f"/api/photo-approvals?photo_project_id={photo['id']}").json()[0]["calls_used"] == 1
    assert "MOCK_SIGNATURE" not in json.dumps(client.get(f"/api/photo-projects/{photo['id']}/runs").json())


def test_retest_cancel_recovery_discards_late_download_then_new_key_succeeds(client, monkeypatch):
    photo = new_photo(client)
    entered, release = threading.Event(), threading.Event()
    calls = []
    downloads = 0

    async def handler(request):
        nonlocal downloads
        calls.append(request)
        if request.method == "POST":
            return httpx.Response(200, json={"data": [{"url": URL}]})
        downloads += 1
        if downloads == 1:
            return httpx.Response(503)
        if downloads == 2:
            entered.set()
            while not release.is_set():
                await asyncio.sleep(.005)
        return httpx.Response(200, content=png_bytes(), headers={"Content-Type": "image/png"})

    image_transport(monkeypatch, handler)
    mock_dns(monkeypatch)
    aliyun_config(client)
    original = done(client, _direct(client, photo, "generation", approval_id=approval(client, photo)["id"]))
    assert original["status"] == "failed"
    endpoint = f"/api/photo-projects/{photo['id']}/runs/{original['id']}/recover-image"
    recovery = client.post(endpoint, json={"idempotency_key": "cancel-me"}).json()
    try:
        assert entered.wait(2)
        assert client.post(f"/api/runs/{recovery['id']}/cancel", json={}).json()["status"] == "cancelled"
        release.set()
        _idle(client)
        assert client.get(f"/api/photo-projects/{photo['id']}/assets").json() == []
        assert client.get(f"/api/runs/{recovery['id']}").json()["status"] == "cancelled"
        retry = done(client, client.post(endpoint, json={"idempotency_key": "retry-after-cancel"}).json())
        assert retry["status"] == "succeeded", retry
        assert [request.method for request in calls] == ["POST", "GET", "GET", "GET"]
        assert len(client.get(f"/api/photo-projects/{photo['id']}/assets").json()) == 1
    finally:
        release.set()

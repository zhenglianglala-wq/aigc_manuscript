"""The minimum clip supports the same edit / export contract as longer clips."""
import csv
import io

import pytest

from test_workflows import apply, project, run


@pytest.mark.parametrize('profile', ['generic_text_to_video', 'motion_first_image_to_video'])
def test_one_second_clip_covers_timeline_rewrite_and_export(client, profile):
    p = project(client, '手指轻触桌面', duration=1)
    patched = client.patch(f"/api/projects/{p['id']}", json={
        'base_revision': p['current_revision'],
        'brief': {**p['brief'], 'prompt_profile': profile},
    })
    assert patched.status_code == 200, patched.text
    p = apply(client, patched.json(), run(client, patched.json()))
    confirmed = client.post(f"/api/projects/{p['id']}/story/confirm", json={'base_revision': p['current_revision']})
    assert confirmed.status_code == 200, confirmed.text
    p = confirmed.json()
    p = apply(client, p, run(client, p, 'timeline'))
    doc = p['document']
    assert [(b['start_second'], b['end_second']) for b in doc['beats']] == [(0, 1)]
    assert [(s['start_second'], s['end_second'], s['beat_seconds']) for s in doc['shots']] == [(0, 1, [0])]
    p = apply(client, p, run(client, p, 'rewrite', start_second=0, end_second=1, instruction='指尖保持接触桌面'))
    assert '指尖保持接触桌面' in p['document']['beats'][0]['visual']
    from tools.compiler import check_document
    assert check_document(p['document'], p['brief'], require_timeline=True)['valid']
    exported = client.get(f"/api/projects/{p['id']}/exports?format=csv")
    assert exported.status_code == 200
    assert len(list(csv.DictReader(io.StringIO(exported.text)))) == 1
    outside = client.post(f"/api/projects/{p['id']}/runs", json={
        'kind': 'rewrite', 'base_revision': p['current_revision'],
        'idempotency_key': 'outside-single-second', 'start_second': 0, 'end_second': 2,
    })
    assert outside.status_code == 422, outside.text


def test_duration_minimum_is_shared_by_profile_create_and_update(client):
    saved = client.patch('/api/profile', json={'default_duration_seconds': 1})
    assert saved.status_code == 200, saved.text
    assert client.get('/api/profile').json()['default_duration_seconds'] == 1
    p = project(client, duration=4)
    changed = client.patch(f"/api/projects/{p['id']}", json={
        'base_revision': p['current_revision'], 'brief': {**p['brief'], 'duration_seconds': 1},
    })
    assert changed.status_code == 200, changed.text
    assert client.get(f"/api/projects/{p['id']}").json()['brief']['duration_seconds'] == 1
    for invalid in (0, -1, 1.5, 121):
        assert client.patch('/api/profile', json={'default_duration_seconds': invalid}).status_code == 422
        rejected = client.patch(f"/api/projects/{p['id']}", json={
            'base_revision': changed.json()['current_revision'], 'brief': {**p['brief'], 'duration_seconds': invalid},
        })
        assert rejected.status_code == 422, rejected.text

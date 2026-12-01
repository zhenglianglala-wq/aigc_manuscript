"""Merged constraints remain editable without widening manual constraint limits."""
from test_photos import generated_prompt, new_photo


def photo_with_constraints(client, required):
    p = new_photo(client)
    response = client.patch(f"/api/photo-projects/{p['id']}", json={
        'base_revision': p['current_revision'],
        'brief': {**p['brief'], 'must_avoid': required},
    })
    assert response.status_code == 200, response.text
    return generated_prompt(client, response.json())


def test_full_sixty_constraints_round_trip_and_preserve_required_terms(client):
    required = [f'简介禁项{i}' for i in range(30)]
    manual = [f'手动禁项{i}' for i in range(30)]
    p = photo_with_constraints(client, required)
    endpoint = f"/api/photo-projects/{p['id']}/prompt"
    saved = client.patch(endpoint, json={
        'base_revision': p['current_revision'],
        'changes': {'negative_constraints': manual},
    })
    assert saved.status_code == 200, saved.text
    p = saved.json()
    assert len(p['prompt']['negative_constraints']) == 60
    fields = ('subject', 'environment', 'composition', 'lighting', 'camera',
              'style', 'color', 'mood', 'details', 'negative_constraints')
    for lighting in ('清晨柔光', '傍晚柔光'):
        changes = {f: p['prompt'][f] for f in fields}
        changes['lighting'] = lighting
        saved = client.patch(endpoint, json={
            'base_revision': p['current_revision'], 'changes': changes,
        })
        assert saved.status_code == 200, saved.text
        p = saved.json()
        assert p['prompt']['lighting'] == lighting
        assert set(p['prompt']['negative_constraints']) == set(required + manual)
    assert client.get(f"/api/photo-projects/{p['id']}").json() == p


def test_merged_request_still_rejects_thirty_one_extra_terms_atomically(client):
    required = [f'简介禁项{i}' for i in range(29)]
    p = photo_with_constraints(client, required)
    response = client.patch(f"/api/photo-projects/{p['id']}/prompt", json={
        'base_revision': p['current_revision'],
        'changes': {'lighting': '不应写入', 'negative_constraints':
                    required + [f'额外禁项{i}' for i in range(31)]},
    })
    assert response.status_code == 422, response.text
    assert response.json()['error']['code'] == 'INVALID_INPUT'
    assert client.get(f"/api/photo-projects/{p['id']}").json() == p


def test_duplicate_terms_do_not_consume_extra_slots_or_remove_required(client):
    required = ['简介必须保留']
    manual = [f'手动禁项{i}' for i in range(30)]
    p = photo_with_constraints(client, required)
    response = client.patch(f"/api/photo-projects/{p['id']}/prompt", json={
        'base_revision': p['current_revision'],
        'changes': {'negative_constraints': manual + manual},
    })
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved['prompt']['negative_constraints'] == manual + required
    rejected = client.patch(f"/api/photo-projects/{p['id']}/prompt", json={
        'base_revision': saved['current_revision'],
        'changes': {'negative_constraints': ['重复'] * 61},
    })
    assert rejected.status_code == 422
    assert client.get(f"/api/photo-projects/{p['id']}").json() == saved

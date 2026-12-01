"""Optional prices retain unknown cost semantics; no external requests."""


def test_model_prices_can_be_cleared_without_becoming_free(client):
    known = client.patch('/api/settings/model', json={
        'input_price_per_million': 2.5,
        'output_price_per_million': 8,
        'price_date': '2026-10-28',
    })
    assert known.status_code == 200
    cleared = client.patch('/api/settings/model', json={
        'input_price_per_million': None,
        'output_price_per_million': None,
        'price_date': None,
    })
    assert cleared.status_code == 200
    saved = client.get('/api/settings/model').json()
    for key in ('input_price_per_million', 'output_price_per_million', 'price_date'):
        assert saved[key] is None
    project = client.post('/api/projects', json={
        'brief': {'description': '窗边的告别', 'duration_seconds': 5},
    }).json()
    request = {'project_id': project['id'], 'max_calls': 1}
    rejected = client.post('/api/approvals', json=request)
    assert rejected.status_code == 422
    assert rejected.json()['error']['code'] == 'UNKNOWN_COST'
    accepted = client.post('/api/approvals', json={**request, 'accept_unknown_cost': True})
    assert accepted.status_code == 201
    assert accepted.json()['calls_used'] == 0
    assert accepted.json()['model_binding']['input_price_per_million'] is None


def test_one_missing_price_is_unknown_but_explicit_zero_is_preserved(client):
    partial = client.patch('/api/settings/model', json={
        'input_price_per_million': 0, 'output_price_per_million': None,
    })
    assert partial.status_code == 200
    assert partial.json()['input_price_per_million'] == 0
    assert partial.json()['output_price_per_million'] is None
    project = client.post('/api/projects', json={
        'brief': {'description': '电车经过雨夜', 'duration_seconds': 5},
    }).json()
    request = {'project_id': project['id'], 'max_calls': 1, 'budget': 0.01}
    assert client.post('/api/approvals', json=request).status_code == 422
    assert client.patch('/api/settings/model', json={
        'output_price_per_million': 0,
    }).status_code == 200
    accepted = client.post('/api/approvals', json=request)
    assert accepted.status_code == 201
    assert accepted.json()['budget'] == 0.01
    assert client.patch('/api/settings/model', json={
        'input_price_per_million': -1,
    }).status_code == 422

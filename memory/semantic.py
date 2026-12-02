"""Search confirmed episodes using a frozen source set and embedding model."""

import hashlib
import json
import math
import os

from backend.store import DomainError, now
from tools.embeddings import configured, embed_text, model_identity, provider_status, resolve_model


def body_hash(memory):
    return hashlib.sha256(memory.get('content', '').encode()).hexdigest()


def eligible(memory, owner, project_id):
    return bool(
        memory
        and memory.get('owner_id', 'local-owner') == owner
        and memory.get('status') == 'confirmed'
        and memory.get('memory_type') == 'episode'
        and memory.get('content', '').strip()
        and (memory.get('scope') == 'user'
             or memory.get('scope') == 'project' and memory.get('project_id') == project_id)
    )


def episodes(store, project_id):
    owner = store.project(project_id).get('owner_id', 'local-owner')
    return [memory for memory in store.list('memory') if eligible(memory, owner, project_id)]


def _source_fingerprint(memories):
    sources = sorted(
        (memory['id'], memory['version'], body_hash(memory),
         memory.get('scope'), memory.get('project_id'), memory.get('owner_id', 'local-owner'))
        for memory in memories
    )
    return hashlib.sha256(json.dumps(sources).encode()).hexdigest()


def assert_retrieval_current(store, project_id, metadata):
    """Reject an incomplete or outdated ranking before the launch transaction commits."""
    expected = metadata and metadata.get('source_fingerprint')
    if expected is not None and _source_fingerprint(episodes(store, project_id)) != expected:
        raise DomainError('RETRIEVAL_STALE', '创作事件在语义准备期间已修改，请保留输入并重试', 409, True)


def index_record(store, memory_id):
    if hasattr(store, 'get_embedding'):
        return store.get_embedding(memory_id)
    return store.get('memory_embedding', memory_id, False)


def _same_source(current, expected):
    return (
        eligible(current, expected.get('owner_id', 'local-owner'), expected.get('project_id'))
        and current.get('version') == expected.get('version')
        and current.get('scope') == expected.get('scope')
        and current.get('project_id') == expected.get('project_id')
        and body_hash(current) == body_hash(expected)
    )


def _same_index(record, expected, model, dimension=None):
    if not record:
        return False
    return (
        record['model'] == model
        and (dimension is None or record['dimension'] == dimension)
        and record['memory_version'] == expected['version']
        and record['content_hash'] == body_hash(expected)
        and record.get('owner_id') == expected.get('owner_id', 'local-owner')
        and record.get('scope') == expected.get('scope')
        and record.get('project_id') == expected.get('project_id')
    )


async def index_memory(store, memory, *, config=None, query=None, force=False):
    """Commit a vector only while its original source and embedding space still match."""
    if getattr(store.conn, 'in_transaction', False):
        raise DomainError('SEMANTIC_TRANSACTION', '嵌入计算不能在数据库事务内执行', 500)
    identifier = memory['id']
    live = store.get('memory', identifier, False)
    if not _same_source(live, memory):
        return {'status': 'stale', 'id': identifier}
    config = config or await resolve_model(configured(store))
    if config['provider'] == 'disabled':
        return {'status': 'skipped', 'id': identifier}

    model = query['model'] if query else model_identity(config)
    dimension = query['dimension'] if query else None
    if not force and _same_index(index_record(store, identifier), live, model, dimension):
        return {'status': 'current', 'id': identifier}
    vector = await embed_text(live['content'], config=config, query=False)
    if query and (vector['model'], vector['dimension']) != (model, dimension):
        raise DomainError('SEMANTIC_UNAVAILABLE', '查询与创作事件的嵌入模型或维度不一致，请重试', 503, True)
    record = {
        'id': identifier, 'owner_id': live.get('owner_id', 'local-owner'),
        'scope': live['scope'], 'project_id': live.get('project_id'),
        'memory_version': live['version'], 'content_hash': body_hash(live),
        'model': vector['model'], 'dimension': vector['dimension'],
        'vector': vector['vector'], 'updated_at': now(),
    }
    with store.tx():
        current = store.get('memory', identifier, False)
        if not _same_source(current, live):
            return {'status': 'stale', 'id': identifier}
        if not force and _same_index(index_record(store, identifier), live, record['model'], record['dimension']):
            return {'status': 'current', 'id': identifier}
        if hasattr(store, 'upsert_embedding'):
            store.upsert_embedding(record)
        else:
            store.put('memory_embedding', record)
    return {'status': 'indexed', 'id': identifier, 'model': record['model'],
            'dimension': record['dimension'], 'version': record['memory_version']}


async def _query(store, project_id, focus, config):
    if not focus.strip():
        focus = store.project(project_id).get('brief', {}).get('description', '')
    return await embed_text(focus, config=config, query=True)


async def prepare_query(store, project_id, focus):
    if not episodes(store, project_id):
        return None
    config = await resolve_model(configured(store))
    if config['provider'] == 'disabled':
        return None
    return await _query(store, project_id, focus, config)


def threshold():
    try:
        value = float(os.environ.get('EMBEDDING_MIN_SCORE') or '.55')
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or not 0 <= value <= 1:
        raise DomainError('SEMANTIC_UNAVAILABLE', 'EMBEDDING_MIN_SCORE 必须是0至1之间的数值', 503)
    return value


def _metadata(status):
    return {'status': status, 'method': 'cosine', 'model': None, 'dimension': None,
            'matched': [], 'resource': 'local_cpu', 'paid': False}


def retrieve_episodes(store, project_id, focus, limit=5, prepared_query=None, *, source_memories=None):
    """Rank candidates in the prepared embedding space without making model calls."""
    owner = store.project(project_id).get('owner_id', 'local-owner')
    limit = max(0, min(int(limit), 5))
    metadata = _metadata('empty')
    live = {row['id']: row for row in (episodes(store, project_id) if source_memories is None else source_memories)}
    if not live or not limit:
        return [], metadata
    if prepared_query is None:
        if configured(store)['provider'] == 'disabled':
            return [], {**metadata, 'status': 'skipped', 'reason': 'EMBEDDING_MODE=disabled'}
        raise DomainError('SEMANTIC_UNAVAILABLE', '语义查询尚未在事务外准备，不能使用关键词替代', 503, True)

    query = prepared_query
    metadata.update(status='ready', model=query['model'], dimension=query['dimension'],
                    threshold=threshold(), query_cache_hit=query.get('cache_hit', False))
    if hasattr(store, 'search_embeddings'):
        candidates = store.search_embeddings(query['vector'], query['model'], query['dimension'],
                                             owner, project_id, limit=200)
    else:
        candidates = []
        for record in store.list('memory_embedding'):
            memory = live.get(record['id'])
            if not memory or not _same_index(record, memory, query['model'], query['dimension']):
                continue
            vector = record['vector']
            denominator = math.hypot(*vector) * math.hypot(*query['vector'])
            if len(vector) == query['dimension'] and denominator:
                score = sum(a * b for a, b in zip(vector, query['vector'])) / denominator
                candidates.append({**record, 'score': score})
        candidates.sort(key=lambda row: (-row['score'], row['id']))
    selected = []
    for record in candidates:
        memory = live.get(record['id'])
        if (not memory or not _same_index(record, memory, query['model'], query['dimension'])
                or not math.isfinite(record['score']) or record['score'] < metadata['threshold']):
            continue
        selected.append({**memory, 'semantic_score': record['score'], 'semantic_version': memory['version'],
                         'content_hash': record['content_hash']})
        metadata['matched'].append({'id': memory['id'], 'score': record['score'], 'version': memory['version'],
                                    'reason': 'cosine_similarity', 'model': query['model']})
        if len(selected) >= limit:
            break
    return selected, metadata


async def prepare_retrieval(store, project_id, focus):
    memories = episodes(store, project_id)
    source_fingerprint = _source_fingerprint(memories)
    if not memories:
        return [], {**_metadata('empty'), 'source_fingerprint': source_fingerprint}
    config = await resolve_model(configured(store))
    if config['provider'] == 'disabled':
        return [], {**_metadata('skipped'), 'reason': 'EMBEDDING_MODE=disabled'}

    # Query first so an obsolete index with the same model name but different
    # vector dimensions gets rebuilt automatically before ranking.
    query = await _query(store, project_id, focus, config)
    for memory in memories:
        await index_memory(store, memory, config=config, query=query)

    # Cached queries may have skipped model work. Recheck the active Ollama tag
    # before serving a ranking even when every document index was already warm.
    if model_identity(await resolve_model(config)) != model_identity(config):
        raise DomainError('SEMANTIC_UNAVAILABLE', 'Ollama 模型版本已改变，请重试语义检索', 503, True)
    metadata = {'source_fingerprint': source_fingerprint}
    assert_retrieval_current(store, project_id, metadata)
    selected, ranking = retrieve_episodes(store, project_id, focus, prepared_query=query, source_memories=memories)
    return selected, {**ranking, **metadata}


def semantic_status(store, config=None):
    config = config or configured(store)
    state = provider_status(config)
    memories = [row for row in store.list('memory')
                if eligible(row, row.get('owner_id', 'local-owner'), row.get('project_id'))]
    indexed = sum(_same_index(index_record(store, row['id']), row, state['model']) for row in memories)
    return {**state, 'confirmed_episodes': len(memories), 'indexed': indexed, 'pending': len(memories)-indexed,
            'threshold': threshold(), 'limit': 5}


async def read_semantic_status(store):
    config = configured(store)
    try:
        config = await resolve_model(config)
    except DomainError as exc:
        state = semantic_status(store, config)
        return {**state, 'status': 'not_loaded', 'available': False, 'loaded': False,
                'indexed': 0, 'pending': state['confirmed_episodes'], 'error': exc.message}
    return semantic_status(store, config)


async def reindex_memories(store):
    memories = [row for row in store.list('memory')
                if eligible(row, row.get('owner_id', 'local-owner'), row.get('project_id'))]
    if not memories:
        return {'results': [], 'status': semantic_status(store)}
    config = await resolve_model(configured(store))
    results = [await index_memory(store, row, config=config, force=True) for row in memories]
    return {'results': results, 'status': semantic_status(store, config)}

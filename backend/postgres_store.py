"""PostgreSQL persistence with pooled connections and serialized domain writes.

The application has one scheduler per schema. A session lock enforces this at
runtime; transaction advisory locks serialize state transitions across processes.
Only this schema's relations count towards database storage, never other apps.
"""
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import threading

import psycopg
from psycopg import sql
from psycopg_pool import ConnectionPool, PoolTimeout

from backend.store import Store, DomainError, dumps, now

SCHEMA_VERSION = 2
DEFAULT_SCHEMA = 'aigc_studio'


def valid_schema(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-z_][a-z0-9_]{0,62}', value) or value.startswith('pg_') or value in ('public', 'information_schema'):
        raise ValueError('POSTGRES_SCHEMA must be a dedicated lowercase schema name')
    return value


def database_error(exc):
    state = getattr(exc, 'sqlstate', None)
    if state in ('53100', '53200', '53400'):
        return DomainError('STORAGE_LIMIT', '数据库存储资源不足，请清理后重试', 507)
    if state in ('40001', '40P01', '55P03', '57014') or isinstance(exc, PoolTimeout):
        return DomainError('STORAGE_BUSY', '数据库繁忙，请稍后重试', 503, True)
    if isinstance(exc, (psycopg.OperationalError, psycopg.InterfaceError)):
        return DomainError('DATABASE_UNAVAILABLE', 'PostgreSQL暂不可用，请检查服务和连接配置', 503, True)
    return DomainError('DATABASE_ERROR', '数据库操作失败，事务已回滚', 500)


class _ConnectionBridge:
    """Parameter bridge for shared codec SQL; deliberately no SQLite emulation."""
    def __init__(self, store):
        self.store = store

    @property
    def in_transaction(self):
        return getattr(self.store._local, 'connection', None) is not None

    def execute(self, statement, params=None):
        if not isinstance(statement, str):
            raise DomainError('DATABASE_DIALECT', '共享SQL必须使用明确的SQL文本', 500)
        if re.match(r'\s*(PRAGMA|BEGIN\s+IMMEDIATE|VACUUM)\b', statement, re.I):
            raise DomainError('DATABASE_DIALECT', '此数据库不支持SQLite专用操作', 500)
        # Shared statements contain only identifier SQL and qmark parameters.
        # JSON dialect queries live in adapter methods below, never translated.
        statement = re.sub(r'\browid\b', 'seq', statement)
        if params is not None:
            statement = statement.replace('?', '%s')
        return self.store._execute(statement, params)


class PostgresStore(Store):
    health_backend = 'postgresql'

    def __init__(self, data_dir, database_url, *, schema=None, max_database_bytes=None, initialize=True):
        self.schema = valid_schema(schema or os.environ.get('POSTGRES_SCHEMA') or DEFAULT_SCHEMA)
        configured = max_database_bytes if max_database_bytes is not None else os.environ.get('STORAGE_DATABASE_MAX_BYTES') or 512*1024*1024
        if isinstance(configured, bool) or not str(configured).isdigit() or int(configured) <= 0:
            raise ValueError('STORAGE_DATABASE_MAX_BYTES must be a positive integer')
        self.max_database_bytes = int(configured)
        self.path = Path(data_dir).resolve()
        self.path.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self._local = threading.local()
        self._runtime_connection = None
        self._runtime_lost = False
        self._closed = False
        self._write_key = int.from_bytes(hashlib.sha256(('aigc-write:'+self.schema).encode()).digest()[:8], 'big', signed=True)
        self._runtime_key = int.from_bytes(hashlib.sha256(('aigc-runtime:'+self.schema).encode()).digest()[:8], 'big', signed=True)
        self.conn = _ConnectionBridge(self)
        try:
            self.pool = ConnectionPool(database_url, min_size=1, max_size=6, timeout=5, open=False,
                                       kwargs={'autocommit': True, 'connect_timeout': 5,
                                               'options': f'-c search_path={self.schema},public -c application_name=aigc-script-studio'})
            self.pool.open(wait=True, timeout=8)
            self._initialize_schema()
            if initialize:
                self._initialize_records()
        except (psycopg.Error, PoolTimeout) as exc:
            if hasattr(self, 'pool'):
                self.pool.close()
            raise database_error(exc) from None
        except Exception:
            if hasattr(self, 'pool'):
                self.pool.close()
            raise

    def _initialize_schema(self):
        with self.pool.connection() as connection, connection.transaction():
            connection.execute('SELECT pg_advisory_xact_lock(%s)', (self._write_key,))
            connection.execute(sql.SQL('CREATE SCHEMA IF NOT EXISTS {}').format(sql.Identifier(self.schema)))
            connection.execute('CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public')
            connection.execute('CREATE TABLE IF NOT EXISTS schema_version (singleton boolean PRIMARY KEY DEFAULT TRUE CHECK(singleton), version integer NOT NULL)')
            row = connection.execute('SELECT version FROM schema_version WHERE singleton=TRUE').fetchone()
            if row and row[0] > SCHEMA_VERSION:
                raise DomainError('DATABASE_SCHEMA_NEWER', '数据库版本高于当前程序，禁止降级启动', 409)
            connection.execute("CREATE TABLE IF NOT EXISTS entities (seq bigserial UNIQUE NOT NULL, kind text NOT NULL, id text NOT NULL, project_id text, value text NOT NULL CHECK ((value::jsonb->>'id')=id), PRIMARY KEY(kind,id))")
            connection.execute('CREATE INDEX IF NOT EXISTS by_project ON entities(kind,project_id)')
            connection.execute("CREATE INDEX IF NOT EXISTS by_conversation ON entities(project_id,(value::jsonb->>'conversation_id'),seq) WHERE kind='message'")
            connection.execute("CREATE INDEX IF NOT EXISTS run_key ON entities(project_id,(value::jsonb->>'idempotency_key'),(COALESCE(value::jsonb->>'conversation_id',''))) WHERE kind='run'")
            connection.execute("CREATE INDEX IF NOT EXISTS run_status ON entities((value::jsonb->>'status')) WHERE kind='run'")
            connection.execute('CREATE TABLE IF NOT EXISTS memory_embeddings (id text PRIMARY KEY, owner_id text NOT NULL, scope text NOT NULL CHECK(scope IN (\'user\',\'project\')), project_id text, memory_version integer NOT NULL, content_hash text NOT NULL, model text NOT NULL, dimension integer NOT NULL CHECK(dimension BETWEEN 1 AND 4096), embedding public.vector NOT NULL, updated_at text NOT NULL)')
            connection.execute('CREATE INDEX IF NOT EXISTS embedding_scope ON memory_embeddings(owner_id,model,dimension,project_id)')
            if not row:
                connection.execute('INSERT INTO schema_version(singleton,version) VALUES(TRUE,%s)', (SCHEMA_VERSION,))
            elif row[0] < SCHEMA_VERSION:
                # Older PG schemas using the entity format can normalize in the
                # same transaction; no schema-version change is committed alone.
                self._local.connection = connection
                try:
                    from backend.content_store import migrate_content
                    migrate_content(self)
                    connection.execute('UPDATE schema_version SET version=%s WHERE singleton=TRUE', (SCHEMA_VERSION,))
                finally:
                    self._local.connection = None

    def _initialize_records(self):
        with self.tx():
            if not self.get('profile', 'owner', False):
                self.put('profile', {'id':'owner','owner_id':'local-owner','display_name':'创作者','language':'zh','default_duration_seconds':30,'default_aspect_ratio':'9:16','default_style':'电影感'})
            if not self.get('preferences', 'owner', False):
                from backend.workspace_state import PREFERENCE_DEFAULTS
                self.put('preferences', {'id':'owner','owner_id':'local-owner',**PREFERENCE_DEFAULTS})
            for conversation in self.list('conversation'):
                if 'context_policy' not in conversation:
                    conversation.update(context_policy='project_memory', legacy_context_policy=True, updated_at=conversation.get('updated_at', conversation.get('created_at', now())))
                    self.put('conversation', conversation)
            for memory in self.list('memory'):
                if 'memory_type' not in memory:
                    memory['memory_type'] = 'preference'
                    self.put('memory', memory)

    def _execute(self, statement, params=None):
        try:
            connection = getattr(self._local, 'connection', None)
            if connection is not None:
                return connection.execute(statement, params)
            if not re.match(r'\s*(SELECT|SHOW|EXPLAIN)\b', statement, re.I):
                raise DomainError('TRANSACTION_REQUIRED', '数据库写入必须位于事务内', 500)
            with self.pool.connection() as connection:
                return connection.execute(statement, params)
        except (psycopg.Error, PoolTimeout) as exc:
            raise database_error(exc) from None

    @contextmanager
    def tx(self):
        with self.lock:
            self._assert_runtime_alive()
            if self.conn.in_transaction:
                raise DomainError('TRANSACTION_NESTED', '禁止嵌套数据库写事务', 500)
            owner = self._runtime_connection
            try:
                with self._write_connection() as connection, connection.transaction():
                    connection.execute("SET LOCAL lock_timeout='5s'")
                    connection.execute("SET LOCAL statement_timeout='30s'")
                    connection.execute('SELECT pg_advisory_xact_lock(%s)', (self._write_key,))
                    self._local.connection = connection
                    try:
                        before = self.persistent_bytes()
                        live_before = self._live_bytes()
                        self._local.live_estimate = live_before
                        budget_before = self.capacity_measure() if hasattr(self, 'capacity_measure') else None
                        yield
                        after = self.persistent_bytes()
                        live_after = self._live_bytes()
                        if live_after > self.max_database_bytes and live_after > live_before:
                            raise DomainError('STORAGE_LIMIT', '数据库活数据容量已达上限，请清理数据', 507)
                        if after > self.max_database_bytes and after > before:
                            raise DomainError('STORAGE_LIMIT', '数据库分配空间已达上限，请维护数据库', 507)
                        if budget_before is not None:
                            budget_after = self.capacity_measure()
                            if budget_after > self.capacity_limit() and budget_after > budget_before:
                                raise DomainError('STORAGE_LIMIT', '本地持久数据容量已达上限，请先清理数据', 507)
                    finally:
                        self._local.live_estimate = None
                        self._local.connection = None
            except (psycopg.Error, PoolTimeout) as exc:
                if owner is not None and owner.closed:
                    self._runtime_lost = True
                    self._assert_runtime_alive()
                raise database_error(exc) from None
            except DomainError:
                if owner is not None and owner.closed:
                    self._runtime_lost = True
                    self._assert_runtime_alive()
                raise

    @contextmanager
    def _write_connection(self):
        # The same database session owns the scheduler lock and commits its
        # writes. Terminating it also rolls back any uncommitted work.
        if self._runtime_connection is not None:
            yield self._runtime_connection
        else:
            with self.pool.connection() as connection:
                yield connection

    @contextmanager
    def _read_transaction(self):
        with self.lock:
            if self.conn.in_transaction:
                yield
                return
            try:
                with self.pool.connection() as connection, connection.transaction():
                    connection.execute("SET LOCAL lock_timeout='5s'")
                    connection.execute("SET LOCAL statement_timeout='30s'")
                    connection.execute('SELECT pg_advisory_xact_lock_shared(%s)', (self._write_key,))
                    self._local.connection = connection
                    try:
                        yield
                    finally:
                        self._local.connection = None
            except (psycopg.Error, PoolTimeout) as exc:
                raise database_error(exc) from None

    def get(self, kind, id, required=True):
        with self._read_transaction():
            return super().get(kind, id, required)

    def list(self, kind, project_id=None, *, decode=True):
        with self._read_transaction():
            return super().list(kind, project_id, decode=decode)

    def _json_text(self, field):
        return f"(value::jsonb->>'{field}')"

    def find_project_run(self, project_id, key, conversation_id=None):
        with self._read_transaction():
            return super().find_project_run(project_id, key, conversation_id)

    def active_runs(self):
        with self._read_transaction():
            return super().active_runs()

    def _live_bytes(self):
        # Conservatively count primary/secondary index keys and tuple headers.
        row = self.conn.execute('SELECT COALESCE(SUM(octet_length(value)+octet_length(kind)+octet_length(id)+COALESCE(octet_length(project_id),0)+320),0) FROM entities').fetchone()
        vector = self.conn.execute('SELECT COALESCE(SUM(pg_column_size(m)+192),0) FROM memory_embeddings m').fetchone()
        return int(row[0])+int(vector[0])

    def put(self, kind, value):
        if not self.conn.in_transaction:
            raise DomainError('TRANSACTION_REQUIRED', '数据库写入必须位于事务内', 500)
        return super().put(kind, value)

    def _put_encoded(self, kind, identifier, project_id, value):
        # Count the actual stored payload, including interned blobs. Use an
        # estimate within the transaction and verify it against SQL at commit.
        encoded_size = sum(len(part.encode('utf-8')) for part in (kind, identifier, project_id or '', value)) + 320
        existing = self.conn.execute(
            'SELECT octet_length(value)+octet_length(kind)+octet_length(id)'
            '+COALESCE(octet_length(project_id),0)+320 FROM entities WHERE kind=? AND id=?',
            (kind, identifier),
        ).fetchone()
        delta = encoded_size-(existing[0] if existing else 0)
        estimate = getattr(self._local, 'live_estimate', None)
        if estimate is None:
            estimate = self._live_bytes()
        if delta > 0 and estimate + delta > self.max_database_bytes:
            raise DomainError('STORAGE_LIMIT', '数据库容量不足，请先清理数据', 507)
        super()._put_encoded(kind, identifier, project_id, value)
        self._local.live_estimate = estimate + delta

    def delete(self, kind, id):
        if not self.conn.in_transaction:
            raise DomainError('TRANSACTION_REQUIRED', '数据库写入必须位于事务内', 500)
        self._local.live_estimate = None
        return super().delete(kind, id)

    def check_capacity(self, incoming_bytes=0):
        if type(incoming_bytes) is not int or incoming_bytes < 0:
            raise ValueError('incoming_bytes must be a nonnegative integer')
        with self._read_transaction():
            if self._live_bytes()+incoming_bytes+16*1024 > self.max_database_bytes:
                raise DomainError('STORAGE_LIMIT', '数据库剩余容量不足，请先清理数据', 507)

    def persistent_bytes(self):
        with self.lock:
            row = self.conn.execute("SELECT COALESCE(SUM(pg_total_relation_size(c.oid)),0) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=? AND c.relkind IN ('r','m')", (self.schema,)).fetchone()
            return int(row[0])

    def database_stats(self):
        with self.lock:
            allocated = self.persistent_bytes()
            live = self._live_bytes()
            return {'allocated_bytes':allocated,'live_bytes':live,'reusable_bytes':max(0,allocated-live),'limit_bytes':self.max_database_bytes,'backend':self.health_backend,'schema':self.schema,'reusable_estimate':True}

    def checkpoint(self):
        # PostgreSQL WAL/checkpoints belong to the DBA, never fake SQLite PRAGMA.
        return None

    def reclaim(self):
        with self.lock:
            if self.conn.in_transaction:
                raise DomainError('STORAGE_BUSY', '数据库维护不能在写事务中执行', 503, True)
            before = self.persistent_bytes()
            try:
                with self.pool.connection() as connection:
                    for table in ('entities','memory_embeddings'):
                        connection.execute(sql.SQL('VACUUM (ANALYZE) {}.{}').format(sql.Identifier(self.schema),sql.Identifier(table)))
            except (psycopg.Error, PoolTimeout) as exc:
                raise database_error(exc) from None
            return {'before_bytes':before,'after_bytes':self.persistent_bytes(),'method':'vacuum-analyze','note':'dead tuples become reusable; shrinking relation files requires planned DBA maintenance'}

    def recent_summary_messages(self, conversation_id, project_id, limit=32, excluded_id=None):
        with self._read_transaction():
            rows = self.conn.execute("SELECT m.value FROM entities m WHERE m.kind='message' AND m.project_id=? AND m.value::jsonb->>'conversation_id'=? AND m.id!=? AND NOT EXISTS(SELECT 1 FROM entities e WHERE e.kind='excluded_source' AND e.id=m.id) ORDER BY m.seq DESC LIMIT ?", (project_id,conversation_id,excluded_id or '',limit)).fetchall()
            return [json.loads(row[0]) for row in reversed(rows)]

    def message_positions(self, ids):
        if not ids:
            return {}
        with self._read_transaction():
            return dict(self.conn.execute("SELECT id,seq FROM entities WHERE kind='message' AND id=ANY(?)", (list(ids),)).fetchall())

    def summaries_with_source(self, id):
        with self._read_transaction():
            rows = self.conn.execute("SELECT s.value FROM entities s WHERE s.kind='conversation_summary' AND EXISTS(SELECT 1 FROM jsonb_array_elements(s.value::jsonb->'fragments') f WHERE f->>'message_id'=?)", (id,)).fetchall()
            return [json.loads(row[0]) for row in rows]

    def acquire_runtime(self):
        with self.lock:
            if self._runtime_connection is not None:
                self._assert_runtime_alive()
                return
            connection = self.pool.getconn()
            try:
                if not connection.execute('SELECT pg_try_advisory_lock(%s)', (self._runtime_key,)).fetchone()[0]:
                    raise DomainError('RUNTIME_ALREADY_ACTIVE', '此数据库已有工作台调度器运行，请停止旧实例后重试', 409)
                self._runtime_connection = connection
                self._runtime_lost = False
            except Exception:
                self.pool.putconn(connection)
                raise

    def _assert_runtime_alive(self):
        if self._runtime_lost:
            raise DomainError('RUNTIME_LOCK_LOST', '调度器数据库连接已断开，写入已停止；请重启工作台', 503)
        if self._runtime_connection is not None:
            try:
                self._runtime_connection.execute('SELECT 1')
            except psycopg.Error:
                self._runtime_lost = True
                raise DomainError('RUNTIME_LOCK_LOST', '调度器数据库连接已断开，写入已停止；请重启工作台', 503) from None

    def release_runtime(self):
        with self.lock:
            connection = self._runtime_connection
            if connection is not None:
                try:
                    connection.execute('SELECT pg_advisory_unlock(%s)', (self._runtime_key,))
                except psycopg.Error:
                    # PostgreSQL released the session lock when the connection
                    # died. Still return/discard the connection and close pool.
                    pass
                finally:
                    self._runtime_connection = None
                    self.pool.putconn(connection)

    def recover_interrupted_runs(self):
        if self._runtime_connection is None:
            raise DomainError('RUNTIME_REQUIRED', '恢复任务前须取得独占调度器锁', 409)
        count = 0
        with self.tx():
            for run in self.active_runs():
                run.update(status='interrupted', error={'code':'INTERRUPTED','message':'服务重启，请手动重试','retryable':True},updated_at=now())
                self.put('run', run)
                count += 1
        return count

    def close(self):
        with self.lock:
            if self._closed:
                return
            try:
                self.release_runtime()
            finally:
                self.pool.close()
                self._closed = True

    def export_sqlite(self, path):
        path = Path(path)
        if path.exists():
            raise ValueError('Export destination already exists')
        try:
            with self._read_transaction(), sqlite3.connect(path) as target:
                target.execute('CREATE TABLE entities (kind TEXT NOT NULL,id TEXT NOT NULL,project_id TEXT,value TEXT NOT NULL,PRIMARY KEY(kind,id))')
                target.execute('CREATE INDEX by_project ON entities(kind,project_id)')
                rows = self.conn.execute('SELECT kind,id,project_id,value FROM entities ORDER BY seq').fetchall()
                target.executemany('INSERT INTO entities(kind,id,project_id,value) VALUES(?,?,?,?)', rows)
                target.execute('PRAGMA user_version=2')
        except Exception:
            path.unlink(missing_ok=True)
            raise

    def backup_estimate_bytes(self):
        with self._read_transaction():
            return max(self.persistent_bytes(), self._live_bytes()*2)

    @staticmethod
    def _vector(vector):
        if not isinstance(vector, list) or not 1 <= len(vector) <= 4096 or any(type(v) not in (int,float) or not math.isfinite(v) for v in vector) or not any(v != 0 for v in vector):
            raise DomainError('EMBEDDING_INVALID', '检索向量须为有限非零向量', 422)
        return '['+','.join(format(float(v),'.17g') for v in vector)+']'

    def upsert_embedding(self, record):
        if not self.conn.in_transaction:
            raise DomainError('TRANSACTION_REQUIRED', '向量写入必须位于事务内', 500)
        vector = self._vector(record['vector'])
        if len(record['vector']) != record['dimension']:
            raise DomainError('EMBEDDING_INVALID', '检索向量维度不一致', 422)
        self.check_capacity(len(vector.encode())+2048)
        self.conn.execute('INSERT INTO memory_embeddings(id,owner_id,scope,project_id,memory_version,content_hash,model,dimension,embedding,updated_at) VALUES(?,?,?,?,?,?,?,?,?::public.vector,?) ON CONFLICT(id) DO UPDATE SET owner_id=excluded.owner_id,scope=excluded.scope,project_id=excluded.project_id,memory_version=excluded.memory_version,content_hash=excluded.content_hash,model=excluded.model,dimension=excluded.dimension,embedding=excluded.embedding,updated_at=excluded.updated_at', tuple(record.get(field) for field in ('id','owner_id','scope','project_id','memory_version','content_hash','model','dimension'))+(vector,record['updated_at']))
        self._local.live_estimate = None

    def delete_embedding(self, memory_id):
        if not self.conn.in_transaction:
            raise DomainError('TRANSACTION_REQUIRED', '向量删除必须位于事务内', 500)
        deleted = self.conn.execute('DELETE FROM memory_embeddings WHERE id=?', (memory_id,))
        if deleted.rowcount:
            self._local.live_estimate = None

    def get_embedding(self, memory_id):
        with self._read_transaction():
            row = self.conn.execute('SELECT id,owner_id,scope,project_id,memory_version,content_hash,model,dimension,updated_at FROM memory_embeddings WHERE id=?', (memory_id,)).fetchone()
            fields = ('id','owner_id','scope','project_id','memory_version','content_hash','model','dimension','updated_at')
            return dict(zip(fields,row)) if row else None

    def search_embeddings(self, vector, model, dimension, owner_id, project_id, limit=50):
        value = self._vector(vector)
        if len(vector) != dimension or type(limit) is not int or not 1 <= limit <= 200:
            raise DomainError('EMBEDDING_INVALID', '检索参数无效', 422)
        with self._read_transaction():
            rows = self.conn.execute("SELECT id,owner_id,scope,project_id,memory_version,content_hash,model,dimension,updated_at,1-(embedding <=> ?::public.vector) AS score FROM memory_embeddings WHERE model=? AND dimension=? AND owner_id=? AND (scope='user' OR (scope='project' AND project_id=?)) ORDER BY embedding <=> ?::public.vector,id LIMIT ?", (value,model,dimension,owner_id,project_id,value,limit)).fetchall()
            fields = ('id','owner_id','scope','project_id','memory_version','content_hash','model','dimension','updated_at','score')
            return [dict(zip(fields,row)) for row in rows]

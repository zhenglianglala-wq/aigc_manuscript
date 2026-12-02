"""SQLite is the only persistence writer. All service writes use transactions."""
import json, os, sqlite3, threading, shutil
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timezone
from uuid import uuid4

def now(): return datetime.now(timezone.utc).isoformat()
def uid(): return str(uuid4())
def dumps(v): return json.dumps(v,ensure_ascii=False,separators=(',',':'))
class DomainError(Exception):
    def __init__(self,code,message,status=400,retryable=False):
        self.code,self.message,self.status,self.retryable=code,message,status,retryable
class Store:
    health_backend='sqlite'
    def __init__(self,data_dir,max_database_bytes=None):
        configured=max_database_bytes if max_database_bytes is not None else os.environ.get('STORAGE_DATABASE_MAX_BYTES') or 512*1024*1024
        if isinstance(configured,bool) or not str(configured).isdigit() or int(configured)<=0:
            raise ValueError('STORAGE_DATABASE_MAX_BYTES must be a positive integer')
        self.max_database_bytes=int(configured)
        self.path=Path(data_dir).resolve();self.path.mkdir(parents=True,exist_ok=True)
        self.db_path=self.path/'studio.sqlite3';self.lock=threading.RLock()
        self.conn=sqlite3.connect(self.db_path,check_same_thread=False)
        version=self.conn.execute('PRAGMA user_version').fetchone()[0]
        tables={x[0] for x in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        if version>2 or tables and tables!={'entities'}:
            self.conn.close();raise RuntimeError('Unsupported database schema; restore or migrate explicitly')
        self.conn.execute('PRAGMA journal_mode=WAL');self.conn.execute('PRAGMA foreign_keys=ON')
        self.conn.execute('PRAGMA busy_timeout=5000')
        self.conn.execute('PRAGMA wal_autocheckpoint=1000')
        self.conn.execute('PRAGMA journal_size_limit=8388608')
        self.page_size=self.conn.execute('PRAGMA page_size').fetchone()[0]
        self.max_pages=self.max_database_bytes//self.page_size
        if self.max_pages<8:
            self.conn.close();raise ValueError('Database capacity must allow at least 8 SQLite pages')
        # SQLite cannot lower max_page_count below an existing file. The commit
        # guard below prevents growth while permitting operators to clean it.
        migrating=bool(tables) and version<2
        self._migrating=migrating
        if migrating:
            # Normalization moves each source once before freeing its old pages.
            # Reserve bounded migration scratch space, never business growth.
            existing_pages=self.conn.execute('PRAGMA page_count').fetchone()[0]
            if shutil.disk_usage(self.path).free<existing_pages*self.page_size+64*1024*1024:
                self.conn.close();raise DomainError('STORAGE_LIMIT','旧库迁移需要临时磁盘空间，请先释放空间',507)
            self.conn.execute(f'PRAGMA max_page_count={max(self.max_pages,existing_pages*2+32)}')
        else:self.conn.execute(f'PRAGMA max_page_count={self.max_pages}')
        self.conn.execute('CREATE TABLE IF NOT EXISTS entities (kind TEXT NOT NULL,id TEXT NOT NULL,project_id TEXT,value TEXT NOT NULL,PRIMARY KEY(kind,id))')
        self.conn.execute('CREATE INDEX IF NOT EXISTS by_project ON entities(kind,project_id)')
        self.conn.execute("CREATE INDEX IF NOT EXISTS by_conversation ON entities(project_id,json_extract(value,'$.conversation_id')) WHERE kind='message'")
        self.conn.execute("CREATE INDEX IF NOT EXISTS run_key ON entities(project_id,json_extract(value,'$.idempotency_key'),COALESCE(json_extract(value,'$.conversation_id'),'')) WHERE kind='run'")
        self.conn.execute("CREATE INDEX IF NOT EXISTS run_status ON entities(json_extract(value,'$.status')) WHERE kind='run'")
        self.conn.commit()
        with self.tx():
            if not self.get('profile','owner',False):
                self.put('profile',{'id':'owner','owner_id':'local-owner','display_name':'创作者','language':'zh','default_duration_seconds':30,'default_aspect_ratio':'9:16','default_style':'电影感'})
            if not self.get('preferences','owner',False):
                from backend.workspace_state import PREFERENCE_DEFAULTS
                self.put('preferences',{'id':'owner','owner_id':'local-owner',**PREFERENCE_DEFAULTS})
            for c in self.list('conversation'):
                if 'context_policy' not in c:
                    c.update(context_policy='project_memory',legacy_context_policy=True,updated_at=c.get('updated_at',c.get('created_at',now())));self.put('conversation',c)
            for m in self.list('memory'):
                if 'memory_type' not in m:
                    # Field backfill is a migration, not a content edit: version/updated_at untouched,
                    # so legacy memories do not drop back to candidate (docs/memory-design.md §9).
                    m.update(memory_type='preference');self.put('memory',m)
            for r in self.list('run'):
                if r['status'] in ('queued','running','validating'):
                    r.update(status='interrupted',error={'code':'INTERRUPTED','message':'服务重启，请手动重试','retryable':True},updated_at=now());self.put('run',r)
            if version<2:
                from backend.content_store import migrate_content
                migrate_content(self)
                self.conn.execute('PRAGMA user_version=2')
        self._migrating=False
        if migrating:self.reclaim()
    @contextmanager
    def tx(self):
        with self.lock:
            try:
                self.conn.execute('BEGIN IMMEDIATE')
                before=self._used_pages()
                budget_before=self.capacity_measure() if hasattr(self,'capacity_measure') else None
                yield
                after=self._used_pages()
                if after>self.max_pages and after>before:
                    if self._migrating:raise DomainError('MIGRATION_CAPACITY','旧库升级后的数据超过容量配置，请调大 STORAGE_DATABASE_MAX_BYTES 后重试；原数据保持不变',507)
                    raise DomainError('STORAGE_LIMIT','数据库容量已达上限，请清理数据或调整容量配置',507)
                if budget_before is not None:
                    budget_after=self.capacity_measure()
                    if budget_after>self.capacity_limit() and budget_after>budget_before:
                        raise DomainError('STORAGE_LIMIT','本地持久数据容量已达上限，请先清理数据',507)
                self.conn.commit()
            except sqlite3.Error as exc:
                self.conn.rollback()
                self._raise_storage_error(exc)
            except Exception:
                self.conn.rollback();raise
    @staticmethod
    def _raise_storage_error(exc):
        code=getattr(exc,'sqlite_errorcode',0)&255
        if code==sqlite3.SQLITE_FULL:
            raise DomainError('STORAGE_LIMIT','数据库容量或磁盘空间不足，请清理后重试',507) from exc
        if code in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED):
            raise DomainError('STORAGE_BUSY','数据库正在处理其他写入，请稍后重试',503,True) from exc
        raise exc
    def _used_pages(self):
        return self.conn.execute('PRAGMA page_count').fetchone()[0]-self.conn.execute('PRAGMA freelist_count').fetchone()[0]
    def check_capacity(self,incoming_bytes=0):
        """Conservative admission check; the SQLite transaction is the hard gate."""
        if not isinstance(incoming_bytes,int) or incoming_bytes<0:
            raise ValueError('incoming_bytes must be a nonnegative integer')
        with self.lock:
            needed=(incoming_bytes+self.page_size-1)//self.page_size+4
            if self._used_pages()+needed>self.max_pages:
                raise DomainError('STORAGE_LIMIT','数据库剩余容量不足，请先清理数据',507)
    def reclaim(self):
        """Return unused pages to the filesystem, outside any write transaction."""
        with self.lock:
            if self.conn.in_transaction:
                raise DomainError('STORAGE_BUSY','空间回收不能在写入事务中执行',503,True)
            try:
                checkpoint=self.conn.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()
                if checkpoint[0]:
                    raise DomainError('STORAGE_BUSY','仍有数据库读写占用，请稍后回收空间',503,True)
                before=self.db_path.stat().st_size
                self.conn.execute('VACUUM')
                self.conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
                # Reapply the configured ceiling after compacting an old large DB.
                self.conn.execute(f'PRAGMA max_page_count={self.max_pages}')
                return {'before_bytes':before,'after_bytes':self.db_path.stat().st_size}
            except sqlite3.Error as exc:
                self._raise_storage_error(exc)
    def get(self,kind,id,required=True):
        with self.lock:
            row=self.conn.execute('SELECT value FROM entities WHERE kind=? AND id=?',(kind,str(id))).fetchone()
            if row:
                from backend.content_store import decode_entity
                return decode_entity(self,kind,json.loads(row[0]))
        if required:raise DomainError('NOT_FOUND',f'{kind} 不存在',404)
    def list(self,kind,project_id=None,*,decode=True):
        with self.lock:
            rows=self.conn.execute('SELECT value FROM entities WHERE kind=?'+(' AND project_id=?' if project_id is not None else '')+' ORDER BY rowid',(kind,project_id) if project_id is not None else (kind,)).fetchall()
            if not decode:
                return [json.loads(row[0]) for row in rows]
            from backend.content_store import decode_entity
            return [decode_entity(self,kind,json.loads(x[0])) for x in rows]

    def _json_text(self, field):
        return f"json_extract(value,'$.{field}')"

    def find_project_run(self, project_id, key, conversation_id=None):
        from backend.content_store import decode_entity
        conversation = self._json_text('conversation_id')
        request_key = self._json_text('idempotency_key')
        with self.lock:
            row = self.conn.execute(
                f"SELECT value FROM entities WHERE kind='run' AND project_id=? AND {request_key}=? "
                f"AND COALESCE({conversation},'')=? ORDER BY rowid LIMIT 1",
                (project_id, key, conversation_id or ''),
            ).fetchone()
            return decode_entity(self, 'run', json.loads(row[0])) if row else None

    def active_runs(self):
        from backend.content_store import decode_entity
        status = self._json_text('status')
        with self.lock:
            rows = self.conn.execute(
                f"SELECT value FROM entities WHERE kind='run' AND {status} IN ('queued','running','validating')"
            ).fetchall()
            return [decode_entity(self, 'run', json.loads(row[0])) for row in rows]

    def conversation_activity(self, project_id, conversation_id):
        conversation = self._json_text('conversation_id')
        created = self._json_text('created_at')
        status = self._json_text('status')
        params = (project_id, conversation_id)
        with self.lock:
            count, last = self.conn.execute(
                f"SELECT COUNT(*),MAX({created}) FROM entities WHERE kind='message' AND project_id=? AND {conversation}=?",
                params,
            ).fetchone()
            active = self.conn.execute(
                f"SELECT COUNT(*) FROM entities WHERE kind='run' AND project_id=? AND {conversation}=? "
                f"AND {status} IN ('queued','running','validating')",
                params,
            ).fetchone()[0]
        return count, last, active
    def put(self,kind,value):
        from backend.content_store import encode_entity
        source=value
        value=encode_entity(self,kind,value)
        project_id = None if kind == 'workspace_state' else value.get('project_id')
        self._put_encoded(kind, str(value['id']), project_id, dumps(value))
        if kind=='message':
            from context.summaries import message_changed
            message_changed(self,source)
        elif kind=='excluded_source':
            from context.summaries import source_excluded
            source_excluded(self,source['id'])
        elif kind=='memory':
            if hasattr(self,'delete_embedding'):self.delete_embedding(source['id'])
            else:self.delete('memory_embedding',source['id'])

    def _put_encoded(self, kind, identifier, project_id, value):
        self.conn.execute(
            'INSERT INTO entities(kind,id,project_id,value) VALUES(?,?,?,?) '
            'ON CONFLICT(kind,id) DO UPDATE SET project_id=excluded.project_id,value=excluded.value',
            (kind, identifier, project_id, value),
        )
    def delete(self,kind,id):
        message=self.get(kind,id,False) if kind=='message' else None
        self.conn.execute('DELETE FROM entities WHERE kind=? AND id=?',(kind,str(id)))
        if kind=='message':
            from context.summaries import message_deleted
            message_deleted(self,id,message.get('conversation_id') if message else None)
        elif kind=='conversation':self.delete('conversation_summary',id)
        elif kind=='memory':
            if hasattr(self,'delete_embedding'):self.delete_embedding(id)
            else:self.delete('memory_embedding',id)
    def project(self,id):return self.get('project',id)
    def match_version(self,p,base):
        if p['current_revision']!=base:raise DomainError('REVISION_CONFLICT','当前版本已改变，请刷新并比较',409)
    def write_revision(self,p,document,source,brief=None,title=None):
        parent=p['current_revision'];version=parent+1
        p.update(current_revision=version,document=document,updated_at=now())
        if brief is not None:p['brief']=brief
        if title is not None:p['title']=title
        self.put('project',p)
        self.put('revision',{'id':f"{p['id']}:{version}",'project_id':p['id'],'version':version,'parent_version':parent,'source':source,'document':document,'brief':p['brief'],'title':p['title'],'created_at':now()})
        return p
    def recent_summary_messages(self,conversation_id,project_id,limit=32,excluded_id=None):
        with self.lock:
            rows=self.conn.execute("SELECT m.value FROM entities m WHERE m.kind='message' AND m.project_id=? AND json_extract(m.value,'$.conversation_id')=? AND m.id!=? AND NOT EXISTS(SELECT 1 FROM entities e WHERE e.kind='excluded_source' AND e.id=m.id) ORDER BY m.rowid DESC LIMIT ?",(project_id,conversation_id,excluded_id or '',limit)).fetchall()
            return [json.loads(row[0]) for row in reversed(rows)]
    def message_positions(self,ids):
        if not ids:return {}
        with self.lock:
            marks=','.join('?' for _ in ids)
            return dict(self.conn.execute(f"SELECT id,rowid FROM entities WHERE kind='message' AND id IN ({marks})",ids).fetchall())
    def summaries_with_source(self,id):
        with self.lock:
            return [json.loads(row[0]) for row in self.conn.execute("SELECT s.value FROM entities s WHERE s.kind='conversation_summary' AND EXISTS(SELECT 1 FROM json_each(s.value,'$.fragments') f WHERE json_extract(f.value,'$.message_id')=?)",(id,)).fetchall()]
    def database_stats(self):
        with self.lock:
            pages=self.conn.execute('PRAGMA page_count').fetchone()[0]
            free=self.conn.execute('PRAGMA freelist_count').fetchone()[0]
            return {'allocated_bytes':pages*self.page_size,'reusable_bytes':free*self.page_size,'limit_bytes':self.max_database_bytes,'backend':self.health_backend}
    def persistent_bytes(self):return self.database_stats()['allocated_bytes']
    def checkpoint(self):
        with self.lock:
            if not self.conn.in_transaction:self.conn.execute('PRAGMA wal_checkpoint(PASSIVE)')
    def close(self):
        with self.lock:
            if not self.conn.in_transaction:self.conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            self.conn.close()
    def export_sqlite(self,path):
        with self.lock,sqlite3.connect(path) as target:self.conn.backup(target)
    def backup_estimate_bytes(self):return self.persistent_bytes()
    def acquire_runtime(self):return None
    def release_runtime(self):return None
    def recover_interrupted_runs(self):return 0

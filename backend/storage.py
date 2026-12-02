"""Storage policy and maintenance, separate from domain artifacts and workflows.

Compaction retains provenance edges and idempotency receipts. Original messages,
confirmed memories and revisions are user artifacts; capacity gates bound them.
"""
from dataclasses import dataclass,asdict
from datetime import datetime,timedelta,timezone
import hashlib,json,logging,os,shutil
from pathlib import Path
from backend.store import DomainError,now

ACTIVE={'queued','running','validating'}
MiB=1024*1024
logger=logging.getLogger(__name__)


def setting(name,default):
    value=os.environ.get(name) or str(default)
    if not value.isdigit() or int(value)<=0:raise ValueError(f'{name} must be a positive integer')
    return int(value)


@dataclass(frozen=True)
class StoragePolicy:
    context_days:int=30
    full_contexts:int=100
    backup_count:int=5
    backup_days:int=30
    @classmethod
    def configured(cls):
        return cls(setting('STORAGE_CONTEXT_DAYS',30),setting('STORAGE_FULL_CONTEXTS',100),setting('STORAGE_BACKUP_COUNT',5),setting('STORAGE_BACKUP_DAYS',30))


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def request_matches(run,request):
    return run.get('request_fingerprint')==fingerprint(request) if run.get('archived') else run['request']==request


def data_bytes(store):
    groups={'database':0,'wal':0,'backups':0,'photo-assets':0,'photo-receipts':0,'style-references':0,'other':0}
    # No symlink traversal. Inventory only sizes, never file contents.
    for root,dirs,files in os.walk(store.path,followlinks=False):
        dirs[:]=[d for d in dirs if not (Path(root)/d).is_symlink()]
        for name in files:
            path=Path(root)/name
            try:
                if path.is_symlink():continue
                relative=path.relative_to(store.path)
                group='database' if relative.as_posix()=='studio.sqlite3' else 'wal' if relative.as_posix() in ('studio.sqlite3-wal','studio.sqlite3-shm') else relative.parts[0] if relative.parts[0] in groups else 'other'
                groups[group]+=path.stat().st_size
            except FileNotFoundError:continue
    return groups


def check_data_capacity(store,incoming_bytes=0):
    if incoming_bytes<0:raise ValueError('incoming_bytes must be nonnegative')
    with store.lock:
        total=sum(data_bytes(store).values());limit=setting('STORAGE_TOTAL_MAX_BYTES',2*1024*MiB)
        free=shutil.disk_usage(store.path).free
        if total+incoming_bytes>limit or free-incoming_bytes<setting('STORAGE_MIN_FREE_BYTES',64*MiB):
            raise DomainError('STORAGE_LIMIT','本地存储容量不足，请清理项目、素材或备份后重试',507)



def managed_bytes(store):
    """Persistent quota; WAL and VACUUM scratch space are reported separately."""
    groups=data_bytes(store)
    return store.persistent_bytes()+sum(size for group,size in groups.items() if group not in ('database','wal'))


def bind_capacity(store):
    store.capacity_measure=lambda:managed_bytes(store)
    store.capacity_limit=lambda:setting('STORAGE_TOTAL_MAX_BYTES',2*1024*MiB)


def admit_run(store):
    """Call under the launch transaction, after idempotency lookup."""
    active=store.active_runs()
    if len(active)>=4:raise DomainError('RUN_LIMIT','已有4个任务执行中，请等待完成后再提交',429,True)
    store.check_capacity((len(active)+1)*2*MiB)
    # Reserve output headroom for every admitted job, including a 20 MiB image.
    check_data_capacity(store,(len(active)+1)*24*MiB)


def storage_stats(store):
    with store.lock:
        groups=data_bytes(store)
        database=store.database_stats()
        counts={kind:count for kind,count in store.conn.execute('SELECT kind,COUNT(*) FROM entities GROUP BY kind')}
        return {'total_bytes':sum(groups.values()),'managed_bytes':managed_bytes(store),'limit_bytes':setting('STORAGE_TOTAL_MAX_BYTES',2*1024*MiB),'free_disk_bytes':shutil.disk_usage(store.path).free,'files':groups,'database':database,'counts':counts,'policy':asdict(StoragePolicy.configured()),'last_maintenance':store.get('storage','maintenance',False),'backend':store.health_backend}


def _expired(record,cutoff):
    try:return datetime.fromisoformat(record.get('created_at','')).astimezone(timezone.utc)<cutoff
    except (ValueError,TypeError):return False


def maintain(store,policy=None,reclaim=False):
    policy=policy or StoragePolicy.configured();stamp=datetime.now(timezone.utc)
    cutoff=stamp-timedelta(days=policy.context_days);retired=[];changed={'contexts':0,'runs':0,'backups':0,'orphan_files':0}
    with store.lock:
        with store.tx():
            runs=store.list('run');active={r['context_id'] for r in runs if r['status'] in ACTIVE and r.get('context_id')}
            contexts=store.list('context');buckets={}
            for c in contexts:buckets.setdefault((c.get('project_id'),c.get('photo_project_id')),[]).append(c)
            compact=set()
            for group in buckets.values():
                group.sort(key=lambda c:(c.get('created_at',''),c['id']),reverse=True)
                full=0
                for c in group:
                    if c['id'] in active or c.get('archived'):continue
                    if full>=policy.full_contexts or _expired(c,cutoff):compact.add(c['id'])
                    else:full+=1
            for c in contexts:
                if c['id'] not in compact:continue
                c.update(messages=[],memories=[],summary={'text':'','source_message_ids':c.get('summary',{}).get('source_message_ids',[]),'method':'retention-compacted'},archived=True,archived_at=now())
                c.pop('style_references_snapshot',None)
                store.put('context',c);changed['contexts']+=1
            archived_contexts=compact|{c['id'] for c in contexts if c.get('archived')}
            for r in runs:
                if r['status'] in ACTIVE or r.get('archived') or not (r.get('context_id') in archived_contexts or _expired(r,cutoff)):continue
                req=r.get('request',{})
                r['request_fingerprint']=fingerprint(req)
                if req.get('message_body'):r['message_fingerprint']=fingerprint(req['message_body'])
                if req.get('original_request') is not None:r['photo_request_fingerprint']=fingerprint({'request':req['original_request'],'settings':req.get('settings_snapshot')})
                r.update(request={},result={'archived':True},archived=True,archived_at=now())
                for field in ('physics_guidance_snapshot','performance_guidance_snapshot','style_references_snapshot'):r.pop(field,None)
                if r.get('error'):r['error']['message']='历史任务正文已按保留策略清理'
                store.put('run',r);changed['runs']+=1
            backups=sorted(store.list('backup'),key=lambda b:(b.get('created_at',''),b['id']),reverse=True)
            kept = 0
            for backup in backups:
                if backup.get('retired'):
                    retired.append(backup)
                elif kept < policy.backup_count and not _expired(backup, stamp - timedelta(days=policy.backup_days)):
                    kept += 1
                else:
                    backup['retired'] = True
                    store.put('backup', backup)
                    retired.append(backup)
                    changed['backups'] += 1
            # Removing bodies must never remove the provenance used by invalidate().
            can_record=not hasattr(store,'capacity_limit') or managed_bytes(store)<store.capacity_limit()
            if can_record:
                store.put('storage',{'id':'maintenance','at':now(),'compacted':changed.copy()})
            from backend.content_store import collect_content
            changed['content_versions']=collect_content(store)
        # Only after commit, and while holding the same lock as asset/backup writers.
        cleared = []
        for backup in retired:
            filename = backup.get('filename', '')
            identifier = backup['id']
            if filename in (f'{identifier}.zip', f'{identifier}.sqlite3') and Path(filename).name == filename:
                try:
                    (store.path/'backups'/filename).unlink(missing_ok=True)
                except OSError:
                    logger.warning('Retired backup file could not be removed; maintenance will retry')
                    continue
            cleared.append(identifier)
        if cleared:
            with store.tx():
                for identifier in cleared:
                    store.delete('backup', identifier)
        live_assets={a['filename'] for a in store.list('photo_asset')}
        recoverable={r['id'] for r in runs if not r.get('archived') and r['status'] in ACTIVE|{'failed','interrupted'} and r.get('kind')=='photo_image'}
        # A recovery may still be downloading an original terminal run's receipt.
        recoverable.update(r.get('recovery_of') for r in runs if r['status'] in ACTIVE)
        for folder,allowed in [('photo-assets',live_assets),('photo-receipts',{rid+'.json' for rid in recoverable if rid})]:
            directory=store.path/folder
            if not directory.exists() or directory.is_symlink():continue
            for p in directory.iterdir():
                if p.is_file() and not p.is_symlink() and p.name not in allowed:
                    p.unlink(missing_ok=True);changed['orphan_files']+=1
        if reclaim and not any(r['status'] in ACTIVE for r in runs):changed['reclaim']=store.reclaim()
        else:store.checkpoint()
    return {'compacted':changed,'stats':storage_stats(store)}

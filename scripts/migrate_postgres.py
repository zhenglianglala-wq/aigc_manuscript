"""Validate and copy a SQLite workspace or portable ZIP into an empty PostgreSQL schema.

The source is opened read-only, normalized only in a temporary copy, and never
removed. Point --data-dir at the existing media directory; media is not moved.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import psycopg
from psycopg import sql
from backend.postgres_store import PostgresStore, DEFAULT_SCHEMA, valid_schema
from backend.store import Store, DomainError
from scripts.backup import validate
from scripts.photo_backup import asset_records, checksum, reference_files, safe_filename, unpack_validated


def digest_rows(rows):
    digest = hashlib.sha256()
    for row in sorted(rows, key=lambda row: (row[0], row[1])):
        digest.update(json.dumps(list(row), ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
        digest.update(b'\n')
    return digest.hexdigest()


def rows_from_sqlite(path):
    with sqlite3.connect(f'{Path(path).resolve().as_uri()}?mode=ro', uri=True) as connection:
        return connection.execute('SELECT kind,id,project_id,value FROM entities ORDER BY rowid').fetchall()


def validate_media(path, data_dir):
    root = Path(data_dir).resolve()
    for record in asset_records(path):
        name = safe_filename(record['filename'])
        file = root/'photo-assets'/name
        if not file.is_file() or file.is_symlink() or file.parent.is_symlink():
            raise ValueError('Photo files missing: --data-dir must point at the original workspace media')
    for name in reference_files(path):
        file = root/name
        if not file.is_file() or file.is_symlink() or file.parent.is_symlink() or file.parent.parent.is_symlink():
            raise ValueError('Reference frames missing: --data-dir must point at the original workspace media')

def validate_empty_target(url, schema):
    """Check a preview target without bootstrapping its schema or media directory."""
    with psycopg.connect(url, connect_timeout=5) as connection:
        for table in ('entities', 'memory_embeddings'):
            exists = connection.execute('SELECT to_regclass(%s)', (f'{schema}.{table}',)).fetchone()[0]
            if exists and connection.execute(
                sql.SQL('SELECT EXISTS(SELECT 1 FROM {}.{})').format(sql.Identifier(schema), sql.Identifier(table))
            ).fetchone()[0]:
                raise DomainError('MIGRATION_TARGET_NOT_EMPTY', '迁移目标已有数据，禁止覆盖', 409)


def install_media(source, destination):
    """Publish validated files before committing rows; an interrupted copy can resume."""
    for group in ('photo-assets', 'style-references'):
        for file in sorted((source / group).glob('**/*')):
            if not file.is_file():
                continue
            relative = file.relative_to(source)
            target = destination / relative
            if any((destination.joinpath(*relative.parts[:depth])).is_symlink()
                   for depth in range(1, len(relative.parts) + 1)):
                raise ValueError('Restore media destination contains a symbolic link')
            if target.exists():
                if not target.is_file() or checksum(file) != checksum(target):
                    raise ValueError('Restore media destination already contains a different file')
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix='.restore-') as staged:
                with file.open('rb') as reader:
                    shutil.copyfileobj(reader, staged)
                staged.flush()
                os.fsync(staged.fileno())
                os.link(staged.name, target)


def migrate(source, database_url, data_dir, *, schema=DEFAULT_SCHEMA, confirm=False):
    source = Path(source).resolve()
    schema = valid_schema(schema)
    if source.suffix.lower() == '.zip':
        with unpack_validated(source) as media:
            return _migrate(media / 'studio.sqlite3', database_url, data_dir, schema, confirm, media)
    return _migrate(source, database_url, data_dir, schema, confirm)


def _migrate(source, database_url, data_dir, schema, confirm, media=None):
    validate(source)
    validate_media(source, media or data_dir)
    original_rows = rows_from_sqlite(source)
    plan = {'source_schema':'sqlite','target_backend':'postgresql','source_entities':len(original_rows),
            'source_counts':dict(Counter(row[0] for row in original_rows)), 'source_digest':digest_rows(original_rows),
            'schema':schema,'source_retained':True,'media_directory':str(Path(data_dir).resolve())}
    if not confirm:
        validate_empty_target(database_url, schema)
        return {**plan, 'status':'validated', 'next_step':'Stop source and target writers, then repeat with --confirm'}
    target = PostgresStore(data_dir, database_url, schema=schema, initialize=False)
    try:
        target.acquire_runtime()
        with tempfile.TemporaryDirectory(prefix='aigc-pg-migrate-') as temporary:
            directory = Path(temporary)
            staged = directory/'studio.sqlite3'
            with sqlite3.connect(f'{source.as_uri()}?mode=ro',uri=True) as incoming, sqlite3.connect(staged) as outgoing:
                incoming.backup(outgoing)
            # Normalization's temporary copy is allowed extra scratch space;
            # PostgreSQL still independently enforces its configured quota.
            staged_store = Store(directory,max_database_bytes=max(staged.stat().st_size*4,512*1024*1024))
            staged_store.close()
            validate(staged)
            validate_media(staged, media or data_dir)
            rows = rows_from_sqlite(staged)
            expected_digest = digest_rows(rows)
            with target.tx():
                if target.conn.execute('SELECT COUNT(*) FROM entities').fetchone()[0] or target.conn.execute('SELECT COUNT(*) FROM memory_embeddings').fetchone()[0]:
                    raise DomainError('MIGRATION_TARGET_NOT_EMPTY', '迁移目标已被其他进程写入，禁止覆盖', 409)
                target.check_capacity(sum(len(row[3].encode('utf-8'))+len(row[0])+len(row[1])+320 for row in rows))
                for kind, identifier, project_id, value in rows:
                    # Persist normalized representations without re-running write
                    # hooks or changing immutable context/source versions.
                    target.conn.execute('INSERT INTO entities(kind,id,project_id,value) VALUES(?,?,?,?)', (kind,identifier,project_id,value))
                actual = target.conn.execute('SELECT kind,id,project_id,value FROM entities ORDER BY seq').fetchall()
                if digest_rows(actual) != expected_digest or len(actual) != len(rows):
                    raise ValueError('PostgreSQL migration row verification failed')
                exported = directory/'verified.sqlite3'
                target.export_sqlite(exported)
                validate(exported)
                if digest_rows(rows_from_sqlite(source)) != plan['source_digest']:
                    raise DomainError('MIGRATION_SOURCE_CHANGED', '迁移期间源数据库改变，请停止源服务后重试；目标事务已回滚', 409)
                if media:
                    install_media(media, target.path)
            # A stopped source must still match its preflight snapshot. Never
            # delete it; the operator controls service cutover and archival.
            source_unchanged = digest_rows(rows_from_sqlite(source)) == plan['source_digest']
            return {**plan,'status':'migrated','entities':len(rows),'counts':dict(Counter(row[0] for row in rows)),
                    'normalized_digest':expected_digest,'source_unchanged':source_unchanged,
                    'warning':None if source_unchanged else 'Source changed during migration: keep writers stopped and reconcile before cutover'}
    finally:
        target.close()


def main():
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env',override=False)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--data-dir',type=Path,required=True)
    parser.add_argument('--database-url-env',default='DATABASE_URL',help='Environment variable name; never put credentials on the command line')
    parser.add_argument('--schema',default=os.environ.get('POSTGRES_SCHEMA') or DEFAULT_SCHEMA)
    parser.add_argument('--confirm',action='store_true',help='Confirm all source writers are stopped and import into an empty target')
    args = parser.parse_args()
    url = os.environ.get(args.database_url_env)
    if not url:
        raise SystemExit('Database URL environment variable is not configured')
    try:
        print(json.dumps(migrate(args.source,url,args.data_dir,schema=args.schema,confirm=args.confirm),ensure_ascii=False,indent=2))
    except (DomainError,ValueError,sqlite3.Error,psycopg.Error,OSError) as exc:
        message = exc.message if isinstance(exc,DomainError) else 'Migration validation failed; source data was retained'
        raise SystemExit(message) from None


if __name__ == '__main__':
    main()

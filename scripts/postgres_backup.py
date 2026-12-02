"""Verified pg_dump data archives; restore only into an empty stopped schema.

Database-native archives preserve pgvector indexes' data. Local photo/reference
files require the workspace's portable media bundle as a separate backup.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from backend.postgres_store import PostgresStore, DEFAULT_SCHEMA, valid_schema
from backend.store import DomainError, now
from scripts.backup import validate
from scripts.migrate_postgres import digest_rows

COPY_COLUMNS = {
    'entities': ('seq', 'kind', 'id', 'project_id', 'value'),
    'memory_embeddings': (
        'id', 'owner_id', 'scope', 'project_id', 'memory_version', 'content_hash',
        'model', 'dimension', 'embedding', 'updated_at',
    ),
}


def checksum(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        while chunk := stream.read(1024*1024):
            digest.update(chunk)
    return digest.hexdigest()


def command(tool, url, container=None):
    values = conninfo_to_dict(url)
    env = os.environ.copy()
    mapping = {'host':'PGHOST','port':'PGPORT','dbname':'PGDATABASE','user':'PGUSER','password':'PGPASSWORD','sslmode':'PGSSLMODE','sslrootcert':'PGSSLROOTCERT'}
    for key, name in mapping.items():
        if key in values:
            env[name] = values[key]
    if container:
        docker = shutil.which('docker') or '/Users/zhengliang/.docker/bin/docker'
        if not Path(docker).is_file():
            raise ValueError('Docker client unavailable; install PostgreSQL client tools')
        # The selected container runs the intended PostgreSQL service, so access
        # its loopback endpoint. Passwords stay in subprocess environment.
        env['PGHOST']='127.0.0.1';env['PGPORT']='5432'
        args=[docker,'exec','-i']
        for name in mapping.values():
            if name in env:
                args += ['--env',name]
        return args+[container,tool],env
    binary = shutil.which(tool)
    if not binary:
        raise ValueError(f'{tool} unavailable; install PostgreSQL 17 client tools or pass --container')
    return [binary],env


def run_client(args, env, *, stdin=None, stdout=None):
    result = subprocess.run(args,env=env,stdin=stdin,stdout=stdout,stderr=subprocess.PIPE,timeout=600)
    if result.returncode:
        raise ValueError('PostgreSQL client failed; inspect database service logs without exposing credentials')


def manifest_path(path):
    return Path(str(path)+'.json')


def dump_facts(connection):
    entities = connection.execute(
        'SELECT kind,id,project_id,value FROM entities ORDER BY seq'
    ).fetchall()
    vectors = connection.execute(
        'SELECT id,owner_id,scope,project_id,memory_version,content_hash,model,'
        'dimension,embedding::text,updated_at FROM memory_embeddings ORDER BY id'
    ).fetchall()
    vector_digest = hashlib.sha256(
        json.dumps(vectors, ensure_ascii=False, separators=(',', ':')).encode()
    ).hexdigest()
    return {'entities': len(entities), 'entity_digest': digest_rows(entities),
            'embeddings': len(vectors), 'embedding_digest': vector_digest}


def backup(url, destination, data_dir, *, schema=DEFAULT_SCHEMA, container=None):
    schema=valid_schema(schema);destination=Path(destination)
    if destination.exists() or manifest_path(destination).exists():
        raise ValueError('Backup destination already exists')
    destination.parent.mkdir(parents=True,exist_ok=True)
    staged=destination.with_name(destination.name+'.partial')
    metadata_file=manifest_path(destination).with_name(manifest_path(destination).name+'.partial')
    store=PostgresStore(data_dir,url,schema=schema,initialize=False)
    try:
        args,env=command('pg_dump',url,container)
        with store.lock, store.pool.connection() as connection, connection.transaction():
            connection.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            connection.execute("SET LOCAL lock_timeout='5s'")
            snapshot = connection.execute('SELECT pg_export_snapshot()').fetchone()[0]
            facts = dump_facts(connection)
            with staged.open('xb') as output:
                run_client(args+['--format=custom','--data-only','--no-owner','--no-acl',
                                 f'--snapshot={snapshot}',f'--schema={schema}',
                                 f'--exclude-table={schema}.schema_version'],env,stdout=output)
            metadata={'format':'aigc-pg-data-v1','schema':schema,'schema_version':2,'created_at':now(),
                      'sha256':checksum(staged), **facts,
                      'local_media_included':False}
            metadata_file.write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding='utf-8')
            os.chmod(staged,0o600);os.chmod(metadata_file,0o600)
            os.replace(staged,destination);os.replace(metadata_file,manifest_path(destination))
        return metadata
    finally:
        staged.unlink(missing_ok=True);metadata_file.unlink(missing_ok=True);store.close()


def inspect_archive(source):
    source = Path(source)
    try:
        with manifest_path(source).open(encoding='utf-8') as manifest:
            raw = manifest.read(65537)
        if len(raw) > 65536:
            raise ValueError('Backup manifest is oversized')
        metadata = json.loads(raw)
        if not isinstance(metadata, dict) or metadata.get('format') != 'aigc-pg-data-v1' or metadata.get('schema_version') != 2:
            raise ValueError('Backup format validation failed')
        for field in ('entities', 'embeddings'):
            if type(metadata.get(field)) is not int or metadata[field] < 0:
                raise ValueError('Backup manifest counts are invalid')
        hashes = ('sha256', 'entity_digest', 'embedding_digest') if 'embedding_digest' in metadata else ('sha256', 'entity_digest')
        for field in hashes:
            if not isinstance(metadata.get(field), str) or not re.fullmatch(r'[0-9a-f]{64}', metadata[field]):
                raise ValueError('Backup manifest checksum is invalid')
        valid_schema(metadata.get('schema'))
        if checksum(source) != metadata['sha256']:
            raise ValueError('Backup checksum validation failed')
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError('Backup file or manifest could not be read') from exc
    return metadata


def copy_dump(connection, stream, source_schema, target_schema):
    """Import just the data blocks emitted by pg_restore, on our transaction."""
    headers = {}
    for table, columns in COPY_COLUMNS.items():
        for schema_name in (source_schema, f'"{source_schema}"'):
            header = f'COPY {schema_name}.{table} ({", ".join(columns)}) FROM stdin;'
            headers[header.encode()] = table
    seen = set()
    for line in stream:
        if not line.startswith(b'COPY '):
            continue
        table = headers.get(line.rstrip(b'\r\n'))
        if table is None or table in seen:
            raise ValueError('Unexpected or repeated table in backup')
        seen.add(table)
        statement = sql.SQL('COPY {}.{} ({}) FROM STDIN').format(
            sql.Identifier(target_schema), sql.Identifier(table),
            sql.SQL(', ').join(map(sql.Identifier, COPY_COLUMNS[table])),
        )
        with connection.cursor().copy(statement) as copy:
            for row in stream:
                if row.rstrip(b'\r\n') == b'\\.':
                    break
                copy.write(row)
            else:
                raise ValueError('Incomplete table data in backup')
    if seen != set(COPY_COLUMNS):
        raise ValueError('Required table missing from backup')


def restore(url, source, data_dir, *, schema=DEFAULT_SCHEMA, container=None, confirm=False):
    schema = valid_schema(schema)
    metadata = inspect_archive(source)
    if not confirm:
        raise ValueError('Archive verified. Stop all writers and repeat with --confirm; target must be empty')
    store=PostgresStore(data_dir,url,schema=schema,initialize=False)
    try:
        store.acquire_runtime()
        args, env = command('pg_restore', url, container)
        with tempfile.TemporaryDirectory(prefix='aigc-pg-restore-') as temporary, tempfile.TemporaryFile() as stream:
            with Path(source).open('rb') as input_file:
                run_client(args+['--data-only','--no-owner','--no-acl','--file=-',
                                 f"--schema={metadata['schema']}"], env, stdin=input_file, stdout=stream)
            stream.seek(0)
            with store.tx():
                connection = store._local.connection
                if connection.execute('SELECT EXISTS(SELECT 1 FROM entities) OR EXISTS(SELECT 1 FROM memory_embeddings)').fetchone()[0]:
                    raise ValueError('Restore target is not empty; existing data cannot be overwritten')
                copy_dump(connection, stream, metadata['schema'], schema)
                actual = dump_facts(connection)
                if any(actual[key] != metadata[key] for key in actual if key in metadata):
                    raise ValueError('Restored data verification failed')
                exported = Path(temporary)/'verified.sqlite3'
                store.export_sqlite(exported)
                validate(exported)
                next_seq = connection.execute('SELECT COALESCE(MAX(seq), 0) + 1 FROM entities').fetchone()[0]
                connection.execute(sql.SQL('ALTER SEQUENCE {}.entities_seq_seq RESTART WITH {}').format(
                    sql.Identifier(schema), sql.Literal(next_seq)))
        return {'restored':True,'entities':metadata['entities'],'embeddings':metadata['embeddings'],'media_restored':False}
    finally:
        store.close()


def main():
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env',override=False)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['backup','validate','restore'])
    parser.add_argument('file',type=Path)
    parser.add_argument('--database-url-env',default='DATABASE_URL')
    parser.add_argument('--data-dir',type=Path,default=ROOT/'data')
    parser.add_argument('--schema',default=os.environ.get('POSTGRES_SCHEMA') or DEFAULT_SCHEMA)
    parser.add_argument('--container',default=os.environ.get('POSTGRES_BACKUP_CONTAINER'),help='Explicit PostgreSQL container providing pg_dump/pg_restore')
    parser.add_argument('--confirm',action='store_true')
    args=parser.parse_args()
    try:
        if args.action=='validate':
            result=inspect_archive(args.file)
        else:
            url=os.environ.get(args.database_url_env)
            if not url:
                raise ValueError('Database URL environment variable is not configured')
            if args.action=='backup':result=backup(url,args.file,args.data_dir,schema=args.schema,container=args.container)
            else:result=restore(url,args.file,args.data_dir,schema=args.schema,container=args.container,confirm=args.confirm)
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except (ValueError,DomainError,psycopg.Error,subprocess.SubprocessError):
        raise SystemExit('PostgreSQL backup operation failed; validate configuration, archive, and empty target requirements') from None


if __name__=='__main__':
    main()

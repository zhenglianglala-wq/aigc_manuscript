"""Verified pg_dump data archives; restore only into an empty stopped schema.

Database-native archives preserve pgvector indexes' data. Local photo/reference
files require the workspace's portable media bundle as a separate backup.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))
import psycopg
from psycopg.conninfo import conninfo_to_dict
from backend.postgres_store import PostgresStore, DEFAULT_SCHEMA, valid_schema
from backend.store import DomainError, now
from scripts.backup import validate
from scripts.migrate_postgres import digest_rows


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
        with store._read_transaction():
            rows=store.conn.execute('SELECT kind,id,project_id,value FROM entities ORDER BY seq').fetchall()
            vectors=store.conn.execute('SELECT COUNT(*) FROM memory_embeddings').fetchone()[0]
            with staged.open('xb') as output:
                run_client(args+['--format=custom','--data-only','--no-owner','--no-acl',f'--schema={schema}',f'--exclude-table={schema}.schema_version'],env,stdout=output)
            metadata={'format':'aigc-pg-data-v1','schema':schema,'schema_version':2,'created_at':now(),
                      'sha256':checksum(staged),'entities':len(rows),'entity_digest':digest_rows(rows),'embeddings':vectors,
                      'local_media_included':False}
            metadata_file.write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding='utf-8')
            os.chmod(staged,0o600);os.chmod(metadata_file,0o600)
            os.replace(staged,destination);os.replace(metadata_file,manifest_path(destination))
        return metadata
    finally:
        staged.unlink(missing_ok=True);metadata_file.unlink(missing_ok=True);store.close()


def inspect_archive(source):
    source=Path(source)
    metadata=json.loads(manifest_path(source).read_text(encoding='utf-8'))
    if metadata.get('format')!='aigc-pg-data-v1' or metadata.get('schema_version')!=2 or checksum(source)!=metadata.get('sha256'):
        raise ValueError('Backup checksum or format validation failed')
    valid_schema(metadata['schema'])
    return metadata


def restore(url, source, data_dir, *, schema=DEFAULT_SCHEMA, container=None, confirm=False):
    metadata=inspect_archive(source)
    if metadata['schema']!=schema:
        raise ValueError('Backup and target schema names must match')
    if not confirm:
        raise ValueError('Archive verified. Stop all writers and repeat with --confirm; target must be empty')
    store=PostgresStore(data_dir,url,schema=schema,initialize=False)
    failure=None
    try:
        store.acquire_runtime()
        args,env=command('pg_restore',url,container)
        with store.lock,store.pool.connection() as connection,connection.transaction():
            connection.execute('SELECT pg_advisory_xact_lock(%s)',(store._write_key,))
            store._local.connection=connection
            try:
                if connection.execute('SELECT COUNT(*) FROM entities').fetchone()[0] or connection.execute('SELECT COUNT(*) FROM memory_embeddings').fetchone()[0]:
                    raise ValueError('Restore target is not empty; existing data cannot be overwritten')
                try:
                    with Path(source).open('rb') as input_file:
                        run_client(args+['--data-only','--single-transaction','--no-owner','--no-acl','--exit-on-error',f'--schema={schema}','--dbname='+env.get('PGDATABASE','postgres')],env,stdin=input_file)
                    actual=connection.execute('SELECT kind,id,project_id,value FROM entities ORDER BY seq').fetchall()
                    vectors=connection.execute('SELECT COUNT(*) FROM memory_embeddings').fetchone()[0]
                    if len(actual)!=metadata['entities'] or digest_rows(actual)!=metadata['entity_digest'] or vectors!=metadata['embeddings']:
                        raise ValueError('Restored data verification failed')
                    if store._live_bytes()>store.max_database_bytes:
                        raise ValueError('Restored data exceeds configured database quota')
                    with tempfile.TemporaryDirectory(prefix='aigc-pg-restore-') as temporary:
                        exported=Path(temporary)/'verified.sqlite3';store.export_sqlite(exported);validate(exported)
                except Exception as exc:
                    # pg_restore commits its own atomic transaction. Since the
                    # target was proven empty and remains runtime-locked, remove
                    # an invalid import and COMMIT that cleanup before reporting.
                    connection.execute('TRUNCATE entities,memory_embeddings RESTART IDENTITY')
                    failure=exc
            finally:
                store._local.connection=None
        if failure:
            raise ValueError('Restore validation failed; empty target retained') from None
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

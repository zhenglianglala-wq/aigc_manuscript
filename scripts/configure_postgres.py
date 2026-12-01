"""Configure an isolated local PostgreSQL deployment without printing credentials."""
import argparse
import os
from pathlib import Path
import secrets
import shutil
import subprocess
from urllib.parse import quote
from dotenv import dotenv_values

ROOT=Path(__file__).resolve().parents[1]


def configure(path):
    path=Path(path)
    current=dotenv_values(path) if path.exists() else {}
    if current.get('DATABASE_URL'):
        return False
    if current.get('STORE_BACKEND') not in (None,'','postgresql','postgres'):
        raise SystemExit('Existing STORE_BACKEND is explicit. Update it yourself before PostgreSQL setup.')
    password=current.get('POSTGRES_PASSWORD') or secrets.token_urlsafe(32)
    values={'STORE_BACKEND':'postgresql','POSTGRES_PASSWORD':password,'DATABASE_URL':f'postgresql://aigc:{quote(password,safe="")}@127.0.0.1:55432/aigc_studio'}
    text=path.read_text() if path.exists() else (ROOT/'.env.example').read_text()
    # Replace only empty database configuration keys; preserve all model settings.
    lines=[];written=set()
    for line in text.splitlines():
        key=line.split('=',1)[0].strip() if '=' in line and not line.lstrip().startswith('#') else None
        if key in values:
            lines.append(key+'='+values[key]);written.add(key)
        else:lines.append(line)
    lines.extend(key+'='+value for key,value in values.items() if key not in written)
    if path.exists():
        backup=path.with_name(path.name+'.pre-postgres')
        if not backup.exists():
            fd=os.open(backup,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            with os.fdopen(fd,'w') as output:output.write(text)
    temporary=path.with_name(path.name+'.postgres-tmp')
    fd=os.open(temporary,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    try:
        with os.fdopen(fd,'w') as output:output.write('\n'.join(lines)+'\n')
        os.replace(temporary,path)
    finally:temporary.unlink(missing_ok=True)
    return True


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start',action='store_true')
    args=parser.parse_args()
    configured=configure(ROOT/'.env')
    print('Local PostgreSQL configured.' if configured else 'Existing DATABASE_URL preserved.')
    if args.start:
        docker=shutil.which('docker') or str(Path.home()/'.docker/bin/docker')
        subprocess.run([docker,'compose','--env-file',str(ROOT/'.env'),'-f',str(ROOT/'compose.yaml'),'up','-d','--wait','postgres'],cwd=ROOT,check=True)
        print('PostgreSQL ready at 127.0.0.1:55432. Credentials remain in local .env.')


if __name__=='__main__':main()

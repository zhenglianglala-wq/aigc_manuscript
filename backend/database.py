"""Explicit database selection; production never falls back to local SQLite."""
import os
from pathlib import Path
from backend.store import DomainError, Store


def create_store(data_dir=None, *, backend=None, database_url=None):
    selected = backend or os.environ.get('STORE_BACKEND') or 'postgresql'
    directory = data_dir or os.environ.get('DATA_DIR') or Path(__file__).resolve().parents[1]/'data'
    if selected == 'sqlite':
        return Store(directory)
    if selected not in ('postgresql','postgres'):
        raise ValueError('STORE_BACKEND must be postgresql or explicit sqlite')
    url = database_url or os.environ.get('DATABASE_URL')
    if not url:
        raise DomainError('DATABASE_URL_REQUIRED', '生产模式须配置PostgreSQL DATABASE_URL；测试离线模式请明确选择STORE_BACKEND=sqlite', 503)
    from backend.postgres_store import PostgresStore
    return PostgresStore(directory, url)

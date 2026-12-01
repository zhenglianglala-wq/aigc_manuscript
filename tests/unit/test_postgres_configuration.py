from pathlib import Path
from scripts.configure_postgres import configure
from dotenv import dotenv_values


def test_local_database_configuration_preserves_existing_settings(tmp_path):
    env=tmp_path/'.env';env.write_text('LLM_API_KEY=local-placeholder\nDATABASE_URL=\nSTORE_BACKEND=\n')
    assert configure(env)
    values=dotenv_values(env)
    assert values['LLM_API_KEY']=='local-placeholder'
    assert values['STORE_BACKEND']=='postgresql'
    assert values['DATABASE_URL'].startswith('postgresql://aigc:')
    assert ':55432/aigc_studio' in values['DATABASE_URL']
    assert values['POSTGRES_PASSWORD']
    before=env.read_bytes();assert not configure(env);assert env.read_bytes()==before
    assert Path(str(env)+'.pre-postgres').read_text().startswith('LLM_API_KEY=local-placeholder')
    assert env.stat().st_mode&0o077==0

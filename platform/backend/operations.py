"""Credential-free configuration and dependency checks."""
import os
from pathlib import Path
from urllib.parse import urlsplit
from sqlalchemy import text
from sqlalchemy.engine import make_url
from alembic.config import Config
from alembic.script import ScriptDirectory
import redis


def validate_config():
    try:
        database=make_url(os.environ['QUANTAI_DATABASE_URL'])
        if database.drivername!='postgresql+psycopg' or not database.database: raise ValueError()
        origin=urlsplit(os.environ['QUANTAI_ORIGIN'])
        if origin.scheme!='https' or not origin.hostname or origin.username or origin.password or origin.path not in ('','/') or origin.query or origin.fragment: raise ValueError()
        broker=urlsplit(os.environ['QUANTAI_BROKER_URL'])
        if broker.scheme not in ('redis','rediss') or not broker.hostname: raise ValueError()
        _=broker.port
        _=origin.port
        _=database.port
        root=Path(os.environ.get('QUANTAI_ARTIFACT_ROOT',Path(__file__).resolve().parents[1]/'.tmp/m1-artifacts')).resolve()
        platform=Path(__file__).resolve().parents[1]
        if any(root==platform/name or platform/name in root.parents for name in ('src','public','dist','frontend')): raise ValueError()
    except Exception:
        raise RuntimeError('INVALID_SERVICE_CONFIGURATION') from None


def broker_ready():
    client=None
    try:
        client=redis.Redis.from_url(os.environ['QUANTAI_BROKER_URL'],socket_connect_timeout=2,socket_timeout=2)
        return bool(client.ping())
    except Exception:
        return False
    finally:
        if client: client.close()


def readiness(db,root,include_processes=True):
    expected=ScriptDirectory.from_config(Config(str(Path(__file__).with_name('alembic.ini')))).get_current_head()
    try:
        current=db.scalar(text('SELECT version_num FROM alembic_version'))
        schema=current==expected
    except Exception:
        schema=False
    result=dict(database=True,schema=schema,broker=broker_ready(),artifacts=Path(root).is_dir() and os.access(root,os.R_OK|os.W_OK))
    if include_processes:
        for kind in ('worker','coordinator'):
            result[kind]=bool(schema and db.scalar(text("SELECT EXISTS(SELECT 1 FROM process_heartbeats WHERE kind=:kind AND seen_at>clock_timestamp()-interval '30 seconds')"),dict(kind=kind)))
    return result


if __name__=='__main__':
    import json
    import sys
    from sqlalchemy import create_engine
    try:
        validate_config()
        engine=create_engine(os.environ['QUANTAI_DATABASE_URL'],connect_args={'connect_timeout':3})
        with engine.connect() as db:
            result=readiness(db,os.environ.get('QUANTAI_ARTIFACT_ROOT',Path(__file__).resolve().parents[1]/'.tmp/m1-artifacts'),include_processes='--dependencies-only' not in sys.argv)
        print(json.dumps(result))
        raise SystemExit(0 if all(result.values()) else 1)
    except Exception:
        print('{"ready":false}')
        raise SystemExit(1) from None

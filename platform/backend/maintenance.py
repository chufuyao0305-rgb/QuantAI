"""Explicit, database-bound local upgrade plans. No implicit default database."""
import argparse
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import re
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine,text

import backup
from release_bundle import verify,fingerprint,file_sha
from release_doctor import local_configuration
from runtime import MAINTENANCE_LOCK


def binding(db):
    # Requires the local maintenance role; unavailable identity fails closed.
    value=db.execute(text('SELECT system_identifier::text FROM pg_control_system()')).scalar_one()
    row=db.execute(text('SELECT oid::text,datname FROM pg_database WHERE datname=current_database()')).one()
    return fingerprint(dict(cluster=value,oid=row[0],database=row[1]))


def snapshot(db,release,artifacts):
    manifest=verify(release)
    revision=db.scalar(text('SELECT version_num FROM alembic_version'))
    pending=db.scalar(text("SELECT count(*) FROM tasks WHERE status IN ('queued','running','cancel_requested')"))
    others=db.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND backend_type='client backend' AND pid<>pg_backend_pid()"))
    return dict(schema_version=1,database_binding=binding(db),source_revision=revision,target_revision=manifest['migration_head'],
                target_release=manifest['release_id'],artifact_binding=fingerprint(str(Path(artifacts).resolve())),
                pending_tasks=pending,other_clients=others,disk_sufficient=shutil.disk_usage(artifacts).free>1024**3)


def plan(release,artifacts):
    local_configuration();engine=create_engine(os.environ['QUANTAI_DATABASE_URL'],connect_args={'connect_timeout':3})
    try:
        with engine.connect() as db: result=snapshot(db,release,artifacts)
    finally: engine.dispose()
    result['plan_sha256']=fingerprint(result)
    return result


def upgrade(release,artifacts,expected,destination,container):
    local_configuration()
    manifest=verify(release)
    engine=create_engine(os.environ['QUANTAI_DATABASE_URL'],connect_args={'connect_timeout':3})
    try:
        with engine.begin() as db:
            if not db.scalar(text('SELECT pg_try_advisory_xact_lock(:key)'),dict(key=MAINTENANCE_LOCK)): raise ValueError('RUNTIME_OR_MAINTENANCE_ACTIVE')
            current=snapshot(db,release,artifacts)
            if fingerprint(current)!=expected or current['pending_tasks'] or current['other_clients'] or not current['disk_sufficient']: raise ValueError('UPGRADE_PLAN_CHANGED_OR_BLOCKED')
            config=Config(str(Path(release)/'platform/backend/alembic.ini'))
            from alembic.script import ScriptDirectory
            scripts=ScriptDirectory.from_config(config)
            chain={r.revision for r in scripts.walk_revisions()}
            if current['source_revision'] not in chain: raise ValueError('UNKNOWN_SOURCE_REVISION')
            # SHARE permits pg_dump's ACCESS SHARE and blocks all data writers.
            names=db.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")).all()
            quote=db.dialect.identifier_preparer.quote
            if names: db.execute(text('LOCK TABLE '+','.join('public.'+quote(n) for n in names)+' IN SHARE MODE'))
            from sqlalchemy.engine import make_url
            url=make_url(os.environ['QUANTAI_DATABASE_URL'])
            def dump(stream):
                # Local container must be explicitly named; credentials are
                # passed through the environment, never printed or in argv.
                env=dict(os.environ,PGPASSWORD=url.password or '')
                result=subprocess.run(['docker','exec','-i',container,'pg_dump','-U',url.username or 'postgres','-d',url.database,'-Fc'],stdout=stream,stderr=subprocess.PIPE,env=env)
                if result.returncode: raise ValueError('BACKUP_DUMP_FAILED')
            backup.create(destination,artifacts,dump,metadata=current)
            config.attributes['connection']=db
            command.upgrade(config,manifest['migration_head'])
            if db.scalar(text('SELECT version_num FROM alembic_version'))!=manifest['migration_head']: raise ValueError('UPGRADE_REVISION_MISMATCH')
            if db.scalar(text("SELECT to_regclass('public.release_history') IS NOT NULL")):
                db.execute(text('INSERT INTO release_history(release_id,source_revision,target_revision,database_binding,backup_manifest_sha256) VALUES (:release,:source,:target,:binding,:backup)'),dict(
                    release=manifest['release_id'],source=current['source_revision'],target=manifest['migration_head'],binding=current['database_binding'],backup=file_sha(Path(destination)/'backup-manifest.json')))
        return dict(status='upgraded',release_id=manifest['release_id'],backup_manifest_sha256=file_sha(Path(destination)/'backup-manifest.json'))
    finally: engine.dispose()


def restore(bundle,release,source_binding,container,database,artifacts):
    """Restore into a newly created database and artifact directory only."""
    local_configuration();manifest=backup.verify(bundle);target=verify(release)
    metadata=manifest.get('release_metadata',{})
    if metadata.get('database_binding')!=source_binding or metadata.get('source_revision')!=target['migration_head']: raise ValueError('RESTORE_BINDING_OR_RELEASE_MISMATCH')
    if not re.fullmatch(r'qa_restore_[a-z0-9_]{1,40}',database): raise ValueError('NEW_RESTORE_DATABASE_REQUIRED')
    artifacts=Path(artifacts).absolute()
    if artifacts.exists(): raise ValueError('NEW_RESTORE_ARTIFACT_DIRECTORY_REQUIRED')
    from sqlalchemy.engine import make_url
    url=make_url(os.environ['QUANTAI_DATABASE_URL']);temporary='/tmp/qa-release-'+uuid4().hex+'.dump'
    def docker(*args):
        result=subprocess.run(['docker',*args],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        if result.returncode: raise ValueError('RESTORE_COMMAND_FAILED')
    # createdb refuses an existing name, including an empty database.
    docker('exec',container,'createdb','-U',url.username or 'postgres',database)
    docker('cp',str(Path(bundle)/'database.dump'),container+':'+temporary)
    docker('exec',container,'pg_restore','-U',url.username or 'postgres','-d',database,'--exit-on-error','--single-transaction',temporary)
    backup.inventory(Path(bundle)/'artifacts') # reject links before copy
    shutil.copytree(Path(bundle)/'artifacts',artifacts)
    if backup.inventory(artifacts)!=backup.inventory(Path(bundle)/'artifacts'): raise ValueError('RESTORE_ARTIFACT_MISMATCH')
    engine=create_engine(url.set(database=database),connect_args={'connect_timeout':3})
    try:
        with engine.connect() as db:
            if db.scalar(text('SELECT version_num FROM alembic_version'))!=target['migration_head']: raise ValueError('RESTORE_SCHEMA_MISMATCH')
            count=db.scalar(text("SELECT count(*) FROM pg_tables WHERE schemaname='public'"))
    finally: engine.dispose()
    return dict(status='restored',new_database=True,new_artifacts=True,tables=count,release_id=target['release_id'],source_preserved=True)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('command',choices=['plan','upgrade','restore']);parser.add_argument('--release',required=True);parser.add_argument('--artifacts',required=True)
    parser.add_argument('--plan-sha256');parser.add_argument('--backup');parser.add_argument('--container');parser.add_argument('--source-binding');parser.add_argument('--new-database');args=parser.parse_args()
    try:
        if args.command=='plan': result=plan(args.release,args.artifacts)
        elif args.command=='upgrade':
            if not all((args.plan_sha256,args.backup,args.container)): raise ValueError('EXPLICIT_UPGRADE_ARGUMENTS_REQUIRED')
            result=upgrade(args.release,args.artifacts,args.plan_sha256,args.backup,args.container)
        else:
            if not all((args.backup,args.container,args.source_binding,args.new_database)): raise ValueError('EXPLICIT_RESTORE_ARGUMENTS_REQUIRED')
            result=restore(args.backup,args.release,args.source_binding,args.container,args.new_database,args.artifacts)
        print(json.dumps(result,sort_keys=True))
    except Exception: print('{"error":"MAINTENANCE_OPERATION_FAILED"}');raise SystemExit(1) from None


if __name__=='__main__': main()

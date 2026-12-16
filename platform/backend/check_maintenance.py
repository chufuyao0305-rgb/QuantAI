"""Real 031->032 transaction, protected backup and new-database recovery."""
import json
import os
from pathlib import Path
import shutil
import sys
from uuid import uuid4

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine,text

import backup
from bootstrap import create_admin
import maintenance
import release_bundle as bundle


def package(root,revision,broken=False):
    backend=root/'platform/backend';backend.mkdir(parents=True)
    shutil.copy2(Path(__file__).with_name('alembic.ini'),backend/'alembic.ini')
    migrations = Path(__file__).with_name('migrations')
    bundle.copy_tree(migrations, backend/'migrations')
    scripts = ScriptDirectory(str(migrations))
    allowed = {entry.revision for entry in scripts.walk_revisions(head=revision)}
    for entry in scripts.walk_revisions():
        if entry.revision not in allowed:
            relative = Path(entry.path).resolve().relative_to(migrations.resolve())
            (backend/'migrations'/relative).unlink()
    if broken:
        p=backend/'migrations/versions/032_release_history.py'
        p.write_text(p.read_text().replace("def upgrade():","def upgrade():\n    op.execute('CREATE TABLE rollback_probe(id int)')\n    op.execute('SELECT nonexistent_release_function()')"))
    data=dict(schema_version=1,migration_head=revision,immutable_roots=['platform/backend'],files={'platform/backend/'+k:v for k,v in bundle.files(backend).items()})
    data['release_id']=bundle.fingerprint(data);(root/'release.json').write_text(json.dumps(data));bundle.verify(root)


def main():
    engine=create_engine(os.environ['QUANTAI_DATABASE_URL'])
    if engine.url.database!='qa_test' or engine.url.host!='127.0.0.1': raise ValueError('ISOLATED_DATABASE_REQUIRED')
    root=Path(os.environ['QUANTAI_ARTIFACT_ROOT'])/('m5a-maintenance-'+uuid4().hex);root.mkdir()
    artifacts=root/'artifacts';artifacts.mkdir();(artifacts/'fixture.bin').write_bytes(b'preserved synthetic artifact')
    os.environ['QUANTAI_ARTIFACT_ROOT']=str(artifacts)
    old=root/'release031';new=root/'release032';broken=root/'broken032'
    package(old,'031_news_alerts');package(new,'032_release_history');package(broken,'032_release_history',True)
    config = Config(str(old/'platform/backend/alembic.ini'))
    with engine.begin() as db:
        config.attributes['connection'] = db
        command.upgrade(config, 'head')
        create_admin(db, 'release-'+uuid4().hex, os.environ['QUANTAI_TEST_PASSWORD'], 'Synthetic release test')
    engine.dispose()
    p=maintenance.plan(new,artifacts)
    assert p['source_revision']=='031_news_alerts' and p['other_clients']==0 and p['pending_tasks']==0, (
        p['source_revision'], p['other_clients'], p['pending_tasks'])
    # Wrong digest must fail before a backup is created.
    rejected=root/'rejected'
    try: maintenance.upgrade(new,artifacts,'0'*64,rejected,os.environ['QA_TEST_CONTAINER'])
    except ValueError: pass
    else: raise AssertionError('bad plan accepted')
    assert not rejected.exists()
    failed=root/'failed-backup';bad=maintenance.plan(broken,artifacts)
    try: maintenance.upgrade(broken,artifacts,bad['plan_sha256'],failed,os.environ['QA_TEST_CONTAINER'])
    except Exception: pass
    else: raise AssertionError('broken migration accepted')
    backup.verify(failed)
    with engine.connect() as db:
        assert db.scalar(text('SELECT version_num FROM alembic_version'))=='031_news_alerts'
        assert not db.scalar(text("SELECT to_regclass('rollback_probe') IS NOT NULL"))
        assert db.scalar(text('SELECT count(*) FROM users'))==1
    engine.dispose()
    p=maintenance.plan(new,artifacts);destination=root/'successful-backup'
    result=maintenance.upgrade(new,artifacts,p['plan_sha256'],destination,os.environ['QA_TEST_CONTAINER'])
    with engine.connect() as db:
        assert db.scalar(text('SELECT version_num FROM alembic_version'))=='032_release_history'
        assert db.scalar(text('SELECT count(*) FROM release_history'))==1
    engine.dispose()
    restore_database='qa_restore_'+uuid4().hex
    restore_artifacts=root/'restored-artifacts'
    try:
        maintenance.restore(destination,old,'0'*64,os.environ['QA_TEST_CONTAINER'],restore_database,restore_artifacts)
    except ValueError as exc:
        assert str(exc)=='RESTORE_BINDING_OR_RELEASE_MISMATCH'
    else:
        raise AssertionError('wrong source database binding accepted')
    assert not restore_artifacts.exists()
    restored=maintenance.restore(destination,old,p['database_binding'],os.environ['QA_TEST_CONTAINER'],restore_database,restore_artifacts)
    assert (root/'restored-artifacts/fixture.bin').read_bytes()==(artifacts/'fixture.bin').read_bytes()
    report=dict(status='passed',transactional_ddl_rollback=True,backup_verified=True,old_release_new_database_restore=restored['status']=='restored',wrong_plan_rejected=True,wrong_source_binding_rejected=True,source_preserved=True)
    (root/'evidence.json').write_text(json.dumps(report,indent=2));print(json.dumps(report));print(root/'evidence.json');engine.dispose()


if __name__=='__main__': main()

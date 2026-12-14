"""Verify isolated database restore and artifact copy without logging data."""
import os
import sys
from uuid import uuid4
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil
import json
import time
from hashlib import sha256
from sqlalchemy import create_engine, text

source = create_engine(os.environ["QUANTAI_DATABASE_URL"])
assert source.url.database == "qa_test"
if sys.argv[1:] == ['prepare']:
    from bootstrap import create_admin
    import tasks
    import worker
    with source.begin() as db:
        user, space = create_admin(db, 'restore-' + uuid4().hex, os.environ['QUANTAI_TEST_PASSWORD'], 'Recovery fixture')
        task, _ = tasks.submit(db, space, user, uuid4(), None, source='fixture')
    worker.execute.run(str(task), 1)
    with source.connect() as db:
        assert db.scalar(text("SELECT status FROM tasks WHERE id=:id"),dict(id=task)) == 'succeeded'
    print('Recovery synthetic snapshot prepared')
    raise SystemExit(0)
validation_started = time.perf_counter()
restored = create_engine(source.url.set(database="qa_restore"))
row_count = 0
with source.connect() as a, restored.connect() as b:
    names = a.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")).all()
    assert names == b.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")).all()
    for name in names:
        assert name.isidentifier()
        statement = text(f'SELECT to_jsonb(t)::text FROM "{name}" t ORDER BY 1')
        source_rows = a.scalars(statement).all()
        assert source_rows == b.scalars(statement).all(), "Restored table differs"
        row_count += len(source_rows)
root = Path(os.environ.get("QUANTAI_RESTORE_ARTIFACT_ROOT", os.environ["QUANTAI_ARTIFACT_ROOT"])).resolve()
assert root.is_dir() and (root.name.startswith("m1-check-") or (root.name == "artifacts" and root.parent.name.startswith("m1-check-")))
with TemporaryDirectory(prefix="restore-check-", dir=root.parent) as temp:
    copy = Path(temp) / "artifacts"
    shutil.copytree(root, copy)
    files = sorted(p.relative_to(root) for p in root.rglob("*") if p.is_file())
    assert files, "No artifact recovery evidence"
    for path in files:
        assert sha256((root/path).read_bytes()).digest() == sha256((copy/path).read_bytes()).digest()
    # Exercise the application against the restored database and copied files.
    os.environ['QUANTAI_DATABASE_URL'] = restored.url.render_as_string(hide_password=False)
    os.environ['QUANTAI_ARTIFACT_ROOT'] = str(copy)
    from fastapi.testclient import TestClient
    from app import app
    with restored.connect() as db:
        login = db.scalar(text("SELECT login FROM users WHERE login LIKE 'restore-%' LIMIT 1"))
    client = TestClient(app, base_url='https://testserver', client=('restore-check',50000))
    client.headers.update({'Origin':os.environ['QUANTAI_ORIGIN'], 'X-CSRF-Token':client.get('/api/v1/auth/csrf').json()['data']['csrf']})
    assert client.post('/api/v1/auth/login',json=dict(login=login,password=os.environ['QUANTAI_TEST_PASSWORD'])).status_code == 200
    versions = client.get('/api/v1/snapshots').json()['data']['items']
    assert len(versions) == 1 and versions[0]['current']
    assert client.get('/api/v1/artifacts/'+versions[0]['artifact_id']+'/download').content[:4] == b'PAR1'
    bars = client.get('/api/v1/instruments/'+versions[0]['instrument_id']+'/bars')
    assert bars.status_code == 200 and len(bars.json()['data']['items']) == 3
print("Isolated database, artifact copy and restored application reads verified")
if os.environ.get('QUANTAI_RESTORE_STARTED_AT'):
    from recovery_report import build
    manifest = json.loads((root.parent/'backup-manifest.json').read_text(encoding='utf-8'))
    report = build(manifest, restore_started_at=os.environ['QUANTAI_RESTORE_STARTED_AT'],
                   restore_seconds=float(os.environ['QUANTAI_RESTORE_SECONDS']),
                   validation_seconds=time.perf_counter()-validation_started,
                   table_count=len(names), row_count=row_count, artifact_count=len(files),
                   artifact_bytes=sum((root/path).stat().st_size for path in files))
    # Keep this outside the verified backup bundle so its inventory stays valid.
    destination = root.parent.with_name(root.parent.name+'-recovery.json')
    with destination.open('x', encoding='utf-8') as output:
        json.dump(report, output, sort_keys=True)
    print(json.dumps(report, sort_keys=True))

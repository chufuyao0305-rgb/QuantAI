import json
import pytest
from backup import create
from retention import preview, execute


def test_preview_orders_verified_backups_without_deleting(tmp_path):
    source = tmp_path/'source'; source.mkdir()
    root = tmp_path/'bundles'; root.mkdir()
    for name, date in [('new', '2026-12-14'), ('old', '2026-12-13')]:
        target = create(root/name, source, lambda stream: stream.write(b'dump'))
        manifest_path = target/'backup-manifest.json'
        manifest = json.loads(manifest_path.read_text())
        manifest['completed_at'] = date+'T00:00:00+00:00'
        manifest_path.write_text(json.dumps(manifest))
    broken = root/'broken'; broken.mkdir()
    (broken/'backup-manifest.json').write_text('{}')
    result = preview(root, 1)
    assert result['retained'] == ['new']
    assert result['cleanup_candidates'] == ['old']
    assert result['excluded_unverified'] == ['broken']
    assert result['deletion_performed'] is False
    assert (root/'old'/'database.dump').read_bytes() == b'dump'
    (root/'new'/'database.dump').write_bytes(b'corrupt')
    result = preview(root, 1)
    assert result['retained'] == ['old']
    assert result['cleanup_candidates'] == []
    assert result['excluded_unverified'] == ['broken', 'new']


@pytest.mark.parametrize('keep', [0, -1, True, 1.5])
def test_invalid_keep(tmp_path, keep):
    with pytest.raises(ValueError):
        preview(tmp_path, keep)


def test_execute_deletes_only_candidates_and_writes_ledger(tmp_path):
    source = tmp_path/'source'; source.mkdir()
    root = tmp_path/'bundles'; root.mkdir()
    for name, date in [('new', '2026-12-14'), ('mid', '2026-12-13'), ('old', '2026-12-12')]:
        target = create(root/name, source, lambda stream: stream.write(b'dump'))
        manifest = json.loads((target/'backup-manifest.json').read_text())
        manifest['completed_at'] = date + 'T00:00:00+00:00'
        (target/'backup-manifest.json').write_text(json.dumps(manifest))
    broken = root/'broken'; broken.mkdir()
    (broken/'backup-manifest.json').write_text('{}')
    ledger = tmp_path/'ledger.json'
    result = execute(root, 1, ledger)
    assert result['deletion_performed'] is True
    assert result['retained'] == ['new']
    assert {d['name'] for d in result['deleted']} == {'mid', 'old'}
    assert result['excluded_unverified'] == ['broken']
    assert (root/'new').is_dir()
    assert not (root/'mid').exists() and not (root/'old').exists()
    assert (root/'broken').is_dir()
    record = json.loads(ledger.read_text())
    assert record['retained'] == ['new'] and record['deleted'] == result['deleted']
    after = preview(root, 1)
    assert after['cleanup_candidates'] == [] and after['retained'] == ['new']


def test_execute_refuses_linked_bundle(tmp_path):
    import os
    source = tmp_path/'source'; source.mkdir()
    root = tmp_path/'bundles'; root.mkdir()
    create(root/'a', source, lambda stream: stream.write(b'dump'))
    link = root/'b'
    try:
        os.symlink(root/'a', link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip('Symlink creation unavailable')
    result = preview(root, 1)
    assert 'b' in result['excluded_unverified']
    assert result['cleanup_candidates'] == []

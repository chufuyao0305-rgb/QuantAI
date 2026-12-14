from pathlib import Path
import pytest
from backup import create, verify


def test_bundle_integrity_and_no_overwrite(tmp_path):
    artifacts=tmp_path/'source'; artifacts.mkdir(); (artifacts/'bars').write_bytes(b'sample')
    target=tmp_path/'backup'
    create(target,artifacts,lambda stream: stream.write(b'dump'))
    verify(target)
    with pytest.raises(ValueError):
        create(target,artifacts,lambda stream: stream.write(b'other'))
    (target/'artifacts'/'bars').write_bytes(b'altered')
    with pytest.raises(ValueError): verify(target)


def test_mutation_does_not_publish(tmp_path):
    artifacts=tmp_path/'source'; artifacts.mkdir(); (artifacts/'bars').write_bytes(b'before')
    def dump(stream):
        stream.write(b'dump'); (artifacts/'bars').write_bytes(b'changed')
    with pytest.raises(ValueError): create(tmp_path/'backup',artifacts,dump)
    assert not (tmp_path/'backup'/'backup-manifest.json').exists()

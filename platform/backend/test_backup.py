from pathlib import Path
import pytest
from backup import create, verify, keygen, encrypt, decrypt, _gpg_binary


def _gpg_available():
    try:
        _gpg_binary()
        return True
    except ValueError:
        return False


requires_gpg = pytest.mark.skipif(not _gpg_available(), reason='GPG binary not available')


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


@requires_gpg
def test_encrypt_decrypt_roundtrip_keeps_key_out_of_bundle(tmp_path):
    artifacts = tmp_path/'source'; artifacts.mkdir(); (artifacts/'bars').write_bytes(b'sample')
    bundle = tmp_path/'backup'
    create(bundle, artifacts, lambda stream: stream.write(b'dump'))
    key = tmp_path/'backup.key'
    keygen(key)
    passphrase = key.read_text().strip()
    archive = tmp_path/'backup.gpg'
    encrypt(bundle, archive, key)
    assert archive.is_file()
    assert passphrase.encode() not in archive.read_bytes()
    restored = tmp_path/'restored'
    decrypt(archive, restored, key)
    verify(restored)
    assert (restored/'database.dump').read_bytes() == b'dump'
    assert (restored/'artifacts'/'bars').read_bytes() == b'sample'


def test_encrypt_requires_verified_bundle_and_external_key(tmp_path):
    artifacts = tmp_path/'source'; artifacts.mkdir()
    bundle = tmp_path/'backup'
    create(bundle, artifacts, lambda stream: stream.write(b'dump'))
    (bundle/'artifacts').rmdir(); (bundle/'artifacts').mkdir(); (bundle/'artifacts'/'x').write_bytes(b'x')
    with pytest.raises(ValueError):
        encrypt(bundle, tmp_path/'out.gpg', tmp_path/'missing.key')
    key = tmp_path/'backup.key'; keygen(key)
    with pytest.raises(ValueError):
        encrypt(bundle, tmp_path/'out.gpg', key)  # bundle no longer verifies
    with pytest.raises(ValueError):
        decrypt(tmp_path/'nope.gpg', tmp_path/'out', key)

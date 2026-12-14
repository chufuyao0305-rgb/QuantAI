import pytest
from capacity import measure


def test_synthetic_measurement_and_cleanup(tmp_path):
    result = measure(tmp_path, files=3, kib=2)
    assert result['sample'] == dict(artifact_files=3, artifact_bytes=6144)
    assert result['create_seconds'] > 0 and result['verify_seconds'] > 0
    assert result['production_capacity'] is None
    assert result['includes_database_dump'] is False
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize('files,kib', [(0,1), (257,1), (1,0), (1,1025), (True,1)])
def test_bounded_sample(tmp_path, files, kib):
    with pytest.raises(ValueError):
        measure(tmp_path, files=files, kib=kib)
    assert list(tmp_path.iterdir()) == []

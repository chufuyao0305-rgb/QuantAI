import pytest
from check_capacity import summarize


def test_percentiles():
    result = summarize(list(range(1,21)), 10)
    assert result['p50_seconds'] == 10
    assert result['p95_seconds'] == 19
    assert result['operations_per_second'] == 2


@pytest.mark.parametrize('samples,elapsed', [([],1), ([1],0), ([float('nan')],1), ([-1],1)])
def test_invalid_measurements(samples, elapsed):
    with pytest.raises(ValueError):
        summarize(samples, elapsed)

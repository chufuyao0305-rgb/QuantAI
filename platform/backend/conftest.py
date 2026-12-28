"""Automated suites never reach the real provider: model calls go to the loopback test double."""
import os

import pytest


@pytest.fixture(scope='session', autouse=True)
def deepseek_test_double():
    if os.environ.get('QUANTAI_DEEPSEEK_BASE_URL'):
        yield
        return
    import deepseek_test_double
    server = deepseek_test_double.serve()
    os.environ.update(QUANTAI_DEEPSEEK_BASE_URL=f'http://127.0.0.1:{server.server_port}',
                      DEEPSEEK_API_KEY='test-double-key', QUANTAI_TRADINGAGENTS_LIVE_ENABLED='1',
                      QUANTAI_LIVE_MODELS_ENABLED='1')
    yield
    server.shutdown()


@pytest.fixture(autouse=True)
def reset_test_double():
    yield
    import deepseek_test_double
    deepseek_test_double.behave()

"""Versioned fixed factor set used by the local synthetic training adapter."""
from hashlib import sha256
import json

FEATURES = {
    'return_1': 'close[t] / close[t-1] - 1',
    'return_3': 'close[t] / close[t-3] - 1',
    'intraday': 'close[t] / open[t] - 1',
    'range': '(high[t] - low[t]) / open[t]',
}
FACTOR_SPEC = dict(name='synthetic_ohlcv_factors_v1', expressions=FEATURES,
                   window_sessions=3, available_at='session_close_15:00_Asia/Shanghai',
                   source='versioned_synthetic_ohlcv', label='close[t+1] / open[t+1] - 1')
FACTOR_VERSION = sha256(json.dumps(FACTOR_SPEC, sort_keys=True, separators=(',', ':')).encode()).hexdigest()

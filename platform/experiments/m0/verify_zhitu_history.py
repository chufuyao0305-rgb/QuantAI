"""Replay a local Zhitu capture into an immutable research-only Qlib snapshot."""
from __future__ import annotations

import argparse
from datetime import date, datetime
from hashlib import sha256 as hash_bytes
import importlib.metadata
import json
import math
from pathlib import Path
import re
import shutil
import tempfile

import numpy as np
import pandas as pd

import verify_qlib_pipeline as qlib_experiment
from verify_qlib_pipeline import dump_qlib, encoded, file_hashes, sha256
from zhitu_history_capture import ROUTES
from zhitu_probe import HISTORY_WINDOW, MAX_BYTES, PLATFORM, ProbeError

SOURCE_FIELDS = {'o': 'open', 'h': 'high', 'l': 'low', 'c': 'close', 'pc': 'previous_close'}
PRICE_FIELDS = [f'{basis}_{field}' for basis in ('raw', 'br') for field in SOURCE_FIELDS.values()]
QLIB_FIELDS = [*PRICE_FIELDS, 'volume_shares']
SYMBOL = 'SZ000001'
INSTRUMENT_ID = 'CN:SZ:000001'
ACTION_DATE = date(2025, 6, 12)
RESTRICTIONS = [
    'sample_trading_dates_are_observed_not_exchange_calendar',
    'vendor_historical_availability_and_revision_times_unknown',
    'vendor_adjustment_anchor_and_corporate_action_factor_unverified',
    'volume_unit_inferred_from_this_unadjusted_sample',
    'no_strict_or_exploratory_execution_with_this_snapshot',
]


def number(row: dict, field: str, *, positive: bool = True) -> float:
    value = row.get(field)
    if (type(value) not in (int, float) or not math.isfinite(value)
            or (value <= 0 if positive else value < 0)):
        raise ProbeError(f'HISTORY_NUMBER_INVALID:{field}')
    return float(value)


def normalize(payload: object) -> dict[date, dict]:
    if not isinstance(payload, list) or not payload or len(payload) > 10:
        raise ProbeError('HISTORY_EMPTY_OR_INVALID')
    start, end = (datetime.strptime(HISTORY_WINDOW[key], '%Y%m%d').date() for key in ('st', 'et'))
    bars = {}
    for row in payload:
        if not isinstance(row, dict):
            raise ProbeError('HISTORY_ROW_INVALID')
        timestamp = row.get('t')
        if not isinstance(timestamp, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', timestamp):
            raise ProbeError('HISTORY_DATE_INVALID')
        try:
            session = date.fromisoformat(timestamp)
        except ValueError:
            raise ProbeError('HISTORY_DATE_INVALID') from None
        if not start <= session <= end:
            raise ProbeError('HISTORY_OUTSIDE_WINDOW')
        if session in bars:
            raise ProbeError('HISTORY_DUPLICATE_SESSION')
        if type(row.get('sf')) not in (int, float) or row['sf'] != 0:
            raise ProbeError('HISTORY_SUSPENSION_UNSUPPORTED')
        prices = {name: number(row, field) for field, name in SOURCE_FIELDS.items()}
        if any(not prices['low'] <= prices[field] <= prices['high'] for field in ('open', 'close')):
            raise ProbeError('HISTORY_OHLC_INVALID')
        bars[session] = {**prices, 'volume': number(row, 'v'), 'amount': number(row, 'a')}
    return bars


def align_sample(raw: dict[date, dict], adjusted: dict[date, dict]) -> pd.DataFrame:
    if (set(raw) != set(adjusted) or ACTION_DATE not in raw
            or not any(day < ACTION_DATE for day in raw) or not any(day > ACTION_DATE for day in raw)):
        raise ProbeError('HISTORY_SESSION_COVERAGE_MISMATCH')
    # Given CNY turnover, infer whether raw v is shares or lots. Check every bar
    # against the raw price envelope to avoid importing the quote endpoint's unit.
    candidates = [scale for scale in (1, 100) if all(
        bar['low'] <= bar['amount'] / (bar['volume'] * scale) <= bar['high'] for bar in raw.values()
    )]
    if len(candidates) != 1:
        raise ProbeError('HISTORY_VOLUME_UNIT_UNVERIFIED')
    scale = candidates[0]
    rows = []
    for session in sorted(raw):
        left, right = raw[session], adjusted[session]
        if left['volume'] != right['volume'] or left['amount'] != right['amount']:
            raise ProbeError('HISTORY_VOLUME_OR_AMOUNT_MISMATCH')
        shares = left['volume'] * scale
        if not shares.is_integer() or shares > 2**53:
            raise ProbeError('HISTORY_SHARE_COUNT_INVALID')
        rows.append({'instrument_id': SYMBOL, 'market_instrument_id': INSTRUMENT_ID,
                     'date': pd.Timestamp(session), 'source_volume': left['volume'],
                     'amount_cny': left['amount'], 'volume_shares': int(shares),
                     **{f'raw_{field}': left[field] for field in SOURCE_FIELDS.values()},
                     **{f'br_{field}': right[field] for field in SOURCE_FIELDS.values()}})
    return pd.DataFrame(rows)


def read_capture(capture: Path) -> tuple[dict, dict]:
    metadata = json.loads((capture / 'capture.json').read_text(encoding='utf-8'))
    if (metadata['schema_version'] != 1 or metadata['source'] != 'zhitu'
            or metadata['provider_code'] != '000001.SZ' or metadata['window'] != HISTORY_WINDOW
            or set(metadata['responses']) != set(ROUTES)):
        raise ProbeError('HISTORY_CAPTURE_INVALID')
    payloads = {}
    for basis, route in ROUTES.items():
        response = metadata['responses'][basis]
        file = capture / f'{basis}.json'
        with file.open('rb') as stream:
            raw = stream.read(MAX_BYTES + 1)
        if (response['endpoint'] != route or len(raw) > MAX_BYTES
                or response['sha256'] != hash_bytes(raw).hexdigest()):
            raise ProbeError('HISTORY_CAPTURE_INTEGRITY_FAILED')
        fetched = datetime.fromisoformat(response['fetched_at'])
        if fetched.utcoffset() is None or fetched.date() <= date(2025, 6, 18):
            raise ProbeError('HISTORY_FETCH_TIME_INVALID')
        payloads[basis] = json.loads(raw)
    return metadata, payloads


def verify_provider(snapshot: Path, frame: pd.DataFrame, output: Path) -> None:
    import qlib
    from qlib.data import D

    qlib.init(provider_uri=str(snapshot / 'provider'), region='cn', kernels=1,
              expression_cache=None, dataset_cache=None,
              exp_manager={'class': 'MLflowExpManager', 'module_path': 'qlib.workflow.expm',
                           'kwargs': {'uri': (output / 'mlruns').as_uri(), 'default_exp_name': 'm0-zhitu-history'}})
    from_parquet = pd.read_parquet(snapshot / 'bars.parquet')
    pd.testing.assert_frame_equal(frame, from_parquet)
    dates = pd.DatetimeIndex(frame.date.array)
    actual = D.features([SYMBOL], [f'${name}' for name in QLIB_FIELDS], dates[0], dates[-1])
    expected = frame.set_index(['instrument_id', 'date'])[QLIB_FIELDS]
    expected.index.names = ['instrument', 'datetime']
    pd.testing.assert_index_equal(actual.index, expected.index)
    np.testing.assert_array_equal(actual.to_numpy(), expected.to_numpy().astype('float32'))
    pd.testing.assert_index_equal(pd.DatetimeIndex(D.calendar()), dates)
    if D.list_instruments(D.instruments('all'), as_list=True) != [SYMBOL]:
        raise ProbeError('HISTORY_QLIB_INSTRUMENT_MISMATCH')


def validate_snapshot(snapshot: Path, version: str, identity: dict) -> dict:
    manifest = json.loads((snapshot / 'manifest.json').read_text(encoding='utf-8'))
    if (manifest['version'] != version or manifest['identity'] != identity
            or manifest['files'] != file_hashes(snapshot)):
        raise ProbeError('HISTORY_SNAPSHOT_INTEGRITY_FAILED')
    return manifest


def run(capture: Path, output: Path) -> dict:
    capture_metadata, payloads = read_capture(capture)
    bars = {basis: normalize(payload) for basis, payload in payloads.items()}
    if any(len(bars[basis]) != capture_metadata['responses'][basis]['rows'] for basis in ROUTES):
        raise ProbeError('HISTORY_CAPTURE_ROW_COUNT_MISMATCH')
    frame = align_sample(bars['n'], bars['br'])
    dump_script = PLATFORM.parent / 'references' / 'qlib' / 'scripts' / 'dump_bin.py'
    identity = {'schema_version': 1, 'capture': capture_metadata, 'dump_sha256': sha256(dump_script),
                'adapter_sha256': sha256(Path(__file__)),
                'dump_wrapper_sha256': sha256(Path(qlib_experiment.__file__)),
                'dependency_lock_sha256': sha256(Path(__file__).with_name('requirements-qlib-win-py312.lock.txt')),
                'package_versions': {p: importlib.metadata.version(p) for p in ('pyqlib', 'pandas', 'pyarrow')}}
    version = hash_bytes(encoded(identity)).hexdigest()
    snapshots = output / 'snapshots'
    snapshots.mkdir(parents=True, exist_ok=True)
    destination = snapshots / version
    if destination.exists():
        manifest = validate_snapshot(destination, version, identity)
        verify_provider(destination, frame, output)
        validate_snapshot(destination, version, identity)
        return manifest

    before = frame[frame.date < pd.Timestamp(ACTION_DATE)].iloc[-1]
    on = frame[frame.date == pd.Timestamp(ACTION_DATE)].iloc[0]
    with tempfile.TemporaryDirectory(prefix='zhitu-pending-', dir=output) as directory:
        pending = Path(directory)
        frame.to_parquet(pending / 'bars.parquet', index=False)
        dump_qlib(frame, pending, dump_script, QLIB_FIELDS)
        files = file_hashes(pending)
        verify_provider(pending, frame, output)
        if files != file_hashes(pending):
            raise ProbeError('HISTORY_PROVIDER_MUTATED')
        manifest = {
            'status': 'passed', 'version': version, 'identity': identity, 'files': files,
            'data_kind': 'real_provider_daily_bars', 'source': 'zhitu', 'rows': len(frame),
            'instrument_mapping': {INSTRUMENT_ID: SYMBOL}, 'currency': 'CNY',
            'observed_time_basis': 'Asia/Shanghai trading date; historical available_at unknown',
            'source_to_shares_multiplier': int(frame.volume_shares.iloc[0] / frame.source_volume.iloc[0]),
            'qlib_fields': QLIB_FIELDS, 'strict_backtest_ready': False, 'restrictions': RESTRICTIONS,
            'comparison': {'action_date': ACTION_DATE.isoformat(),
                           'raw_previous_close_differs_from_prior_close': bool(on.raw_previous_close != before.raw_close),
                           'adjusted_to_raw_close_ratio_changed': bool(not np.isclose(
                               on.br_close / on.raw_close, before.br_close / before.raw_close))},
        }
        shutil.copytree(pending, destination)
        with (destination / 'manifest.json').open('xb') as commit:
            commit.write(encoded(manifest))
    return validate_snapshot(destination, version, identity)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture_id', help='Capture ID printed by zhitu_history_capture.py')
    args = parser.parse_args()
    if not re.fullmatch('[0-9a-f]{32}', args.capture_id):
        parser.error('Invalid capture ID')
    directory = PLATFORM / '.tmp' / 'zhitu-history'
    result = run(directory / 'captures' / args.capture_id, directory)
    print(json.dumps({key: result[key] for key in ('status', 'rows', 'version', 'source_to_shares_multiplier',
                                                   'comparison', 'strict_backtest_ready')}, indent=2))

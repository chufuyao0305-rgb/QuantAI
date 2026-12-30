"""Formal Qlib snapshot, validation, and execution pipeline (decoupled from experiments/m0)."""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
FIELDS = ['open', 'high', 'low', 'close', 'volume', 'factor']
RESTRICTIONS = [
    'synthetic_prices_and_calendar_not_market_evidence',
    'no_corporate_actions_factor_is_one',
    'PIT_and_historical_universe_unverified',
    'T_plus_1_delisting_and_board_specific_rules_unverified',
    'example_fees_no_tax_or_slippage_model',
    'rule_based_signal_not_trained_model_prediction',
]
CONFIG = {
    'schema_version': 1, 'mode': 'exploratory', 'data_kind': 'synthetic_ohlcv',
    'price_basis': 'raw_CNY', 'volume_unit': 'shares', 'timezone': 'Asia/Shanghai',
    'signal': 'close_t / close_t_minus_1 - 1; observed after close; trade next session open',
    'account': 100000.0, 'topk': 2, 'n_drop': 1,
    'benchmark': 'synthetic_zero_return_series',
    'exchange': {'deal_price': 'open', 'open_cost': 0.0005, 'close_cost': 0.0015,
                 'min_cost': 5.0, 'trade_unit': 100, 'limit_threshold': 0.095},
    'restrictions': RESTRICTIONS,
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def runtime_lock_sha256() -> str:
    version = f'{sys.version_info.major}{sys.version_info.minor}'
    target = 'linux' if platform.system() == 'Linux' else 'win'
    for base in (Path(__file__).parent, ROOT / 'experiments' / 'm0'):
        lock = base / f'requirements-qlib-{target}-py{version}.lock.txt'
        if lock.is_file():
            return sha256(lock)
    # Fallback digest of installed core versions when lockfile is absent on custom Linux builds
    pkgs = {name: importlib.metadata.version(name) for name in ('pyqlib', 'lightgbm', 'pandas', 'numpy', 'scikit-learn')
            if importlib.util.find_spec(name.replace('pyqlib', 'qlib').replace('scikit-learn', 'sklearn')) is not None}
    return hashlib.sha256(encoded(pkgs)).hexdigest()


def encoded(value) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode('utf-8')


def require_mode(mode: str) -> None:
    if mode != 'exploratory':
        raise ValueError('STRICT_UNAVAILABLE: PIT, universe and market rules are unverified')


def make_fixture() -> pd.DataFrame:
    rows = []
    dates = pd.bdate_range('2024-01-02', periods=48)
    for j in range(4):
        for i, dt in enumerate(dates):
            opening = round(10 + j * 3 + i * 0.015 + 0.4 * np.sin((i + j * 3) / 3), 2)
            closing = round(opening + 0.12 * np.cos((i + j * 2) / 2), 2)
            rows.append({
                'instrument_id': f'SYNTH_{j}', 'date': dt,
                'open': opening, 'high': max(opening, closing) + 0.1,
                'low': min(opening, closing) - 0.1, 'close': closing,
                'volume': 100000 + i * 1000, 'factor': 1.0,
            })
    return pd.DataFrame(rows)


def validate_frame(frame: pd.DataFrame, volume_unit: str, *, allow_cn: bool = False) -> pd.DataFrame:
    if volume_unit != 'shares':
        raise ValueError('VOLUME_UNIT_UNKNOWN')
    columns = ['instrument_id', 'date', *FIELDS]
    if frame.empty or set(frame.columns) != set(columns):
        raise ValueError('SCHEMA_INVALID')
    result = frame[columns].copy()
    pattern = r'(SYNTH_[0-9]+|(SH|SZ|BJ)[0-9]{6})' if allow_cn else r'SYNTH_[0-9]+'
    if not result.instrument_id.map(lambda x: isinstance(x, str) and bool(re.fullmatch(pattern, x))).all():
        raise ValueError('SYNTHETIC_ID_REQUIRED')
    try:
        dates = pd.to_datetime(result.date, errors='raise')
        if dates.dt.tz is not None or dates.isna().any() or not dates.eq(dates.dt.normalize()).all():
            raise ValueError('DATE_INVALID')
        result['date'] = dates
    except (TypeError, AttributeError) as exc:
        raise ValueError('DATE_INVALID') from exc
    if result.duplicated(['instrument_id', 'date']).any():
        raise ValueError('DUPLICATE_BAR')
    for field in FIELDS:
        if not pd.api.types.is_numeric_dtype(result[field]) or pd.api.types.is_bool_dtype(result[field]):
            raise ValueError(f'NUMERIC_INVALID:{field}')
        if not np.isfinite(result[field].to_numpy(dtype=float)).all():
            raise ValueError(f'NON_FINITE:{field}')
    if (result[['open', 'high', 'low', 'close']] <= 0).any().any():
        raise ValueError('PRICE_INVALID')
    if (result.volume < 0).any() or not result.volume.eq(np.floor(result.volume)).all():
        raise ValueError('VOLUME_INVALID')
    if not result.factor.eq(1.0).all():
        raise ValueError('CORPORATE_ACTION_UNSUPPORTED')
    if (result.high < result[['open', 'close', 'low']].max(axis=1)).any() or (result.low > result[['open', 'close', 'high']].min(axis=1)).any():
        raise ValueError('OHLC_INVALID')
    calendars = [tuple(group.date.sort_values()) for _, group in result.groupby('instrument_id')]
    if len(set(calendars)) != 1 or len(calendars[0]) < 4:
        raise ValueError('CALENDAR_COVERAGE_INVALID')
    return result.sort_values(['instrument_id', 'date']).reset_index(drop=True)


def file_hashes(directory: Path) -> dict:
    return {p.relative_to(directory).as_posix(): sha256(p)
            for p in sorted(directory.rglob('*')) if p.is_file() and p.name != 'manifest.json'}


def verify_snapshot(directory: Path) -> dict:
    manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
    if manifest['files'] != file_hashes(directory):
        raise ValueError('SNAPSHOT_INTEGRITY_FAILED')
    identity = {key: manifest[key] for key in ('input_sha256', 'dump_script_sha256', 'config', 'pyqlib')}
    if manifest['version'] != hashlib.sha256(encoded(identity)).hexdigest():
        raise ValueError('SNAPSHOT_IDENTITY_FAILED')
    return manifest


def dump_qlib(frame: pd.DataFrame, pending: Path, dump_script: Path, fields: list[str]) -> None:
    csv_dir = pending / 'csv'
    csv_dir.mkdir()
    for symbol, group in frame.groupby('instrument_id', sort=True):
        group.to_csv(csv_dir / f'{symbol}.csv', columns=['date', *fields], index=False)
    completed = subprocess.run([
        sys.executable, str(dump_script), 'dump_all', '--data_path', str(csv_dir),
        '--qlib_dir', str(pending / 'provider'), '--include_fields', ','.join(fields),
        '--max_workers', '1',
    ], capture_output=True, text=True, timeout=120)
    if completed.returncode:
        raise RuntimeError(f'QLIB_DUMP_FAILED: exit={completed.returncode}; {completed.stderr[-2000:]}')
    expected = ['provider/calendars/day.txt', 'provider/instruments/all.txt'] + [
        f'provider/features/{symbol.lower()}/{field}.day.bin'
        for symbol in frame.instrument_id.unique() for field in fields
    ]
    if any(not (pending / name).is_file() for name in expected):
        raise RuntimeError('QLIB_DUMP_INCOMPLETE')


def publish_snapshot(frame: pd.DataFrame, output: Path, dump_script: Path, *, allow_cn: bool = False) -> Path:
    frame = validate_frame(frame, CONFIG['volume_unit'], allow_cn=allow_cn)
    config = CONFIG
    if allow_cn:
        if not frame.instrument_id.str.fullmatch(r'(SH|SZ|BJ)[0-9]{6}').all():
            raise ValueError('REAL_A_SHARE_REQUIRED')
        config = dict(CONFIG, mode='point_in_time', data_kind='pit_real_ohlcv',
                      price_basis='registered_pit', signal='frozen_model_score', benchmark='equal_weight_universe_close_to_close',
                      restrictions=['point_in_time_bounded','not_investment_advice'])
    identity = {
        'input_sha256': hashlib.sha256(frame.to_csv(index=False, float_format='%.10g').encode()).hexdigest(),
        'dump_script_sha256': sha256(dump_script), 'config': config,
        'pyqlib': importlib.metadata.version('pyqlib'),
    }
    version = hashlib.sha256(encoded(identity)).hexdigest()
    snapshots = output / 'snapshots'
    snapshots.mkdir(parents=True, exist_ok=True)
    destination = snapshots / version
    if destination.exists():
        verify_snapshot(destination)
        return destination
    with tempfile.TemporaryDirectory(prefix='pending-', dir=snapshots) as temporary:
        pending = Path(temporary) / 'snapshot'
        pending.mkdir()
        frame.to_parquet(pending / 'bars.parquet', index=False)
        dump_qlib(frame, pending, dump_script, FIELDS)
        manifest = {**identity, 'version': version, 'files': file_hashes(pending)}
        (pending / 'manifest.json').write_bytes(encoded(manifest))
        verify_snapshot(pending)
        shutil.copytree(pending, destination, ignore=shutil.ignore_patterns('manifest.json'))
        with (destination / 'manifest.json').open('xb') as stream:
            stream.write(encoded(manifest))
    return destination


def load_snapshot(output: Path, experiment_name: str, frame=None, *, allow_cn: bool = False):
    dump_script = ROOT.parent / 'references' / 'qlib' / 'scripts' / 'dump_bin.py'
    if allow_cn and (frame is None or frame.empty):
        raise ValueError('REAL_PIT_BARS_REQUIRED')
    snapshot = publish_snapshot(make_fixture() if frame is None else frame, output, dump_script, allow_cn=allow_cn)
    manifest = verify_snapshot(snapshot)
    import qlib
    from qlib.data import D
    qlib.init(provider_uri=str(snapshot / 'provider'), region='cn', kernels=1,
              expression_cache=None, dataset_cache=None,
              exp_manager={'class': 'MLflowExpManager', 'module_path': 'qlib.workflow.expm',
                           'kwargs': {'uri': (output / 'mlruns').as_uri(), 'default_exp_name': experiment_name}})
    source = pd.read_parquet(snapshot / 'bars.parquet')
    symbols = sorted(source.instrument_id.unique())
    dates = pd.DatetimeIndex(sorted(source.date.unique()))
    actual = D.features(symbols, ['$' + field for field in FIELDS], dates[0], dates[-1])
    actual.columns = FIELDS
    expected = source.set_index(['instrument_id', 'date'])[FIELDS]
    expected.index.names = actual.index.names
    pd.testing.assert_index_equal(actual.index, expected.index)
    np.testing.assert_array_equal(actual.to_numpy(), expected.to_numpy().astype(np.float32))
    pd.testing.assert_index_equal(pd.DatetimeIndex(D.calendar(start_time=dates[0], end_time=dates[-1])), dates)
    universe = D.list_instruments(D.instruments('all'), start_time=dates[0], end_time=dates[-1], as_list=True)
    if sorted(universe) != symbols:
        raise AssertionError('INSTRUMENT_ROUNDTRIP_FAILED')
    return snapshot, manifest, actual, dates


def run_backtest(signal, actual: pd.DataFrame, dates: pd.DatetimeIndex, start, end, *, repeats=1, strategy_params=None, pit=False):
    from qlib.backtest import backtest
    from qlib.contrib.strategy.signal_strategy import TopkDropoutStrategy

    dates = pd.DatetimeIndex(dates)
    if pit:
        closes = actual['close'].unstack('instrument').sort_index()
        benchmark = closes.pct_change(fill_method=None).mean(axis=1, skipna=False).loc[start:end]
        if not benchmark.index.equals(dates[(dates >= start) & (dates <= end)]) or not np.isfinite(benchmark).all():
            raise ValueError('INCOMPLETE_PIT_BENCHMARK')
    else:
        benchmark = pd.Series(0.0, index=dates)
    symbols = sorted(actual.index.get_level_values('instrument').unique())

    class AuditedTopk(TopkDropoutStrategy):
        def __init__(self):
            params = strategy_params or CONFIG
            super().__init__(signal=signal, topk=params['topk'], n_drop=params['n_drop'])
            self.orders = []

        def generate_trade_decision(self, execute_result=None):
            self.trade_start, _ = self.trade_calendar.get_step_time()
            self.signal_start, _ = self.trade_calendar.get_step_time(shift=1)
            return super().generate_trade_decision(execute_result)

        def post_exe_step(self, execute_result):
            for order, value, cost, price in execute_result:
                self.orders.append({
                    'instrument': order.stock_id, 'direction': int(order.direction),
                    'signal_available_at': (self.signal_start + pd.Timedelta(hours=15)).isoformat() + '+08:00',
                    'executed_at': (self.trade_start + pd.Timedelta(hours=9, minutes=30)).isoformat() + '+08:00',
                    'requested': float(order.amount), 'filled': float(order.deal_amount),
                    'price': float(price), 'value': float(value), 'cost': float(cost),
                })

    reports, orders = [], []
    position_artifact = []
    for _ in range(repeats):
        strategy = AuditedTopk()
        portfolio, _ = backtest(
            start_time=start, end_time=end, account=CONFIG['account'], benchmark=benchmark,
            strategy=strategy,
            executor={'class': 'SimulatorExecutor', 'module_path': 'qlib.backtest.executor',
                      'kwargs': {'time_per_step': 'day', 'generate_portfolio_metrics': True}},
            exchange_kwargs={**CONFIG['exchange'], 'codes': symbols},
        )
        report, positions = portfolio['1day']
        if not strategy.orders or not np.isfinite(report[['account', 'cash', 'cost']]).all().all():
            raise AssertionError('BACKTEST_OUTPUT_INVALID')
        for order in strategy.orders:
            if pd.Timestamp(order['signal_available_at']) >= pd.Timestamp(order['executed_at']):
                raise AssertionError('SIGNAL_LOOKAHEAD')
            if order['filled'] > 0:
                trade_date = pd.Timestamp(order['executed_at']).tz_localize(None).normalize()
                source_open = actual.loc[(order['instrument'], trade_date), 'open']
                np.testing.assert_allclose(order['price'], source_open, rtol=1e-8, atol=1e-8)
                np.testing.assert_allclose(order['value'], order['filled'] * source_open, rtol=1e-8, atol=1e-8)
                ratio = CONFIG['exchange']['open_cost' if order['direction'] == 1 else 'close_cost']
                np.testing.assert_allclose(order['cost'], max(order['value'] * ratio, 5.0), rtol=1e-8, atol=1e-8)
                np.testing.assert_allclose(order['filled'] % 100, 0, atol=1e-8)
        for dt, position in positions.items():
            np.testing.assert_allclose(position.calculate_value(), report.loc[dt, 'account'], rtol=1e-8, atol=1e-8)
            np.testing.assert_allclose(position.get_cash() + position.calculate_stock_value(),
                                       report.loc[dt, 'account'], rtol=1e-8, atol=1e-8)
        cash = CONFIG['account']
        quantities = {symbol: 0.0 for symbol in symbols}
        run_positions = []
        for dt, row in report.iterrows():
            for order in strategy.orders:
                if pd.Timestamp(order['executed_at']).date() != dt.date():
                    continue
                sign = 1 if order['direction'] == 1 else -1
                cash -= sign * order['value'] + order['cost']
                quantities[order['instrument']] += sign * order['filled']
            stock_value = sum(qty * float(actual.loc[(symbol, dt), 'close'])
                              for symbol, qty in quantities.items())
            np.testing.assert_allclose(cash, row['cash'], rtol=1e-8, atol=1e-8)
            np.testing.assert_allclose(cash + stock_value, row['account'], rtol=1e-8, atol=1e-8)
            run_positions.append({'date': dt.date().isoformat(), 'cash': float(cash),
                                  'quantities': dict(quantities), 'equity': float(cash + stock_value)})
        reports.append(report)
        orders.append(strategy.orders)
        position_artifact = run_positions
    for report, replay_orders in zip(reports[1:], orders[1:]):
        pd.testing.assert_frame_equal(reports[0], report, rtol=1e-8, atol=1e-8)
        if encoded(orders[0]) != encoded(replay_orders):
            raise AssertionError('ORDER_REPLAY_MISMATCH')
    return reports[0], orders[0], position_artifact


def replay_scores(path, bars, sessions, *, expected_version, expected_features, expected_model, expected_index):
    from qlib.backtest.signal import SignalWCache

    predictions = pd.read_parquet(path)
    for column, expected in (('snapshot_version', expected_version), ('feature_version', expected_features),
                             ('model_sha256', expected_model)):
        if not predictions[column].eq(expected).all():
            raise ValueError('PREDICTION_LINEAGE_MISMATCH')
    pd.testing.assert_index_equal(predictions.index, expected_index)
    score = predictions.score
    if not np.isfinite(score.to_numpy()).all():
        raise ValueError('PREDICTION_SCORE_INVALID')
    observed = predictions.index.get_level_values('datetime')
    available = (observed + pd.Timedelta(hours=15)).tz_localize('Asia/Shanghai')
    if not pd.DatetimeIndex(predictions.available_at).equals(available):
        raise ValueError('PREDICTION_AVAILABILITY_INVALID')

    class AuditedSignal(SignalWCache):
        def __init__(self):
            super().__init__(score)
            self.reads = []

        def get_signal(self, start_time, end_time):
            expected = score.xs(start_time, level='datetime').sort_index()
            found = super().get_signal(start_time, end_time)
            pd.testing.assert_series_equal(found.sort_index(), expected)
            self.reads.append(start_time)
            return found

    signal_days = score.index.get_level_values('datetime').unique()
    trade_days = sessions[sessions.get_indexer(signal_days) + 1]
    signal = AuditedSignal()
    curve, orders, positions = run_backtest(signal, bars, sessions, trade_days[0], trade_days[-1], pit=True)
    pd.testing.assert_index_equal(pd.DatetimeIndex(signal.reads, name='datetime'), signal_days)
    pd.testing.assert_index_equal(curve.index, trade_days, check_names=False)
    fills = 0
    for order in orders:
        executed = pd.Timestamp(order['executed_at'])
        traded = executed.tz_localize(None).normalize()
        previous = sessions[sessions.get_loc(traded) - 1]
        row = predictions.loc[(previous, order['instrument'])]
        if not row.available_at < executed or row.available_at != pd.Timestamp(order['signal_available_at']):
            raise AssertionError('PREDICTION_LOOKAHEAD')
        order['score'] = float(row.score)
        fills += order['filled'] > 0
    if not fills:
        raise AssertionError('NO_ACTUAL_FILLS')
    return curve, orders, positions, fills

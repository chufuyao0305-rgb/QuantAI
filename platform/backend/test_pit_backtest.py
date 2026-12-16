"""Offline contract tests for the point-in-time backtest engine."""
from datetime import date
import json

import pit_backtest


def _dataset(bars, fundamentals, universe, end_date="2024-01-31"):
    return dict(bars=bars, fundamentals=fundamentals, universe=universe,
                manifest=dict(end_date=end_date, instrument_count=len(universe),
                              restrictions=["personal_only", "raw_price_corporate_action_gap_unmodeled"]))


def _income(instrument, report, disclosed, jlr):
    return dict(instrument=instrument, kind="income", report_period=report,
                disclosed_at=disclosed, payload=json.dumps(dict(jlr=jlr)))


def test_bars_for_strategy_filters_unlisted():
    dataset = _dataset(
        bars=[dict(instrument="CN:SZ:000001", date="1990-01-02", open=1, high=1, low=1, close=1, volume_shares=100),
              dict(instrument="CN:SZ:000001", date="2024-01-02", open=1, high=1, low=1, close=1, volume_shares=100)],
        fundamentals=[], universe={"CN:SZ:000001": date(1991, 4, 3)})
    rows = pit_backtest.bars_for_strategy(dataset)
    assert [r["date"] for r in rows] == ["2024-01-02"]


def test_fundamental_growth_ignores_future_disclosure():
    dataset = _dataset([], [
        _income("A", "2022-12-31", "2023-04-30", 100.0),
        _income("A", "2023-12-31", "2024-04-30", 150.0),  # not yet disclosed as of 2024-01-31
    ], {"A": None})
    assert pit_backtest.fundamental_growth(dataset, date(2024, 1, 31)) == {"A": None}
    assert pit_backtest.fundamental_growth(dataset, date(2024, 5, 1)) == {"A": 0.5}


def test_fundamental_growth_leak_injection_rejected():
    dataset = _dataset([], [
        _income("A", "2022-12-31", "2023-04-30", 100.0),
        _income("A", "2023-12-31", "2024-04-30", 1e9),  # future huge leak
    ], {"A": None})
    assert pit_backtest.fundamental_growth(dataset, date(2024, 1, 31)) == {"A": None}


def test_fundamental_growth_negative_yoy():
    dataset = _dataset([], [
        _income("A", "2022-12-31", "2023-04-30", 100.0),
        _income("A", "2023-12-31", "2024-04-30", 80.0),
    ], {"A": None})
    assert pit_backtest.fundamental_growth(dataset, date(2024, 5, 1)) == {"A": -0.2}


def test_run_momentum_produces_orders_and_equity():
    bars = []
    for instrument in ("CN:SZ:000001", "CN:SZ:600000"):
        for i, day in enumerate(("2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-08")):
            close = 10.0 + i
            bars.append(dict(instrument=instrument, date=day, open=close - 0.1, high=close + 0.2,
                             low=close - 0.2, close=close, volume_shares=1000))
    dataset = _dataset(bars, [], {"CN:SZ:000001": None, "CN:SZ:600000": None})
    orders, equity, cash = pit_backtest.run_momentum(dict(kind="close_momentum", params=dict(window=1)), dataset)
    assert isinstance(equity, list) and equity
    assert equity[-1]["equity"] > 0
    assert cash > 0

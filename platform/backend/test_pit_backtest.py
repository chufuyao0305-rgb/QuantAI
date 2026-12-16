"""Offline contract tests for the point-in-time backtest engine."""
from datetime import date
import json

import pit_backtest


def _dataset(bars, fundamentals, universe, end_date="2024-01-31", valuations=None, delisting=None):
    return dict(bars=bars, fundamentals=fundamentals, valuations=valuations or [],
                universe=universe, delisting=delisting or {},
                manifest=dict(end_date=end_date, instrument_count=len(universe),
                              restrictions=["personal_only", "raw_price_corporate_action_gap_unmodeled"],
                              files=dict(valuations=dict(sha256="x")) if valuations else {}))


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


def _val(instrument, day, pe, trading=True, is_st=False):
    return dict(instrument=instrument, date=day, close=10.0, pe_ttm=pe, pb_mrq=1.0, ps_ttm=1.0,
                pcf_ncf_ttm=1.0, turnover_pct=1.0, trading=trading, is_st=is_st,
                available_at=f"{day}T15:00:00+08:00")


def test_valuation_as_of_skips_future_st_halted_and_nonpositive():
    dataset = _dataset([], [], {"A": None, "B": None, "C": None}, valuations=[
        _val("A", "2024-01-02", 8.0),
        _val("A", "2024-01-10", 5.0),  # future vs as_of 01-05
        _val("B", "2024-01-03", 3.0, trading=False),
        _val("C", "2024-01-03", -2.0),
        _val("C", "2024-01-04", 4.0, is_st=True),
    ])
    scores = pit_backtest.valuation_as_of(dataset, date(2024, 1, 5), "pe_ttm")
    assert scores == {"A": 8.0, "B": None, "C": None}


def test_valuation_ignores_same_day_leak():
    """Trade day open may only use prior-session valuations (date < trade day)."""
    days = ("2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-08")
    bars = []
    valuations = []
    for instrument, pe_series in (("CN:SZ:000001", (30, 30, 30, 30, 1)),
                                  ("CN:SZ:600000", (10, 10, 10, 10, 10))):
        for i, day in enumerate(days):
            bars.append(dict(instrument=instrument, date=day, open=10.0, high=10.2, low=9.8,
                             close=10.0, volume_shares=1000))
            valuations.append(_val(instrument, day, pe_series[i]))
    dataset = _dataset(bars, [], {"CN:SZ:000001": None, "CN:SZ:600000": None}, valuations=valuations)
    # On 01-08, if same-day PE=1 leaked, 000001 would win; prior-day PE still 30 so 600000 wins.
    orders, equity, cash = pit_backtest.run_valuation(
        dict(kind="valuation_value", params=dict(field="pe_ttm", top_n=1, hold_days=1)), dataset)
    buys = [o for o in orders if o["side"] == "buy" and o["date"] == "2024-01-08"]
    assert len(buys) == 1 and buys[0]["instrument_id"] == "CN:SZ:600000"
    assert equity and equity[-1]["equity"] > 0


def test_run_valuation_requires_rows():
    dataset = _dataset(
        [dict(instrument="A", date="2024-01-02", open=1, high=1, low=1, close=1, volume_shares=1)],
        [], {"A": None}, valuations=[])
    try:
        pit_backtest.run_valuation(dict(kind="valuation_value", params=dict(field="pe_ttm", top_n=1, hold_days=1)),
                                   dataset)
        assert False, "expected PIT_VALUATIONS_REQUIRED"
    except ValueError as error:
        assert str(error) == "PIT_VALUATIONS_REQUIRED"

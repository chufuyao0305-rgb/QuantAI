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
    # On 01-08, if same-day PE=1 leaked, 000001 would win; prior-day PE still 30 so 600000 stays held without churning.
    orders, equity, cash = pit_backtest.run_valuation(
        dict(kind="valuation_value", params=dict(field="pe_ttm", top_n=1, hold_days=1)), dataset)
    assert all(o["instrument_id"] == "CN:SZ:600000" for o in orders)
    assert not any(o["instrument_id"] == "CN:SZ:000001" for o in orders)
    assert len([o for o in orders if o["side"] == "buy"]) == 1
    assert equity and equity[-1]["equity"] > 0


def test_momentum_handles_suspended_instrument_without_crash():
    bars = [
        dict(instrument="CN:SZ:000001", date="2024-01-02", open=10.0, high=10.5, low=9.8, close=10.0, volume_shares=1000),
        dict(instrument="CN:SZ:000001", date="2024-01-03", open=10.5, high=11.0, low=10.3, close=11.0, volume_shares=1000),
        dict(instrument="CN:SZ:000001", date="2024-01-04", open=11.0, high=11.5, low=10.8, close=11.2, volume_shares=1000),
        # 000001 suspended on 2024-01-05; 600000 continues trading
        dict(instrument="CN:SZ:000001", date="2024-01-08", open=11.2, high=11.6, low=11.0, close=11.4, volume_shares=1000),
        dict(instrument="CN:SH:600000", date="2024-01-02", open=8.0, high=8.2, low=7.9, close=8.0, volume_shares=1000),
        dict(instrument="CN:SH:600000", date="2024-01-03", open=8.1, high=8.3, low=8.0, close=8.2, volume_shares=1000),
        dict(instrument="CN:SH:600000", date="2024-01-04", open=8.2, high=8.4, low=8.1, close=8.3, volume_shares=1000),
        dict(instrument="CN:SH:600000", date="2024-01-05", open=8.3, high=8.5, low=8.2, close=8.4, volume_shares=1000),
        dict(instrument="CN:SH:600000", date="2024-01-08", open=8.4, high=8.6, low=8.3, close=8.5, volume_shares=1000),
    ]
    dataset = _dataset(bars, [], {"CN:SZ:000001": None, "CN:SH:600000": None})
    orders, equity, cash = pit_backtest.run_momentum(dict(kind="close_momentum", params=dict(window=1)), dataset)
    assert len(equity) == 5
    # On suspended day 2024-01-05, equity stays marked to last valid close instead of crashing or collapsing.
    day_05 = next(row for row in equity if row["date"] == "2024-01-05")
    assert day_05["equity"] > 90000.0


def test_valuation_marks_suspended_holding_to_last_close():
    bars = [
        dict(instrument="CN:SH:600000", date="2024-01-02", open=10.0, high=10.2, low=9.8, close=10.0, volume_shares=1000),
        dict(instrument="CN:SH:600000", date="2024-01-03", open=10.0, high=10.2, low=9.8, close=10.0, volume_shares=1000),
        # 600000 suspended on 2024-01-04 while held
        dict(instrument="CN:SH:600000", date="2024-01-05", open=10.0, high=10.2, low=9.8, close=10.0, volume_shares=1000),
        dict(instrument="CN:SZ:000001", date="2024-01-02", open=10.0, high=10.2, low=9.8, close=10.0, volume_shares=1000),
        dict(instrument="CN:SZ:000001", date="2024-01-03", open=10.0, high=10.2, low=9.8, close=10.0, volume_shares=1000),
        dict(instrument="CN:SZ:000001", date="2024-01-04", open=10.0, high=10.2, low=9.8, close=10.0, volume_shares=1000),
        dict(instrument="CN:SZ:000001", date="2024-01-05", open=10.0, high=10.2, low=9.8, close=10.0, volume_shares=1000),
    ]
    valuations = [
        _val("CN:SH:600000", "2024-01-02", 5.0),
        _val("CN:SH:600000", "2024-01-03", 5.0),
        _val("CN:SH:600000", "2024-01-05", 5.0),
        _val("CN:SZ:000001", "2024-01-02", 20.0),
        _val("CN:SZ:000001", "2024-01-03", 20.0),
        _val("CN:SZ:000001", "2024-01-04", 20.0),
        _val("CN:SZ:000001", "2024-01-05", 20.0),
    ]
    dataset = _dataset(bars, [], {"CN:SH:600000": None, "CN:SZ:000001": None}, valuations=valuations)
    _, equity, _ = pit_backtest.run_valuation(
        dict(kind="valuation_value", params=dict(field="pe_ttm", top_n=1, hold_days=5)), dataset)
    day_04 = next(row for row in equity if row["date"] == "2024-01-04")
    assert day_04["market_value"] > 90000.0
    assert day_04["equity"] > 99000.0


def test_fundamental_growth_uses_latest_restatement_as_of():
    dataset = _dataset([], [
        _income("A", "2022-12-31", "2023-04-01", 100.0),
        _income("A", "2022-12-31", "2023-08-01", 120.0),  # restated prior period
        _income("A", "2023-12-31", "2024-04-01", 150.0),
        _income("A", "2023-12-31", "2024-06-01", 180.0),  # restated current period
    ], {"A": None})
    # Before 2024-06-01 restatement: uses 150 vs restated prior 120 -> +0.25
    assert pit_backtest.fundamental_growth(dataset, date(2024, 5, 1)) == {"A": 0.25}
    # After 2024-06-01 restatement: uses 180 vs 120 -> +0.5
    assert pit_backtest.fundamental_growth(dataset, date(2024, 7, 1)) == {"A": 0.5}


def test_sina_hfq_adjustment_eliminates_ex_dividend_split_gap():
    """2-for-1 split on 2024-01-04 halves raw price (20 -> 10) while Sina hfq factor doubles (1 -> 2)."""
    bars = [
        dict(instrument="CN:SZ:000001", date="2024-01-02", open=20.0, high=20.5, low=19.8, close=20.0, volume_shares=10000),
        dict(instrument="CN:SZ:000001", date="2024-01-03", open=20.2, high=20.6, low=20.0, close=20.4, volume_shares=10000),
        # Split day: raw price drops 50% to 10.2, hfq factor rises 1.0 -> 2.0 so adjusted price stays 20.4
        dict(instrument="CN:SZ:000001", date="2024-01-04", open=10.2, high=10.5, low=10.1, close=10.3, volume_shares=20000),
        dict(instrument="CN:SZ:000001", date="2024-01-05", open=10.3, high=10.6, low=10.2, close=10.4, volume_shares=20000),
    ]
    dataset = _dataset(bars, [], {"CN:SZ:000001": None})
    dataset["manifest"]["adjust_factors"] = {
        "CN:SZ:000001": {
            "hfq": [{"date": "2024-01-04", "factor": 2.0}, {"date": "2024-01-02", "factor": 1.0}],
            "qfq": [{"date": "2024-01-04", "factor": 1.0}, {"date": "2024-01-02", "factor": 2.0}],
        }
    }
    rows, basis = pit_backtest.prepare_bars(dataset)
    assert basis == "hfq"
    by_day = {r["date"]: r for r in rows}
    assert by_day["2024-01-03"]["close"] == 20.4
    assert by_day["2024-01-04"]["open"] == 20.4
    assert by_day["2024-01-04"]["close"] == 20.6

    # Backtest across split date must NOT suffer a fake -50% crash.
    orders, equity, _, _, used_basis = pit_backtest.run_momentum(
        dict(kind="close_momentum", params=dict(window=1)), dataset, return_details=True)
    assert used_basis == "hfq"
    assert all(row["equity"] > 95000.0 for row in equity)
    assert all(o["shares"] % 100 == 0 for o in orders)


def test_cn_board_price_limits_block_limit_up_buy_and_limit_down_sell():
    import cn_market_rules as cn

    assert cn.price_limit_ratio("CN:SH:600519", "2024-01-02") == 0.10
    assert cn.price_limit_ratio("CN:SH:600519", "2024-01-02", is_st=True) == 0.05
    assert cn.price_limit_ratio("CN:SH:688001", "2024-01-02") == 0.20
    assert cn.price_limit_ratio("CN:SZ:300750", "2020-08-23") == 0.10
    assert cn.price_limit_ratio("CN:SZ:300750", "2020-08-24") == 0.20
    assert cn.stamp_duty_rate("2023-08-27") == 0.001
    assert cn.stamp_duty_rate("2023-08-28") == 0.0005

    # One-tick limit-up at open on 2024-01-04 (prev close 10.0 -> limit up 11.0) must block buy.
    bars = [
        dict(instrument="CN:SZ:000001", date="2024-01-02", open=9.5, high=9.7, low=9.4, close=9.6, volume_shares=10000),
        dict(instrument="CN:SZ:000001", date="2024-01-03", open=9.7, high=10.1, low=9.6, close=10.0, volume_shares=10000),
        dict(instrument="CN:SZ:000001", date="2024-01-04", open=11.0, high=11.0, low=11.0, close=11.0, volume_shares=10000),
        dict(instrument="CN:SZ:000001", date="2024-01-05", open=10.8, high=11.0, low=10.7, close=10.9, volume_shares=10000),
    ]
    dataset = _dataset(bars, [], {"CN:SZ:000001": None})
    orders, _, _, blocked, _ = pit_backtest.run_momentum(
        dict(kind="close_momentum", params=dict(window=1)), dataset, return_details=True)
    assert any(b["date"] == "2024-01-04" and b["reason"] == "LIMIT_UP_BLOCKED" for b in blocked)
    assert not any(o["side"] == "buy" and o["date"] == "2024-01-04" for o in orders)


def test_cn_costs_enforce_min_commission_stamp_duty_and_100_share_lots():
    import cn_market_rules as cn

    exec_p, comm, tax, fee = cn.fill_and_costs("buy", 10.0, 100, "2024-01-05")
    assert exec_p == 10.005  # +5 bps slippage
    transfer = round(10.005 * 100 * 0.00001, 6)
    assert comm == 5.0 and tax == 0.0 and fee == round(5.0 + transfer, 6)  # min commission + transfer fee

    exec_p2, comm2, tax2, fee2 = cn.fill_and_costs("sell", 100.0, 1000, "2024-01-05")
    assert exec_p2 == 99.95  # -5 bps slippage
    assert comm2 == round(99950.0 * 0.0003, 6)
    assert tax2 == round(99950.0 * 0.0005, 6)  # 0.05% post-2023-08-28
    transfer2 = round(99950.0 * 0.00001, 6)
    assert fee2 == round(comm2 + tax2 + transfer2, 6)

    _, _, tax_old, _ = cn.fill_and_costs("sell", 100.0, 1000, "2023-08-01")
    assert tax_old == round(99950.0 * 0.001, 6)  # 0.1% pre-2023-08-28


def test_t_plus_1_blocks_same_day_sell_and_allows_next_day():
    import cn_market_rules as cn

    assert cn.t1_sellable_shares([(500, "2024-01-05")], "2024-01-05") == 0
    assert cn.t1_sellable_shares([(500, "2024-01-04"), (300, "2024-01-05")], "2024-01-05") == 500
    assert cn.t1_sellable_shares([(500, "2024-01-04"), (300, "2024-01-05")], "2024-01-08") == 800


def test_pit_backtest_result_produces_standard_metrics_and_manifest(monkeypatch):
    from types import SimpleNamespace

    bars = [
        dict(instrument="CN:SZ:000001", date="2024-01-02", open=10.0, high=10.2, low=9.9, close=10.0, volume_shares=10000),
        dict(instrument="CN:SZ:000001", date="2024-01-03", open=10.1, high=10.5, low=10.0, close=10.4, volume_shares=10000),
        dict(instrument="CN:SZ:000001", date="2024-01-04", open=10.5, high=11.0, low=10.4, close=10.9, volume_shares=10000),
        dict(instrument="CN:SZ:000001", date="2024-01-05", open=10.8, high=10.9, low=10.2, close=10.3, volume_shares=10000),
        dict(instrument="CN:SZ:000001", date="2024-01-08", open=10.2, high=10.3, low=9.9, close=10.0, volume_shares=10000),
    ]
    dataset = _dataset(bars, [], {"CN:SZ:000001": None})
    dataset["manifest"]["adjust_factors"] = {
        "CN:SZ:000001": {"hfq": [{"date": "2024-01-02", "factor": 1.0}]}
    }
    monkeypatch.setattr(pit_backtest, "load", lambda db, wid, pid: dataset)
    fake_row = SimpleNamespace(
        strategy_id="strat-1",
        config={"pit_dataset_id": "pit-1"},
        kind="close_momentum",
        params={"window": 1},
        provenance={"origin": "user"},
        workspace_id="w1",
    )
    fake_db = SimpleNamespace(execute=lambda *a, **kw: SimpleNamespace(one=lambda: fake_row))
    res = pit_backtest.result(fake_db, "task-1")
    assert res["mode"] == "point_in_time"
    assert res["execution"]["price_basis"] == "hfq"
    assert res["execution"]["trade_unit"] == 100
    assert res["execution"]["price_limit_model"] == "cn_board_rules"
    sm = res["standard_metrics"]["values"]
    assert set(["total_return", "annual_return", "max_drawdown", "volatility", "sharpe", "turnover_mean", "turnover_total", "total_fees"]).issubset(sm.keys())
    assert sm["max_drawdown"]["value"] >= 0.0
    assert res["schema_version"] == 2
    assert res["manifest"]["engine"] == "pit"
    assert res["manifest"]["mode"] == "point_in_time"
    assert res["manifest"]["price_basis"] == "hfq"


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


def test_lake_valuations_carry_trading_status_for_valuation_strategy(tmp_path, monkeypatch):
    # Regression: lake rows lacked `trading`, so valuation_as_of skipped every instrument and no order was ever placed.
    import pit_lake
    import pit_lake_reference

    monkeypatch.setenv("QUANTAI_PIT_LAKE_ROOT", str(tmp_path / "lake"))
    # December sessions decide January membership, so December rows are required for a non-empty universe.
    days = ["2024-12-02", "2024-12-03", "2025-01-02", "2025-01-03", "2025-01-06"]
    for day in days:
        ymd = day.replace("-", "")
        bars = [
            dict(instrument_id="CN:SH:600519", date=day, name="贵州茅台", prev_close=20.0,
                 open=20.0, high=20.2, low=19.8, close=20.0, volume=100000.0, amount=2_000_000.0),
            dict(instrument_id="CN:SZ:000001", date=day, name="平安银行", prev_close=15.0,
                 open=15.0, high=15.2, low=14.8, close=15.0, volume=200000.0, amount=3_000_000.0),
        ]
        pit_lake._write_parquet(pit_lake.lake_root() / "bars" / f"_tdx_day_{ymd}.parquet", bars)
        snapshot = [
            dict(instrument_id="CN:SH:600519", date=day, close=20.0, pe_ttm=30.0, pb_mrq=9.0,
                 is_st=False, tradestatus="1", source="baostock_public"),
            dict(instrument_id="CN:SZ:000001", date=day, close=15.0, pe_ttm=5.0, pb_mrq=0.6,
                 is_st=False, tradestatus="0", source="baostock_public"),
        ]
        pit_lake._write_parquet(pit_lake.lake_root() / "valuations" / f"_snapshot_val_{ymd}.parquet", snapshot)
    pit_lake_reference.build()

    dataset = pit_backtest.load_from_lake("2025-01-02", days[-1], universe_size=2)
    scores = pit_backtest.valuation_as_of(dataset, date(2025, 1, 6), "pe_ttm")
    assert scores["CN:SH:600519"] == 30.0, "trading instrument with valid PE must be ranked"
    assert scores["CN:SZ:000001"] is None, "halted instrument must not be ranked"


def test_dsl_backtest_directly_on_pit_lake_reference_tables(tmp_path, monkeypatch):
    import pit_lake
    import pit_lake_reference
    import strategy_dsl

    monkeypatch.setenv("QUANTAI_PIT_LAKE_ROOT", str(tmp_path / "lake"))
    # December sessions decide January membership; January amount must not leak backward.
    days = (
        [f"2024-12-{d:02d}" for d in (2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 16, 17, 18, 19, 20, 23, 24, 25, 26, 27, 30, 31)]
        + [f"2025-01-{d:02d}" for d in (2, 3, 6, 7, 8, 9, 10, 13, 14, 15, 16, 17, 20, 21, 22, 23, 24)]
    )
    for idx, day in enumerate(days):
        px_a = round(20.0 + idx * 0.4, 2)
        px_b = round(15.0 + idx * 0.2, 2)
        prev_a = round(px_a - 0.4, 2) if idx else 20.0
        # Simulate an ex-dividend day on the January window for 600519
        if day == "2025-01-13":
            prev_a = round(prev_a - 1.0, 2)
        late_amount = 50_000_000.0 if day.startswith("2025-01") else 1_000.0
        rows = [
            dict(instrument_id="CN:SH:600519", date=day, name="贵州茅台", prev_close=prev_a,
                 open=px_a, high=round(px_a * 1.01, 2), low=round(px_a * 0.99, 2), close=px_a,
                 volume=100000.0, amount=px_a * 100000.0),
            dict(instrument_id="CN:SZ:000001", date=day, name="平安银行", prev_close=round(px_b - 0.2, 2) if idx else 15.0,
                 open=px_b, high=round(px_b * 1.01, 2), low=round(px_b * 0.99, 2), close=px_b,
                 volume=200000.0, amount=px_b * 200000.0),
            dict(instrument_id="CN:SH:600001", date=day, name="*ST样本", prev_close=5.0,
                 open=5.0, high=5.05, low=4.95, close=5.0, volume=50000.0, amount=250000.0),
            dict(instrument_id="CN:SZ:000002", date=day, name="万科A", prev_close=8.0,
                 open=8.0, high=8.1, low=7.9, close=8.0, volume=1000.0, amount=late_amount),
        ]
        pit_lake._write_parquet(pit_lake.lake_root() / "bars" / f"_tdx_day_{day.replace('-', '')}.parquet", rows)

    pit_lake_reference.build()
    dataset = pit_backtest.load_from_lake("2025-01-02", days[-1], universe_size=2)
    assert "CN:SH:600001" not in dataset["universe"], "ST stock excluded from default top-N universe"
    assert "CN:SZ:000002" not in dataset["universe"], "January liquidity must not enter the January universe"
    assert set(dataset["universe"]) == {"CN:SH:600519", "CN:SZ:000001"}
    assert dataset["manifest"]["universe_rule"] == "pit_monthly_trailing_amount"

    strat = dict(
        id="s-dsl-lake",
        kind="dsl_rules",
        params=strategy_dsl.validate_params(dict(
            entry_logic="all",
            entry_rules=[dict(indicator="return_5", op="gt", value=0.0)],
            exit_rules=[],
            rank_by="return_5",
            rank_order="desc",
            top_n=2,
            hold_days=3,
            max_position_weight=0.5,
        )),
    )
    orders, equity, cash, blocked, price_basis = strategy_dsl.run_dsl(strat, dataset, pit_backtest.INITIAL_CASH)
    assert price_basis == "hfq"
    assert len(equity) == 17
    assert len(orders) > 0
    assert all(o["shares"] % 100 == 0 for o in orders)
    rows, _ = pit_backtest.prepare_bars(dataset)
    checks = pit_backtest.reconcile_ledger(orders, equity, rows, pit_backtest.INITIAL_CASH)
    assert checks["passed"], checks
    bench = pit_backtest.equal_weight_benchmark(dataset, rows)
    assert bench["curve"] and bench["name"] == "equal_weight_pit_universe"


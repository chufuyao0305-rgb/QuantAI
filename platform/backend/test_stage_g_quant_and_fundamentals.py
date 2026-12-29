"""Unit tests for Stage G: factor IC decay monitor, multi-strategy portfolio allocation, and PIT fundamental anomalies."""
from datetime import date, timedelta
import math

import pytest

import factor_eval
import fundamental_anomalies
import strategy_portfolio


def _make_business_dates(n: int, start: date = date(2025, 1, 2)) -> list[str]:
    out = []
    cur = start
    while len(out) < n:
        if cur.weekday() < 5:
            out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


def test_factor_decay_monitor_detects_statuses():
    bars = factor_eval._synthetic_bars(securities=12, sessions=80, seed=42)
    report = factor_eval.compute_factor_decay(bars, horizon=3, recent_window=15, min_history=25)
    assert report["securities"] == 12
    assert report["sessions"] == 80
    assert report["as_of"] is not None
    assert len(report["factors"]) == len(factor_eval.EVAL_FACTORS)
    total_counts = sum(report["summary"].values())
    assert total_counts == len(factor_eval.EVAL_FACTORS)
    for f in report["factors"]:
        assert f["status"] in ("healthy", "warning", "decayed", "insufficient_data")
        if f["status"] != "insufficient_data":
            assert f["baseline_rank_ic"] is not None
            assert f["recent_rank_ic"] is not None
            assert 0.0 <= f["recent_win_rate"] <= 1.0


def test_strategy_portfolio_allocation_four_schemes_and_correlation():
    dates = _make_business_dates(80)
    # Construct 3 strategies with distinct vol & partial negative correlation
    eq1, eq2, eq3 = 100.0, 100.0, 100.0
    c1, c2, c3 = [], [], []
    for i, d in enumerate(dates):
        r1 = 0.001 + 0.018 * math.sin(i * 0.35)
        r2 = 0.0008 + 0.006 * math.cos(i * 0.35 + 1.2)
        r3 = 0.0006 - 0.010 * math.sin(i * 0.35) + 0.004 * math.sin(i * 0.8)
        eq1 *= (1.0 + r1)
        eq2 *= (1.0 + r2)
        eq3 *= (1.0 + r3)
        c1.append(dict(date=d, equity=round(eq1, 4)))
        c2.append(dict(date=d, equity=round(eq2, 4)))
        c3.append(dict(date=d, equity=round(eq3, 4)))

    res = strategy_portfolio.allocate_strategy_portfolio(
        [
            dict(id="s1", name="高波动动量", equity_curve=c1),
            dict(id="s2", name="低波动红利", equity_curve=c2),
            dict(id="s3", name="反转对冲", equity_curve=c3),
        ],
        max_weight=0.60,
    )
    assert res["common_sessions"] == 79
    assert len(res["strategies"]) == 3
    corr = res["correlation_matrix"]["values"]
    assert corr[0][0] == 1.0 and corr[0][2] < 0.0  # s1 and s3 negatively correlated

    for scheme in ("equal_weight", "inverse_vol", "risk_parity", "min_variance"):
        alloc = res["allocations"][scheme]
        w_sum = sum(alloc["weights"].values())
        assert abs(w_sum - 1.0) < 1e-3
        assert alloc["diversification_ratio"] >= 1.0
        assert len(alloc["equity_curve"]) == 79

    # Low-vol strategy s2 should receive higher weight than high-vol s1 under risk_parity and inverse_vol
    assert res["allocations"]["risk_parity"]["weights"]["s2"] > res["allocations"]["risk_parity"]["weights"]["s1"]
    assert res["allocations"]["min_variance"]["weights"]["s2"] <= 0.6001


def test_fundamental_anomalies_strict_pit_and_compare_offline_fallback():
    rows = {
        "CN:SH:600519": [
            dict(
                instrument_id="CN:SH:600519",
                report_period="2026-06-30",
                disclosed_at="2026-08-15",
                roe=0.16,
                np_margin=0.52,
                gp_margin=0.91,
                net_profit=41000000000,
                net_profit_yoy=0.18,
                revenue_yoy=0.16,
                debt_to_assets=0.19,
                cfo_to_np=1.08,
            ),
            dict(
                instrument_id="CN:SH:600519",
                report_period="2026-09-30",
                disclosed_at="2026-10-25",
                roe=0.22,
                np_margin=0.53,
                gp_margin=0.92,
                net_profit=61000000000,
                net_profit_yoy=0.55,
                revenue_yoy=0.20,
                debt_to_assets=0.18,
                cfo_to_np=1.12,
            ),
            # Future disclosure that MUST be ignored when as_of = 2026-11-01
            dict(
                instrument_id="CN:SH:600519",
                report_period="2026-12-31",
                disclosed_at="2027-04-01",
                roe=-0.20,
                net_profit=-100,
                net_profit_yoy=-0.90,
                debt_to_assets=0.95,
                cfo_to_np=-0.5,
            ),
        ],
        "CN:SZ:000002": [
            dict(
                instrument_id="CN:SZ:000002",
                report_period="2026-06-30",
                disclosed_at="2026-08-20",
                roe=0.06,
                np_margin=0.10,
                net_profit=200000000,
                net_profit_yoy=-0.10,
                debt_to_assets=0.72,
                cfo_to_np=0.60,
            ),
            dict(
                instrument_id="CN:SZ:000002",
                report_period="2026-09-30",
                disclosed_at="2026-10-28",
                roe=-0.03,
                np_margin=0.02,
                net_profit=100000000,
                net_profit_yoy=-0.65,
                debt_to_assets=0.86,
                cfo_to_np=-0.15,
            ),
        ],
    }

    scan = fundamental_anomalies.detect_anomalies_from_rows(rows, as_of="2026-11-01", only_risks=False)
    assert scan["scanned_instruments"] == 2
    assert scan["summary"]["high"] == 1
    assert scan["summary"]["positive"] == 1

    by_id = {x["instrument_id"]: x for x in scan["items"]}
    # 600519 must NOT see 2027-04-01 future bad record
    assert by_id["CN:SH:600519"]["level"] == "positive"
    assert by_id["CN:SH:600519"]["report_period"] == "2026-09-30"
    assert any(f["code"] == "ROE_BREAKOUT" for f in by_id["CN:SH:600519"]["flags"])

    # 000002 must trigger high-risk flags
    assert by_id["CN:SZ:000002"]["level"] == "high"
    codes = {f["code"] for f in by_id["CN:SZ:000002"]["flags"]}
    assert {"ROE_PLUNGE", "PROFIT_SLUMP", "CASHFLOW_DIVERGENCE", "LEVERAGE_SPIKE", "MARGIN_EROSION"} <= codes

    # Compare endpoint logic with offline fallback (db=None, use fallback)
    cmp_res = fundamental_anomalies.compare_instruments_fundamentals(
        ["CN:SH:600519", "CN:SZ:000002"],
        as_of="2026-11-01",
        include_ai_summary=True,
        db=None,
        rows_override=rows,
    )
    assert cmp_res["count"] == 2
    assert cmp_res["ai_summary"]["mode"] == "offline_fallback"
    assert cmp_res["ai_summary"]["leader_code"] == "CN:SH:600519"
    assert len(cmp_res["ai_summary"]["risk_alerts"]) >= 1


def test_fundamental_anomalies_historical_as_of_reads_matching_quarters(tmp_path, monkeypatch):
    """磁盘存在超过 8 个季报分区时，查询历史 as_of 仍须读取不晚于该日期的季度文件。"""
    import pyarrow as pa
    import pyarrow.parquet as pq
    import pit_fundamentals_lake

    monkeypatch.setenv("QUANTAI_PIT_LAKE_ROOT", str(tmp_path / "lake"))
    fdir = pit_fundamentals_lake.fundamentals_dir()
    fdir.mkdir(parents=True, exist_ok=True)
    quarters = [
        (2022, 1, "2022-03-31", "2022-04-28"),
        (2022, 2, "2022-06-30", "2022-08-28"),
        (2022, 3, "2022-09-30", "2022-10-28"),
        (2022, 4, "2022-12-31", "2023-03-28"),
        (2023, 1, "2023-03-31", "2023-04-28"),
        (2023, 2, "2023-06-30", "2023-08-28"),
        (2023, 3, "2023-09-30", "2023-10-28"),
        (2023, 4, "2023-12-31", "2024-03-28"),
        (2024, 1, "2024-03-31", "2024-04-28"),
        (2024, 2, "2024-06-30", "2024-08-28"),
        (2024, 3, "2024-09-30", "2024-10-28"),
        (2024, 4, "2024-12-31", "2025-03-28"),
    ]
    for y, q, rp, disc in quarters:
        pq.write_table(
            pa.Table.from_pylist([
                dict(
                    instrument_id="CN:SH:600519",
                    report_period=rp,
                    disclosed_at=disc,
                    roe=0.20 if y >= 2023 else -0.05,
                    net_profit=100.0,
                    net_profit_yoy=-0.40 if (y == 2022 and q == 2) else 0.15,
                    debt_to_assets=0.20,
                    cfo_to_np=1.0,
                )
            ]),
            pit_fundamentals_lake.quarter_path(y, q),
        )

    res = fundamental_anomalies.scan_lake_anomalies(as_of="2022-09-15", instruments=["CN:SH:600519"])
    assert res["scanned_instruments"] == 1
    assert res["summary"]["high"] == 1
    assert res["items"][0]["report_period"] == "2022-06-30"


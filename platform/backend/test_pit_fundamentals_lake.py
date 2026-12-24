"""Unit & contract tests for Stage E1: PIT quarterly fundamentals lake across screening, DSL backtest & AI research."""
from __future__ import annotations

from datetime import date

import pit_fundamentals_lake as pfl
import pit_lake
import pit_lake_engine
import screens
import strategy_dsl


def test_pit_fundamentals_anti_lookahead_restatement_and_debt_ratio(tmp_path, monkeypatch):
    monkeypatch.setenv("QUANTAI_PIT_LAKE_ROOT", str(tmp_path))
    pit_lake_engine.invalidate_cross_section_cache()

    # Verify debt ratio helper avoids Baostock liabilityToAsset decimal bug
    assert pfl._compute_debt_to_assets(1.146904, 0.001281) == round(1.0 - 1.0 / 1.146904, 6)
    assert pfl._compute_debt_to_assets(None, 0.42) == 0.42

    # Seed Q3 2025 disclosed 2025-10-30 + a restatement disclosed 2026-01-15 + Q4 2025 disclosed 2026-04-20
    pfl.save_quarter_rows(2025, 3, [
        dict(
            instrument_id="CN:SH:600519",
            report_period="2025-09-30",
            disclosed_at="2025-10-30",
            source="baostock_public",
            roe=0.2637,
            np_margin=0.5208,
            gp_margin=0.9129,
            net_profit=66898804746.17,
            net_profit_yoy=0.0625,
            debt_to_assets=0.1281,
            cfo_to_np=0.5710,
        ),
        dict(
            instrument_id="CN:SH:600519",
            report_period="2025-09-30",
            disclosed_at="2026-01-15",
            source="baostock_public",
            roe=0.2700,
            net_profit_yoy=0.0700,
            debt_to_assets=0.1250,
            cfo_to_np=0.6000,
        ),
    ])
    pfl.save_quarter_rows(2025, 4, [
        dict(
            instrument_id="CN:SH:600519",
            report_period="2025-12-31",
            disclosed_at="2026-04-20",
            source="baostock_public",
            roe=0.3500,
            net_profit_yoy=0.1200,
            debt_to_assets=0.1100,
            cfo_to_np=0.9500,
        ),
    ])

    # Before 2025-10-30: zero leakage!
    assert pfl.read_latest_pit("2025-10-29") == {}

    # On 2025-11-01: sees original Q3 disclosure, NOT restatement or Q4!
    lat1 = pfl.read_latest_pit("2025-11-01")["CN:SH:600519"]
    assert lat1["report_period"] == "2025-09-30"
    assert lat1["disclosed_at"] == "2025-10-30"
    assert abs(lat1["roe"] - 0.2637) < 1e-6

    # On 2026-02-01: sees restated Q3 disclosure, still NOT Q4!
    lat2 = pfl.read_latest_pit("2026-02-01")["CN:SH:600519"]
    assert lat2["disclosed_at"] == "2026-01-15"
    assert abs(lat2["roe"] - 0.2700) < 1e-6

    # On 2026-05-01: sees Q4 disclosure
    lat3 = pfl.read_latest_pit("2026-05-01")["CN:SH:600519"]
    assert lat3["report_period"] == "2025-12-31"
    assert abs(lat3["roe"] - 0.3500) < 1e-6

    st = pfl.status()
    assert st["available"] is True
    assert st["quarter_files"] == 2
    assert st["instruments"] == 1


def test_cross_section_and_dsl_backtest_consume_pit_fundamentals_causally(tmp_path, monkeypatch):
    monkeypatch.setenv("QUANTAI_PIT_LAKE_ROOT", str(tmp_path))
    pit_lake_engine.invalidate_cross_section_cache()

    # Build 2 stocks with 30 bars + valuations + PIT fundamentals
    days = [date(2025, 10, d) for d in range(1, 31) if date(2025, 10, d).weekday() < 5] + [
        date(2025, 11, d) for d in range(1, 20) if date(2025, 11, d).weekday() < 5
    ]
    for inst, pe, roe_val, debt_val in [
        ("CN:SH:600519", 18.0, 0.26, 0.13),
        ("CN:SZ:000002", 12.0, 0.03, 0.78),
    ]:
        bars, vals = [], []
        p = 100.0
        for d in days:
            p = round(p * 1.003, 2)
            bars.append(dict(instrument_id=inst, date=d.isoformat(), open=p, high=p * 1.01, low=p * 0.99, close=p, volume=100000, amount=p * 100000))
            vals.append(dict(instrument_id=inst, date=d.isoformat(), close=p, pe_ttm=pe, pb_mrq=2.0, ps_ttm=2.0, pcf_ncf_ttm=10.0, is_st=False, tradestatus="1"))
        pit_lake.merge_bars(inst, bars, days[0], days[-1])
        pit_lake.merge_valuations(inst, vals, days[0], days[-1], basic=dict(name=inst, ipo_date=date(2005, 1, 1)))
        pfl.save_quarter_rows(2025, 3, [
            dict(
                instrument_id=inst,
                report_period="2025-09-30",
                disclosed_at="2025-10-30",
                source="baostock_public",
                roe=roe_val,
                net_profit_yoy=0.15 if roe_val > 0.1 else -0.25,
                debt_to_assets=debt_val,
                cfo_to_np=0.80,
            ),
        ])

    # Cross-section before disclosure: roe is None -> roe_min=0.10 matches 0 stocks
    cs_before = pit_lake_engine.query_lake_cross_section(as_of="2025-10-28")
    cands_before, _ = screens.execute_cross_section(cs_before["items"], dict(roe_min=0.10, factor_weights=dict(roe=1.0), top_n=10))
    assert len(cands_before) == 0

    # Cross-section after disclosure: only 600519 passes roe>=0.10 & debt<=0.50
    cs_after = pit_lake_engine.query_lake_cross_section(as_of="2025-11-10")
    cands_after, _ = screens.execute_cross_section(
        cs_after["items"],
        dict(roe_min=0.10, debt_to_assets_max=0.50, factor_weights=dict(roe=0.6, pe_ttm=-0.4), top_n=10),
    )
    assert [c["instrument_id"] for c in cands_after] == ["CN:SH:600519"]

    # DSL indicator timeline: roe is strictly None before 2025-10-30 and populated on/after 2025-10-30
    series = [dict(date=d.isoformat(), close=100.0 + i, volume=1000.0) for i, d in enumerate(days)]
    inds = strategy_dsl._compute_symbol_indicators(
        series,
        {},
        [dict(report_period="2025-09-30", disclosed_at="2025-10-30", roe=0.26, debt_to_assets=0.13)],
    )
    by_dt = {series[i]["date"]: inds[i] for i in range(len(series))}
    assert by_dt["2025-10-29"]["roe"] is None
    assert abs(by_dt["2025-10-30"]["roe"] - 0.26) < 1e-6
    assert abs(by_dt["2025-10-30"]["debt_to_assets"] - 0.13) < 1e-6

    # DSL validation accepts quality-value rules
    validated = strategy_dsl.validate_params(dict(
        entry_logic="all",
        entry_rules=[
            dict(indicator="pe_ttm", op="lt", value=25.0),
            dict(indicator="roe", op="gt", value=0.10),
            dict(indicator="debt_to_assets", op="lt", value=0.60),
        ],
        exit_rules=[],
        rank_by="roe",
        rank_order="desc",
        top_n=10,
        hold_days=20,
    ))
    assert validated["rank_by"] == "roe"


def test_sync_quarters_eastmoney_parses_and_merges_balance(tmp_path, monkeypatch):
    import pit_fundamentals_lake
    monkeypatch.setenv("QUANTAI_PIT_LAKE_ROOT", str(tmp_path))
    monkeypatch.setattr(pit_fundamentals_lake, "_em_fetch_all_pages", lambda client, rpt, cols, flt, page_size=500: (
        [
            dict(
                SECURITY_CODE="600519", TRADE_MARKET="上交所主板", REPORTDATE="2025-09-30 00:00:00",
                NOTICE_DATE="2025-10-30 00:00:00", BASIC_EPS=51.53, TOTAL_OPERATE_INCOME=130903889634.88,
                YSTZ=6.32, PARENT_NETPROFIT=64626746712.18, SJLTZ=6.25, WEIGHTAVG_ROE=24.64,
                XSMLL=91.29, MGJYXJJE=30.502,
            ),
            dict(
                SECURITY_CODE="920001", TRADE_MARKET="北交所", REPORTDATE="2025-09-30 00:00:00",
                NOTICE_DATE="2025-10-28 00:00:00", BASIC_EPS=1.0, TOTAL_OPERATE_INCOME=100.0,
                YSTZ=10.0, PARENT_NETPROFIT=20.0, SJLTZ=15.0, WEIGHTAVG_ROE=12.0,
                XSMLL=40.0, MGJYXJJE=1.1,
            ),
            dict(
                SECURITY_CODE="830001", TRADE_MARKET="全国中小企业股份转让系统", REPORTDATE="2025-09-30 00:00:00",
                NOTICE_DATE="2025-10-28 00:00:00", BASIC_EPS=0.5, TOTAL_OPERATE_INCOME=50.0,
                YSTZ=5.0, PARENT_NETPROFIT=5.0, SJLTZ=5.0, WEIGHTAVG_ROE=8.0,
                XSMLL=30.0, MGJYXJJE=0.5,
            ),
        ]
        if rpt == "RPT_LICO_FN_CPD"
        else [
            dict(
                SECURITY_CODE="600519", REPORT_DATE="2025-09-30 00:00:00",
                NOTICE_DATE="2025-10-30 00:00:00", TOTAL_ASSETS=304738184929.86,
                TOTAL_LIABILITIES=39033160057.01, DEBT_ASSET_RATIO=12.808753, CURRENT_RATIO=661.93,
            )
        ]
    ))

    res = pit_fundamentals_lake.sync_quarters_eastmoney([(2025, 3)], force=True)
    assert res["quarters_written"] == 1
    assert res["synced_rows"] == 2  # excludes NEEQ stock 830001
    got = pit_fundamentals_lake.read_latest_pit("2025-10-30", {"CN:SH:600519", "CN:BJ:920001"})
    m = got["CN:SH:600519"]
    assert abs(m["roe"] - 0.2464) < 1e-6
    assert abs(m["net_profit_yoy"] - 0.0625) < 1e-6
    assert abs(m["revenue_yoy"] - 0.0632) < 1e-6
    assert abs(m["debt_to_assets"] - 0.128088) < 1e-5
    assert abs(m["gp_margin"] - 0.9129) < 1e-6
    assert abs(m["np_margin"] - (64626746712.18 / 130903889634.88)) < 1e-5
    assert abs(m["cfo_to_np"] - (30.502 / 51.53)) < 1e-5
    assert "CN:BJ:920001" in got

    # pit_backtest.fundamental_growth must handle flat pit_fundamentals_lake rows without KeyError('kind')
    import pit_backtest
    from datetime import date
    flat_rows = pit_fundamentals_lake.read_range_pit("2025-12-31", {"CN:SH:600519", "CN:BJ:920001"})
    g_before = pit_backtest.fundamental_growth(dict(fundamentals=flat_rows), date(2025, 10, 29))
    assert "CN:SH:600519" not in g_before
    assert abs(g_before["CN:BJ:920001"] - 0.15) < 1e-6
    g_on = pit_backtest.fundamental_growth(dict(fundamentals=flat_rows), date(2025, 10, 30))
    assert abs(g_on["CN:SH:600519"] - 0.0625) < 1e-6

    # research_evidence.pit_disclosures falls back to pit_fundamentals_lake even if stock_research fails or market is SSE/CN
    import research_evidence, market_reference, stock_research
    monkeypatch.setattr(market_reference, "instruments", lambda *a, **kw: [dict(local_symbol="600519", market="CN", provider_symbol="600519.SH")])
    monkeypatch.setattr(stock_research, "fundamental_disclosures", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("no snapshot")))
    disc_before = research_evidence.pit_disclosures(None, None, "dummy", "2025-10-29")
    assert disc_before == []
    disc_on = research_evidence.pit_disclosures(None, None, "dummy", "2025-10-30")
    assert len(disc_on) == 1
    assert disc_on[0]["report_period"] == "2025-09-30"
    assert abs(disc_on[0]["summary"]["roe"] - 0.2464) < 1e-6
    assert abs(disc_on[0]["summary"]["debt_to_assets"] - 0.128088) < 1e-5




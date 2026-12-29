"""Tests for DuckDB/Polars PIT data lake columnar engine, incremental sync, and full-market multi-factor screening."""
from datetime import date, timedelta
import pytest

import pit_lake
import pit_lake_engine
import screens


def _seed_lake(tmp_path, monkeypatch):
    monkeypatch.setenv("QUANTAI_PIT_LAKE_ROOT", str(tmp_path / "lake"))
    start = date(2025, 1, 2)
    days = []
    d = start
    while len(days) < 30:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)

    # 3 real A-share stocks + 1 ST stock + 1 suspended stock + 1 not-yet-listed stock
    specs = [
        ("CN:SZ:000001", "平安银行", "银行", 10.0, 0.008, 1_000_000, 6.5, 0.65, False, False, date(1991, 4, 3)),
        ("CN:SH:600519", "贵州茅台", "食品饮料", 1500.0, 0.004, 200_000, 24.0, 7.2, False, False, date(2001, 8, 27)),
        ("CN:SZ:300750", "宁德时代", "电力设备", 200.0, 0.012, 500_000, 18.0, 3.8, False, False, date(2018, 6, 11)),
        ("CN:SZ:000004", "*ST国华", "计算机", 12.0, 0.02, 300_000, 15.0, 2.0, True, False, date(1991, 1, 14)),
        ("CN:SH:600000", "浦发银行", "银行", 9.0, 0.005, 800_000, 5.5, 0.5, False, True, date(1999, 11, 10)),
        ("CN:BJ:830001", "未来新股", "机械设备", 20.0, 0.01, 100_000, 12.0, 1.5, False, False, date(2026, 1, 1)),
    ]

    for inst, name, ind, base, drift, vol, pe, pb, is_st, suspended, ipo in specs:
        bars = []
        vals = []
        price = base
        use_days = days[:-2] if suspended else days
        for i, day in enumerate(use_days):
            open_p = round(price, 4)
            close_p = round(price * (1.0 + drift * (1 if i % 3 != 0 else -0.3)), 4)
            high_p = round(max(open_p, close_p) * 1.01, 4)
            low_p = round(min(open_p, close_p) * 0.99, 4)
            bars.append(dict(
                instrument_id=inst,
                date=day.isoformat(),
                open=open_p,
                high=high_p,
                low=low_p,
                close=close_p,
                volume=vol * (1.5 if i == len(use_days) - 1 else 1.0),
            ))
            vals.append(dict(
                instrument_id=inst,
                date=day.isoformat(),
                pe_ttm=pe,
                pb_mrq=pb,
                ps_ttm=2.0,
                pcf_ncf_ttm=10.0,
                is_st=is_st,
                tradestatus="0" if suspended else "1",
            ))
            price = close_p
        pit_lake.merge_bars(inst, bars, use_days[0], use_days[-1])
        pit_lake.merge_valuations(inst, vals, use_days[0], use_days[-1], basic=dict(name=name, ipo_date=ipo))
        pit_lake.write_meta(inst, dict(industry=ind))
        # Seed PIT fundamentals: 2023-12-31 disclosed 2024-03-30, 2024-12-31 disclosed 2025-01-20 (before as_of),
        # plus a future restatement disclosed 2025-04-01 (must NOT leak at as_of = days[-1]).
        pit_lake.merge_fundamentals(
            inst,
            [
                dict(instrument_id=inst, kind="income", report_period="2023-12-31", disclosed_at="2024-03-30", net_profit=100.0),
                dict(instrument_id=inst, kind="income", report_period="2024-12-31", disclosed_at="2025-01-20", net_profit=130.0),
                dict(instrument_id=inst, kind="income", report_period="2024-12-31", disclosed_at="2025-04-01", net_profit=999.0),
            ],
            days[-1],
        )
    return days


def test_duckdb_polars_cross_section_and_pit_guards(tmp_path, monkeypatch):
    days = _seed_lake(tmp_path, monkeypatch)
    caps = pit_lake_engine.engine_capabilities()
    assert caps["duckdb"] is not None
    assert caps["polars"] is not None
    assert caps["primary"] == "duckdb+polars"

    panel = pit_lake_engine.query_lake_cross_section(as_of=days[-1])
    assert panel["engine"] == "duckdb+polars"
    by_id = {r["instrument_id"]: r for r in panel["items"]}

    # Future-listed stock must be excluded at as_of
    assert "CN:BJ:830001" not in by_id
    assert len(by_id) == 5

    # Fundamental PIT guard: future 2025-04-01 restatement (999) must not leak; YoY = (130-100)/100 = 0.3
    assert by_id["CN:SZ:000001"]["net_profit_yoy"] == pytest.approx(0.3, abs=1e-4)
    assert by_id["CN:SZ:000001"]["return_20"] is not None
    assert by_id["CN:SZ:000001"]["rsi_14"] is not None
    assert by_id["CN:SZ:000004"]["is_st"] is True
    assert by_id["CN:SH:600000"]["suspended"] is True


def test_cross_section_multi_factor_screen_filters_and_ranking(tmp_path, monkeypatch):
    days = _seed_lake(tmp_path, monkeypatch)
    panel = pit_lake_engine.query_lake_cross_section(as_of=days[-1])

    # Default excludes ST and suspended -> 3 tradable stocks left
    req = screens.Screen(
        mode="cross_section",
        source="pit_lake",
        as_of=days[-1].isoformat(),
        pe_ttm_min=1.0,
        pe_ttm_max=30.0,
        net_profit_yoy_min=0.1,
        factor_weights={"pe_ttm": -0.6, "return_20": 0.4},
        standardize="rank",
        top_n=10,
    )
    candidates, matched = screens.execute_cross_section(panel["items"], req.model_dump(mode="json"))
    assert matched == 3
    ids = [c["instrument_id"] for c in candidates]
    assert "CN:SZ:000004" not in ids  # ST excluded
    assert "CN:SH:600000" not in ids  # suspended excluded
    # Verify composite_score descending order
    scores = [c["composite_score"] for c in candidates]
    assert scores == sorted(scores, reverse=True)

    # Exchange + industry filter
    req_ind = screens.Screen(
        mode="cross_section",
        exchanges=["SZ"],
        industries=["电力设备"],
        factor_weights={"return_5": 1.0},
        standardize="zscore",
    )
    c2, m2 = screens.execute_cross_section(panel["items"], req_ind.model_dump(mode="json"))
    assert m2 == 1
    assert c2[0]["instrument_id"] == "CN:SZ:300750"

    # Invalid factor weight must be rejected
    with pytest.raises(Exception):
        screens.Screen(mode="cross_section", factor_weights={"__import__": 1.0})


def test_incremental_sync_plan_and_fault_isolation(tmp_path, monkeypatch):
    days = _seed_lake(tmp_path, monkeypatch)
    s_old, e_old = days[0], days[-1]
    e_new = e_old + timedelta(days=5)

    plan = pit_lake_engine.build_sync_plan(["CN:SZ:000001", "CN:SH:600036"], s_old, e_new)
    assert plan["total"] == 2
    assert plan["needs_sync"] == 2
    # 000001 already covers [s_old, e_old], so missing range should only start after e_old
    item_001 = next(x for x in plan["items"] if x["instrument_id"] == "CN:SZ:000001")
    assert len(item_001["missing_ranges"]) == 1
    assert item_001["missing_ranges"][0][0] == (e_old + timedelta(days=1)).isoformat()

    calls = []

    def fake_fetch(inst, s, e):
        calls.append((inst, s.isoformat(), e.isoformat()))
        if inst == "CN:SH:600036":
            raise RuntimeError("simulated upstream timeout")
        return [dict(instrument_id=inst, date=e.isoformat(), open=12.0, high=12.5, low=11.8, close=12.3, volume=500000)]

    res = pit_lake_engine.sync_universe_incremental(
        ["CN:SZ:000001", "CN:SH:600036"], s_old, e_new, fetch_bars=fake_fetch
    )
    assert res["synced"] == 1
    assert res["failed_count"] == 1
    assert res["failed"][0]["instrument_id"] == "CN:SH:600036"
    assert res["rows_written"] == 1

    # Re-running the same range for 000001 must skip without fetching
    calls.clear()
    res2 = pit_lake_engine.sync_universe_incremental(["CN:SZ:000001"], s_old, e_new, fetch_bars=fake_fetch)
    assert res2["skipped_up_to_date"] == 1
    assert res2["synced"] == 0
    assert calls == []


def test_tdx_market_sync_parallel_downloads_resume_and_holidays(tmp_path, monkeypatch):
    import astock_market

    monkeypatch.setenv("QUANTAI_PIT_LAKE_ROOT", str(tmp_path / "lake"))
    holiday = date(2026, 10, 1)
    broken = date(2026, 10, 9)
    fetched = []

    def fake_package(day, a_shares_only=True):
        fetched.append(day)
        if day == holiday:
            return None
        if day == broken:
            raise RuntimeError("simulated corrupt zip")
        return [dict(instrument_id="CN:SZ:000001", date=day.isoformat(), open=10.0, high=10.5, low=9.8,
                     close=10.2, volume=1000, amount=10200.0, name="平安银行")]

    monkeypatch.setattr(astock_market, "tdx_daily_package", fake_package)
    seen = []
    res = pit_lake_engine.sync_market_tdx_range(
        date(2026, 9, 28), date(2026, 10, 11), refresh_meta=False, download_workers=4, progress=seen.append,
    )
    weekdays = [d for d in (date(2026, 9, 28) + timedelta(days=i) for i in range(14)) if d.weekday() < 5]
    assert sorted(fetched) == weekdays
    assert seen == [d.isoformat() for d in weekdays]
    assert res["skipped_holidays"] == [holiday.isoformat()]
    assert [f["date"] for f in res["failed_days"]] == [broken.isoformat()]
    assert len(res["synced_days"]) == len(weekdays) - 2 and res["total_rows_written"] == len(weekdays) - 2

    fetched.clear()
    rerun = pit_lake_engine.sync_market_tdx_range(
        date(2026, 9, 28), date(2026, 10, 11), refresh_meta=False, download_workers=4,
    )
    assert sorted(fetched) == [holiday, broken]
    assert len(rerun["skipped_cached"]) == len(weekdays) - 2


def test_reference_tables_from_tdx_days_adjustment_st_listing_and_schema_upgrade(tmp_path, monkeypatch):
    import astock_market
    import pit_lake_reference

    monkeypatch.setenv("QUANTAI_PIT_LAKE_ROOT", str(tmp_path / "lake"))
    days = [date(2026, 3, 2) + timedelta(days=i) for i in range(12)]
    days = [d for d in days if d.weekday() < 5]
    ex_day, st_day, ipo_day, migrate_day = days[3], days[4], days[2], days[6]
    pit_lake._write_parquet(pit_lake.lake_root() / "bars" / f"_tdx_day_{days[0].strftime('%Y%m%d')}.parquet",
                            [dict(instrument_id="CN:SZ:000001", date=days[0].isoformat(), open=1.0, high=1.0,
                                  low=1.0, close=1.0, volume=1.0, amount=1.0)])
    fetched = []

    def row(inst, d, close, prev, name, open_=None):
        o = close if open_ is None else open_
        return dict(instrument_id=inst, date=d.isoformat(), name=name, prev_close=prev, open=o,
                    high=max(o, close), low=min(o, close) if o > 0 else 0.0, close=close,
                    volume=100.0 if o > 0 else 0.0, amount=1000.0)

    def fake_package(day, a_shares_only=True):
        fetched.append(day)
        # 1.0 cash dividend: from ex_day the exchange reference previous close is 9.0
        rows = [row("CN:SZ:000001", day, 10.0 if day < ex_day else 9.0, 10.0 if day < ex_day else 9.0, "平安银行")]
        rows.append(row("CN:SH:600001", day, 5.0, 5.0, "*ST样本" if day >= st_day else "样本股",
                        open_=0.0 if day == days[1] else None))
        if day >= ipo_day:
            rows.append(row("CN:SH:688999", day, 30.0, 25.0 if day == ipo_day else 30.0, "新股"))
        if day < migrate_day:
            rows.append(row("CN:BJ:430001", day, 8.0, 8.0, "北交样本"))
        else:
            rows.append(row("CN:BJ:920001", day, 8.0, 8.0, "北交新名" if day == days[-1] else "北交样本"))
        if day <= days[1]:
            rows.append(row("CN:SZ:000999", day, 3.0, 3.0, "退市样本"))
        return rows

    monkeypatch.setattr(astock_market, "tdx_daily_package", fake_package)
    pit_lake_engine.sync_market_tdx_range(days[0], days[-1], refresh_meta=False)
    assert fetched == days, "legacy day partition without name/prev_close must be re-ingested"

    manifest = pit_lake_reference.build()
    assert manifest["sessions"] == len(days) and manifest["sessions_missing_prev_close"] == 0
    assert pit_lake_reference.load_calendar() == [d.isoformat() for d in days]
    assert manifest["restrictions"] == ["scraped_public_unlicensed", "personal_only"]

    assert pit_lake_reference.hfq_factor("CN:SZ:000001", days[2]) == 1.0
    assert pit_lake_reference.hfq_factor("CN:SZ:000001", ex_day) == pytest.approx(10.0 / 9.0)
    raw = [dict(date=d.isoformat(), close=10.0 if d < ex_day else 9.0) for d in days]
    hfq = pit_lake_reference.adjust_rows("CN:SZ:000001", raw, "hfq")
    assert {round(r["close"], 6) for r in hfq} == {10.0}
    qfq = pit_lake_reference.adjust_rows("CN:SZ:000001", raw, "qfq")
    assert {round(r["close"], 6) for r in qfq} == {9.0} and qfq[-1]["close"] == 9.0
    assert pit_lake_reference.hfq_factor("CN:SH:600001", days[-1]) == 1.0

    import pyarrow.parquet as pq
    ref = pit_lake_reference.reference_dir()
    inst = {r["instrument_id"]: r for r in pq.read_table(ref / "instruments.parquet").to_pylist()}
    assert inst["CN:SH:688999"]["ipo_date"] == ipo_day and not inst["CN:SH:688999"]["listed_before_window"]
    assert inst["CN:SZ:000001"]["ipo_date"] is None and inst["CN:SZ:000001"]["listed_before_window"]
    assert inst["CN:SZ:000999"]["delisted"] and inst["CN:SZ:000999"]["last_date"] == days[1]
    assert inst["CN:BJ:430001"]["code_successor"] == "CN:BJ:920001" and not inst["CN:BJ:430001"]["delisted"]
    assert inst["CN:BJ:920001"]["code_predecessor"] == "CN:BJ:430001" and inst["CN:BJ:920001"]["ipo_date"] is None
    assert inst["CN:SH:600001"]["suspended_sessions"] == 1
    status = pq.read_table(ref / "status_intervals.parquet").to_pylist()
    assert [(s["instrument_id"], s["kind"], s["start_date"], s["end_date"]) for s in status] == [
        ("CN:SH:600001", "st", st_day, days[-1]),
        ("CN:SZ:000999", "delisting", days[0], days[1]),
    ]

    before = {r["instrument_id"]: r for r in pit_lake_engine.query_lake_cross_section(as_of=days[3])["items"]}
    after = {r["instrument_id"]: r for r in pit_lake_engine.query_lake_cross_section(as_of=days[-1])["items"]}
    assert before["CN:SH:600001"]["is_st"] is False and after["CN:SH:600001"]["is_st"] is True


def test_cross_section_skips_tdx_suspended_rows_and_lake_never_stores_open_session(tmp_path, monkeypatch):
    import astock_market
    import bars
    from datetime import datetime, timezone

    monkeypatch.setenv("QUANTAI_PIT_LAKE_ROOT", str(tmp_path / "lake"))
    last = date(2026, 10, 16)

    def fake_package(day, a_shares_only=True):
        rows = [dict(instrument_id="CN:SZ:000001", date=day.isoformat(), open=10.0, high=10.5, low=9.8,
                     close=10.0 + day.day / 100, volume=1000, amount=10000.0)]
        if day == last:
            rows.append(dict(instrument_id="CN:SH:600421", date=day.isoformat(), open=0.0, high=0.0, low=0.0,
                             close=11.53, volume=0, amount=0.0))
        else:
            rows.append(dict(instrument_id="CN:SH:600421", date=day.isoformat(), open=11.5, high=11.6, low=11.4,
                             close=11.53, volume=500, amount=5765.0))
        return rows

    monkeypatch.setattr(astock_market, "tdx_daily_package", fake_package)
    pit_lake_engine.sync_market_tdx_range(date(2026, 10, 12), last, refresh_meta=False)
    panel = pit_lake_engine.query_lake_cross_section(as_of=last)
    by_id = {r["instrument_id"]: r for r in panel["items"]}
    active = by_id["CN:SZ:000001"]
    assert active["trade_date"] == last.isoformat() and active["suspended"] is False
    suspended = by_id["CN:SH:600421"]
    assert suspended["trade_date"] == (last - timedelta(days=1)).isoformat()
    assert suspended["suspended"] is True
    assert suspended["open"] > 0 and suspended["low"] > 0

    utc = timezone.utc
    assert bars._last_closed_session_date(datetime(2026, 12, 22, 3, 0, tzinfo=utc)) == date(2026, 12, 21)
    assert bars._last_closed_session_date(datetime(2026, 12, 22, 7, 30, tzinfo=utc)) == date(2026, 12, 22)
    assert bars._last_closed_session_date(datetime(2026, 12, 21, 17, 0, tzinfo=utc)) == date(2026, 12, 21)

    today = date(2026, 12, 22)
    monkeypatch.setattr(bars, "_last_closed_session_date", lambda now=None: date(2026, 12, 21))

    def fake_daily(code, start, end, adjust=""):
        return [dict(date=d.isoformat(), open=1500.0, high=1510.0, low=1495.0, close=1505.0,
                     volume_shares=1000, amount_cny=1.5e6) for d in (date(2026, 12, 21), today)]

    monkeypatch.setattr(astock_market, "tencent_daily", fake_daily)
    returned = bars._fetch_on_demand_bars("CN:SH:600519", "raw", date(2026, 12, 1), today)
    assert [r["date"] for r in returned] == ["2026-12-21", "2026-12-22"]
    stored = pit_lake._read_parquet(pit_lake.bars_path("CN:SH:600519"))
    assert [str(r["date"])[:10] for r in stored] == ["2026-12-21"]


def test_default_as_of_anchors_to_latest_tdx_day_and_snapshot_valuations_pit(tmp_path, monkeypatch):
    """On-demand per-stock bars for day T+1 must not shift full-market default as_of away from TDX day T,
    snapshot valuations must feed PE/PB filters strictly by date <= as_of, and TDX partitions serve BJ history."""
    import bars

    monkeypatch.setenv("QUANTAI_ARTIFACTS_DIR", str(tmp_path))
    pit_lake_engine.invalidate_cross_section_cache()
    bars._TDX_BARS_CACHE.clear()

    d1, d2, d3 = date(2026, 12, 18), date(2026, 12, 21), date(2026, 12, 22)
    bars_dir = pit_lake.lake_root() / "bars"
    bars_dir.mkdir(parents=True, exist_ok=True)
    for day in (d1, d2):
        pit_lake._write_parquet(
            bars_dir / f"_tdx_day_{day.isoformat().replace('-', '')}.parquet",
            [
                dict(instrument_id="CN:SH:600519", date=day.isoformat(), name="贵州茅台",
                     prev_close=1500.0, open=1500.0, high=1520.0, low=1490.0, close=1510.0, volume=1000.0, amount=1.5e6),
                dict(instrument_id="CN:SZ:000001", date=day.isoformat(), name="平安银行",
                     prev_close=10.0, open=10.0, high=10.2, low=9.9, close=10.1, volume=2000.0, amount=2e4),
                dict(instrument_id="CN:BJ:430047", date=day.isoformat(), name="诺思兰德",
                     prev_close=12.0, open=12.0, high=12.5, low=11.8, close=12.3, volume=500.0, amount=6e3),
            ],
        )

    # One single stock gets an on-demand bar for d3 while TDX full-market is still at d2.
    pit_lake.merge_bars(
        "CN:SH:600519",
        [dict(instrument="CN:SH:600519", date=d3.isoformat(), open=1510.0, high=1530.0, low=1505.0,
              close=1525.0, volume_shares=1200, amount_cny=1.8e6)],
        d3,
        d3,
    )

    written = pit_lake_engine.save_snapshot_valuations(
        [
            dict(instrument_id="CN:SH:600519", name="贵州茅台", price=1510.0, pe_ttm=22.5, pb=7.1, suspended=False),
            dict(instrument_id="CN:SZ:000001", name="平安银行", price=10.1, pe_ttm=5.8, pb=0.62, suspended=False),
        ],
        d2,
    )
    assert written == 2

    # Full-market default query must stay anchored to d2 so 000001 & 430047 are NOT falsely suspended.
    panel = pit_lake_engine.query_lake_cross_section()
    assert panel["as_of"] == d2.isoformat()
    by_id = {r["instrument_id"]: r for r in panel["items"]}
    assert by_id["CN:SH:600519"]["suspended"] is False and by_id["CN:SH:600519"]["pe_ttm"] == pytest.approx(22.5)
    assert by_id["CN:SZ:000001"]["suspended"] is False and by_id["CN:SZ:000001"]["pb_mrq"] == pytest.approx(0.62)
    assert by_id["CN:BJ:430047"]["suspended"] is False

    # PIT guard: at d1 (< d2), d2 valuation snapshot must NOT leak.
    earlier = pit_lake_engine.query_lake_cross_section(as_of=d1)
    earlier_by_id = {r["instrument_id"]: r for r in earlier["items"]}
    assert earlier_by_id["CN:SH:600519"]["pe_ttm"] is None

    # Default PE 0-40 screen hits both valued stocks.
    cands, matched = screens.execute_cross_section(
        panel["items"], dict(pe_ttm_min=0, pe_ttm_max=40, exclude_st=True, exclude_suspended=True, top_n=20)
    )
    assert matched == 2 and {c["instrument_id"] for c in cands} == {"CN:SH:600519", "CN:SZ:000001"}

    # BJ historical symbol served directly from TDX day partitions.
    bj_rows = bars._tdx_rows_for_instrument("CN:BJ:430047")
    assert [str(r["date"])[:10] for r in bj_rows] == [d1.isoformat(), d2.isoformat()]

    # Immutable historical valuation guard: overwrite=False must not clobber existing partition.
    skipped = pit_lake_engine.save_snapshot_valuations(
        [dict(instrument_id="CN:SH:600519", name="贵州茅台", price=9999.0, pe_ttm=99.0, pb=99.0, suspended=False)],
        d2,
        overwrite=False,
    )
    assert skipped == 0
    panel_after = pit_lake_engine.query_lake_cross_section(as_of=d2)
    by_id_after = {r["instrument_id"]: r for r in panel_after["items"]}
    assert by_id_after["CN:SH:600519"]["pe_ttm"] == pytest.approx(22.5)


def test_data_center_canonical_codes_gap_ranges_stats_and_hfq_cross_section(tmp_path, monkeypatch):
    """Regression suite for Data Center audit fixes:
    1. Code normalization prevents split keys (000001.SZ -> CN:SZ:000001).
    2. Disjoint sync windows preserve interior missing ranges (no gap masking) & empty fetches do not mark covered.
    3. stats() accurately counts TDX day partitions & never counts _market_meta.json as a ghost instrument.
    4. sync_market_tdx_range never writes today's live snapshot valuation into historical partitions.
    5. Cross-section technical returns apply hfq adjustment on ex-dividend days.
    """
    import astock_market
    import pit_lake_reference
    import pit_lake_jobs

    monkeypatch.setenv("QUANTAI_PIT_LAKE_ROOT", str(tmp_path / "lake"))
    pit_lake_engine.invalidate_cross_section_cache()

    # 1. Canonical normalization & disjoint range tracking
    assert pit_lake.canonical_instrument_id("000001.SZ") == "CN:SZ:000001"
    assert pit_lake.canonical_instrument_id("sh.600519") == "CN:SH:600519"
    assert pit_lake.canonical_instrument_id("BJ920001") == "CN:BJ:920001"

    def fake_fetch(inst, s, e):
        assert inst == "CN:SZ:000001"
        if s == date(2025, 3, 1):
            return []  # Empty fetch must NOT mark [2025-03-01, 2025-03-10] covered
        return [dict(instrument_id=inst, date=s.isoformat(), open=10.0, high=10.2, low=9.8, close=10.0, volume=1000.0)]

    # Sync June first, then January -> interior Feb-May gap must remain detectable
    res1 = pit_lake_engine.sync_universe_incremental(["000001.SZ"], date(2025, 6, 1), date(2025, 6, 10), fetch_bars=fake_fetch)
    assert res1["synced"] == 1 and res1["rows_written"] == 1
    assert pit_lake.bars_path("CN:SZ:000001").exists()
    assert not pit_lake.bars_path("000001.SZ").exists()

    res2 = pit_lake_engine.sync_universe_incremental(["000001.SZ"], date(2025, 1, 1), date(2025, 1, 10), fetch_bars=fake_fetch)
    assert res2["synced"] == 1
    plan = pit_lake_engine.build_sync_plan(["000001.SZ"], date(2025, 1, 1), date(2025, 6, 10))
    assert plan["items"][0]["instrument_id"] == "CN:SZ:000001"
    assert plan["items"][0]["missing_ranges"] == [["2025-01-11", "2025-05-31"]]

    # Empty fetch does not falsely mark window covered
    res_empty = pit_lake_engine.sync_universe_incremental(["000001.SZ"], date(2025, 3, 1), date(2025, 3, 10), fetch_bars=fake_fetch)
    assert res_empty["empty_count"] == 1 and res_empty["synced"] == 0
    plan_after_empty = pit_lake_engine.build_sync_plan(["000001.SZ"], date(2025, 3, 1), date(2025, 3, 10))
    assert plan_after_empty["needs_sync"] == 1

    # 2. Historical TDX sync must NOT write today's live valuation snapshot into historical date partitions
    hist_days = [date(2024, 5, 6), date(2024, 5, 7), date(2024, 5, 8)]

    def fake_tdx(day, a_shares_only=True):
        # 50% stock split / ex-dividend on 2024-05-07: prior close 20.0, exchange prev_close 10.0, close 10.0 (true return = 0%)
        if day == hist_days[0]:
            return [dict(instrument_id="CN:SH:600519", date=day.isoformat(), name="贵州茅台", prev_close=20.0,
                         open=20.0, high=20.0, low=20.0, close=20.0, volume=100.0, amount=2000.0)]
        return [dict(instrument_id="CN:SH:600519", date=day.isoformat(), name="贵州茅台", prev_close=10.0,
                     open=10.0, high=10.0, low=10.0, close=10.0, volume=200.0, amount=2000.0)]

    monkeypatch.setattr(astock_market, "tdx_daily_package", fake_tdx)
    monkeypatch.setattr(astock_market, "market_snapshot", lambda board="all": [
        dict(instrument_id="CN:SH:600519", name="贵州茅台", price=1500.0, pe_ttm=25.0, pb=8.0, suspended=False)
    ])
    sync_res = pit_lake_engine.sync_market_tdx_range(hist_days[0], hist_days[-1], refresh_meta=True)
    assert sync_res["valuations_written"] == 0, "Historical sync must NOT write today's live PE/PB into past dates"
    assert sync_res["reference_rebuilt"] is True

    # 3. stats() accurately counts TDX partitions & excludes _market_meta.json as a ghost instrument
    st = pit_lake.stats()
    assert st["tdx_day_files"] == 3
    assert st["tdx_bar_rows"] == 3
    assert st["instrument_count"] == 2  # CN:SZ:000001 + CN:SH:600519 (NOT 3 with ghost _market_meta)
    assert all(item["instrument"] is not None for item in st["instruments"])

    # 4. Ex-dividend day cross-section return_1 must be ~0.0 (hfq-adjusted), NOT -0.5
    panel = pit_lake_engine.query_lake_cross_section(as_of=hist_days[1])
    by_id = {r["instrument_id"]: r for r in panel["items"]}
    assert by_id["CN:SH:600519"]["close"] == pytest.approx(10.0)
    assert by_id["CN:SH:600519"]["return_1"] == pytest.approx(0.0, abs=1e-5)

    # 5. Health report & async job runner
    health = pit_lake_engine.lake_health_report()
    assert health["tdx_day_files"] == 3
    assert health["reference"] is not None

    job = pit_lake_jobs.submit_job("ws-1", "u-1", "rebuild_reference", {})
    assert job["kind"] == "rebuild_reference"
    # Wait briefly for background thread to finish
    import time
    for _ in range(40):
        jobs = pit_lake_jobs.list_jobs("ws-1")
        if jobs and jobs[0]["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.05)
    assert jobs[0]["status"] == "succeeded"


def test_cross_section_from_rows_preserves_wide_fundamentals_and_hfq():
    """cross_section_from_rows 须保留宽表财务指标并支持传入 adj_events_df 复权计算。"""
    import polars as pl

    bars = [
        dict(instrument_id="CN:SH:600519", date="2025-05-06", open=20.0, high=20.0, low=20.0, close=20.0, volume=100.0, amount=2000.0),
        dict(instrument_id="CN:SH:600519", date="2025-05-07", open=10.0, high=10.0, low=10.0, close=10.0, volume=200.0, amount=2000.0),
    ]
    adj_df = pl.DataFrame([
        dict(instrument_id="CN:SH:600519", date="2025-05-07", hfq_factor=2.0),
    ])
    fundamentals = [
        dict(
            instrument_id="CN:SH:600519",
            report_period="2025-03-31",
            disclosed_at="2025-04-28",
            roe=0.22,
            np_margin=0.51,
            gp_margin=0.91,
            net_profit_yoy=0.14,
            debt_to_assets=0.18,
            cfo_to_np=1.05,
        ),
        # 未来披露不得泄漏
        dict(
            instrument_id="CN:SH:600519",
            report_period="2025-06-30",
            disclosed_at="2025-08-15",
            roe=-0.50,
            debt_to_assets=0.95,
        ),
    ]
    panel = pit_lake_engine.cross_section_from_rows(
        bars, fundamentals=fundamentals, as_of="2025-05-07", adj_events_df=adj_df
    )
    assert len(panel["items"]) == 1
    row = panel["items"][0]
    assert row["return_1"] == pytest.approx(0.0, abs=1e-5)
    assert row["roe"] == pytest.approx(0.22)
    assert row["debt_to_assets"] == pytest.approx(0.18)
    assert row["cfo_to_np"] == pytest.approx(1.05)
    assert row["np_margin"] == pytest.approx(0.51)
    assert row["gp_margin"] == pytest.approx(0.91)
    assert row["net_profit_yoy"] == pytest.approx(0.14)




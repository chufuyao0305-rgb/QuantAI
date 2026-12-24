"""GAP-21 Brinson inputs: SW/CSI table parsing, Tencent closes, snapshot cache and incremental sync (no network)."""
import json

import pytest

import official_constituents as oc
import official_market_data as omd

SW_ROWS = [
    ["股票代码", "计入日期", "行业代码", "更新日期"],
    ["000001", 33331.0, "440101", 42304.6],
    ["000001", 44407.0, "480301", 46006.7],
    ["600519", 36000.0, "340301", 42304.6],
]

CSI_ROWS = [
    ["日期Date", "指数代码 Index Code", "指数名称 Index Name", "指数英文名称", "成份券代码Constituent Code",
     "成份券名称Constituent Name", "成份券英文名称", "交易所", "交易所英文", "权重(%)weight"],
    ["20261130", "000300", "沪深300", "CSI 300", "600519", "贵州茅台", "Kweichow", "上海证券交易所", "SSE", 60.0],
    ["20261130", "000300", "沪深300", "CSI 300", "000001", "平安银行", "Ping An", "深圳证券交易所", "SZSE", 40.0],
]


def _weights(weight_date: str) -> dict:
    return {
        "index_code": "000300",
        "weight_date": weight_date,
        "constituents": [
            {"code": "000001", "name": "平安银行", "weight_pct": 40.0},
            {"code": "600519", "name": "贵州茅台", "weight_pct": 60.0},
        ],
    }


def test_excel_serial_dates_are_converted():
    assert oc.excel_serial_to_date(44197) == "2021-01-01"
    assert oc.excel_serial_to_date(33331) == "1991-04-03"


def test_sw_table_parses_serial_dates_and_keeps_point_in_time_lookup():
    rows = oc.parse_sw_classify_table(SW_ROWS)
    assert [r["start_date"] for r in rows if r["code"] == "000001"] == ["1991-04-03", "2021-07-30"]
    # Before the 2021 reclassification Ping An sat under legacy 440000; after it, 480000.
    assert omd.sw_industry_as_of(rows, "000001", as_of="2020-01-01")["l1_code"] == "440000"
    assert omd.sw_industry_as_of(rows, "000001", as_of="2022-01-01")["l1_code"] == "480000"


def test_sw_table_rejects_changed_header_and_empty_input():
    with pytest.raises(ValueError, match="SW_CLASSIFY_HEADER_CHANGED"):
        oc.parse_sw_classify_table([["代码", "日期", "行业"], ["000001", 33331.0, "440101"]])
    with pytest.raises(ValueError, match="SW_CLASSIFY_EMPTY"):
        oc.parse_sw_classify_table([])


def test_csi_table_parses_weight_date_and_constituents():
    doc = oc.parse_csi_closeweight_table(CSI_ROWS, "000300")
    assert doc["weight_date"] == "2026-11-30"
    assert [c["code"] for c in doc["constituents"]] == ["000001", "600519"]
    assert sum(c["weight_pct"] for c in doc["constituents"]) == pytest.approx(100.0)


def test_csi_table_accepts_numeric_date_cells_without_serial_conversion():
    rows = [list(CSI_ROWS[0]), [20261130.0] + CSI_ROWS[1][1:], [20261130.0] + CSI_ROWS[2][1:]]
    assert oc.parse_csi_closeweight_table(rows, "000300")["weight_date"] == "2026-11-30"


def test_csi_table_rejects_bad_weight_sum_and_mixed_dates():
    bad_sum = [CSI_ROWS[0], CSI_ROWS[1][:-1] + [10.0], CSI_ROWS[2][:-1] + [10.0]]
    with pytest.raises(ValueError, match="CSI_WEIGHT_SUM_INVALID"):
        oc.parse_csi_closeweight_table(bad_sum, "000300")
    mixed = [CSI_ROWS[0], CSI_ROWS[1], ["20261129"] + CSI_ROWS[2][1:]]
    with pytest.raises(ValueError, match="CSI_WEIGHT_DATE_AMBIGUOUS"):
        oc.parse_csi_closeweight_table(mixed, "000300")


def test_tencent_symbol_prefixes_and_rejects_other_exchanges():
    assert oc.tencent_symbol("600519") == "sh600519"
    assert oc.tencent_symbol("000001") == "sz000001"
    assert oc.tencent_symbol("300750") == "sz300750"
    with pytest.raises(ValueError, match="EXCHANGE_UNSUPPORTED"):
        oc.tencent_symbol("430047")


def test_tencent_payload_parses_unadjusted_closes_and_empty_days():
    payload = {"code": 0, "data": {"sh600519": {"day": [
        ["2026-01-02", "1", "1700.5", "1710", "1690", "100"],
        ["2026-01-05", "1", "1720.0", "1730", "1710", "90"],
    ]}}}
    assert oc.parse_tencent_closes(payload, "sh600519") == {"2026-01-02": 1700.5, "2026-01-05": 1720.0}
    assert oc.parse_tencent_closes({"code": 0, "data": {"sz000001": {"day": []}}}, "sz000001") == {}


def test_tencent_payload_rejects_errors_format_changes_and_bad_prices():
    with pytest.raises(RuntimeError, match="TENCENT_KLINE_ERROR"):
        oc.parse_tencent_closes({"code": 1001, "data": {}}, "sh600519")
    with pytest.raises(RuntimeError, match="FORMAT_CHANGED"):
        oc.parse_tencent_closes({"code": 0, "data": {}}, "sh600519")
    with pytest.raises(RuntimeError, match="BAD_CLOSE"):
        oc.parse_tencent_closes({"code": 0, "data": {"sh600519": {"day": [["2026-01-02", "1", "0", "1", "1", "1"]]}}}, "sh600519")


def test_fetch_tencent_closes_falls_back_to_next_host_and_trims_window(monkeypatch):
    calls = []

    def fake_get(url, *, referer, timeout, context=None):
        calls.append(url)
        if "web.ifzq" in url:
            raise OSError("primary host down")
        return json.dumps({"code": 0, "data": {"sz000001": {"day": [
            ["2025-12-31", "1", "2.0", "1", "1", "1"],
            ["2026-01-02", "1", "3.0", "1", "1", "1"],
            ["2026-02-01", "1", "9.0", "1", "1", "1"],
        ]}}}).encode("utf-8")

    monkeypatch.setattr(oc, "_http_get", fake_get)
    closes = oc.fetch_tencent_closes("000001", "2026-01-01", "2026-01-31")
    assert closes == {"2026-01-02": 3.0}
    assert len(calls) == 2 and "web.ifzq" in calls[0] and "ifzq.gtimg.cn" in calls[1]
    assert calls[1].endswith("/appstock/app/newfqkline/get?param=sz000001,day,2026-01-01,2026-01-31,640,")


def test_fetch_tencent_closes_raises_when_every_host_fails(monkeypatch):
    def always_fail(url, *, referer, timeout, context=None):
        raise OSError("down")

    monkeypatch.setattr(oc, "_http_get", always_fail)
    with pytest.raises(RuntimeError, match="TENCENT_KLINE_FETCH_FAILED:600519"):
        oc.fetch_tencent_closes("600519", "2026-01-01", "2026-01-31")


def test_snapshot_selection_is_point_in_time(tmp_path):
    for weight_date in ("2026-10-30", "2026-11-30"):
        oc.save_weight_snapshot("000300", {"index_code": "000300", "weight_date": weight_date, "constituents": []}, root=tmp_path)

    snap, following = oc.select_weight_snapshot("000300", "2026-11-02", root=tmp_path)
    assert snap["weight_date"] == "2026-10-30" and following == "2026-11-30"
    snap, following = oc.select_weight_snapshot("000300", "2026-12-01", root=tmp_path)
    assert snap["weight_date"] == "2026-11-30" and following is None
    # Before the first snapshot nothing is effective.
    assert oc.select_weight_snapshot("000300", "2026-09-01", root=tmp_path) == (None, "2026-10-30")
    assert oc.list_weight_snapshots("000300", root=tmp_path) == ["2026-10-30", "2026-11-30"]


def test_sync_saves_snapshot_then_extends_closes_incrementally(monkeypatch, tmp_path):
    monkeypatch.setattr(oc, "fetch_csi_closeweight", lambda code, timeout=60: _weights("2026-11-30"))
    monkeypatch.setattr(oc, "fetch_sw_classify", lambda timeout=60: oc.parse_sw_classify_table(SW_ROWS))
    calls = []

    def fake_closes(code, start, end, timeout=20):
        calls.append((code, start, end))
        if code == "000001":
            raise RuntimeError("TENCENT_KLINE_FETCH_FAILED:000001")
        return {start: 100.0, end: 120.0} if start != end else {end: 120.0}

    monkeypatch.setattr(oc, "fetch_tencent_closes", fake_closes)
    first = oc.sync_benchmark_sector_inputs("000300", end_date="2026-12-10", root=tmp_path, sleep_seconds=0)
    assert first["failed_codes"] == ["000001"] and first["with_closes"] == 1
    assert {c[1] for c in calls if c[0] == "600519"} == {"2026-11-30"}  # first fetch starts at the snapshot date

    snap = oc.load_weight_snapshot("000300", "2026-11-30", root=tmp_path)
    assert {c["code"]: c["l1_code"] for c in snap["constituents"]} == {"000001": "480000", "600519": "340000"}
    closes_doc = oc.load_benchmark_closes("000300", root=tmp_path)
    assert closes_doc["synced_through"] == "2026-12-10"
    assert set(closes_doc["closes"]["600519"]) == {"2026-11-30", "2026-12-10"}
    assert closes_doc["failed_codes"] == ["000001"]

    # Second run: only days after the last cached close are requested.
    calls.clear()
    second = oc.sync_benchmark_sector_inputs("000300", end_date="2026-12-18", root=tmp_path, sleep_seconds=0)
    assert second["synced_through"] == "2026-12-18"
    assert [c for c in calls if c[0] == "600519"] == [("600519", "2026-12-11", "2026-12-18")]
    assert oc.load_benchmark_closes("000300", root=tmp_path)["synced_through"] == "2026-12-18"
    assert omd.load_sw_history(root=tmp_path)


def test_sync_rejects_unsupported_benchmark_and_overlong_span(monkeypatch, tmp_path):
    with pytest.raises(ValueError, match="BENCHMARK_UNSUPPORTED"):
        oc.sync_benchmark_sector_inputs("399300", end_date="2026-12-18", root=tmp_path)
    monkeypatch.setattr(oc, "fetch_csi_closeweight", lambda code, timeout=60: _weights("2024-01-31"))
    monkeypatch.setattr(oc, "fetch_sw_classify", lambda timeout=60: oc.parse_sw_classify_table(SW_ROWS))
    with pytest.raises(ValueError, match="SYNC_SPAN_TOO_LONG"):
        oc.sync_benchmark_sector_inputs("000300", end_date="2026-12-18", root=tmp_path, sleep_seconds=0)


def test_missing_cache_is_empty_not_error(tmp_path):
    assert oc.list_weight_snapshots("000300", root=tmp_path) == []
    assert oc.load_weight_snapshot("000300", "2026-11-30", root=tmp_path) is None
    assert oc.load_benchmark_closes("000300", root=tmp_path) == {"index_code": "000300", "synced_through": None, "closes": {}}


def test_csi_http_helpers_retry_transient_timeout(monkeypatch):
    class _FakeResp:
        def __init__(self, body: bytes):
            self._body = body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return self._body

    calls = {"oc": 0, "omd": 0}

    def flaky_oc(req, timeout=None, context=None):
        calls["oc"] += 1
        if calls["oc"] < 3:
            raise TimeoutError("The read operation timed out")
        return _FakeResp(b"ok-bytes")

    monkeypatch.setattr(oc, "urlopen", flaky_oc)
    assert oc._http_get("https://example.invalid/x", referer="https://example.invalid/", timeout=5, retries=3, backoff_seconds=0) == b"ok-bytes"
    assert calls["oc"] == 3

    def flaky_omd(req, timeout=None):
        calls["omd"] += 1
        if calls["omd"] == 1:
            raise TimeoutError("The read operation timed out")
        payload = '{"code":"200","data":[{"indexCode":"000905","tradeDate":"20261222","close":5800.5,"open":5790,"high":5810,"low":5780}]}'
        return _FakeResp(payload.encode("utf-8"))

    monkeypatch.setattr(omd, "urlopen", flaky_omd)
    rows = omd.fetch_csi_index_daily("000905", "2026-12-20", "2026-12-22", timeout=5, retries=3, backoff_seconds=0)
    assert calls["omd"] == 2 and len(rows) == 1 and rows[0]["close"] == 5800.5

"""Unit tests for A-share news entity linking, noise filtering, and focus-stock CNINFO alerts."""
from datetime import datetime, timezone

import pytest

import alert_webhooks
import news_alerts
import news_entity_linker
import task_schedules


SAMPLE_CATALOG = news_entity_linker.compile_catalog([
    ("CN:SH:600548", "深高速"),
    ("CN:SH:603232", "格尔软件"),
    ("CN:SZ:001965", "招商公路"),
    ("CN:SH:600519", "贵州茅台"),
    ("CN:SH:601318", "中国平安"),
    ("CN:SZ:300502", "新易盛"),
    ("CN:SZ:000001", "平安银行"),
    ("CN:SH:600000", "浦发银行"),
    ("CN:SZ:000651", "格力电器"),
    ("CN:SH:600111", "*ST北稀"),
    ("CN:SH:600888", "新疆众和"),
    ("CN:SH:601000", "唐山港"),
    ("CN:SZ:300024", "机器人"),
    ("CN:SH:600999", "茅台"),  # synthetic 2-char non-ambiguous test entry
])


def test_extract_instruments_matches_real_cls_headlines_without_false_positives():
    # Real CLS headlines observed in production test server
    assert news_entity_linker.extract_instruments(
        "格尔软件：目前公司抗量子密码相关业务正处于市场推广初期", catalog=SAMPLE_CATALOG
    ) == ["CN:SH:603232"]

    assert news_entity_linker.extract_instruments(
        "深高速：招商公路对公司持股比例增至10%", catalog=SAMPLE_CATALOG
    ) == ["CN:SH:600548", "CN:SZ:001965"]

    # Pure social/non-A-share headline must return empty
    assert news_entity_linker.extract_instruments(
        "黑龙江省对哈尔滨市有关企业宰销濒死病猪问题提级调查", catalog=SAMPLE_CATALOG
    ) == []

    # Ambiguous generic words & casual 2-char words must NOT false-match
    assert news_entity_linker.extract_instruments(
        "平安夜中国经济稳中向好，招商引资持续推进", catalog=SAMPLE_CATALOG
    ) == []

    # Explicit code & ST prefix stripping
    assert news_entity_linker.extract_instruments(
        "公告快讯：600519.SH 与 300502 获北向资金净买入", catalog=SAMPLE_CATALOG
    ) == ["CN:SH:600519", "CN:SZ:300502"]

    # 2-char non-ambiguous name matched in company lead context
    assert news_entity_linker.extract_instruments(
        "茅台：季度营收超预期", catalog=SAMPLE_CATALOG
    ) == ["CN:SH:600999"]

    # Generic industry noun stock name ("机器人") must NOT false-match generic industry news,
    # but MUST match when used as explicit company headline lead ("机器人：...")
    assert news_entity_linker.extract_instruments(
        "具身智能机器人零部件研发取得突破", catalog=SAMPLE_CATALOG
    ) == []
    assert news_entity_linker.extract_instruments(
        "机器人：签订重大工业自动化合同", catalog=SAMPLE_CATALOG
    ) == ["CN:SZ:300024"]


def test_public_rows_links_entities_and_filters_noise_when_only_a_share():
    fake_raw = [
        dict(
            source_id="cls",
            external_id="1",
            title="深高速：招商公路对公司持股比例增至10%",
            summary="深高速晚间公告",
            url="https://www.cls.cn/detail/1",
            published_at="2026-12-24T17:30:00+08:00",
            instruments=[],
        ),
        dict(
            source_id="cls",
            external_id="2",
            title="某地市监局开展冬季食品安全专项检查",
            summary="与上市公司无关",
            url="https://www.cls.cn/detail/2",
            published_at="2026-12-24T17:31:00+08:00",
            instruments=[],
        ),
    ]
    now = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)

    all_rows = news_alerts.public_rows(
        "cls", None, 20, now, fetch=lambda s, c, l: fake_raw, only_a_share=False, catalog=SAMPLE_CATALOG
    )
    assert len(all_rows) == 2
    assert all_rows[0]["content"]["instruments"] == ["CN:SH:600548", "CN:SZ:001965"]
    assert all_rows[1]["content"]["instruments"] == []

    filtered_rows = news_alerts.public_rows(
        "cls", None, 20, now, fetch=lambda s, c, l: fake_raw, only_a_share=True, catalog=SAMPLE_CATALOG
    )
    assert len(filtered_rows) == 1
    assert filtered_rows[0]["content"]["instruments"] == ["CN:SH:600548", "CN:SZ:001965"]


def test_focus_announcement_schedule_validation():
    cleaned, days = task_schedules.validate_params("news_import", {}, enabled=True)
    assert days == 0
    assert cleaned == dict(times_cst=["08:30", "12:30", "17:30", "20:30", "23:30"], per_stock=20, max_stocks=30)

    cleaned2, _ = task_schedules.validate_params(
        "news_import", dict(times_cst=["20:00", "08:15"], per_stock=10, max_stocks=50), enabled=True
    )
    assert cleaned2 == dict(times_cst=["08:15", "20:00"], per_stock=10, max_stocks=50)
    assert task_schedules.utc_minutes(cleaned2["times_cst"]) == [15, 12 * 60]

    for bad in (
        dict(source="cls", limit=20),
        dict(times_cst=[]),
        dict(times_cst=["24:00"]),
        dict(times_cst=["08:30", "08:30"]),
        dict(per_stock=4),
        dict(max_stocks=51),
        dict(max_stocks=True),
    ):
        with pytest.raises(ValueError, match="SCHEDULE_PARAMS_INVALID"):
            task_schedules.validate_params("news_import", bad, enabled=True)

    assert task_schedules.news_import_params(dict(source="cls", limit=5)) == task_schedules.news_import_params({})


def test_focus_announcement_rows_read_frozen_codes_without_truncation():
    calls = []

    def fetch(source, code, limit):
        calls.append((source, code, limit))
        if code == "000001.SZ":
            raise ValueError("NEWS_NETWORK_FAILED")
        return [dict(source_id="cninfo", external_id=f"{code}-{i}", title=f"{code} 公告 {i}", summary=None,
                     url=f"https://www.cninfo.com.cn/{code}/{i}", published_at="2026-12-24T00:00:00+08:00",
                     instruments=[]) for i in range(limit)]

    now = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
    stats = {}
    rows = news_alerts.public_rows(
        "watchlist_cninfo", None, 5, now, fetch=fetch, catalog=SAMPLE_CATALOG,
        codes=["600548.SH", "000001.SZ", "001965.SZ"], since=now, stats=stats,
    )
    assert calls == [("cninfo", "600548.SH", 5), ("cninfo", "000001.SZ", 5), ("cninfo", "001965.SZ", 5)]
    assert len(rows) == 10
    assert stats == dict(codes=3, failed_codes=["000001.SZ"])

    with pytest.raises(ValueError, match="NEWS_NETWORK_FAILED"):
        news_alerts.public_rows("watchlist_cninfo", None, 5, now, fetch=fetch, catalog=SAMPLE_CATALOG,
                                codes=["000001.SZ"], since=now)


def test_format_news_events_payload_for_wecom_and_feishu():
    events = [
        dict(
            title="关于收到中国证监会立案告知书的公告",
            url="https://www.cninfo.com.cn/new/disclosure/detail?annoId=123",
            instruments=["CN:SZ:300502"],
            event_type="risk_regulatory",
            event_label_zh="监管/风险警示",
        ),
        dict(
            title="2026年年度业绩预告：净利润预增80%-100%",
            url="https://www.cninfo.com.cn/new/disclosure/detail?annoId=456",
            instruments=["CN:SH:600519"],
            event_type="earnings",
            event_label_zh="业绩/财报",
        ),
    ]
    wecom = alert_webhooks.format_news_events_payload("wecom", events)
    assert wecom["msgtype"] == "markdown"
    md = wecom["markdown"]["content"]
    assert "监管/风险警示" in md and "300502" in md
    assert "业绩/财报" in md and "600519" in md
    assert "color=\"warning\"" in md

    feishu = alert_webhooks.format_news_events_payload("feishu", events)
    assert feishu["msgtype"] == "text"
    assert "300502" in feishu["content"]["text"]


def test_cninfo_next_day_announcement_date_clamped_to_retrieved():
    # Evening CNINFO disclosures carry next-day 00:00:00+08:00 announcementTime; must remain visible at `retrieved`.
    fake_cninfo = [
        dict(
            source_id="cninfo",
            external_id="anno-nextday",
            title="关于控股股东增持股份的公告",
            summary="其他",
            url="https://www.cninfo.com.cn/new/disclosure/detail?annoId=anno-nextday",
            published_at="2026-12-25T00:00:00+08:00",
            instruments=["CN:SH:600519"],
        )
    ]
    retrieved = datetime(2026, 12, 24, 10, 20, tzinfo=timezone.utc)
    rows = news_alerts.public_rows(
        "cninfo", "600519.SH", 5, retrieved, fetch=lambda s, c, l: fake_cninfo, catalog=SAMPLE_CATALOG
    )
    assert len(rows) == 1
    src = rows[0]["source"]
    assert src["published_at"] <= src["available_at"] <= retrieved.isoformat()

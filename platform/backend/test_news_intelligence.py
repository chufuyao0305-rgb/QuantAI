"""Pure-function checks for news annotation v2, cross-source dedup, event study maths and AI review validation."""
from datetime import datetime, timedelta, timezone
import json
from urllib.parse import parse_qs, urlsplit

import pytest

import news_alerts
import news_dedup
import news_events
import news_insights
import public_news
import task_schedules

TZ = timezone(timedelta(hours=8))


@pytest.mark.parametrize("title,label,event,impact", [
    ("公司与客户签署重大合同", "positive", "contract_order", "medium"),
    ("关于终止回购股份的公告", "negative", "buyback", "medium"),
    ("公司收到证监会立案告知书", "negative", "risk_regulatory", "high"),
    ("净利润同比增长35%", "positive", "earnings", "high"),
    ("关于召开2026年第一次临时股东大会的通知", "neutral", "governance", "low"),
    ("今日天气晴朗", "unassessed", "general", "low"),
])
def test_analyze_labels_events_and_impact(title, label, event, impact):
    result = news_events.analyze(title)
    assert (result["label"], result["event_type"], result["impact_level"]) == (label, event, impact)
    assert -100 <= result["score"] <= 100


def test_negation_and_reversal_change_direction():
    assert news_events.analyze("公司表示不会签署该合同")["label"] != "positive"
    assert news_events.analyze("公司表示不会签署该合同")["negated_terms"] == ["签署"]
    reversed_ = news_events.analyze("关于终止回购股份的公告")
    assert reversed_["score"] < 0 and "回购" in reversed_["negated_terms"]


def test_small_earnings_move_is_not_high_impact():
    assert news_events.analyze("净利润同比增长3%")["impact_level"] == "medium"


def test_annotation_versions_stay_verifiable():
    content = dict(title={"zh": "关于回购股份并获批的公告"}, summary={"zh": ""}, origin=news_alerts.PUBLIC_ORIGIN)
    v1 = news_alerts.annotate(content, news_alerts.CN_V1_ALGORITHM)
    v2 = news_alerts.annotate(content)
    assert v1["algorithm"] == news_alerts.CN_V1_ALGORITHM and v2["algorithm"] == news_alerts.CN_ALGORITHM
    assert news_alerts.annotate(content, v1["algorithm"]) == v1
    assert v2["label"] == "positive" and v2["event_type"] == "buyback" and v2["not_live_sentiment"] is True
    assert news_alerts.derived(content, v2) == ("buyback", v2["impact_level"], v2["score"])
    assert news_alerts.derived(content, v1)[0] == "buyback"


def test_v3_capex_pattern_and_unlinked_impact_cap_leave_v2_frozen():
    capex = dict(title={"zh": "厦门钨业：子公司拟投资9.2亿元建设钨钼矿采选二期工程"}, summary={"zh": ""},
                 origin=news_alerts.PUBLIC_ORIGIN, instruments=["CN:SH:600549"])
    v3 = news_alerts.annotate(capex)
    v2 = news_alerts.annotate(capex, news_alerts.CN_V2_ALGORITHM)
    assert v3["algorithm"] == "cn-finance-v3" and v3["dictionary_sha256"] == news_events.LEXICON_V3_SHA256
    assert (v3["label"], v3["event_type"], v3["matched_terms"]) == ("positive", "contract_order", ["投资9.2亿元建设"])
    assert (v2["label"], v2["event_type"], v2["dictionary_sha256"]) == ("unassessed", "general", news_events.LEXICON_SHA256)
    assert news_alerts.annotate(capex, v2["algorithm"]) == v2
    unlisted = "字节跳动：员工违规被辞退，9人被提起民事诉讼"
    assert news_events.analyze(unlisted, linked=False)["impact_level"] == "low"
    assert news_events.analyze(unlisted, linked=True)["impact_level"] == "high"
    assert news_events.analyze(unlisted, linked=None)["impact_level"] == "high"
    assert news_events.analyze(unlisted, version="v2", linked=False)["impact_level"] == "high"
    assert news_events.analyze("央行宣布降准0.5个百分点", linked=False)["impact_level"] == "medium"
    with pytest.raises(ValueError):
        news_events.analyze("x", version="v9")


def test_dedup_merges_same_lead_with_a_shared_amount():
    cls = "中国电建：联合体中标76.61亿元成都轨道交通施工总承包项目"
    wscn = ("中国电建：与下属子公司中电建成都建设投资有限公司、中国水利水电第五工程局有限公司及其他外部单位组成联合体，"
            "中标成都轨道交通12号线一期工程施工总承包项目施工1标段，中标总金额约76.61亿元。")
    assert news_dedup.facts(cls) == {"76.61亿"}
    assert news_dedup.best_match(wscn, [("a", cls)])[0] == "a"
    assert news_dedup.best_match(wscn, [("b", "中国电建：前11月新签合同额1.2万亿元")])[0] is None
    assert news_dedup.best_match(wscn, [("c", "中国中铁：联合体中标76.61亿元成都轨道交通项目")])[0] is None


def test_dedup_merges_rewired_headlines_only():
    cls = "【宁德时代拟投资100亿元建设新基地】财联社12月28日电，宁德时代公告……"
    wscn = "宁德时代：拟投资100亿元建设新基地"
    assert news_dedup.normalize("【宁德时代拟投资100亿元建设新基地】") == "宁德时代拟投资100亿元建设新基地"
    assert news_dedup.subject("财联社12月28日电，宁德时代：拟投资") == "宁德时代"
    assert news_dedup.best_match(wscn, [("a", cls)])[0] == "a"
    assert news_dedup.best_match(wscn, [("b", "宁德时代：拟在匈牙利投资建设新工厂")])[0] is None
    assert news_dedup.best_match(wscn, [("c", "比亚迪：11月新能源汽车销量同比增长")])[0] is None
    assert news_dedup.best_match("短讯", [("d", "短讯")]) == (None, 0.0)


def test_session_index_respects_the_close():
    dates = ["2026-12-24", "2026-12-25", "2026-12-28"]
    assert news_insights._session_index(dates, datetime(2026, 12, 25, 10, 0, tzinfo=TZ)) == 1
    assert news_insights._session_index(dates, datetime(2026, 12, 25, 15, 30, tzinfo=TZ)) == 2
    assert news_insights._session_index(dates, datetime(2026, 12, 26, 9, 0, tzinfo=TZ)) == 2
    assert news_insights._session_index(dates, datetime(2026, 12, 28, 16, 0, tzinfo=TZ)) is None


def test_reaction_computes_excess_over_benchmark():
    dates = [f"2026-12-{d:02d}" for d in (21, 22, 23, 24, 25, 28, 29)]
    closes = [10.0, 10.0, 11.0, 11.0, 11.0, 11.0, 12.0]
    bench = {d: 100.0 for d in dates} | {"2026-12-23": 101.0, "2026-12-29": 102.0}
    out = news_insights.reaction(datetime(2026, 12, 23, 9, 0, tzinfo=TZ), dates, closes, bench)
    assert out["session"] == "2026-12-23"
    assert out["t1_return"] == 10.0 and out["t1_excess"] == 9.0
    assert out["t5_return"] == 20.0 and out["t5_excess"] == 18.0
    assert news_insights.reaction(datetime(2026, 12, 20, tzinfo=TZ), dates, closes, bench) is None
    groups = news_insights._aggregate([dict(out, event_type="buyback"), dict(out, event_type="buyback", t1_excess=-1.0)], "event_type")
    assert groups[0]["n"] == 2 and groups[0]["t1_mean_excess"] == 4.0 and groups[0]["t1_win_rate"] == 50


def test_ai_review_output_is_validated_and_bounded():
    good = news_insights._validated(dict(summary="回购", sentiment="Positive", impact="medium",
                                         affected=["CN:SH:600519", "CN:SZ:000001", "CN:SH:600519"]), ["CN:SH:600519"])
    assert good["sentiment"] == "positive" and good["affected"] == ["CN:SH:600519"]
    for bad in (None, dict(summary="", sentiment="positive", impact="low"), dict(summary="x", sentiment="bullish", impact="low")):
        with pytest.raises(ValueError, match="NEWS_REVIEW_INVALID"):
            news_insights._validated(bad, [])


def test_eastmoney_keeps_only_articles_naming_the_stock(monkeypatch):
    body = {"result": {"cmsArticleWebOld": [
        {"code": "a", "title": "贵州茅台发布年报", "content": "", "url": "https://x/1", "date": "2026-12-16 09:30:00"},
        {"code": "b", "title": "白酒板块午后走强", "content": "多只个股上涨" + "x" * 80 + "贵州茅台", "url": "https://x/2",
         "date": "2026-12-16 09:31:00"},
        {"code": "c", "title": "沪指收涨", "content": "贵州茅台领涨白酒", "url": "https://x/3", "date": "2026-12-16 09:32:00"}]}}
    seen = []
    monkeypatch.setattr(public_news, "stock_name", lambda digits, allow_remote=True: "贵州茅台")

    def get(url, headers, data=None):
        seen.append(url)
        return b"jQuery_news(" + json.dumps(body).encode() + b")"

    monkeypatch.setattr(public_news, "_get", get)
    rows = public_news.eastmoney("600519.SH", 10)
    assert [r["external_id"] for r in rows] == ["a", "c"]
    param = json.loads(parse_qs(urlsplit(seen[0]).query)["param"][0])
    assert param["keyword"] == "贵州茅台"


def test_news_stream_schedule_params_are_bounded():
    ok, days = task_schedules.validate_params("news_stream", dict(sources=["cls", "cls"], interval_minutes=5, limit=10, only_a_share=True),
                                              enabled=True)
    assert ok == dict(sources=["cls"], interval_minutes=5, limit=10, only_a_share=True) and days == 0
    assert task_schedules.validate_params("news_stream", {}, enabled=True)[0]["sources"] == ["cls", "wallstreetcn"]
    for bad in (dict(sources=[]), dict(sources=["cninfo"]), dict(interval_minutes=4), dict(interval_minutes=61),
                dict(limit=51), dict(only_a_share="yes")):
        with pytest.raises(ValueError):
            task_schedules.validate_params("news_stream", bad, enabled=True)

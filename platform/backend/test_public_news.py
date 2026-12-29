from datetime import datetime, timezone, timedelta
import json

import pytest

import news_alerts
import public_news

TZ = timezone(timedelta(hours=8))


def fake(monkeypatch, responses):
    calls = []
    def get(url, headers, data=None):
        calls.append(url)
        for prefix, body in responses.items():
            if url.startswith(prefix):
                return body if isinstance(body, bytes) else json.dumps(body).encode()
        raise AssertionError(url)
    monkeypatch.setattr(public_news, "_get", get)
    return calls


def test_cninfo_maps_announcements_to_summary_link_rows(monkeypatch):
    midnight = int(datetime(2026, 12, 15, tzinfo=TZ).timestamp() * 1000)
    fake(monkeypatch, {
        "https://www.cninfo.com.cn/new/data/szse_stock.json": {"stockList": [{"code": "600519", "orgId": "gssh0600519"}]},
        "https://www.cninfo.com.cn/new/hisAnnouncement/query": {"announcements": [
            {"announcementId": "1222", "announcementTitle": "<em>贵州茅台</em>关于回购股份的公告",
             "announcementTypeName": "回购", "announcementTime": midnight}]}})
    rows = public_news.fetch("cninfo", "600519.SH", 5)
    assert rows == [dict(source_id="cninfo", external_id="1222", title="贵州茅台关于回购股份的公告", summary="回购",
                         url="https://www.cninfo.com.cn/new/disclosure/detail?annoId=1222",
                         published_at="2026-12-15T00:00:00+08:00", instruments=["CN:SH:600519"])]


def test_eastmoney_unwraps_jsonp_and_upgrades_http(monkeypatch):
    body = {"result": {"cmsArticleWebOld": [
        {"code": "a1", "title": "平安银行<em>000001</em>业绩预增", "content": "x" * 300,
         "url": "http://finance.eastmoney.com/a/1.html", "date": "2026-12-16 09:30:00"},
        {"code": "a1", "title": "dup", "content": "", "url": "http://finance.eastmoney.com/a/1.html",
         "date": "2026-12-16 09:31:00"}]}}
    fake(monkeypatch, {"https://search-api-web.eastmoney.com/": b"jQuery_news(" + json.dumps(body).encode() + b")"})
    rows = public_news.fetch("eastmoney", "000001.SZ", 5)
    assert len(rows) == 1
    assert rows[0]["url"] == "https://finance.eastmoney.com/a/1.html"
    assert rows[0]["title"] == "平安银行000001业绩预增" and rows[0]["summary"] == "x" * 300
    assert rows[0]["published_at"] == "2026-12-16T09:30:00+08:00" and rows[0]["instruments"] == ["CN:SZ:000001"]


def test_market_wide_sources_have_no_instruments(monkeypatch):
    calls = fake(monkeypatch, {
        "https://www.cls.cn/v1/roll/get_roll_list": {"errno": 0, "data": {"roll_data": [
            {"id": 9, "title": "", "content": "【快讯】某公司中标重大项目", "shareurl": "https://api3.cls.cn/share/article/9",
             "ctime": 1797000000}]}},
        "https://api-one-wscn.awtmt.com/apiv1/content/lives": {"code": 20000, "data": {"items": [
            {"id": 7, "title": "", "content_text": "A股收盘", "uri": "https://wallstreetcn.com/livenews/7",
             "display_time": 1797000000}]}}})
    cls_rows = public_news.fetch("cls", limit=3)
    wscn_rows = public_news.fetch("wallstreetcn", limit=3)
    assert cls_rows[0]["title"] == "【快讯】某公司中标重大项目" and cls_rows[0]["instruments"] == []
    assert wscn_rows[0]["url"] == "https://wallstreetcn.com/livenews/7" and wscn_rows[0]["instruments"] == []
    assert "sign=" in calls[0] and "rn=3" in calls[0]
    long_flash = "行云科技" + "合作内容" * 80
    fake(monkeypatch, {"https://www.cls.cn/v1/roll/get_roll_list": {"errno": 0, "data": {"roll_data": [
        {"id": 10, "title": "行云科技合作", "content": long_flash, "shareurl": "https://api3.cls.cn/share/article/10",
         "ctime": 1797000000}]}}})
    assert public_news.fetch("cls", None, 1)[0]["summary"] == long_flash
    assert len(long_flash) > 200


@pytest.mark.parametrize("source,code,limit", [("cninfo", None, 5), ("cls", "000001.SZ", 5), ("other", None, 5),
                                               ("cls", None, 0), ("cls", None, 51)])
def test_fetch_rejects_invalid_requests_without_network(monkeypatch, source, code, limit):
    fake(monkeypatch, {})
    with pytest.raises(public_news.Rejected, match="NEWS_SOURCE_INVALID"):
        public_news.fetch(source, code, limit)


def test_schema_surprises_are_rejected(monkeypatch):
    fake(monkeypatch, {"https://api-one-wscn.awtmt.com/": {"code": 20000, "data": {"items": [
        {"id": 1, "content_text": "x", "uri": "javascript:alert(1)", "display_time": 1797000000}]}}})
    with pytest.raises(public_news.Rejected, match="NEWS_SCHEMA_INVALID"):
        public_news.fetch("wallstreetcn", limit=1)
    fake(monkeypatch, {"https://www.cls.cn/": {"errno": 1}})
    with pytest.raises(public_news.Rejected, match="NEWS_RESPONSE_REJECTED"):
        public_news.fetch("cls", limit=1)


def test_import_model_requires_code_only_for_per_stock_sources():
    assert news_alerts.Import().source == "fixture"
    assert news_alerts.Import(source="cninfo", code="600519.SH").limit == 20
    assert news_alerts.Import(source="cls", limit=50).code is None
    for bad in (dict(source="cninfo"), dict(source="cls", code="600519.SH"), dict(source="eastmoney", code="600519"),
                dict(source="cls", limit=51), dict(source="cls", limit="5")):
        with pytest.raises(ValueError):
            news_alerts.Import(**bad)


def test_public_rows_bound_availability_and_annotate_in_chinese():
    retrieved = datetime(2026, 12, 15, 18, 0, tzinfo=TZ)
    raw = [dict(source_id="cninfo", external_id="1", title="关于回购股份并获批的公告", summary=None,
                url="https://www.cninfo.com.cn/a", published_at="2026-12-15T00:00:00+08:00", instruments=["CN:SH:600519"]),
           dict(source_id="cninfo", external_id="2", title="风险提示公告", summary="减持",
                url="https://www.cninfo.com.cn/b", published_at="2026-12-14T00:00:00+08:00", instruments=["CN:SH:600519"])]
    rows = news_alerts.public_rows("cninfo", "600519.SH", 2, retrieved, fetch=lambda s, c, l: raw)
    assert rows[0]["source"]["available_at"] == retrieved.isoformat()
    assert rows[1]["source"]["available_at"] == "2026-12-14T23:59:59+08:00"
    first = rows[0]["content"]
    assert first["body"] is None and first["rights"] == "summary_link_only" and first["summary"] == {"zh": "", "en": ""}
    assert first["origin"] == news_alerts.PUBLIC_ORIGIN
    annotation = news_alerts.annotate(first)
    assert annotation["algorithm"] == news_alerts.CN_ALGORITHM and annotation["label"] == "positive"
    assert annotation["matched_terms"] == ["回购", "获批"] and annotation["synthetic"] is False
    assert news_alerts.annotate(rows[1]["content"])["label"] == "negative"


def test_public_rows_keep_exact_time_for_flash_news():
    retrieved = datetime(2026, 12, 16, 10, 0, tzinfo=TZ)
    raw = [dict(source_id="cls", external_id="9", title="某公司中标", summary="中标",
                url="https://www.cls.cn/detail/9", published_at="2026-12-16T09:30:00+08:00", instruments=[])]
    row = news_alerts.public_rows("cls", None, 1, retrieved, fetch=lambda s, c, l: raw)[0]
    assert row["source"]["published_at"] == row["source"]["available_at"] == "2026-12-16T09:30:00+08:00"
    assert news_alerts.annotate(row["content"])["label"] == "positive"

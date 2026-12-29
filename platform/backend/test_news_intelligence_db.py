"""News centre over a real database: ordering, filters, cross-source merge, topics, insights, event study and AI review."""
from datetime import date, timedelta

from sqlalchemy import text

from test_identity import client, sign_in, engine  # noqa: F401 - pytest fixture
from test_paper import post
import news_entity_linker
import news_insights
import public_news
import worker

ROWS = {
    "cls": [
        dict(source_id="cls", external_id="c1", title="【宁德时代拟投资100亿元建设新基地】财联社12月1日电，宁德时代公告。", summary=None,
             url="https://www.cls.cn/detail/c1", published_at="2026-12-01T10:00:00+08:00", instruments=[]),
        dict(source_id="cls", external_id="c2", title="贵州茅台：拟每10股派发现金红利300元", summary=None,
             url="https://www.cls.cn/detail/c2", published_at="2026-12-02T10:00:00+08:00", instruments=[]),
    ],
    "wallstreetcn": [
        dict(source_id="wallstreetcn", external_id="w1", title="宁德时代：拟投资100亿元建设新基地", summary=None,
             url="https://wallstreetcn.com/livenews/w1", published_at="2026-12-01T10:05:00+08:00", instruments=[]),
    ],
}
DIRECTORY = {"300750": dict(org="gssz0300750", name="宁德时代", category="A股"),
             "600519": dict(org="gssh0600519", name="贵州茅台", category="A股")}


def _collect(c, source):
    response = post(c, "news-imports", dict(source=source, limit=10))
    assert response.status_code == 202, response.text
    identifier = response.json()["data"]["task_id"]
    worker.execute.run(identifier, 1)
    task = c.get("/api/v1/tasks/" + identifier).json()["data"]
    assert task["status"] == "succeeded", task
    return task["result"]


def _setup(c, monkeypatch):
    monkeypatch.setattr(public_news, "fetch", lambda source, code, limit: [dict(r) for r in ROWS[source]][:limit])
    monkeypatch.setattr(public_news, "stock_directory", lambda allow_remote=True: DIRECTORY)
    monkeypatch.setitem(news_entity_linker._CACHE, "code_to_id", {})
    space, _ = sign_in(c)
    first = _collect(c, "cls")
    second = _collect(c, "wallstreetcn")
    with engine.begin() as db:
        user = db.scalar(text("SELECT owner_id FROM news_items WHERE workspace_id=:s LIMIT 1"), dict(s=space))
    return space, user, first, second


def test_feed_orders_filters_merges_and_names(client, monkeypatch):
    _, _, first, second = _setup(client, monkeypatch)
    assert first["added_items"] == 2 and second["added_items"] == 0 and second["merged_sources"] == 1
    feed = client.get("/api/v1/news", params=dict(public_only="true")).json()["data"]
    titles = [i["content"]["title"]["zh"] for i in feed["items"]]
    assert titles[0].startswith("贵州茅台") and titles[1].startswith("【宁德时代")
    catl = feed["items"][1]
    assert sorted(s["source_id"] for s in catl["sources"]) == ["cls", "wallstreetcn"]
    assert catl["content"]["instruments"] == ["CN:SZ:300750"] and feed["names"]["CN:SZ:300750"] == "宁德时代"
    assert feed["items"][0]["annotation"]["event_type"] == "dividend" and feed["items"][0]["annotation"]["label"] == "positive"

    def ids(**params):
        return [i["id"] for i in client.get("/api/v1/news", params=dict(public_only="true", **params)).json()["data"]["items"]]

    assert ids(event_type="dividend") == [feed["items"][0]["id"]]
    assert ids(source="wallstreetcn") == [catl["id"]]
    assert ids(q="宁德") == [catl["id"]] and ids(q="%") == []
    assert ids(instrument="CN:SH:600519") == [feed["items"][0]["id"]]
    page = client.get("/api/v1/news", params=dict(public_only="true", limit=1)).json()["data"]
    assert [i["id"] for i in page["items"]] == [feed["items"][0]["id"]]
    assert ids(limit=1, before=page["next_cursor"]) == [catl["id"]]
    assert client.get("/api/v1/news", params=dict(before="00000000-0000-0000-0000-000000000000")).status_code == 404


def test_topics_insights_and_collection_status(client, monkeypatch):
    _setup(client, monkeypatch)
    topics = client.get("/api/v1/news/topics").json()["data"]
    by_id = {t["instrument"]: t for t in topics["items"]}
    assert by_id["CN:SZ:300750"]["name"] == "宁德时代" and by_id["CN:SH:600519"]["positive"] == 1
    assert topics["event_summary"]["by_event"]
    status = client.get("/api/v1/news/collection").json()["data"]
    totals = {s["source_id"]: s["total"] for s in status["sources"]}
    assert totals == {"cls": 2, "wallstreetcn": 1} and status["multi_source_items"] == 1
    assert {i["source"] for i in status["imports"]} == {"cls", "wallstreetcn"} and status["schedule"] is None
    insights = client.get("/api/v1/news/insights", params=dict(days=180)).json()["data"]
    assert insights["total"] == 2 and insights["multi_source_items"] == 1 and len(insights["series"]) == 180
    assert client.get("/api/v1/news/event-study", params=dict(instrument="SYNTH_0")).status_code == 422


def test_event_study_uses_first_tradable_session(client, monkeypatch):
    space, user, _, _ = _setup(client, monkeypatch)
    days = [date(2026, 11, 25) + timedelta(days=i) for i in range(20)]
    bars = [dict(date=d.isoformat(), close=10 + i * 0.1) for i, d in enumerate(days)]
    bench = [dict(date=d.isoformat(), close=100.0) for d in days]
    with engine.begin() as db:
        study = news_insights.event_study(db, space, user, "CN:SZ:300750", days=365,
                                          stock_bars=lambda code, start, end: bars, benchmark_bars=lambda start, end: bench)
        assert study["evaluated"] == 1 and study["items"][0]["session"] == "2026-12-01"
        assert study["items"][0]["t1_excess"] == study["items"][0]["t1_return"] > 0
        assert study["by_event"][0]["n"] == 1

        def broken(code, start, end):
            raise OSError("offline")

        try:
            news_insights.event_study(db, space, user, "CN:SZ:300750", days=365, stock_bars=broken)
        except ValueError as error:
            assert str(error) == "NEWS_PRICE_UNAVAILABLE"
        else:
            raise AssertionError("price failure must surface")


def test_reannotate_upgrades_old_labels_but_keeps_referenced_evidence(client, monkeypatch):
    import news_alerts
    from strategy_versions import digest, encoded

    space, user, _, _ = _setup(client, monkeypatch)
    feed = client.get("/api/v1/news", params=dict(public_only="true")).json()["data"]["items"]
    maotai, catl = feed[0]["id"], feed[1]["id"]
    with engine.begin() as db:
        for identifier, algorithm in ((maotai, news_alerts.CN_V1_ALGORITHM), (catl, news_alerts.CN_V2_ALGORITHM)):
            content = db.scalar(text("SELECT content FROM news_items WHERE id=:id"), dict(id=identifier))
            old = news_alerts.annotate(content, algorithm)
            db.execute(text("UPDATE news_items SET annotation=CAST(:a AS jsonb),annotation_sha256=:h,label=:l WHERE id=:id"),
                       dict(a=encoded(old), h=digest(old), l=old["label"], id=identifier))
    monkeypatch.setattr(news_alerts, "referenced_items", lambda db: {catl})

    def algorithm(identifier):
        return client.get(f"/api/v1/news/{identifier}").json()["data"]["annotation"]["algorithm"]

    with engine.begin() as db:
        dry = news_alerts.reannotate_public(db)
    assert dry["applied"] is False and dry["upgraded"] >= 1 and dry["referenced"] >= 1 and dry["integrity_failed"] == 0
    assert algorithm(maotai) == news_alerts.CN_V1_ALGORITHM
    with engine.begin() as db:
        news_alerts.reannotate_public(db, apply=True)
    assert algorithm(maotai) == news_alerts.CN_ALGORITHM and algorithm(catl) == news_alerts.CN_V2_ALGORITHM
    positive = client.get("/api/v1/news", params=dict(public_only="true", label="positive")).json()["data"]["items"]
    assert maotai in [i["id"] for i in positive]
    with engine.begin() as db:
        assert news_alerts.reannotate_public(db)["upgraded"] == 0


def test_reimport_completes_a_summary_cut_by_an_earlier_import(client, monkeypatch):
    full = "【行云科技合作】" + "合作内容包括渠道销售与认证。" * 12
    cut = full[:200]
    url = "https://www.cls.cn/detail/cut1"
    row = dict(source_id="cls", external_id="cut1", title="行云科技合作", summary=cut, url=url,
               published_at="2026-12-03T10:00:00+08:00", instruments=[])
    monkeypatch.setattr(public_news, "fetch", lambda source, code, limit: [dict(row)])
    monkeypatch.setattr(public_news, "stock_directory", lambda allow_remote=True: DIRECTORY)
    monkeypatch.setitem(news_entity_linker._CACHE, "code_to_id", {})
    sign_in(client)
    _collect(client, "cls")
    stored = client.get("/api/v1/news", params=dict(public_only="true", q="行云科技")).json()["data"]["items"][0]
    assert stored["content"]["summary"]["zh"] == cut

    row["summary"] = full
    _collect(client, "cls")
    restored = client.get("/api/v1/news/" + stored["id"]).json()["data"]
    assert restored["content"]["summary"]["zh"] == full
    assert restored["sources"][0]["item_sha256"] == restored["sha256"]
    assert client.get("/api/v1/news/" + stored["id"]).status_code == 200


def test_ai_review_is_stored_once_and_listed(client, monkeypatch):
    space, user, _, _ = _setup(client, monkeypatch)
    maotai = client.get("/api/v1/news", params=dict(instrument="CN:SH:600519")).json()["data"]["items"][0]
    calls = []

    def call(prompt, payload):
        calls.append(payload)
        return dict(summary="贵州茅台拟高比例分红", sentiment="positive", impact="medium",
                    affected=["CN:SH:600519", "CN:SZ:300750"], rationale="现金分红", uncertainty="股东大会审议"), {"total_tokens": 10}, "0.0012"

    with engine.begin() as db:
        review, created = news_insights.ai_review(db, space, user, maotai["id"], call=call)
        again, repeated = news_insights.ai_review(db, space, user, maotai["id"], call=call)
    assert created and not repeated and len(calls) == 1 and again == review
    assert review["affected"] == ["CN:SH:600519"] and review["agrees_with_rule"] is True and review["cost_cny"] == "0.0012"
    assert calls[0]["instruments"] == ["CN:SH:600519"] and calls[0]["sources"] == ["cls"]
    listed = client.get("/api/v1/news", params=dict(instrument="CN:SH:600519")).json()["data"]
    assert listed["reviews"][maotai["id"]]["summary"] == review["summary"]
    assert post(client, f"news/{maotai['id']}/ai-review", {}).status_code == 200
    other = client.get("/api/v1/news", params=dict(instrument="CN:SZ:300750")).json()["data"]["items"][0]
    monkeypatch.setenv("QUANTAI_LIVE_MODELS_ENABLED", "0")
    refused = post(client, f"news/{other['id']}/ai-review", {})
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "NEWS_AI_DISABLED"

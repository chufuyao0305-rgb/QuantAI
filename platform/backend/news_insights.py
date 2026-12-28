"""News sentiment series, post-event price reaction and on-demand AI review.

- `insights`: daily volume / label mix / sentiment index for the market or one instrument.
- `event_study`: per-event excess return of the stock over CSI 300 on the first tradable
  session (T+1) and over five sessions (T+5), aggregated by event type and label.
  Prices: Tencent forward-adjusted daily bars (a-stock-data, D-048); benchmark: CSI official.
- `ai_review`: one bounded DeepSeek JSON call per item under the shared monthly ledger,
  stored once so repeated views never pay twice. The output is inference, not fact.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
import re
import threading
import time as clock

from sqlalchemy import text

import news_alerts
from strategy_versions import digest, encoded

TZ = timezone(timedelta(hours=8))
CLOSE = time(15, 0)
BENCHMARK = "000300"
EVENT_LIMIT = 80
PRICE_CACHE_SECONDS = 900
REVIEW_SOURCE = "news_review"
REVIEW_PROMPT_VERSION = "news-review-v1"
REVIEW_SENTIMENTS = ("positive", "negative", "neutral", "mixed")
REVIEW_IMPACTS = ("high", "medium", "low")
REVIEW_PROMPT = (
    "你是A股资讯分析助手。只依据输入的标题、摘要、来源与关联证券判断，不得补充输入中没有的事实或数字。"
    "输出JSON：summary（不超过60字的客观摘要）、sentiment（positive/negative/neutral/mixed，指对关联证券的方向）、"
    "impact（high/medium/low）、affected（只能从输入instruments中选择的证券代码列表）、"
    "rationale（不超过80字，说明判断依据）、uncertainty（不超过40字，说明主要不确定性）。不构成投资建议。"
)

_PRICE_CACHE: dict[str, tuple[float, list[dict]]] = {}
_PRICE_LOCK = threading.Lock()


def _cutoff(as_of):
    return news_alerts.aware(as_of or datetime.now(timezone.utc))


def insights(db, space, user, as_of=None, instrument=None, days=30):
    """Daily series of collected public news in Asia/Shanghai calendar days, zero-filled, plus source and event mix."""
    cutoff = _cutoff(as_of)
    news_alerts.ensure_index(db, space, user)
    days = max(1, min(180, int(days)))
    start = (cutoff.astimezone(TZ) - timedelta(days=days - 1)).date()
    params = dict(s=space, u=user, cutoff=cutoff, start=datetime.combine(start, time(0), TZ), instrument=instrument,
                  origin=news_alerts.PUBLIC_ORIGIN)
    scope = ("workspace_id=:s AND owner_id=:u AND content->>'origin'=:origin"
             " AND first_available_at<=:cutoff AND first_available_at>=:start"
             " AND (CAST(:instrument AS text) IS NULL OR instruments @> ARRAY[CAST(:instrument AS text)])")
    rows = db.execute(text(f"""SELECT (first_available_at AT TIME ZONE 'Asia/Shanghai')::date AS day, count(*) AS total,
            count(*) FILTER (WHERE label='positive') AS positive, count(*) FILTER (WHERE label='negative') AS negative,
            count(*) FILTER (WHERE label='mixed') AS mixed, count(*) FILTER (WHERE impact_level='high') AS high_impact,
            round(avg(sentiment_score)) AS avg_score
        FROM news_items WHERE {scope} GROUP BY 1 ORDER BY 1"""), params).mappings().all()
    by_day = {r["day"]: r for r in rows}
    series = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        r = by_day.get(day)
        total = int(r["total"]) if r else 0
        positive = int(r["positive"]) if r else 0
        negative = int(r["negative"]) if r else 0
        series.append(dict(date=day.isoformat(), total=total, positive=positive, negative=negative,
                           mixed=int(r["mixed"]) if r else 0, high_impact=int(r["high_impact"]) if r else 0,
                           sentiment_index=round(100 * (positive - negative) / total) if total else None,
                           avg_score=int(r["avg_score"]) if r and r["avg_score"] is not None else None))
    sources = db.execute(text(f"""SELECT ns.source_id, count(DISTINCT news_items.id) AS n FROM news_items
        JOIN news_sources ns ON ns.item_id=news_items.id WHERE {scope} GROUP BY 1 ORDER BY 2 DESC"""), params).all()
    events = db.execute(text(f"""SELECT coalesce(event_type,'general') AS kind, count(*) AS n,
            count(*) FILTER (WHERE label='positive') AS positive, count(*) FILTER (WHERE label='negative') AS negative
        FROM news_items WHERE {scope} GROUP BY 1 ORDER BY 2 DESC"""), params).all()
    multi = db.scalar(text(f"""SELECT count(*) FROM news_items WHERE {scope}
        AND (SELECT count(*) FROM news_sources ns WHERE ns.item_id=news_items.id)>1"""), params)
    total = sum(p["total"] for p in series)
    return dict(as_of=cutoff.isoformat(), instrument=instrument, days=days, total=total,
                multi_source_items=int(multi or 0), series=series,
                by_source=[dict(source_id=r.source_id, count=r.n) for r in sources],
                by_event=[dict(event_type=r.kind, count=r.n, positive=r.positive, negative=r.negative) for r in events])


def collection_status(db, space, user):
    """Per-source library coverage, the latest import task per source and the news_stream schedule."""
    sources = db.execute(text("""SELECT ns.source_id, count(*) AS total,
            count(*) FILTER (WHERE (ns.payload->>'available_at')::timestamptz > now() - interval '1 day') AS last_24h,
            max((ns.payload->>'available_at')::timestamptz) AS latest_at,
            max((ns.payload->>'retrieved_at')::timestamptz) AS retrieved_at
        FROM news_sources ns JOIN news_items i ON i.id=ns.item_id
        WHERE i.workspace_id=:s AND i.owner_id=:u GROUP BY 1 ORDER BY 2 DESC"""), dict(s=space, u=user)).mappings().all()
    imports = db.execute(text("""SELECT DISTINCT ON (coalesce(ni.inputs->>'source','fixture'))
            coalesce(ni.inputs->>'source','fixture') AS source, t.id, t.status, t.error_code, t.created_at, tr.payload
        FROM news_imports ni JOIN tasks t ON t.id=ni.task_id LEFT JOIN task_results tr ON tr.task_id=t.id
        WHERE t.workspace_id=:s AND t.owner_id=:u
        ORDER BY coalesce(ni.inputs->>'source','fixture'), t.created_at DESC"""), dict(s=space, u=user)).mappings().all()
    schedule = db.execute(text("""SELECT enabled, params, last_run_at, next_run_at, last_outcome FROM login_summary_schedules
        WHERE workspace_id=:s AND owner_id=:u AND kind='news_stream'"""), dict(s=space, u=user)).mappings().first()
    multi = db.scalar(text("""SELECT count(*) FROM news_items i WHERE i.workspace_id=:s AND i.owner_id=:u
        AND (SELECT count(*) FROM news_sources ns WHERE ns.item_id=i.id)>1"""), dict(s=space, u=user))

    def stamp(value):
        return value.isoformat() if value else None

    def result(payload):
        if not isinstance(payload, dict):
            return None
        return {k: payload.get(k) for k in ("fetched", "added_items", "added_sources", "merged_sources", "linked_items") if k in payload}

    return dict(
        sources=[dict(source_id=r["source_id"], total=r["total"], last_24h=r["last_24h"], latest_at=stamp(r["latest_at"]),
                      retrieved_at=stamp(r["retrieved_at"])) for r in sources],
        imports=[dict(source=r["source"], task_id=str(r["id"]), status=r["status"], error_code=r["error_code"],
                      created_at=stamp(r["created_at"]), result=result(r["payload"])) for r in imports],
        schedule=dict(enabled=bool(schedule["enabled"]), params=schedule["params"], last_run_at=stamp(schedule["last_run_at"]),
                      next_run_at=stamp(schedule["next_run_at"]), last_outcome=schedule["last_outcome"]) if schedule else None,
        multi_source_items=int(multi or 0),
    )


def _code(instrument):
    match = re.fullmatch(r"CN:(SH|SZ|BJ):(\d{6})", instrument or "")
    if not match:
        raise ValueError("NEWS_INSTRUMENT_UNSUPPORTED")
    return f"{match[2]}.{match[1]}"


def _stock_bars(code, start, end):
    import astock_market

    key = f"{code}:{start}:{end}"
    now = clock.monotonic()
    with _PRICE_LOCK:
        cached = _PRICE_CACHE.get(key)
        if cached and now - cached[0] < PRICE_CACHE_SECONDS:
            return cached[1]
    bars = astock_market.tencent_daily(code, start, end, adjust="qfq")
    with _PRICE_LOCK:
        _PRICE_CACHE[key] = (now, bars)
        if len(_PRICE_CACHE) > 200:
            _PRICE_CACHE.pop(next(iter(_PRICE_CACHE)))
    return bars


def _benchmark_bars(start, end):
    import official_market_data

    return official_market_data.get_benchmark_daily(BENCHMARK, start.isoformat(), end.isoformat(), allow_fetch=True)


def _session_index(dates, moment):
    """First session on which the news could be traded: same day if before the close, otherwise the next."""
    local = moment.astimezone(TZ)
    day = local.date().isoformat()
    for i, d in enumerate(dates):
        if d > day or (d == day and local.time() < CLOSE):
            return i
    return None


def _ret(closes, base, i):
    return closes[i] / closes[base] - 1 if 0 <= base and i < len(closes) else None


def reaction(event_moment, dates, closes, bench):
    """T+1 / T+5 cumulative returns from the close before the first tradable session; excess vs benchmark."""
    i = _session_index(dates, event_moment)
    if i is None or i == 0:
        return None
    base = i - 1
    out = dict(session=dates[i])
    for label, horizon in (("t1", 0), ("t5", 4)):
        end = i + horizon
        raw = _ret(closes, base, end)
        b0 = bench.get(dates[base])
        b1 = bench.get(dates[end]) if end < len(dates) else None
        bench_ret = b1 / b0 - 1 if b0 and b1 else None
        out[f"{label}_return"] = round(raw * 100, 2) if raw is not None else None
        out[f"{label}_excess"] = round((raw - bench_ret) * 100, 2) if raw is not None and bench_ret is not None else None
    return out


def _aggregate(rows, key):
    groups = {}
    for row in rows:
        groups.setdefault(row[key], []).append(row)
    out = []
    for name, members in groups.items():
        entry = dict(key=name, n=len(members))
        for horizon in ("t1", "t5"):
            values = [m[f"{horizon}_excess"] for m in members if m.get(f"{horizon}_excess") is not None]
            entry[f"{horizon}_count"] = len(values)
            entry[f"{horizon}_mean_excess"] = round(sum(values) / len(values), 2) if values else None
            entry[f"{horizon}_win_rate"] = round(100 * sum(v > 0 for v in values) / len(values)) if values else None
        out.append(entry)
    return sorted(out, key=lambda e: (-e["n"], str(e["key"])))


def event_study(db, space, user, instrument, as_of=None, days=180, stock_bars=None, benchmark_bars=None):
    cutoff = _cutoff(as_of)
    code = _code(instrument)
    news_alerts.ensure_index(db, space, user)
    days = max(7, min(365, int(days)))
    rows = db.execute(text("""SELECT id, first_available_at, coalesce(event_type,'general') AS event_type,
            coalesce(label,'unassessed') AS label, impact_level, content->'title'->>'zh' AS title
        FROM news_items WHERE workspace_id=:s AND owner_id=:u AND instruments @> ARRAY[CAST(:i AS text)]
          AND first_available_at<=:cutoff AND first_available_at>:start
        ORDER BY first_available_at DESC LIMIT :n"""),
        dict(s=space, u=user, i=instrument, cutoff=cutoff, start=cutoff - timedelta(days=days), n=EVENT_LIMIT)).mappings().all()
    base = dict(instrument=instrument, as_of=cutoff.isoformat(), days=days, benchmark=BENCHMARK,
                price_source="tencent_qfq_daily", benchmark_source="csindex_official",
                method="首个可交易时段：收盘前可得记当日，收盘后记次一交易日；以前一交易日收盘为基准，T+1为首个交易日，T+5为连续5个交易日累计；超额=个股-沪深300。")
    if not rows:
        return dict(base, items=[], by_event=[], by_label=[], evaluated=0)
    first_day = min(r["first_available_at"] for r in rows).astimezone(TZ).date() - timedelta(days=15)
    last_day = cutoff.astimezone(TZ).date()
    try:
        bars = (stock_bars or _stock_bars)(code, first_day, last_day)
    except Exception:  # noqa: BLE001 - provider failures surface as one stable code
        raise ValueError("NEWS_PRICE_UNAVAILABLE") from None
    try:
        bench_rows = (benchmark_bars or _benchmark_bars)(first_day, last_day)
    except Exception:  # noqa: BLE001
        bench_rows = []
    if not bars:
        raise ValueError("NEWS_PRICE_UNAVAILABLE")
    dates = [b["date"] for b in bars if b["date"] <= last_day.isoformat()]
    closes = [float(b["close"]) for b in bars if b["date"] <= last_day.isoformat()]
    bench = {r["date"]: float(r["close"]) for r in bench_rows if r.get("close")}
    items = []
    for r in rows:
        result = reaction(r["first_available_at"], dates, closes, bench)
        items.append(dict(id=str(r["id"]), title=r["title"], event_type=r["event_type"], label=r["label"],
                          impact_level=r["impact_level"], available_at=r["first_available_at"].isoformat(),
                          **(result or dict(session=None, t1_return=None, t1_excess=None, t5_return=None, t5_excess=None))))
    evaluated = [i for i in items if i["t1_excess"] is not None]
    return dict(base, items=items, evaluated=len(evaluated), benchmark_available=bool(bench),
                by_event=_aggregate(evaluated, "event_type"), by_label=_aggregate(evaluated, "label"))


def _review_row(db, space, user, identifier):
    return db.execute(text("SELECT payload, sha256, item_sha256, created_at FROM news_ai_reviews WHERE item_id=:id AND workspace_id=:s AND owner_id=:u"),
                      dict(id=identifier, s=space, u=user)).first()


def read_review(db, space, user, identifier):
    row = _review_row(db, space, user, identifier)
    if not row:
        return None
    if digest(row.payload) != row.sha256:
        raise ValueError("NEWS_REVIEW_INTEGRITY")
    return dict(row.payload, created_at=row.created_at.isoformat())


def reviews_for(db, space, user, identifiers):
    if not identifiers:
        return {}
    rows = db.execute(text("SELECT item_id, payload, sha256, created_at FROM news_ai_reviews WHERE workspace_id=:s AND owner_id=:u AND item_id = ANY(CAST(:ids AS uuid[]))"),
                      dict(s=space, u=user, ids=list(identifiers))).all()
    return {str(r.item_id): dict(r.payload, created_at=r.created_at.isoformat()) for r in rows if digest(r.payload) == r.sha256}


def _validated(parsed, instruments):
    if not isinstance(parsed, dict):
        raise ValueError("NEWS_REVIEW_INVALID")
    sentiment = str(parsed.get("sentiment") or "").strip().lower()
    impact = str(parsed.get("impact") or "").strip().lower()
    summary = str(parsed.get("summary") or "").strip()
    if sentiment not in REVIEW_SENTIMENTS or impact not in REVIEW_IMPACTS or not summary:
        raise ValueError("NEWS_REVIEW_INVALID")
    affected = parsed.get("affected") if isinstance(parsed.get("affected"), list) else []
    return dict(summary=summary[:80], sentiment=sentiment, impact=impact,
                affected=[a for a in dict.fromkeys(str(x).strip() for x in affected) if a in instruments][:8],
                rationale=str(parsed.get("rationale") or "").strip()[:120],
                uncertainty=str(parsed.get("uncertainty") or "").strip()[:60])


def ai_review(db, space, user, identifier, call=None):
    """Idempotent per item: a stored review is returned without a new model call."""
    existing = read_review(db, space, user, identifier)
    if existing:
        return existing, False
    record = news_alerts.item(db, space, user, identifier)
    content = record["content"]
    instruments = list(content.get("instruments") or [])
    payload = dict(title=content["title"].get("zh") or content["title"].get("en"),
                   summary=content["summary"].get("zh") or content["summary"].get("en"),
                   sources=sorted({s["source_id"] for s in record["sources"]}),
                   published_at=record["sources"][0]["published_at"], instruments=instruments,
                   rule_annotation=dict(label=record["annotation"]["label"], event_type=record["annotation"].get("event_type")))
    if call is None:
        import strategy_ai_draft

        def call(prompt, body):
            return strategy_ai_draft._call_deepseek_json(prompt, body, db=db, space=space, user=user, source=REVIEW_SOURCE)
    try:
        parsed, usage, cost = call(REVIEW_PROMPT, payload)
    except Exception as error:  # noqa: BLE001 - every provider failure maps to a stable NEWS_ code
        code = str(error)
        raise ValueError("NEWS_AI_DISABLED" if code == "DEEPSEEK_DISABLED" else
                         "NEWS_AI_BUDGET_EXHAUSTED" if "BUDGET" in code else
                         "NEWS_AI_FAILED") from None
    verdict = _validated(parsed, instruments)
    rule_label = record["annotation"]["label"]
    review = dict(verdict, mode="deepseek_live", prompt_version=REVIEW_PROMPT_VERSION,
                  item_sha256=record["sha256"], rule_label=rule_label,
                  agrees_with_rule=None if rule_label == "unassessed" else verdict["sentiment"] == rule_label,
                  usage=usage if isinstance(usage, dict) else None, cost_cny=str(cost) if cost is not None else None,
                  disclaimer="AI 推断，非事实陈述，不构成投资建议。")
    db.execute(text("""INSERT INTO news_ai_reviews(item_id, workspace_id, owner_id, item_sha256, payload, sha256)
        VALUES (:id, :s, :u, :h, CAST(:p AS jsonb), :ph) ON CONFLICT (item_id) DO NOTHING"""),
               dict(id=identifier, s=space, u=user, h=record["sha256"], p=encoded(review), ph=digest(review)))
    return read_review(db, space, user, identifier), True

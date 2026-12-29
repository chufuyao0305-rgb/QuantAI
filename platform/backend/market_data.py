"""Market browsing data service built on the PIT lake.

Quotes list, stock detail and watchlists share one closed-session source: full-market
TDX partitions first, per-stock files only for sessions the partitions do not cover.
Price adjustment is computed locally from the exchange reference previous close.
"""
from __future__ import annotations

import bisect
from datetime import date
import os
import re
import threading
import time

import market_reference
import pit_lake
import pit_lake_engine
import pit_lake_reference

RESTRICTIONS = ["scraped_public_unlicensed", "personal_only"]
BASES = ("raw", "qfq", "hfq")
_KEY_RE = re.compile(r"CN:(SH|SZ|BJ):\d{6}")
_lock = threading.Lock()
_cache: dict[tuple, tuple[float, object]] = {}
_live_cache: dict[str, tuple[float, dict]] = {}
_catalog_cache: dict[tuple, tuple[float, list[dict], int]] = {}

SORTS = ("local_symbol", "close", "return_1", "return_5", "return_20", "turnover", "volume", "volume_ratio_5",
         "pe_ttm", "pb_mrq", "rsi_14", "turnover_pct", "mcap_yi", "main_net_wan")
RANK_METRICS = ("return_1", "return_5", "return_20", "volume_ratio_5", "volatility_5", "rsi_14",
                "pe_ttm", "pb_mrq", "roe", "net_profit_yoy", "turnover", "mcap_yi")


def normalize_key(value: str | None) -> str | None:
    key = pit_lake.canonical_instrument_id(value or "")
    return key if _KEY_RE.fullmatch(key or "") else None


def _num(value) -> float | None:
    return pit_lake_engine._clean_num(value)


def _memo(key: tuple, ttl: float, loader):
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    value = loader()
    with _lock:
        if len(_cache) > 400:
            _cache.clear()
        _cache[key] = (time.monotonic(), value)
    return value


def _sig() -> tuple:
    root = pit_lake.lake_root()
    return (str(root), pit_lake_engine._lake_signature(root), pit_lake_engine._bars_signature(root / "moneyflow"),
            pit_lake_engine._bars_signature(root / "reference"))


def board_of(key: str) -> str:
    _, mkt, code = key.split(":")
    if mkt == "BJ":
        return "bj"
    if code.startswith(("688", "689")):
        return "star"
    if code.startswith(("300", "301")):
        return "chinext"
    return "main"


def lifecycle(key: str) -> dict:
    return pit_lake_reference.lifecycle_map().get(key) or dict(status="listed", successor=None, predecessor=None,
                                                              first_date=None, last_date=None, ipo_date=None)


# ---------------------------------------------------------------- daily bars

def _own_rows(key: str) -> list[dict]:
    import bars
    import pyarrow.parquet as pq

    bars_dir = pit_lake.lake_root() / "bars"
    latest_tdx = pit_lake_engine._latest_tdx_day(bars_dir)
    limit = latest_tdx.isoformat() if latest_tdx else None
    by_day: dict[str, dict] = {}
    path = pit_lake.bars_path(key)
    if path.exists():
        for rec in pq.read_table(path).to_pylist():
            day = str(rec.get("date") or "")[:10]
            close = _num(rec.get("close"))
            if not day or not close or close <= 0 or (limit and day > limit):
                continue
            vol = rec.get("volume", rec.get("volume_shares"))
            amt = next((rec[c] for c in ("amount", "amount_cny", "turnover") if rec.get(c) is not None), None)
            by_day[day] = dict(date=day, open=_num(rec.get("open")) or close, high=_num(rec.get("high")) or close,
                               low=_num(rec.get("low")) or close, close=close,
                               prev_close=_num(rec.get("prev_close", rec.get("previous_close"))),
                               volume=_num(vol) or 0.0, amount=_num(amt), inst=key)
    for rec in bars._tdx_rows_for_instrument(key):
        day = str(rec["date"])[:10]
        close = float(rec["close"])
        by_day[day] = dict(date=day, open=_num(rec.get("open")) or close, high=_num(rec.get("high")) or close,
                           low=_num(rec.get("low")) or close, close=close, prev_close=_num(rec.get("prev_close")),
                           volume=_num(rec.get("volume")) or 0.0, amount=_num(rec.get("amount")), inst=key)
    return [by_day[d] for d in sorted(by_day)]


def raw_history(key: str) -> list[dict]:
    """Unadjusted daily bars with a cumulative backward-adjust factor, splicing a predecessor code."""
    return _memo(("raw", key, _sig()), 900, lambda: _build_raw(key))


def _build_raw(key: str) -> list[dict]:
    rows = _own_rows(key)
    pred = lifecycle(key).get("predecessor")
    if pred:
        first = rows[0]["date"] if rows else "9999-12-31"
        rows = [r for r in _own_rows(pred) if r["date"] < first] + rows
    events = pit_lake_reference._events_by_instrument()
    out: list[dict] = []
    factor = 1.0
    prev = None
    for rec in rows:
        item = dict(rec)
        prior = prev["close"] if prev else None
        ref = item["prev_close"] if item["prev_close"] and item["prev_close"] > 0 else prior
        if prior and ref and abs(prior - ref) > pit_lake_reference.PRICE_EPS:
            ratio = prior / ref
            if pit_lake_reference.RATIO_MIN <= ratio <= pit_lake_reference.RATIO_MAX:
                factor *= ratio
                item["ex_ratio"] = round(ratio, 6)
        elif prior and item["prev_close"] is None and events.get(item["inst"]):
            before = pit_lake_reference.hfq_factor(item["inst"], prev["date"]) if prev["inst"] == item["inst"] else 1.0
            after = pit_lake_reference.hfq_factor(item["inst"], item["date"])
            if after != before:
                factor *= after / before
                ref = prior / (after / before)
                item["ex_ratio"] = round(after / before, 6)
        item["prev_close"] = ref
        item["factor"] = factor
        if item["amount"] is None:
            item["amount"] = round(item["close"] * item["volume"], 2)
        out.append(item)
        prev = item
    return out


def latest_bar(key: str) -> dict | None:
    """The latest closed bar of `key`, read from the shared cross-section when available."""
    panel = cross_section()
    row = panel["by_key"].get(key)
    if row and row.get("close"):
        prev = row.get("prev_close") if row.get("ref_prev") else _prior_close(key, row["trade_date"]) or row.get("prev_close")
        return dict(date=row["trade_date"], open=row["open"], high=row["high"], low=row["low"], close=row["close"],
                    prev_close=prev, volume=row["volume"], amount=row["turnover"])
    master = pit_lake_reference.lifecycle_map()
    if master and key not in master and not pit_lake.bars_path(key).exists():
        return None
    rows = raw_history(key)
    return rows[-1] if rows else None


def _prior_close(key: str, day: str) -> float | None:
    path = pit_lake.bars_path(key)
    if not path.exists():
        return None
    import pyarrow.parquet as pq

    rows = sorted((str(r["date"])[:10], _num(r.get("close"))) for r in pq.read_table(path).to_pylist()
                  if str(r["date"])[:10] < day)
    return rows[-1][1] if rows else None


def adjust(rows: list[dict], basis: str) -> list[dict]:
    if basis not in BASES:
        raise ValueError("INVALID_ADJUST")
    if not rows:
        return []
    anchor = rows[-1]["factor"] if basis == "qfq" else 1.0
    out = []
    for r in rows:
        mult = 1.0 if basis == "raw" else r["factor"] / anchor
        prev = r["prev_close"]
        out.append(dict(
            trade_date=r["date"],
            open=round(r["open"] * mult, 4), high=round(r["high"] * mult, 4),
            low=round(r["low"] * mult, 4), close=round(r["close"] * mult, 4),
            previous_close=round(prev * mult, 4) if prev else None,
            volume_shares=round(r["volume"]), turnover_amount=r["amount"],
            change=r["close"] / prev - 1 if prev else None,
            adj_factor=round(mult, 8),
        ))
    return out


def kline(key: str, basis: str = "qfq", start: date | None = None, end: date | None = None) -> dict:
    rows = raw_history(key)
    if end:
        rows = [r for r in rows if r["date"] <= end.isoformat()]
    items = adjust(rows, basis)
    if start:
        items = [r for r in items if r["trade_date"] >= start.isoformat()]
    events = [dict(date=r["date"], kind="ex_rights", ratio=r["ex_ratio"]) for r in rows if r.get("ex_ratio")]
    pred = lifecycle(key).get("predecessor")
    splice = next((r["date"] for r in rows if r["inst"] == key), None) if pred else None
    if splice and rows and rows[0]["inst"] == pred:
        events.append(dict(date=splice, kind="code_change", predecessor=pred))
    events.sort(key=lambda e: e["date"])
    return dict(lake_id=key, source_id="pit_lake", price_basis=basis, currency="CNY", volume_unit="shares",
                frequency="1d", restrictions=RESTRICTIONS, predecessor=pred if splice else None,
                adjustment="local_prev_close" if basis != "raw" else "none",
                coverage=dict(start=items[0]["trade_date"], end=items[-1]["trade_date"]) if items else None,
                events=events, items=items)


def snapshot_kline(data: dict, basis: str, raw_last: float | None = None) -> dict:
    """Convert a verified snapshot history into the market kline shape."""
    scale = 1.0
    if basis == "qfq" and raw_last and data["items"]:
        scale = raw_last / float(data["items"][-1]["close"])
    items = []
    for r in data["items"]:
        close, prev = float(r["close"]), float(r["previous_close"] or 0) or None
        items.append(dict(trade_date=r["trade_date"], open=round(float(r["open"]) * scale, 4),
                          high=round(float(r["high"]) * scale, 4), low=round(float(r["low"]) * scale, 4),
                          close=round(close * scale, 4), previous_close=round(prev * scale, 4) if prev else None,
                          volume_shares=float(r["volume_shares"]), turnover_amount=float(r["turnover_amount"]),
                          change=close / prev - 1 if prev else None, adj_factor=scale))
    return dict(lake_id=None, source_id=data["source_id"], snapshot_id=data["snapshot_id"], price_basis=basis,
                currency=data["currency"], volume_unit="shares", frequency="1d", restrictions=data["restrictions"],
                predecessor=None, adjustment="snapshot" if basis != "raw" else "none",
                coverage=data["coverage"], events=[], items=items)


# ---------------------------------------------------------------- cross-section

def _session_reference(as_of: str) -> dict[tuple[str, str], tuple]:
    """(inst, day) -> (prev_close, name) from the recent full-market partitions."""
    import duckdb

    bars_dir = pit_lake.lake_root() / "bars"
    files = [f for f in pit_lake_engine._select_partition_files(
        bars_dir, "_tdx_day_", max_ymd=as_of.replace("-", ""), max_recent=30) if "/_tdx_day_" in f]
    if not files:
        return {}
    con = duckdb.connect()
    try:
        src = pit_lake_engine._duckdb_parquet_source(bars_dir, files)
        cols = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet({src}, union_by_name=true)").fetchall()}
        if "prev_close" not in cols:
            return {}
        name = "CAST(name AS VARCHAR)" if "name" in cols else "NULL"
        rows = con.execute(f"""
            SELECT instrument_id, substr(CAST(date AS VARCHAR), 1, 10) d, prev_close, {name}
            FROM read_parquet({src}, union_by_name=true)
            QUALIFY row_number() OVER (PARTITION BY instrument_id ORDER BY date DESC) = 1
        """).fetchall()
        return {(r[0], r[1]): (_num(r[2]), r[3]) for r in rows}
    except duckdb.Error:
        return {}
    finally:
        con.close()


def cross_section(as_of: str | None = None) -> dict:
    return _memo(("cs", as_of, _sig()), 900, lambda: _build_cross_section(as_of))


def _build_cross_section(as_of: str | None) -> dict:
    import pit_moneyflow_lake

    panel = pit_lake_engine.query_lake_cross_section(as_of=as_of, include_fundamentals=False)
    day = str(panel["as_of"])[:10]
    refs = _session_reference(day) if panel["items"] else {}
    mf = pit_moneyflow_lake.read_latest_moneyflow(day) if (pit_lake.lake_root() / "moneyflow").exists() else {}
    mf_date = next((str(r["trade_date"])[:10] for r in mf.values()), None)
    items, by_key = [], {}
    for src in panel["items"]:
        key = normalize_key(src["instrument_id"])
        if not key:
            continue
        ref_prev, ref_name = refs.get((key, src["trade_date"]), (None, None))
        ret = src.get("return_1")
        close = src.get("close")
        prev = ref_prev or (round(close / (1 + ret), 4) if close and ret is not None and ret > -1 else None)
        flow = mf.get(key) or {}
        same_day = bool(flow) and str(flow.get("trade_date"))[:10] == src["trade_date"]
        row = dict(src, instrument_id=key, local_symbol=key.split(":")[2], board=board_of(key),
                   name=ref_name or src.get("name") or "", prev_close=prev, ref_prev=bool(ref_prev),
                   change=round(close - prev, 4) if close and prev else None,
                   turnover_pct=_num(flow.get("turnover_pct")) if same_day else None,
                   mcap_yi=_num(flow.get("mcap_yi")),
                   main_net_wan=_num(flow.get("main_net_wan")) if same_day else None)
        items.append(row)
        by_key[key] = row
    return dict(as_of=day, engine=panel["engine"], items=items, by_key=by_key, moneyflow_date=mf_date)


# ---------------------------------------------------------------- catalog mapping

def catalog(db, space, authorized) -> list[dict]:
    """Deduplicated workspace security directory keyed to lake identifiers."""
    from sqlalchemy import text

    ckey = (str(space), bool(authorized))
    # Snapshots bound by the worker process add aliases without touching this cache.
    stamp = db.scalar(text("SELECT count(*) FROM instrument_aliases WHERE workspace_id=:space"), dict(space=space))
    hit = _catalog_cache.get(ckey)
    if hit and hit[2] == stamp and time.monotonic() - hit[0] < 30:
        return hit[1]
    rows = db.execute(text("""
        SELECT DISTINCT ON (i.exchange, i.local_symbol)
               i.id, i.exchange, i.local_symbol, i.name, i.industry, i.status, i.currency
        FROM instruments i
        WHERE i.workspace_id=:space AND EXISTS (
            SELECT 1 FROM instrument_aliases a WHERE a.instrument_id=i.id
            AND (a.provider IN ('fixture','catalog','tencent','lake') OR :authorized))
        ORDER BY i.exchange, i.local_symbol, CASE WHEN i.status='listed' THEN 0 ELSE 1 END, i.valid_to DESC, i.id
    """), dict(space=space, authorized=authorized)).all()
    out = [dict(instrument_id=str(r.id), market=r.exchange, local_symbol=r.local_symbol, name=r.name or "",
                industry=r.industry or "", status=r.status, currency=r.currency,
                lake_id=market_reference.lake_instrument_id(r.exchange, r.local_symbol)) for r in rows]
    if len(_catalog_cache) > 64:
        _catalog_cache.clear()
    _catalog_cache[ckey] = (time.monotonic(), out, stamp)
    return out


def entries_for(space, authorized, directory: list[dict], ids) -> list[dict]:
    """Catalog entries for business ids, including older duplicate identities."""
    from sqlalchemy import text
    from api_core import engine

    by_id = {d["instrument_id"]: d for d in directory}
    wanted = [str(i) for i in dict.fromkeys(ids)]
    missing = [i for i in wanted if i not in by_id]
    if missing:
        with engine.connect() as db:
            for r in db.execute(text("""
                SELECT i.id, i.exchange, i.local_symbol, i.name, i.industry, i.status, i.currency FROM instruments i
                WHERE i.workspace_id=:space AND i.id = ANY(CAST(:ids AS uuid[])) AND EXISTS (
                    SELECT 1 FROM instrument_aliases a WHERE a.instrument_id=i.id
                    AND (a.provider IN ('fixture','catalog','tencent','lake') OR :authorized))
            """), dict(space=space, ids=missing, authorized=authorized)):
                by_id[str(r.id)] = dict(instrument_id=str(r.id), market=r.exchange, local_symbol=r.local_symbol,
                                        name=r.name or "", industry=r.industry or "", status=r.status,
                                        currency=r.currency,
                                        lake_id=market_reference.lake_instrument_id(r.exchange, r.local_symbol))
    return [by_id[i] for i in wanted if i in by_id]


def invalidate_catalog(space=None) -> None:
    for k in [k for k in _catalog_cache if space is None or k[0] == str(space)]:
        _catalog_cache.pop(k, None)


def resolve(directory: list[dict], key: str) -> dict | None:
    norm = normalize_key(key)
    if norm:
        return next((d for d in directory if d["lake_id"] == norm), None)
    symbol = key.strip().upper()
    hits = [d for d in directory if d["local_symbol"].upper() == symbol]
    return hits[0] if len(hits) == 1 else None


QUOTE_FIELDS = ("trade_date", "open", "high", "low", "close", "prev_close", "change", "volume", "turnover",
                "return_1", "return_5", "return_20", "volume_ratio_5", "volatility_5", "rsi_14", "ma_ratio_5_20",
                "pe_ttm", "pb_mrq", "ps_ttm", "turnover_pct", "mcap_yi", "main_net_wan", "is_st", "suspended")


def quote_row(entry: dict, src: dict | None) -> dict:
    key = entry.get("lake_id")
    life = lifecycle(key) if key else dict(status=entry.get("status"), successor=None)
    status = entry.get("status") if life["status"] == "listed" else life["status"]
    industry = (src or {}).get("industry")
    if not industry or industry == "UNKNOWN":
        industry = entry.get("industry") or "UNKNOWN"
    row = dict(instrument_id=entry.get("instrument_id"), lake_id=key, market=entry["market"],
               local_symbol=entry["local_symbol"], name=(src or {}).get("name") or entry.get("name") or "",
               industry=industry, board=board_of(key) if key else "other", status=status,
               successor=life.get("successor"), currency=entry.get("currency") or "CNY")
    row.update({f: (src or {}).get(f) for f in QUOTE_FIELDS})
    return row


def quote_table(directory: list[dict], *, query: str = "", market: str | None = None, board: str | None = None,
                industry: str | None = None, sort: str = "turnover", order: str = "desc", page: int = 1,
                page_size: int = 30, include_delisted: bool = False, exclude_st: bool = False,
                ids: set[str] | None = None, fallback: dict | None = None) -> dict:
    panel = cross_section()
    needle = query.strip().upper()
    rows = []
    industries: set[str] = set()
    for entry in directory:
        if ids is not None and entry["instrument_id"] not in ids:
            continue
        src = panel["by_key"].get(entry["lake_id"]) if entry["lake_id"] else (fallback or {}).get(entry["instrument_id"])
        row = quote_row(entry, src)
        if not include_delisted and ids is None and row["status"] in ("delisted", "migrated"):
            continue
        industries.add(row["industry"])
        if needle and needle not in row["local_symbol"].upper() and needle not in row["name"].upper():
            continue
        if market and row["market"] != market:
            continue
        if board and row["board"] != board:
            continue
        if industry and row["industry"] != industry:
            continue
        if exclude_st and row.get("is_st"):
            continue
        rows.append(row)
    field = sort if sort in SORTS else "turnover"
    present = [r for r in rows if r.get(field) is not None]
    missing = [r for r in rows if r.get(field) is None]
    present.sort(key=lambda r: (r[field], r["local_symbol"]), reverse=order != "asc")
    missing.sort(key=lambda r: r["local_symbol"])
    rows = present + missing
    offset = (max(1, page) - 1) * page_size
    return dict(as_of=panel["as_of"] if panel["items"] else None, source_id="pit_lake" if panel["items"] else "snapshot",
                moneyflow_date=panel["moneyflow_date"], restrictions=RESTRICTIONS, total=len(rows), page=page,
                page_size=page_size, sort=field, order=order, industries=sorted(industries),
                items=rows[offset:offset + page_size])


# ---------------------------------------------------------------- overview

def _limit_counts(items: list[dict]) -> tuple[int, int]:
    import cn_market_rules

    up = down = 0
    for r in items:
        prev, close = r.get("prev_close"), r.get("close")
        if r.get("suspended") or not prev or not close or r.get("is_st"):
            continue
        ratio = cn_market_rules.price_limit_ratio(r["instrument_id"], r["trade_date"])
        if abs(close - round(prev * (1 + ratio) + 1e-9, 2)) < 0.005:
            up += 1
        elif abs(close - round(prev * (1 - ratio) + 1e-9, 2)) < 0.005:
            down += 1
    return up, down


def _distribution(items: list[dict]) -> list[dict]:
    edges = [-0.07, -0.05, -0.03, -0.01, 0.01, 0.03, 0.05, 0.07]
    counts = [0] * (len(edges) + 1)
    for r in items:
        ret = r.get("return_1")
        if ret is None or r.get("suspended"):
            continue
        counts[bisect.bisect_right(edges, ret)] += 1
    bounds = [None, *edges, None]
    return [dict(low=bounds[i], high=bounds[i + 1], count=c) for i, c in enumerate(counts)]


def indices(as_of: str | None = None) -> list[dict]:
    import official_market_data as omd

    out = []
    root = os.path.join(os.environ.get("QUANTAI_ARTIFACT_ROOT", "."), "market_reference")
    if not os.path.isdir(root):
        return out
    for code, name in omd.SUPPORTED_BENCHMARKS.items():
        try:
            rows = omd.load_benchmark_daily(code)
        except (OSError, ValueError):
            rows = []
        rows = [r for r in rows if not as_of or r["date"] <= as_of][-60:]
        if not rows:
            continue
        last = rows[-1]
        prev = rows[-2]["close"] if len(rows) > 1 else None
        base20 = rows[-21]["close"] if len(rows) > 20 else None
        out.append(dict(code=code, name=name, trade_date=last["date"], close=last["close"],
                        return_1=last["close"] / prev - 1 if prev else None,
                        return_20=last["close"] / base20 - 1 if base20 else None,
                        pe_ttm=last.get("pe_ttm"), spark=[r["close"] for r in rows[-20:]],
                        stale=bool(as_of and last["date"] < as_of)))
    return out


def overview(directory: list[dict], top_n: int = 10) -> dict:
    import market_overview
    import pit_moneyflow_lake

    panel = cross_section()
    base = _memo(("ov", _sig()), 900, lambda: market_overview.compute_overview(
        panel["items"], as_of=panel["as_of"], engine=panel["engine"], top_n=20))
    mapping = {d["lake_id"]: d["instrument_id"] for d in directory if d["lake_id"]}

    def link(row: dict) -> dict:
        src = panel["by_key"].get(row["instrument_id"]) or {}
        return dict(row, lake_id=row["instrument_id"], catalog_id=mapping.get(row["instrument_id"]),
                    return_5=src.get("return_5"), volume_ratio_5=src.get("volume_ratio_5"),
                    main_net_wan=src.get("main_net_wan"), turnover_pct=src.get("turnover_pct"))

    active = [r for r in panel["items"] if not r.get("suspended")]
    flows = [r for r in active if r.get("main_net_wan") is not None]
    inflow = sorted(flows, key=lambda r: -r["main_net_wan"])[:top_n]
    outflow = sorted(flows, key=lambda r: r["main_net_wan"])[:top_n]
    up, down = _memo(("lim", _sig()), 900, lambda: _limit_counts(panel["items"]))
    sector_flow: dict[str, float] = {}
    sector_cap: dict[str, list] = {}
    for r in active:
        ind = r.get("industry") or "UNKNOWN"
        if r.get("main_net_wan") is not None:
            sector_flow[ind] = sector_flow.get(ind, 0.0) + r["main_net_wan"]
        if r.get("mcap_yi") and r.get("return_1") is not None:
            acc = sector_cap.setdefault(ind, [0.0, 0.0])
            acc[0] += r["mcap_yi"] * r["return_1"]
            acc[1] += r["mcap_yi"]
    sectors = []
    for s in base["sectors"]:
        cap = sector_cap.get(s["industry"])
        sectors.append(dict(s, main_net_wan=sector_flow.get(s["industry"]),
                            cap_return_1=cap[0] / cap[1] if cap and cap[1] else None,
                            leader=link(s["leader"]) if s["leader"] else None))
    def margin_summary():
        margin = pit_moneyflow_lake.read_latest_margin(panel["as_of"]) if panel["items"] else {}
        total = sum(_num(r.get("rz_balance")) or 0 for r in margin.values())
        return dict(date=next((str(r["trade_date"])[:10] for r in margin.values()), None),
                    rz_balance=total or None, count=len(margin))
    margin = _memo(("margin", _sig()), 900, margin_summary)
    def slim(r: dict) -> dict:
        return link({k: r.get(k) for k in ("instrument_id", "name", "exchange", "industry", "trade_date",
                                           "close", "return_1", "return_20", "volume", "turnover", "pe_ttm", "is_st")})
    return dict(
        as_of=panel["as_of"] if panel["items"] else None, source_id="pit_lake", restrictions=RESTRICTIONS,
        indices=indices(panel["as_of"] if panel["items"] else None),
        breadth=dict(base["breadth"], limit_up=up, limit_down=down, distribution=_distribution(panel["items"])),
        sectors=sectors,
        top_gainers=[link(r) for r in base["top_gainers"][:top_n]],
        top_losers=[link(r) for r in base["top_losers"][:top_n]],
        top_turnover=[link(r) for r in base["top_turnover"][:top_n]],
        moneyflow=dict(date=panel["moneyflow_date"], available=bool(flows),
                       inflow=[slim(r) for r in inflow], outflow=[slim(r) for r in outflow],
                       net_total_wan=sum(r["main_net_wan"] for r in flows) if flows else None),
        margin=margin,
    )


# ---------------------------------------------------------------- stock profile

def _fundamental_map(as_of: str) -> dict[str, dict]:
    import pit_fundamentals_lake
    return _memo(("fund", as_of, _sig()), 1800, lambda: pit_fundamentals_lake.read_latest_pit(as_of))


def _ranks(as_of: str) -> dict[str, list[float]]:
    def build():
        fund = _fundamental_map(as_of)
        out: dict[str, list[float]] = {}
        active = [r for r in cross_section()["items"] if not r.get("suspended")]
        for m in RANK_METRICS:
            vals = [_metric(r, fund.get(r["instrument_id"]), m) for r in active]
            out[m] = sorted(v for v in vals if v is not None)
        return out
    return _memo(("rank", as_of, _sig()), 1800, build)


def _metric(row: dict, fund: dict | None, metric: str) -> float | None:
    value = _num((fund or {}).get(metric) if metric in ("roe", "net_profit_yoy") else row.get(metric))
    if metric in ("pe_ttm", "pb_mrq") and value is not None and value <= 0:
        return None
    return value


def percentiles(key: str) -> dict:
    panel = cross_section()
    row = panel["by_key"].get(key)
    if not row:
        return {}
    ranks = _ranks(panel["as_of"])
    fund = _fundamental_map(panel["as_of"]).get(key)
    out = {}
    for m in RANK_METRICS:
        value = _metric(row, fund, m)
        dist = ranks.get(m) or []
        if value is None or not dist:
            continue
        out[m] = dict(value=value, percentile=round(bisect.bisect_right(dist, value) / len(dist), 4), n=len(dist))
    return out


def valuation_history(key: str, as_of: str, sessions: int = 750) -> dict:
    import duckdb

    def build():
        val_dir = pit_lake.lake_root() / "valuations"
        files = pit_lake_engine._select_partition_files(val_dir, "_snapshot_val_", max_ymd=as_of.replace("-", ""),
                                                        max_recent=sessions)
        own = str(pit_lake.valuations_path(key)).replace("\\", "/")
        files = [f for f in files if "/_snapshot_val_" in f or f == own]
        series: list[dict] = []
        if files:
            con = duckdb.connect()
            try:
                src = pit_lake_engine._duckdb_parquet_source(val_dir, files)
                cols = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet({src}, union_by_name=true)").fetchall()}
                inst = "instrument_id" if "instrument_id" in cols else "instrument"
                rows = con.execute(f"""
                    SELECT substr(CAST(date AS VARCHAR), 1, 10), pe_ttm, pb_mrq
                    FROM read_parquet({src}, union_by_name=true)
                    WHERE {inst} = ? AND substr(CAST(date AS VARCHAR), 1, 10) <= ? ORDER BY 1
                """, [key, as_of]).fetchall()
                series = [dict(date=d, pe_ttm=_num(pe), pb_mrq=_num(pb)) for d, pe, pb in rows]
            except duckdb.Error:
                series = []
            finally:
                con.close()

        def rank(field):
            vals = [s[field] for s in series if s[field] is not None and s[field] > 0]
            cur = series[-1][field] if series else None
            if cur is None or cur <= 0 or len(vals) < 20:
                return None
            return round(sum(v <= cur for v in vals) / len(vals), 4)

        step = max(1, len(series) // 250)
        sampled = series[::step]
        if series and sampled[-1] is not series[-1]:
            sampled.append(series[-1])
        return dict(as_of=series[-1]["date"] if series else None, sessions=len(series),
                    pe_percentile=rank("pe_ttm"), pb_percentile=rank("pb_mrq"), series=sampled)
    return _memo(("val", key, as_of, _sig()), 1800, build)


def fundamentals(key: str, as_of: str, limit: int = 12) -> list[dict]:
    import pit_fundamentals_lake

    rows = pit_fundamentals_lake.read_history_pit(key, as_of, limit=limit)
    pred = lifecycle(key).get("predecessor")
    if pred and len(rows) < limit:
        seen = {str(r["report_period"])[:10] for r in rows}
        rows += [r for r in pit_fundamentals_lake.read_history_pit(pred, as_of, limit=limit)
                 if str(r["report_period"])[:10] not in seen]
        rows = sorted(rows, key=lambda r: str(r["report_period"]), reverse=True)[:limit]
    return [{k: (_num(v) if isinstance(v, float) else (str(v)[:10] if k in ("report_period", "disclosed_at") and v is not None else v))
             for k, v in r.items()} for r in rows]


def profile(entry: dict, directory: list[dict]) -> dict:
    import pit_moneyflow_lake

    key = entry.get("lake_id") or market_reference.lake_instrument_id(entry["market"], entry["local_symbol"])
    entry = dict(entry, lake_id=key)
    panel = cross_section()
    src = panel["by_key"].get(key) if key else None
    life = lifecycle(key) if key else {}
    successor = resolve(directory, life["successor"]) if life.get("successor") else None
    quote = quote_row(entry, src)
    as_of = panel["as_of"] if panel["items"] else date.today().isoformat()
    body = dict(instrument=entry, quote=quote, as_of=as_of, restrictions=RESTRICTIONS,
                lifecycle=dict(life, successor_id=successor["instrument_id"] if successor else None),
                percentiles={}, valuation=None, fundamentals=[], moneyflow=[], margin=[], peers=[], sector=None)
    if not key:
        return body
    flows = _memo(("flows", key, as_of, _sig()), 900, lambda: {
        kind: [{k: (_num(v) if isinstance(v, float) else str(v)[:10] if k == "trade_date" else v) for k, v in r.items()}
               for r in rows]
        for kind, rows in pit_moneyflow_lake.read_instrument_history(key, as_of, 20).items()})
    industry = quote["industry"]
    peers = []
    if industry != "UNKNOWN":
        group = [r for r in panel["items"] if r.get("industry") == industry and not r.get("suspended")]
        rets = [r["return_1"] for r in group if r.get("return_1") is not None]
        mapping = {d["lake_id"]: d["instrument_id"] for d in directory if d["lake_id"]}
        body["sector"] = dict(industry=industry, count=len(group),
                              return_1=sum(rets) / len(rets) if rets else None,
                              rank=(sorted(group, key=lambda r: -(r.get("return_1") or 0)).index(src) + 1)
                              if src in group else None)
        size = "mcap_yi" if any(r.get("mcap_yi") for r in group) else "turnover"
        top = sorted((r for r in group if r["instrument_id"] != key), key=lambda r: -(r.get(size) or 0))[:6]
        peers = [dict(lake_id=r["instrument_id"], instrument_id=mapping.get(r["instrument_id"]), name=r["name"],
                      close=r["close"], return_1=r["return_1"], pe_ttm=r["pe_ttm"]) for r in top]
    body.update(percentiles=percentiles(key), valuation=valuation_history(key, as_of),
                fundamentals=fundamentals(key, as_of), moneyflow=flows["moneyflow"], margin=flows["margin"],
                peers=peers)
    return body


def compare(entries: list[dict], days: int = 120) -> dict:
    panel = cross_section()
    series = []
    prepared = []
    for entry in entries:
        rows = raw_history(entry["lake_id"])
        prepared.append((entry, rows))
    dates = sorted({r["date"] for _, rows in prepared for r in rows})[-days:]
    start = dates[0] if dates else None
    for entry, rows in prepared:
        window = [r for r in rows if start and r["date"] >= start]
        base = window[0]["close"] * window[0]["factor"] if window else None
        src = panel["by_key"].get(entry["lake_id"])
        fund = _fundamental_map(panel["as_of"]).get(entry["lake_id"]) or {}
        series.append(dict(quote_row(entry, src), roe=_num(fund.get("roe")),
                           net_profit_yoy=_num(fund.get("net_profit_yoy")),
                           points=[dict(date=r["date"], value=round(r["close"] * r["factor"] / base - 1, 6))
                                   for r in window] if base else []))
    return dict(as_of=panel["as_of"], start=start, price_basis="hfq", restrictions=RESTRICTIONS, items=series)


# ---------------------------------------------------------------- live quotes

def live_quotes(keys: list[str]) -> dict[str, dict]:
    """Batched on-demand quotes keyed by lake id, cached for a few seconds."""
    import intraday_monitor

    wanted = list(dict.fromkeys(k for k in (normalize_key(x) for x in keys) if k))[:50]
    now = time.monotonic()
    out = {k: _live_cache[k][1] for k in wanted if k in _live_cache and now - _live_cache[k][0] < 5}
    missing = [k for k in wanted if k not in out]
    if missing:
        if len(_live_cache) > 2000:
            _live_cache.clear()
        for q in intraday_monitor.fetch_realtime_quotes(missing, timeout=6):
            prev = q.get("prev_close")
            row = dict(lake_id=q["instrument_id"], name=q.get("name"), price=q["price"], prev_close=prev,
                       high=q.get("high"), low=q.get("low"), open=q.get("open"),
                       change=round(q["price"] - prev, 4) if prev else None,
                       change_pct=round((q["price"] / prev - 1) * 100, 4) if prev else q.get("change_pct"),
                       amount=round(q["amount_wan"] * 1e4, 2) if q.get("amount_wan") is not None else None,
                       volume=q.get("volume_shares"), turnover_pct=q.get("turnover_pct"),
                       pe_ttm=q.get("pe_ttm"), pb=q.get("pb"), mcap_yi=q.get("mcap_yi"),
                       limit_up=q.get("limit_up"), limit_down=q.get("limit_down"), as_of=q.get("quote_at"))
            out[q["instrument_id"]] = row
            _live_cache[q["instrument_id"]] = (time.monotonic(), row)
    return out

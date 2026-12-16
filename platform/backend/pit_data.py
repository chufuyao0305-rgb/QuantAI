"""Bounded point-in-time dataset builder. No retries or redirects.

Produces an immutable point-in-time dataset for a bounded A-share universe:
raw daily bars (Tencent public scraping, full history, `available_at` = the
bar's own close), Sina qfq/hfq adjustment factors, Zhitu fundamentals
(statements with `disclosed_at` = `plrq`) and baostock daily valuations plus
listing/delisting dates. Authorized by D-047/D-048/D-049.
"""
from datetime import date, datetime
from hashlib import sha256
import json
import os
import re
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, HTTPRedirectHandler, build_opener
from uuid import uuid4

from sqlalchemy import text
import pyarrow as pa
import pyarrow.parquet as pq

import snapshots
import astock_market
import zhitu_fundamentals

MAX_BYTES = 4 * 1024 * 1024
MAX_UNIVERSE = 200
MAX_REQUESTS = 2000
MAX_PIT_DAYS = 7300  # ~20 years, bounded full-history window
SOURCE_ID = "zhitu_pit"

RESTRICTIONS = [
    "personal_only",
    "scraped_public_unlicensed",
    "raw_price_corporate_action_gap_unmodeled",
    "indicator_disclosure_inferred_from_statements",
    "universe_coverage_bounded",
    "observed_calendar_not_exchange_calendar",
]
VALUATION_RESTRICTION = "valuation_ttm_disclosure_basis_unverified"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise snapshots.InvalidSample("ONLINE_REDIRECT")


def load_token():
    token = os.environ.get("ZHITU_API_TOKEN", "").strip()
    if not token:
        path = snapshots.BASE.parent / ".env.local"
        if path.exists():
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                key, separator, value = line.partition("=")
                if separator and key.strip() == "ZHITU_API_TOKEN":
                    token = value.strip().strip("\"'")
    if not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", token):
        raise snapshots.InvalidSample("ONLINE_TOKEN_MISSING")
    return token


def _get_json(path, token):
    """Bounded GET with credential-echo rejection and offline capture."""
    url = f"https://api.zhituapi.com{path}?{urlencode(dict(token=token))}"
    try:
        with build_opener(NoRedirect()).open(
                Request(url, headers={"Accept": "application/json"}), timeout=20) as response:
            raw = response.read(MAX_BYTES + 1)
    except snapshots.InvalidSample:
        raise
    except Exception:
        raise snapshots.InvalidSample("ONLINE_NETWORK_FAILED") from None
    if len(raw) > MAX_BYTES or token.lower().encode() in raw.lower():
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeError):
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED") from None
    if token.lower() in json.dumps(payload, ensure_ascii=False).lower():
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
    root = Path(os.environ.get("QUANTAI_ONLINE_CAPTURE_ROOT", str(snapshots.BASE / "zhitu-online-captures")))
    root.mkdir(parents=True, exist_ok=True)
    digest = sha256(raw).hexdigest()
    (root / (digest + ".json")).write_bytes(raw)
    return payload


def universe(token, reserve):
    """Full A-share directory via /hs/list/all (one request)."""
    reserve()
    payload = _get_json("/hs/list/all", token)
    if not isinstance(payload, list) or not payload:
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
    rows = []
    seen = set()
    for item in payload:
        if not isinstance(item, dict):
            raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
        code, exchange, name = item.get("dm"), item.get("jys"), item.get("mc")
        if not isinstance(code, str) or not isinstance(exchange, str) or not isinstance(name, str) or not name.strip():
            raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
        exchange = exchange.upper()
        match = re.fullmatch(r"(\d{6})(?:\.(SH|SZ))?", code.upper())
        if not match or exchange not in ("SH", "SZ") or (match[2] and match[2] != exchange):
            raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
        provider_code = match[1] + "." + exchange.upper()
        if provider_code in seen:
            raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
        seen.add(provider_code)
        rows.append(dict(instrument_id=f"CN:{exchange.upper()}:{match[1]}",
                         provider_code=provider_code, name=name, market="CN"))
    return rows


def listing_date(code, token, reserve):
    """Listing date (od) for one security, or None when unavailable."""
    reserve()
    _, _, bare = snapshots.zhitu_identity(code)
    payload = _get_json(f"/hs/instrument/{bare}", token)
    if isinstance(payload, list) and len(payload) == 1:
        payload = payload[0]
    if not isinstance(payload, dict):
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
    od = payload.get("od")
    if od is None:
        return None
    if not isinstance(od, str):
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
    try:
        return date.fromisoformat(od)
    except ValueError:
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED") from None


def daily(code, start, end, reserve):
    """Raw daily bars for one security via Tencent public scraping (full history)."""
    reserve()
    instrument, _, _ = snapshots.zhitu_identity(code)
    raw = astock_market.tencent_daily(code, start, end, adjust="")
    return [dict(instrument=instrument, date=bar["date"],
                 open=bar["open"], high=bar["high"], low=bar["low"], close=bar["close"],
                 volume_shares=bar["volume_shares"], amount_cny=bar["amount_cny"],
                 available_at=f"{bar['date']}T15:00:00+08:00") for bar in raw]


def adjust_factors(code, reserve):
    """Sina qfq/hfq adjustment factor series for one security."""
    reserve()
    qfq = astock_market.sina_adjust_factor(code, "qfq")
    reserve()
    hfq = astock_market.sina_adjust_factor(code, "hfq")
    return dict(qfq=qfq, hfq=hfq)


def fundamentals(code, token, reserve):
    """Statements (disclosed_at=plrq) and indicators (disclosed_at=None) for one security."""
    instrument, _, _ = snapshots.zhitu_identity(code)
    rows = []
    for kind, statements in zhitu_fundamentals.statements(code, token, reserve).items():
        for row in statements:
            rows.append(dict(instrument=instrument, kind=kind,
                             report_period=row["report_period"], disclosed_at=row["disclosed_at"],
                             payload=json.dumps(row, ensure_ascii=False, sort_keys=True)))
    for row in zhitu_fundamentals.indicators(code, token, reserve):
        rows.append(dict(instrument=instrument, kind=row["kind"],
                         report_period=row["report_period"], disclosed_at=None,
                         payload=json.dumps(row, ensure_ascii=False, sort_keys=True)))
    return rows


def valuations(codes, start, end, reserve, fetch=None):
    """baostock daily valuations and listing/delisting dates for the universe (one session)."""
    for _ in codes:
        reserve()
        reserve()
    if fetch is None:
        from engines import baostock_process
        fetch = baostock_process.run
    result = fetch(list(codes), start, end)
    rows = []
    for row in result["valuations"]:
        instrument, _, _ = snapshots.zhitu_identity(row["code"])
        rows.append(dict(instrument=instrument, date=row["date"], close=row["close"],
                         pe_ttm=row["pe_ttm"], pb_mrq=row["pb_mrq"], ps_ttm=row["ps_ttm"],
                         pcf_ncf_ttm=row["pcf_ncf_ttm"], turnover_pct=row["turnover_pct"],
                         trading=row["trading"], is_st=row["is_st"],
                         available_at=f"{row['date']}T15:00:00+08:00"))
    basics = {}
    for code, basic in result["basics"].items():
        instrument, _, _ = snapshots.zhitu_identity(code)
        basics[instrument] = dict(
            name=basic["name"], listed=basic["listed"],
            ipo_date=date.fromisoformat(basic["ipo_date"]) if basic["ipo_date"] else None,
            out_date=date.fromisoformat(basic["out_date"]) if basic["out_date"] else None)
    return rows, basics


def _parquet(rows):
    out = pa.BufferOutputStream()
    pq.write_table(pa.Table.from_pylist(rows), out)
    return out.getvalue().to_pybytes()


def build(bars, fundamentals, universe_rows, start, end, factors, requests_used, valuation_rows=None):
    """Produce bars/fundamentals/valuations parquet + manifest.json bytes."""
    bar_data = _parquet(bars)
    fund_data = _parquet(fundamentals)
    val_data = _parquet(valuation_rows) if valuation_rows else None
    files = dict(
        bars=dict(sha256=sha256(bar_data).hexdigest(), size_bytes=len(bar_data)),
        fundamentals=dict(sha256=sha256(fund_data).hexdigest(), size_bytes=len(fund_data)),
    )
    restrictions = list(RESTRICTIONS)
    if val_data is not None:
        files["valuations"] = dict(sha256=sha256(val_data).hexdigest(), size_bytes=len(val_data))
        restrictions.append(VALUATION_RESTRICTION)

    manifest = dict(
        schema_version=2 if val_data is not None else 1, source_id=SOURCE_ID, currency="CNY",
        price_basis=["raw"], volume_unit="shares", price_source="tencent_public_scraped",
        unit_evidence="declared",
        start_date=start.isoformat(), end_date=end.isoformat(),
        instrument_count=len(universe_rows), rows=len(bars), fundamental_rows=len(fundamentals),
        backtest_allowed=True, restrictions=restrictions,
        adjust_factors=factors,
        provenance=dict(capture=dict(requests_used=requests_used)),
        files=files,
        universe={row["instrument_id"]: (row["listing_date"].isoformat() if row.get("listing_date") else None)
                  for row in universe_rows},
    )
    if val_data is not None:
        manifest.update(valuation_rows=len(valuation_rows), valuation_source="baostock_public",
                        delisting={row["instrument_id"]: (row["delisting_date"].isoformat()
                                                          if row.get("delisting_date") else None)
                                   for row in universe_rows})
    raw = snapshots.encode(manifest)
    return bar_data, fund_data, raw, val_data


def prepare(codes, start, end, token=None, reserve=None, with_listing=True, with_valuations=True,
            valuation_fetch=None):
    """Fetch + build a point-in-time dataset for a bounded universe. No DB writes."""
    if token is None:
        token = load_token()
    if not codes or len(codes) > MAX_UNIVERSE:
        raise snapshots.InvalidSample("PIT_UNIVERSE_SIZE_INVALID")
    if not 0 <= (end - start).days < MAX_PIT_DAYS:
        raise snapshots.InvalidSample("PIT_WINDOW_INVALID")
    budget = dict(used=0)

    def reserve():
        budget["used"] += 1
        if budget["used"] > MAX_REQUESTS:
            raise snapshots.InvalidSample("ONLINE_REQUEST_BUDGET_EXCEEDED")

    valuation_rows, basics = (valuations(codes, start, end, reserve, valuation_fetch)
                              if with_valuations else (None, {}))
    bars, fund, universe_rows, factors = [], [], [], {}
    for code in codes:
        bars.extend(daily(code, start, end, reserve))
        fund.extend(fundamentals(code, token, reserve))
        instrument, _, _ = snapshots.zhitu_identity(code)
        factors[instrument] = adjust_factors(code, reserve)
        listing = listing_date(code, token, reserve) if with_listing else None
        basic = basics.get(instrument, {})
        universe_rows.append(dict(instrument_id=instrument, listing_date=listing or basic.get("ipo_date"),
                                  delisting_date=basic.get("out_date")))
    return build(bars, fund, universe_rows, start, end, factors, budget["used"], valuation_rows)


def store(db, space, prepared):
    """Persist a prepared PIT dataset under the artifact root and register tables."""
    bar_data, fund_data, manifest_bytes, val_data = prepared
    manifest = json.loads(manifest_bytes)
    version = sha256(manifest_bytes).hexdigest()
    existing = db.execute(text("SELECT id FROM pit_datasets WHERE workspace_id=:space AND version=:version"),
                          dict(space=space, version=version)).first()
    if existing:
        return str(existing.id)
    dataset_id = str(uuid4())
    folder = snapshots.ROOT / str(space) / "pit" / dataset_id
    folder.mkdir(parents=True, exist_ok=False)
    files = [("bars.parquet", bar_data), ("fundamentals.parquet", fund_data), ("manifest.json", manifest_bytes)]
    if val_data is not None:
        files.insert(2, ("valuations.parquet", val_data))
    for name, content in files:
        with (folder / name).open("xb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
    db.execute(text("""
        INSERT INTO pit_datasets(id,workspace_id,version,size_bytes,instrument_count,
                                 start_date,end_date,requests_used)
        VALUES (:id,:space,:version,:size,:count,:start,:end,:requests)
    """), dict(id=dataset_id, space=space, version=version,
               size=sum(entry["size_bytes"] for entry in manifest["files"].values()) + len(manifest_bytes),
               count=manifest["instrument_count"], start=manifest["start_date"], end=manifest["end_date"],
               requests=manifest["provenance"]["capture"]["requests_used"]))
    for instrument, listing in manifest["universe"].items():
        db.execute(text("INSERT INTO pit_universe(dataset_id,instrument,listing_date) VALUES (:d,:i,:l)"),
                   dict(d=dataset_id, i=instrument, l=listing))
    return dataset_id


def submit(db, space, user, key, codes, start, end):
    """Enqueue a `pit_prepare` task; idempotent by (space, user, key)."""
    if not codes or len(codes) > MAX_UNIVERSE:
        raise snapshots.InvalidSample("PIT_UNIVERSE_SIZE_INVALID")
    if not 0 <= (end - start).days < MAX_PIT_DAYS:
        raise snapshots.InvalidSample("PIT_WINDOW_INVALID")
    existing = db.execute(text(
        "SELECT id FROM tasks WHERE workspace_id=:space AND owner_id=:user "
        "AND operation='pit_prepare' AND idempotency_key=:key"),
        dict(space=space, user=user, key=key)).first()
    if existing:
        row = db.execute(text("SELECT codes,start_date,end_date FROM pit_prepares WHERE task_id=:t"),
                         dict(t=existing.id)).first()
        if row is None or json.loads(row.codes) != codes or row.start_date != start or row.end_date != end:
            raise snapshots.InvalidSample("IDEMPOTENCY_CONFLICT")
        return str(existing.id), False
    fingerprint = sha256(f"pit:v1:{start}:{end}:{','.join(sorted(codes))}".encode()).hexdigest()
    task = db.scalar(text(
        "INSERT INTO tasks(workspace_id,owner_id,operation,idempotency_key,days,input_hash,source_id) "
        "VALUES (:space,:user,'pit_prepare',:key,NULL,:fingerprint,'zhitu_pit') RETURNING id"),
        dict(space=space, user=user, key=key, fingerprint=fingerprint))
    db.execute(text("INSERT INTO pit_prepares(task_id,codes,start_date,end_date) VALUES (:t,CAST(:c AS jsonb),:s,:e)"),
               dict(t=task, c=json.dumps(codes), s=start, e=end))
    import tasks as tasks_mod
    tasks_mod.enqueue(db, task, 1)
    return str(task), True


def result(db, task, codes, start, end):
    """Fetch, build and store a point-in-time dataset; return its summary."""
    space = db.scalar(text("SELECT workspace_id FROM tasks WHERE id=:id"), dict(id=task))
    prepared = prepare(codes, start, end)
    dataset_id = store(db, space, prepared)
    manifest = json.loads(prepared[2])
    return dict(dataset_id=dataset_id, instrument_count=manifest["instrument_count"],
                rows=manifest["rows"], fundamental_rows=manifest["fundamental_rows"],
                valuation_rows=manifest.get("valuation_rows", 0),
                start_date=manifest["start_date"], end_date=manifest["end_date"],
                requests_used=manifest["provenance"]["capture"]["requests_used"])

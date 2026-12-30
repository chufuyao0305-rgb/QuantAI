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
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, HTTPRedirectHandler, build_opener
from uuid import uuid4

from sqlalchemy import text
import pyarrow as pa
import pyarrow.parquet as pq

import snapshots
import astock_market
import pit_lake
import zhitu_fundamentals

MAX_BYTES = 4 * 1024 * 1024
MAX_UNIVERSE = 6000
MAX_REQUESTS = 50000
MAX_PIT_DAYS = 7300  # ~20 years, bounded full-history window
DEFAULT_BATCH_SIZE = 50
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
    """Listing date lookup without Zhitu API; falls back to baostock ipo_date in prepare()."""
    return None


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
    """PIT quarterly fundamentals from local Eastmoney/Baostock fundamentals lake (no Zhitu API)."""
    import pit_fundamentals_lake
    instrument, _, _ = snapshots.zhitu_identity(code)
    lake_rows = pit_fundamentals_lake.read_history_pit(instrument, date.today().isoformat(), limit=32)
    rows = []
    for row in lake_rows:
        rows.append(dict(
            instrument=instrument,
            kind="quarterly_report",
            report_period=row.get("report_period"),
            disclosed_at=row.get("disclosed_at"),
            payload=json.dumps(row, ensure_ascii=False, sort_keys=True),
        ))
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


def build(bars, fundamentals, universe_rows, start, end, factors, requests_used, valuation_rows=None, cache_hits=0,
          captured_at=None):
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

    bars_digest = sha256(json.dumps(
        [dict(instrument=b.get("instrument"), date=str(b.get("date"))[:10],
              open=b.get("open"), high=b.get("high"), low=b.get("low"), close=b.get("close"),
              volume_shares=b.get("volume_shares")) for b in bars],
        sort_keys=True, separators=(",", ":"), default=str,
    ).encode()).hexdigest()
    capture = dict(
        requests_used=requests_used,
        provider="tencent_public_scraped",
        captured_at=captured_at or datetime.now().astimezone().isoformat(timespec="seconds"),
        original_ids=sorted(row["instrument_id"] for row in universe_rows),
        content_sha256=files["bars"]["sha256"],
        bars_sha256=bars_digest,
        adjust_basis="sina_qfq_hfq",
        date_range=dict(start=start.isoformat(), end=end.isoformat()),
        request_counts_are_not_proof=True,
    )
    if cache_hits:
        capture["cache_hits"] = cache_hits
        capture["cache_lineage"] = dict(
            original_capture_sha256=files["bars"]["sha256"],
            captured_at=capture["captured_at"],
            note="cache hits reuse locally stored original capture bytes",
        )

    manifest = dict(
        schema_version=2 if val_data is not None else 1, source_id=SOURCE_ID, currency="CNY",
        price_basis=["raw"], volume_unit="shares", price_source="tencent_public_scraped",
        unit_evidence="declared",
        start_date=start.isoformat(), end_date=end.isoformat(),
        instrument_count=len(universe_rows), rows=len(bars), fundamental_rows=len(fundamentals),
        backtest_allowed=True, restrictions=restrictions,
        adjust_factors=factors,
        provenance=dict(capture=capture),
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
            valuation_fetch=None, check_live=None, use_lake=True, with_fundamentals=True,
            batch_size=DEFAULT_BATCH_SIZE, batch_pause=0.0):
    """Fetch + build a point-in-time dataset for a bounded or full-market universe. No DB writes.

    When `use_lake=True` (default), reuses and incrementally updates the local Parquet
    PIT lake (`pit_lake.py`) per instrument so large universes (CSI300/CSI500/full A-share)
    sync in paced batches and resume cleanly across retries with zero wasted network calls.
    """
    codes = list(dict.fromkeys(codes or []))
    if not codes or len(codes) > MAX_UNIVERSE:
        raise snapshots.InvalidSample("PIT_UNIVERSE_SIZE_INVALID")
    if not 0 <= (end - start).days < MAX_PIT_DAYS:
        raise snapshots.InvalidSample("PIT_WINDOW_INVALID")
    budget = dict(used=0, cache_hits=0)
    custom_reserve = reserve

    def _ensure_live():
        if check_live is not None and not check_live():
            raise ValueError("PIT_PREPARE_STOPPED")

    def _reserve():
        budget["used"] += 1
        if budget["used"] > MAX_REQUESTS:
            raise snapshots.InvalidSample("ONLINE_REQUEST_BUDGET_EXCEEDED")
        if custom_reserve is not None:
            custom_reserve()

    _ensure_live()

    # 1. Valuations & listing/delisting basics (cache-first, batched by `batch_size`)
    valuation_rows = [] if with_valuations else None
    basics = {}
    if with_valuations:
        missing_val_codes = []
        for code in codes:
            instrument, _, _ = snapshots.zhitu_identity(code)
            cached = pit_lake.load_valuations(instrument, start, end) if use_lake else None
            if cached is not None:
                v_rows, v_basic = cached
                valuation_rows.extend(v_rows)
                basics[instrument] = v_basic
                budget["cache_hits"] += 1
            else:
                missing_val_codes.append(code)
        step = max(1, int(batch_size or DEFAULT_BATCH_SIZE))
        for offset in range(0, len(missing_val_codes), step):
            _ensure_live()
            chunk = missing_val_codes[offset:offset + step]
            chunk_rows, chunk_basics = valuations(chunk, start, end, _reserve, valuation_fetch)
            valuation_rows.extend(chunk_rows)
            basics.update(chunk_basics)
            if use_lake:
                by_inst = {}
                for r in chunk_rows:
                    by_inst.setdefault(r["instrument"], []).append(r)
                for c in chunk:
                    inst, _, _ = snapshots.zhitu_identity(c)
                    pit_lake.merge_valuations(inst, by_inst.get(inst, []), start, end, chunk_basics.get(inst))
            if batch_pause > 0 and offset + step < len(missing_val_codes):
                time.sleep(batch_pause)

    # 2. Per-instrument bars, adjustment factors, fundamentals, listing dates (incremental lake)
    bars, fund, universe_rows, factors = [], [], [], {}
    step = max(1, int(batch_size or DEFAULT_BATCH_SIZE))
    s_iso, e_iso = start.isoformat(), end.isoformat()
    for idx, code in enumerate(codes):
        _ensure_live()
        instrument, _, _ = snapshots.zhitu_identity(code)

        # Daily bars (incremental gap-fill when lake enabled)
        cached_bars = pit_lake.load_bars(instrument, start, end) if use_lake else None
        if cached_bars is not None:
            bars.extend(cached_bars)
            budget["cache_hits"] += 1
        elif use_lake:
            meta = pit_lake.read_meta(instrument)
            gaps = pit_lake.missing_ranges(meta.get("bars_min"), meta.get("bars_max"), start, end)
            fetched_rows = []
            for gap_s, gap_e in gaps:
                fetched_rows.extend(daily(code, gap_s, gap_e, _reserve))
            merged = pit_lake.merge_bars(instrument, fetched_rows, start, end)
            bars.extend([r for r in merged if s_iso <= str(r["date"])[:10] <= e_iso])
        else:
            bars.extend(daily(code, start, end, _reserve))

        # Fundamentals (PIT statements + indicators)
        if with_fundamentals:
            cached_fund = pit_lake.load_fundamentals(instrument, end) if use_lake else None
            if cached_fund is not None:
                fund.extend(cached_fund)
                budget["cache_hits"] += 1
            else:
                fetched_fund = fundamentals(code, token, _reserve)
                if use_lake:
                    fetched_fund = pit_lake.merge_fundamentals(instrument, fetched_fund, end)
                fund.extend(fetched_fund)

        # Sina adjustment factors (qfq/hfq)
        cached_factors = pit_lake.load_factors(instrument, end) if use_lake else None
        if cached_factors is not None:
            factors[instrument] = cached_factors
            budget["cache_hits"] += 1
        else:
            fetched_factors = adjust_factors(code, _reserve)
            if use_lake:
                pit_lake.save_factors(instrument, fetched_factors, end)
            factors[instrument] = fetched_factors

        # Listing date
        listing = None
        if with_listing:
            if use_lake:
                hit, cached_ld = pit_lake.load_listing_date(instrument)
                if hit:
                    listing = cached_ld
                    budget["cache_hits"] += 1
                else:
                    listing = listing_date(code, token, _reserve)
                    pit_lake.save_listing_date(instrument, listing)
            else:
                listing = listing_date(code, token, _reserve)

        basic = basics.get(instrument, {})
        universe_rows.append(dict(instrument_id=instrument, listing_date=listing or basic.get("ipo_date"),
                                  delisting_date=basic.get("out_date")))
        if batch_pause > 0 and (idx + 1) % step == 0 and idx + 1 < len(codes):
            time.sleep(batch_pause)

    return build(bars, fund, universe_rows, start, end, factors, budget["used"], valuation_rows,
                 cache_hits=budget["cache_hits"])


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


def store_result(db, task, prepared):
    """Persist an already-prepared PIT dataset inside a short DB transaction."""
    space = db.scalar(text("SELECT workspace_id FROM tasks WHERE id=:id"), dict(id=task))
    dataset_id = store(db, space, prepared)
    manifest = json.loads(prepared[2])
    return dict(dataset_id=dataset_id, instrument_count=manifest["instrument_count"],
                rows=manifest["rows"], fundamental_rows=manifest["fundamental_rows"],
                valuation_rows=manifest.get("valuation_rows", 0),
                start_date=manifest["start_date"], end_date=manifest["end_date"],
                requests_used=manifest["provenance"]["capture"]["requests_used"])


def result(db, task, codes, start, end):
    """Fetch, build and store a point-in-time dataset; return its summary."""
    prepared = prepare(codes, start, end)
    return store_result(db, task, prepared)

"""Export a research dataset from the PIT lake for Qlib (runs in the service interpreter).

Inputs are the Tongdaxin day partitions and the derived reference tables. Outputs:

- bars.parquet: traded sessions only (suspended days are omitted so Qlib treats them as
  untradable), prices backward-adjusted with the lake hfq factor, `factor` carrying that
  factor (Qlib rounds orders to raw 100-share lots with it), volume in adjusted shares,
  raw amount, and open-auction limit flags per board.
- universe.parquet: point-in-time liquidity universe. At every month-end session the top
  `universe_size` names by trailing average amount (excluding ST / delisting-period names
  and names with too little history) form the membership for the following month.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path

import pit_lake_reference

RESTRICTIONS = ["scraped_public_unlicensed", "personal_only", "not_investment_advice"]
# Daily price-limit bands by board; ST names on the main boards use 5%.
LIMIT_SQL = """
    CASE
        WHEN inst LIKE 'CN:BJ:%' THEN 0.30
        WHEN inst LIKE 'CN:SH:688%' OR inst LIKE 'CN:SZ:30%' THEN 0.20
        WHEN upper(name) LIKE '%ST%' THEN 0.05
        ELSE 0.10
    END
"""
# Newly listed names trade without limits on their first sessions.
NO_LIMIT_SESSIONS = 5


def qlib_symbol(instrument: str) -> str:
    _, exchange, code = instrument.split(":")
    return exchange + code


def export(out_dir: Path, start: date, end: date, *, universe_size: int = 1500,
           liquidity_window: int = 60, min_history: int = 40) -> dict:
    import duckdb

    if not 100 <= universe_size <= 6000 or not 5 <= liquidity_window <= 250 or not 1 <= min_history <= liquidity_window:
        raise ValueError("LAKE_EXPORT_INVALID_PARAMS")
    ref_manifest = pit_lake_reference.load_manifest()
    if not ref_manifest:
        raise ValueError("LAKE_REFERENCE_MISSING")
    if start < date.fromisoformat(ref_manifest["first_session"]) or end > date.fromisoformat(ref_manifest["last_session"]):
        raise ValueError("LAKE_EXPORT_OUT_OF_COVERAGE")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ref_dir = pit_lake_reference.reference_dir()
    day_glob = pit_lake_reference._day_glob()
    events = str(ref_dir / "adj_events.parquet").replace("\\", "/")
    instruments = str(ref_dir / "instruments.parquet").replace("\\", "/")

    con = duckdb.connect()
    try:
        con.execute(f"""
            CREATE TEMP TABLE d AS
            SELECT instrument_id AS inst, CAST(date AS DATE) AS d, CAST(name AS VARCHAR) AS name,
                   prev_close, open, high, low, close, volume, amount
            FROM read_parquet('{day_glob}', union_by_name=true)
            WHERE CAST(date AS DATE) <= DATE '{end}' AND open > 0 AND close > 0
        """)
        con.execute(f"""
            CREATE TEMP TABLE f AS
            SELECT d.*, coalesce(e.hfq_factor, 1.0) AS factor,
                   row_number() OVER (PARTITION BY d.inst ORDER BY d.d) AS age,
                   {LIMIT_SQL} AS band
            FROM d ASOF LEFT JOIN read_parquet('{events}') e
              ON d.inst = e.instrument_id AND d.d >= e.ex_date
        """)
        sessions = [r[0] for r in con.sql("SELECT DISTINCT d FROM f ORDER BY 1").fetchall()]
        month_ends = [s for i, s in enumerate(sessions)
                      if start <= s <= end and (i + 1 == len(sessions) or sessions[i + 1].month != s.month)]
        if len(month_ends) < 2:
            raise ValueError("LAKE_EXPORT_WINDOW_TOO_SHORT")

        con.execute(f"""
            CREATE TEMP TABLE liq AS
            SELECT inst, d, name,
                   avg(amount) OVER w AS avg_amount,
                   count(*) OVER w AS hist
            FROM f
            WINDOW w AS (PARTITION BY inst ORDER BY d ROWS BETWEEN {liquidity_window - 1} PRECEDING AND CURRENT ROW)
        """)
        con.execute("CREATE TEMP TABLE me(d DATE)")
        con.executemany("INSERT INTO me VALUES (?)", [(m,) for m in month_ends])
        picks = con.sql(f"""
            SELECT d, inst FROM (
                SELECT l.d, l.inst, row_number() OVER (PARTITION BY l.d ORDER BY l.avg_amount DESC, l.inst) AS rk
                FROM liq l JOIN me USING (d)
                WHERE l.hist >= {min_history} AND upper(l.name) NOT LIKE '%ST%' AND l.name NOT LIKE '%退%'
            ) WHERE rk <= {universe_size}
        """).fetchall()

        # Membership chosen at month-end m applies from the next session through the next month-end.
        next_session = {s: sessions[i + 1] for i, s in enumerate(sessions[:-1])}
        period_end = {m: (month_ends[i + 1] if i + 1 < len(month_ends) else end) for i, m in enumerate(month_ends)}
        by_inst: dict[str, list[tuple[date, date]]] = {}
        for m, inst in sorted(picks, key=lambda r: (r[1], r[0])):
            if m not in next_session or next_session[m] > end:
                continue
            span = (next_session[m], period_end[m])
            spans = by_inst.setdefault(inst, [])
            if spans and next_session.get(spans[-1][1]) == span[0]:
                spans[-1] = (spans[-1][0], span[1])
            else:
                spans.append(span)
        universe_rows = [dict(instrument=qlib_symbol(inst), start_date=a, end_date=b)
                         for inst, spans in sorted(by_inst.items()) for a, b in spans]
        members = sorted(by_inst)
        con.execute("CREATE TEMP TABLE mem(inst VARCHAR)")
        con.executemany("INSERT INTO mem VALUES (?)", [(m,) for m in members])

        raw_bars = con.sql(f"""
            SELECT f.inst AS instrument_id, regexp_replace(f.inst, '^CN:(SH|SZ|BJ):', '\\1') AS instrument,
                   f.d AS date, f.name, f.prev_close, f.age,
                   f.open * factor AS open, f.high * factor AS high, f.low * factor AS low,
                   f.close * factor AS close, f.volume / factor AS volume, f.amount, factor,
                   f.open AS raw_open
            FROM f JOIN mem USING (inst)
            WHERE f.d >= DATE '{start}'
            ORDER BY 1, 2
        """).to_arrow_table().to_pylist()
    finally:
        con.close()

    import cn_market_rules as cn
    import exchange_calendar
    ipo = {}
    try:
        import pyarrow.parquet as pq
        for rec in pq.read_table(ref_dir / "instruments.parquet").to_pylist():
            ipo[rec["instrument_id"]] = rec.get("ipo_date")
    except Exception:
        ipo = {}
    rebuilt = []
    for row in raw_bars:
        inst = row["instrument_id"]
        day = row["date"].isoformat() if hasattr(row["date"], "isoformat") else str(row["date"])[:10]
        is_st = "ST" in str(row.get("name") or "").upper()
        is_delisting = "退" in str(row.get("name") or "")
        listing_sessions = int(row.get("age") or 0)
        listed = ipo.get(inst)
        if listed:
            listed_s = listed.isoformat() if hasattr(listed, "isoformat") else str(listed)[:10]
            try:
                listing_sessions = len(exchange_calendar.sessions(exchange_calendar.exchange_of(inst), listed_s, day))
            except ValueError:
                pass
        elif listed is None and ipo:
            listing_sessions = 10**6
        ratio = cn.price_limit_ratio(inst, day, is_st=is_st, listing_sessions=listing_sessions,
                                     is_delisting=is_delisting)
        prev = float(row["prev_close"] or 0)
        raw_open = float(row["raw_open"] or 0)
        limit_buy = 1.0 if cn.limit_block_reason("buy", raw_open, prev, ratio) else 0.0
        limit_sell = 1.0 if cn.limit_block_reason("sell", raw_open, prev, ratio) else 0.0
        rebuilt.append(dict(instrument=row["instrument"], date=row["date"], open=row["open"], high=row["high"],
                            low=row["low"], close=row["close"], volume=row["volume"], amount=row["amount"],
                            factor=row["factor"], limit_buy=limit_buy, limit_sell=limit_sell))

    import pyarrow as pa
    import pyarrow.parquet as pq

    bars = pa.Table.from_pylist(rebuilt)
    pq.write_table(bars, out_dir / "bars.parquet")
    pq.write_table(pa.Table.from_pylist(universe_rows), out_dir / "universe.parquet")

    files = {name: hashlib.sha256((out_dir / name).read_bytes()).hexdigest()
             for name in ("bars.parquet", "universe.parquet")}
    manifest = dict(
        kind="lake_research_dataset", schema_version=1,
        source=ref_manifest["source"], restrictions=RESTRICTIONS,
        built_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        start_date=start.isoformat(), end_date=end.isoformat(),
        price_basis="hfq_lake_base", volume_unit="adjusted_shares",
        universe=dict(rule="monthly top-N trailing average amount", size=universe_size,
                      liquidity_window=liquidity_window, min_history=min_history,
                      excludes=["ST", "delisting_period"], rebalances=len(month_ends),
                      members_total=len(members), intervals=len(universe_rows)),
        rows=bars.num_rows, sessions=len([s for s in sessions if start <= s <= end]),
        reference=dict(built_at=ref_manifest["built_at"], last_session=ref_manifest["last_session"]),
        files=files,
        rule_version=__import__("cn_market_rules").RULE_VERSION,
    )
    manifest["version"] = hashlib.sha256(json.dumps(
        {k: manifest[k] for k in ("start_date", "end_date", "universe", "files")},
        sort_keys=True).encode()).hexdigest()
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return manifest

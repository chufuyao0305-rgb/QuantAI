"""Point-in-time reference tables derived from Tongdaxin daily partitions in the PIT lake.

Everything is computed from `bars/_tdx_day_*.parquet` (one file per session), so no extra
network traffic is needed:

- calendar:     every session for which an official post-close package exists.
- adj_events:   ex-rights/ex-dividend events. On an ex-date the exchange publishes the
                reference previous close, so `ratio = prior close / prev_close`; the
                cumulative product is a backward-adjust (hfq) factor based at 1.0 on the
                first session the instrument appears in the lake.
- instruments:  security master (first/last session, IPO inside the window, delisting,
                BJ code migrations, suspended session count).
- status_intervals: ST / delisting-period intervals from the per-day security name.

Usage: python pit_lake_reference.py build
"""
from __future__ import annotations

import bisect
from datetime import date, datetime, timezone
import json
from pathlib import Path

import pit_lake

SOURCE = "tdx_daily_package"
RESTRICTIONS = ["scraped_public_unlicensed", "personal_only"]
# Ratios outside this band are package errors rather than corporate actions.
RATIO_MIN, RATIO_MAX = 0.05, 20.0
# Prices carry 2-3 decimals; anything below half a tenth of a cent is rounding noise.
PRICE_EPS = 0.0005
# A-share exchanges rarely list more than ~10 new stocks on one day.
BULK_FIRST_SEEN = 15

_events_cache: dict[str, tuple[float, dict[str, list[tuple[str, float]]]]] = {}


def reference_dir() -> Path:
    return pit_lake.lake_root() / "reference"


def _day_glob() -> str:
    return str(pit_lake.lake_root() / "bars" / "_tdx_day_*.parquet").replace("\\", "/")


def build() -> dict:
    """Rebuild all reference tables from the day partitions; returns the manifest."""
    import duckdb

    out_dir = reference_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    bars_dir = pit_lake.lake_root() / "bars"
    if not any(bars_dir.glob("_tdx_day_*.parquet")):
        raise ValueError("PIT_LAKE_NO_TDX_DAYS")

    con = duckdb.connect()
    try:
        cols = {r[0] for r in con.execute(
            f"DESCRIBE SELECT * FROM read_parquet('{_day_glob()}', union_by_name=true)").fetchall()}
        if not {"prev_close", "name"} <= cols:
            raise ValueError("PIT_LAKE_DAY_SCHEMA_OUTDATED")
        con.execute(f"""
            CREATE TEMP TABLE d AS
            SELECT instrument_id AS inst, CAST(date AS DATE) AS d, CAST(name AS VARCHAR) AS name,
                   prev_close, open, close
            FROM read_parquet('{_day_glob()}', union_by_name=true)
        """)
        missing_schema = con.execute(
            "SELECT count(DISTINCT d) FROM d WHERE prev_close IS NULL").fetchall()[0][0]
        first_session, last_session, sessions = con.execute(
            "SELECT min(d), max(d), count(DISTINCT d) FROM d").fetchall()[0]

        calendar = con.sql("SELECT DISTINCT d AS trade_date FROM d ORDER BY 1").to_arrow_table()

        con.execute(f"""
            CREATE TEMP TABLE ev AS
            WITH s AS (
                SELECT inst, d, prev_close,
                       lag(close) OVER (PARTITION BY inst ORDER BY d) AS prior_close
                FROM d
            )
            SELECT inst, d AS ex_date, prior_close, prev_close, prior_close / prev_close AS ratio
            FROM s
            WHERE prior_close > 0 AND prev_close > 0 AND abs(prior_close - prev_close) > {PRICE_EPS}
        """)
        anomalies = con.execute(
            f"SELECT count(*) FROM ev WHERE ratio < {RATIO_MIN} OR ratio > {RATIO_MAX}").fetchall()[0][0]
        adj_events = con.sql(f"""
            SELECT inst AS instrument_id, ex_date, prior_close, prev_close, ratio,
                   exp(sum(ln(ratio)) OVER (PARTITION BY inst ORDER BY ex_date
                       ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)) AS hfq_factor
            FROM ev WHERE ratio BETWEEN {RATIO_MIN} AND {RATIO_MAX}
            ORDER BY 1, 2
        """).to_arrow_table()

        con.execute(f"""
            CREATE TEMP TABLE m AS
            SELECT inst, min(d) AS first_date, max(d) AS last_date,
                   arg_min(name, d) AS first_name, arg_max(name, d) AS last_name,
                   count(*) AS sessions, count(*) FILTER (WHERE open <= 0) AS suspended_sessions
            FROM d GROUP BY inst
        """)
        instruments = con.sql(f"""
            WITH succ AS (
                SELECT o.inst, min(n.inst) AS successor
                FROM m o JOIN m n
                  ON o.inst LIKE 'CN:BJ:%' AND n.inst LIKE 'CN:BJ:920%' AND o.inst <> n.inst
                 AND o.last_name = n.first_name
                 AND n.first_date > o.last_date
                 AND n.first_date <= o.last_date + INTERVAL 15 DAY
                WHERE o.last_date < DATE '{last_session}'
                GROUP BY o.inst
                HAVING count(*) = 1
            ), pred_all AS (
                SELECT successor AS inst, min(inst) AS predecessor, count(*) AS n FROM succ GROUP BY 1
            ), pred AS (SELECT inst, predecessor FROM pred_all WHERE n = 1),
            succ1 AS (SELECT s.inst, s.successor FROM succ s JOIN pred p ON p.inst = s.successor),
            bulk AS (
                -- More first appearances than any real IPO day means the package widened coverage.
                SELECT split_part(inst, ':', 2) AS ex, first_date FROM m
                GROUP BY 1, 2 HAVING count(*) > {BULK_FIRST_SEEN}
            )
            SELECT m.inst AS instrument_id, m.first_date, m.last_date, m.last_name,
                   m.sessions, m.suspended_sessions,
                   CASE WHEN m.first_date > DATE '{first_session}' AND pred.predecessor IS NULL
                         AND bulk.ex IS NULL THEN m.first_date END AS ipo_date,
                   m.first_date = DATE '{first_session}' AS listed_before_window,
                   bulk.ex IS NOT NULL AS first_seen_in_bulk,
                   m.last_date < DATE '{last_session}' AND succ1.successor IS NULL AS delisted,
                   succ1.successor AS code_successor,
                   pred.predecessor AS code_predecessor
            FROM m
            LEFT JOIN succ1 USING (inst)
            LEFT JOIN pred USING (inst)
            LEFT JOIN bulk ON bulk.ex = split_part(m.inst, ':', 2) AND bulk.first_date = m.first_date
                          AND m.first_date > DATE '{first_session}'
            ORDER BY 1
        """).to_arrow_table()

        status_intervals = con.sql("""
            WITH x AS (
                SELECT inst, d,
                       CASE WHEN name LIKE '%退%' THEN 'delisting'
                            WHEN upper(name) LIKE '%ST%' THEN 'st' END AS kind
                FROM d WHERE name IS NOT NULL
            ), y AS (
                SELECT *, row_number() OVER (PARTITION BY inst ORDER BY d)
                        - row_number() OVER (PARTITION BY inst, kind ORDER BY d) AS grp
                FROM x
            )
            SELECT inst AS instrument_id, kind, min(d) AS start_date, max(d) AS end_date, count(*) AS sessions
            FROM y WHERE kind IS NOT NULL
            GROUP BY inst, kind, grp ORDER BY 1, 3
        """).to_arrow_table()
    finally:
        con.close()

    import pyarrow as pa
    import pyarrow.parquet as pq

    tables = dict(calendar=calendar, adj_events=adj_events, instruments=instruments,
                  status_intervals=status_intervals)
    for name, table in tables.items():
        buf = pa.BufferOutputStream()
        pq.write_table(table, buf)
        pit_lake._atomic_write_bytes(out_dir / f"{name}.parquet", buf.getvalue().to_pybytes())

    inst_rows = instruments.to_pylist()
    manifest = dict(
        source=SOURCE,
        restrictions=RESTRICTIONS,
        built_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        first_session=str(first_session),
        last_session=str(last_session),
        sessions=int(sessions),
        sessions_missing_prev_close=int(missing_schema),
        hfq_base="1.0 on each instrument's first session in the lake window",
        rows={name: table.num_rows for name, table in tables.items()},
        adj_event_instruments=len(set(adj_events.column("instrument_id").to_pylist())),
        adj_ratio_anomalies_dropped=int(anomalies),
        ipo_in_window=sum(1 for r in inst_rows if r["ipo_date"]),
        first_seen_in_bulk=sum(1 for r in inst_rows if r["first_seen_in_bulk"]),
        delisted_in_window=sum(1 for r in inst_rows if r["delisted"]),
        code_migrations=sum(1 for r in inst_rows if r["code_successor"]),
    )
    pit_lake._atomic_write_bytes(out_dir / "manifest.json",
                                 json.dumps(manifest, ensure_ascii=False, indent=1).encode("utf-8"))
    _events_cache.clear()
    return manifest


def load_manifest() -> dict | None:
    path = reference_dir() / "manifest.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None


def load_calendar() -> list[str]:
    import pyarrow.parquet as pq

    path = reference_dir() / "calendar.parquet"
    if not path.exists():
        return []
    return [str(d)[:10] for d in pq.read_table(path).column("trade_date").to_pylist()]


def _events_by_instrument() -> dict[str, list[tuple[str, float]]]:
    import pyarrow.parquet as pq

    path = reference_dir() / "adj_events.parquet"
    if not path.exists():
        return {}
    mtime = path.stat().st_mtime
    hit = _events_cache.get(str(path))
    if hit and hit[0] == mtime:
        return hit[1]
    table = pq.read_table(path, columns=["instrument_id", "ex_date", "hfq_factor"])
    out: dict[str, list[tuple[str, float]]] = {}
    for inst, day, factor in zip(*(table.column(c).to_pylist() for c in table.column_names)):
        out.setdefault(inst, []).append((str(day)[:10], float(factor)))
    _events_cache[str(path)] = (mtime, out)
    return out


def hfq_factor(instrument: str, as_of: str | date) -> float:
    """Cumulative backward-adjust factor in effect on `as_of` (1.0 before the first event)."""
    events = _events_by_instrument().get(instrument) or []
    day = as_of.isoformat() if isinstance(as_of, date) else str(as_of)[:10]
    idx = bisect.bisect_right([e[0] for e in events], day)
    return events[idx - 1][1] if idx else 1.0


def adjust_rows(instrument: str, rows: list[dict], basis: str = "hfq",
                fields=("open", "high", "low", "close")) -> list[dict]:
    """Return copies of raw daily rows with prices adjusted to `hfq` or `qfq` (latest = raw)."""
    if basis not in ("hfq", "qfq"):
        raise ValueError("INVALID_ADJUST")
    events = _events_by_instrument().get(instrument) or []
    days = [e[0] for e in events]
    latest = events[-1][1] if events else 1.0
    out = []
    for row in rows:
        idx = bisect.bisect_right(days, str(row["date"])[:10])
        factor = events[idx - 1][1] if idx else 1.0
        if basis == "qfq":
            factor /= latest
        item = dict(row)
        for f in fields:
            if item.get(f) is not None:
                item[f] = round(float(item[f]) * factor, 6)
        item["adj_factor"] = factor
        out.append(item)
    return out


_master_cache: dict[str, tuple[float, dict[str, dict]]] = {}


def lifecycle_map() -> dict[str, dict]:
    """Security-master lifecycle per instrument (listing, delisting and BJ code migrations)."""
    import pyarrow.parquet as pq

    path = reference_dir() / "instruments.parquet"
    if not path.exists():
        return {}
    mtime = path.stat().st_mtime
    hit = _master_cache.get(str(path))
    if hit and hit[0] == mtime:
        return hit[1]
    out: dict[str, dict] = {}
    for r in pq.read_table(path).to_pylist():
        successor = r.get("code_successor")
        status = "migrated" if successor else ("delisted" if r.get("delisted") else "listed")
        out[str(r["instrument_id"])] = dict(
            status=status,
            successor=successor,
            predecessor=r.get("code_predecessor"),
            first_date=str(r["first_date"])[:10] if r.get("first_date") else None,
            last_date=str(r["last_date"])[:10] if r.get("last_date") else None,
            ipo_date=str(r["ipo_date"])[:10] if r.get("ipo_date") else None,
        )
    _master_cache[str(path)] = (mtime, out)
    return out


if __name__ == "__main__":
    import sys

    if sys.argv[1:] != ["build"]:
        raise SystemExit("usage: python pit_lake_reference.py build")
    print(json.dumps(build(), ensure_ascii=False))

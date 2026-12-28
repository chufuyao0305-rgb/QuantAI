"""Point-in-time (PIT) quarterly financial statements data lake.

Storage layout:
    <pit_lake_root>/fundamentals/_q_<YYYY>Q<1..4>.parquet

Design guarantees:
- Strict anti-lookahead: every record MUST carry a valid disclosure date
  (`disclosed_at` / `pubDate`, YYYY-MM-DD). Queries strictly enforce
  `disclosed_at <= as_of`, deduplicating restatements by keeping the latest
  disclosure per `(instrument_id, report_period)` as of `as_of`.
- Source-agnostic schema: supports any public or commercial financial feed
  (tagged via `source`, e.g. `baostock_public`, `tushare_pro`) without
  changing downstream screening, DSL backtest, or AI research consumers.
- Baostock debt ratio guard: prefers exact accounting identity
  `debt_to_assets = 1 - 1 / assetToEquity` when `assetToEquity >= 1.0`,
  avoiding upstream percent/decimal inconsistency on `liabilityToAsset`.
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from datetime import date
import math
import os
from pathlib import Path
from typing import Iterable
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq

import pit_lake

try:
    import duckdb
except ImportError:  # pragma: no cover
    duckdb = None


FUNDAMENTAL_COLUMNS = (
    "instrument_id",
    "report_period",
    "disclosed_at",
    "source",
    "roe",
    "np_margin",
    "gp_margin",
    "net_profit",
    "eps_ttm",
    "revenue",
    "net_profit_yoy",
    "revenue_yoy",
    "equity_yoy",
    "debt_to_assets",
    "current_ratio",
    "cfo_to_np",
    "cfo_to_or",
)


def fundamentals_dir() -> Path:
    return pit_lake.lake_root() / "fundamentals"


def quarter_path(year: int, quarter: int) -> Path:
    return fundamentals_dir() / f"_q_{int(year)}Q{int(quarter)}.parquet"


def _num(val) -> float | None:
    if val in (None, "", "None", "nan", "NaN"):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _iso_day(val) -> str | None:
    if not val:
        return None
    s = str(val).strip()[:10]
    if len(s) != 10 or s[4] != "-" or s[7] != "-":
        return None
    try:
        date.fromisoformat(s)
    except ValueError:
        return None
    return s


def _compute_debt_to_assets(asset_to_equity: float | None, raw_lta: float | None) -> float | None:
    """Compute reliable debt-to-assets ratio in [0, 2.5]."""
    if asset_to_equity is not None and asset_to_equity >= 1.0:
        derived = 1.0 - 1.0 / asset_to_equity
        if 0.0 <= derived <= 1.0:
            return round(derived, 6)
    if raw_lta is not None and 0.0 <= raw_lta <= 2.5:
        return round(raw_lta, 6)
    return None


def _canonical_inst(code: str) -> str | None:
    s = str(code or "").strip()
    if s.startswith("CN:") and len(s) == 12:
        return s
    low = s.lower()
    if len(low) == 9 and low[:3] in ("sh.", "sz.", "bj.") and low[3:].isdigit():
        return f"CN:{low[:2].upper()}:{low[3:]}"
    if len(s) == 9 and s[6] == "." and s[:6].isdigit() and s[7:].upper() in ("SH", "SZ", "BJ"):
        return f"CN:{s[7:].upper()}:{s[:6]}"
    if len(s) == 8 and s[:2].upper() in ("SH", "SZ", "BJ") and s[2:].isdigit():
        return f"CN:{s[:2].upper()}:{s[2:]}"
    return None


def _to_bs_code(instrument_id: str) -> str | None:
    canon = _canonical_inst(instrument_id)
    if not canon:
        return None
    _, ex, code = canon.split(":")
    if ex not in ("SH", "SZ"):
        return None
    return f"{ex.lower()}.{code}"


def save_quarter_rows(year: int, quarter: int, rows: list[dict], *, merge: bool = True) -> int:
    """Persist quarterly PIT fundamental records atomically, deduplicating by (instrument_id, report_period, disclosed_at)."""
    cleaned: dict[tuple[str, str, str], dict] = {}
    target = quarter_path(year, quarter)
    if merge and target.exists():
        try:
            for existing in pq.read_table(target).to_pylist():
                inst = _canonical_inst(existing.get("instrument_id", ""))
                rp = _iso_day(existing.get("report_period"))
                da = _iso_day(existing.get("disclosed_at"))
                if inst and rp and da:
                    cleaned[(inst, rp, da)] = {col: existing.get(col) for col in FUNDAMENTAL_COLUMNS}
                    cleaned[(inst, rp, da)]["instrument_id"] = inst
                    cleaned[(inst, rp, da)]["report_period"] = rp
                    cleaned[(inst, rp, da)]["disclosed_at"] = da
        except Exception:
            pass

    for raw in rows:
        inst = _canonical_inst(raw.get("instrument_id", ""))
        rp = _iso_day(raw.get("report_period"))
        da = _iso_day(raw.get("disclosed_at"))
        if not (inst and rp and da):
            continue
        rec = dict(
            instrument_id=inst,
            report_period=rp,
            disclosed_at=da,
            source=str(raw.get("source") or "unknown"),
            roe=_num(raw.get("roe")),
            np_margin=_num(raw.get("np_margin")),
            gp_margin=_num(raw.get("gp_margin")),
            net_profit=_num(raw.get("net_profit")),
            eps_ttm=_num(raw.get("eps_ttm")),
            revenue=_num(raw.get("revenue")),
            net_profit_yoy=_num(raw.get("net_profit_yoy")),
            revenue_yoy=_num(raw.get("revenue_yoy")),
            equity_yoy=_num(raw.get("equity_yoy")),
            debt_to_assets=_num(raw.get("debt_to_assets")),
            current_ratio=_num(raw.get("current_ratio")),
            cfo_to_np=_num(raw.get("cfo_to_np")),
            cfo_to_or=_num(raw.get("cfo_to_or")),
        )
        cleaned[(inst, rp, da)] = rec

    if not cleaned:
        return 0
    ordered = [cleaned[k] for k in sorted(cleaned.keys())]
    schema = pa.schema([
        ("instrument_id", pa.string()),
        ("report_period", pa.string()),
        ("disclosed_at", pa.string()),
        ("source", pa.string()),
        ("roe", pa.float64()),
        ("np_margin", pa.float64()),
        ("gp_margin", pa.float64()),
        ("net_profit", pa.float64()),
        ("eps_ttm", pa.float64()),
        ("revenue", pa.float64()),
        ("net_profit_yoy", pa.float64()),
        ("revenue_yoy", pa.float64()),
        ("equity_yoy", pa.float64()),
        ("debt_to_assets", pa.float64()),
        ("current_ratio", pa.float64()),
        ("cfo_to_np", pa.float64()),
        ("cfo_to_or", pa.float64()),
    ])
    table = pa.Table.from_pylist(ordered, schema=schema)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(f".parquet.{os.getpid()}.{uuid4().hex[:8]}.tmp")
    pq.write_table(table, tmp, compression="snappy")
    os.replace(tmp, target)
    pit_lake.write_generation += 1
    return len(ordered)


def _quarter_files() -> list[Path]:
    fdir = fundamentals_dir()
    if not fdir.exists():
        return []
    return sorted(fdir.glob("_q_*.parquet"))


def read_latest_pit(as_of_iso: str, instruments: set[str] | None = None) -> dict[str, dict]:
    """Return latest PIT quarterly financial metrics per instrument strictly respecting `disclosed_at <= as_of_iso`."""
    files = _quarter_files()
    if not files:
        return {}
    as_of_clean = _iso_day(as_of_iso)
    if not as_of_clean:
        return {}

    if duckdb is not None:
        glob_p = str(fundamentals_dir() / "_q_*.parquet").replace("\\", "/")
        con = duckdb.connect()
        try:
            where_inst = ""
            if instruments:
                con.execute("CREATE TEMP TABLE sel(inst VARCHAR)")
                con.executemany("INSERT INTO sel VALUES (?)", [(s,) for s in sorted(instruments)])
                where_inst = "JOIN sel ON sel.inst = q.instrument_id"
            rows = con.execute(f"""
                WITH visible AS (
                    SELECT q.*
                    FROM read_parquet('{glob_p}', union_by_name=true) q
                    {where_inst}
                    WHERE q.disclosed_at IS NOT NULL AND q.disclosed_at <= '{as_of_clean}'
                ),
                dedup AS (
                    SELECT *,
                           row_number() OVER (
                               PARTITION BY instrument_id, report_period
                               ORDER BY disclosed_at DESC
                           ) AS rn_rp
                    FROM visible
                ),
                latest AS (
                    SELECT *,
                           row_number() OVER (
                               PARTITION BY instrument_id
                               ORDER BY report_period DESC, disclosed_at DESC
                           ) AS rn_inst
                    FROM dedup
                    WHERE rn_rp = 1
                )
                SELECT instrument_id, report_period, disclosed_at, source,
                       roe, np_margin, gp_margin, net_profit, eps_ttm, revenue,
                       net_profit_yoy, revenue_yoy, equity_yoy, debt_to_assets, current_ratio,
                       cfo_to_np, cfo_to_or
                FROM latest
                WHERE rn_inst = 1
            """).fetchall()
        finally:
            con.close()
        out: dict[str, dict] = {}
        for row in rows:
            rec = dict(zip(FUNDAMENTAL_COLUMNS, row))
            out[rec["instrument_id"]] = rec
        return out

    # Pure-Python fallback
    by_inst_rp: dict[tuple[str, str], dict] = {}
    for p in files:
        for r in pq.read_table(p).to_pylist():
            inst = str(r.get("instrument_id") or "")
            if instruments is not None and inst not in instruments:
                continue
            da = str(r.get("disclosed_at") or "")[:10]
            rp = str(r.get("report_period") or "")[:10]
            if not (inst and da and rp) or da > as_of_clean:
                continue
            prev = by_inst_rp.get((inst, rp))
            if prev is None or da > str(prev.get("disclosed_at") or "")[:10]:
                by_inst_rp[(inst, rp)] = r
    out_py: dict[str, dict] = {}
    for (inst, rp), r in by_inst_rp.items():
        prev = out_py.get(inst)
        if prev is None or (rp, str(r.get("disclosed_at") or "")) > (
            str(prev.get("report_period") or ""),
            str(prev.get("disclosed_at") or ""),
        ):
            out_py[inst] = r
    return out_py


def read_history_pit(instrument_id: str, as_of_iso: str, limit: int = 8) -> list[dict]:
    """Return strictly PIT (`disclosed_at <= as_of_iso`) quarterly disclosures for a single instrument."""
    canon = _canonical_inst(instrument_id)
    as_of_clean = _iso_day(as_of_iso)
    files = _quarter_files()
    if not (canon and as_of_clean and files):
        return []
    by_rp: dict[str, dict] = {}
    if duckdb is not None:
        glob_p = str(fundamentals_dir() / "_q_*.parquet").replace("\\", "/")
        con = duckdb.connect()
        try:
            rows = con.execute(f"""
                WITH dedup AS (
                    SELECT *,
                           row_number() OVER (
                               PARTITION BY report_period
                               ORDER BY disclosed_at DESC
                           ) AS rn
                    FROM read_parquet('{glob_p}', union_by_name=true)
                    WHERE instrument_id = ? AND disclosed_at IS NOT NULL AND disclosed_at <= ?
                )
                SELECT instrument_id, report_period, disclosed_at, source,
                       roe, np_margin, gp_margin, net_profit, eps_ttm, revenue,
                       net_profit_yoy, revenue_yoy, equity_yoy, debt_to_assets, current_ratio,
                       cfo_to_np, cfo_to_or
                FROM dedup WHERE rn = 1
                ORDER BY report_period DESC, disclosed_at DESC
                LIMIT ?
            """, [canon, as_of_clean, max(1, min(32, int(limit)))]).fetchall()
        finally:
            con.close()
        return [dict(zip(FUNDAMENTAL_COLUMNS, r)) for r in rows]

    for p in files:
        for r in pq.read_table(p).to_pylist():
            if r.get("instrument_id") != canon:
                continue
            da = str(r.get("disclosed_at") or "")[:10]
            rp = str(r.get("report_period") or "")[:10]
            if not (da and rp) or da > as_of_clean:
                continue
            prev = by_rp.get(rp)
            if prev is None or da > str(prev.get("disclosed_at") or "")[:10]:
                by_rp[rp] = r
    return sorted(by_rp.values(), key=lambda x: (x["report_period"], x["disclosed_at"]), reverse=True)[:limit]


def read_range_pit(end_iso: str, instruments: set[str]) -> list[dict]:
    """Load all quarterly PIT records with `disclosed_at <= end_iso` for backtest causal simulation."""
    files = _quarter_files()
    end_clean = _iso_day(end_iso)
    if not (files and end_clean and instruments):
        return []
    if duckdb is not None:
        glob_p = str(fundamentals_dir() / "_q_*.parquet").replace("\\", "/")
        con = duckdb.connect()
        try:
            con.execute("CREATE TEMP TABLE sel(inst VARCHAR)")
            con.executemany("INSERT INTO sel VALUES (?)", [(s,) for s in sorted(instruments)])
            rows = con.execute(f"""
                SELECT q.instrument_id, q.report_period, q.disclosed_at, q.source,
                       q.roe, q.np_margin, q.gp_margin, q.net_profit, q.eps_ttm, q.revenue,
                       q.net_profit_yoy, q.revenue_yoy, q.equity_yoy, q.debt_to_assets, q.current_ratio,
                       q.cfo_to_np, q.cfo_to_or
                FROM read_parquet('{glob_p}', union_by_name=true) q
                JOIN sel ON sel.inst = q.instrument_id
                WHERE q.disclosed_at IS NOT NULL AND q.disclosed_at <= '{end_clean}'
                ORDER BY q.instrument_id, q.disclosed_at, q.report_period
            """).fetchall()
        finally:
            con.close()
        return [dict(zip(FUNDAMENTAL_COLUMNS, r)) for r in rows]

    out = []
    for p in files:
        for r in pq.read_table(p).to_pylist():
            if r.get("instrument_id") in instruments and str(r.get("disclosed_at") or "")[:10] <= end_clean:
                out.append(r)
    out.sort(key=lambda x: (str(x.get("instrument_id")), str(x.get("disclosed_at")), str(x.get("report_period"))))
    return out


def status() -> dict:
    """Return coverage summary of the quarterly PIT fundamentals lake."""
    files = _quarter_files()
    if not files:
        return dict(
            available=False,
            quarter_files=0,
            total_rows=0,
            instruments=0,
            quarters=[],
            sources=[],
            min_report_period=None,
            max_report_period=None,
            min_disclosed_at=None,
            max_disclosed_at=None,
        )
    quarters = [p.stem.replace("_q_", "") for p in files]
    if duckdb is not None:
        glob_p = str(fundamentals_dir() / "_q_*.parquet").replace("\\", "/")
        con = duckdb.connect()
        try:
            agg = con.execute(f"""
                SELECT count(*), count(DISTINCT instrument_id),
                       min(report_period), max(report_period),
                       min(disclosed_at), max(disclosed_at)
                FROM read_parquet('{glob_p}', union_by_name=true)
            """).fetchone()
            srcs = [
                r[0] for r in con.execute(
                    f"SELECT DISTINCT source FROM read_parquet('{glob_p}', union_by_name=true) ORDER BY 1"
                ).fetchall()
                if r[0]
            ]
        finally:
            con.close()
        return dict(
            available=int(agg[0] or 0) > 0,
            quarter_files=len(files),
            total_rows=int(agg[0] or 0),
            instruments=int(agg[1] or 0),
            quarters=quarters,
            sources=srcs,
            min_report_period=agg[2],
            max_report_period=agg[3],
            min_disclosed_at=agg[4],
            max_disclosed_at=agg[5],
        )
    return dict(available=True, quarter_files=len(files), quarters=quarters)


def _fetch_bs_chunk(args: tuple[list[str], list[tuple[int, int]]]) -> list[tuple[int, int, dict]]:
    """Worker process: fetch quarterly profit/growth/balance/cashflow for a chunk of instruments via baostock."""
    import baostock as bs

    instruments, yq_list = args
    results: list[tuple[int, int, dict]] = []
    lg = bs.login()
    if lg.error_code != "0":
        return results

    def _one(rs) -> dict | None:
        if rs.error_code != "0":
            return None
        row = None
        while rs.next():
            row = dict(zip(rs.fields, rs.get_row_data()))
        return row

    try:
        for inst in instruments:
            bcode = _to_bs_code(inst)
            if not bcode:
                continue
            for year, quarter in yq_list:
                try:
                    p_row = _one(bs.query_profit_data(code=bcode, year=year, quarter=quarter))
                    if not p_row:
                        continue
                    pub = _iso_day(p_row.get("pubDate"))
                    stat = _iso_day(p_row.get("statDate"))
                    if not (pub and stat):
                        continue
                    g_row = _one(bs.query_growth_data(code=bcode, year=year, quarter=quarter)) or {}
                    b_row = _one(bs.query_balance_data(code=bcode, year=year, quarter=quarter)) or {}
                    c_row = _one(bs.query_cash_flow_data(code=bcode, year=year, quarter=quarter)) or {}

                    yoy_pni = _num(g_row.get("YOYPNI"))
                    yoy_ni = _num(g_row.get("YOYNI"))
                    rec = dict(
                        instrument_id=inst,
                        report_period=stat,
                        disclosed_at=pub,
                        source="baostock_public",
                        roe=_num(p_row.get("roeAvg")),
                        np_margin=_num(p_row.get("npMargin")),
                        gp_margin=_num(p_row.get("gpMargin")),
                        net_profit=_num(p_row.get("netProfit")),
                        eps_ttm=_num(p_row.get("epsTTM")),
                        revenue=_num(p_row.get("MBRevenue")),
                        net_profit_yoy=yoy_pni if yoy_pni is not None else yoy_ni,
                        equity_yoy=_num(g_row.get("YOYEquity")),
                        debt_to_assets=_compute_debt_to_assets(
                            _num(b_row.get("assetToEquity")),
                            _num(b_row.get("liabilityToAsset")),
                        ),
                        current_ratio=_num(b_row.get("currentRatio")),
                        cfo_to_np=_num(c_row.get("CFOToNP")),
                        cfo_to_or=_num(c_row.get("CFOToOR")),
                    )
                    results.append((year, quarter, rec))
                except Exception:
                    continue
    finally:
        try:
            bs.logout()
        except Exception:
            pass
    return results


def sync_quarters_baostock(
    instruments: Iterable[str],
    quarters: list[tuple[int, int]],
    *,
    workers: int = 4,
    skip_existing: bool = True,
) -> dict:
    """Sync quarterly PIT financial records from baostock_public (personal research use) into quarter partitions."""
    norm_insts = sorted({c for raw in instruments if (c := _canonical_inst(raw)) and _to_bs_code(c)})
    if not norm_insts or not quarters:
        return dict(synced_rows=0, quarters_written=0, skipped=0)

    # Determine already-present (instrument_id, year, quarter) pairs for resumable incremental sync
    existing_by_q: dict[tuple[int, int], set[str]] = {}
    if skip_existing:
        for y, q in quarters:
            p = quarter_path(y, q)
            if p.exists():
                try:
                    tbl = pq.read_table(p, columns=["instrument_id"])
                    existing_by_q[(y, q)] = set(tbl.column("instrument_id").to_pylist())
                except Exception:
                    existing_by_q[(y, q)] = set()

    # Group work per quarter to skip already cached instruments accurately
    by_quarter_rows: dict[tuple[int, int], list[dict]] = {yq: [] for yq in quarters}
    skipped = 0
    for y, q in quarters:
        have = existing_by_q.get((y, q), set())
        pending = [inst for inst in norm_insts if inst not in have]
        skipped += len(norm_insts) - len(pending)
        if not pending:
            continue
        w = max(1, min(int(workers or 1), len(pending), 6))
        if w == 1:
            fetched = _fetch_bs_chunk((pending, [(y, q)]))
        else:
            chunks = [pending[i::w] for i in range(w)]
            fetched = []
            with ProcessPoolExecutor(max_workers=w) as ex:
                for part in ex.map(_fetch_bs_chunk, [(ch, [(y, q)]) for ch in chunks if ch]):
                    fetched.extend(part)
        for fy, fq, rec in fetched:
            by_quarter_rows[(fy, fq)].append(rec)

    written_q = 0
    synced_rows = 0
    for (y, q), rows in by_quarter_rows.items():
        if rows:
            save_quarter_rows(y, q, rows, merge=True)
            written_q += 1
            synced_rows += len(rows)

    import pit_lake_engine
    pit_lake_engine.invalidate_cross_section_cache()
    return dict(
        source="baostock_public",
        requested_instruments=len(norm_insts),
        quarters=[f"{y}Q{q}" for y, q in quarters],
        synced_rows=synced_rows,
        quarters_written=written_q,
        skipped=skipped,
    )


_QUARTER_END = {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}
_EM_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"


def _em_exchange(code6: str, trade_market: str | None) -> str | None:
    if not (code6 and len(code6) == 6 and code6.isdigit()):
        return None
    tm = str(trade_market or "")
    if "上交所" in tm or code6.startswith(("60", "68")):
        return "SH"
    if "深交所" in tm or code6.startswith(("00", "30")):
        return "SZ"
    if "北交所" in tm or code6.startswith(("43", "83", "87", "92")):
        # Exclude NEEQ / non-listed OTC stocks if trade_market explicitly says non-BSE
        if tm and "北交所" not in tm and "京" not in tm:
            return None
        return "BJ"
    return None


def _em_fetch_all_pages(client, report_name: str, columns: str, flt: str, page_size: int = 500) -> list[dict]:
    import time
    out: list[dict] = []
    page = 1
    total_pages = 1
    while page <= total_pages:
        last_err = None
        data = None
        for attempt in range(3):
            try:
                resp = client.get(
                    _EM_URL,
                    params=dict(
                        reportName=report_name,
                        columns=columns,
                        filter=flt,
                        pageSize=str(page_size),
                        pageNumber=str(page),
                        sortColumns="SECURITY_CODE",
                        sortTypes="1",
                    ),
                )
                resp.raise_for_status()
                j = resp.json()
                data = j.get("result") or {}
                break
            except Exception as exc:
                last_err = exc
                time.sleep(0.8 * (2 ** attempt))
        if data is None:
            raise RuntimeError(f"eastmoney {report_name} page {page} failed: {last_err}")
        if page == 1:
            total_pages = int(data.get("pages") or 1)
        rows = data.get("data") or []
        out.extend(rows)
        if not rows:
            break
        page += 1
    return out


def sync_quarters_eastmoney(
    quarters: list[tuple[int, int]],
    *,
    force: bool = False,
) -> dict:
    """Full-market (SH/SZ/BJ) quarterly PIT financial sync from Eastmoney public datacenter API."""
    import httpx

    synced_rows = 0
    quarters_written = 0
    skipped: list[str] = []
    details: dict[str, int] = {}

    with httpx.Client(
        timeout=25,
        follow_redirects=False,
        headers={"User-Agent": "Mozilla/5.0 (QuantAI PIT Lake)"},
    ) as client:
        for year, quarter in quarters:
            q_label = f"{year}Q{quarter}"
            p = quarter_path(year, quarter)
            if p.exists() and p.stat().st_size > 0 and not force:
                skipped.append(q_label)
                continue
            rp = f"{year}-{_QUARTER_END[quarter]}"
            inc_rows = _em_fetch_all_pages(
                client,
                "RPT_LICO_FN_CPD",
                "SECURITY_CODE,TRADE_MARKET,REPORTDATE,NOTICE_DATE,BASIC_EPS,TOTAL_OPERATE_INCOME,YSTZ,PARENT_NETPROFIT,SJLTZ,WEIGHTAVG_ROE,XSMLL,MGJYXJJE",
                f"(REPORTDATE='{rp}')",
            )
            bal_rows = _em_fetch_all_pages(
                client,
                "RPT_DMSK_FN_BALANCE",
                "SECURITY_CODE,REPORT_DATE,NOTICE_DATE,TOTAL_ASSETS,TOTAL_LIABILITIES,DEBT_ASSET_RATIO,CURRENT_RATIO",
                f"(REPORT_DATE='{rp}')",
            )
            bal_by_code: dict[str, dict] = {}
            for b in bal_rows:
                c = str(b.get("SECURITY_CODE") or "").strip()
                if c:
                    bal_by_code[c] = b

            records: list[dict] = []
            for r in inc_rows:
                code6 = str(r.get("SECURITY_CODE") or "").strip()
                ex = _em_exchange(code6, r.get("TRADE_MARKET"))
                if not ex:
                    continue
                pub = _iso_day(r.get("NOTICE_DATE"))
                stat = _iso_day(r.get("REPORTDATE")) or rp
                if not pub:
                    continue
                inst = f"CN:{ex}:{code6}"
                bal = bal_by_code.get(code6) or {}

                roe_pct = _num(r.get("WEIGHTAVG_ROE"))
                gp_pct = _num(r.get("XSMLL"))
                ni_yoy_pct = _num(r.get("SJLTZ"))
                rev_yoy_pct = _num(r.get("YSTZ"))
                rev = _num(r.get("TOTAL_OPERATE_INCOME"))
                net_p = _num(r.get("PARENT_NETPROFIT"))
                eps = _num(r.get("BASIC_EPS"))
                cfps = _num(r.get("MGJYXJJE"))

                np_margin = round(net_p / rev, 6) if (net_p is not None and rev is not None and abs(rev) > 1e-6) else None
                # Avoid sign inversion on loss-making stocks where eps < 0 flips cfps/eps sign
                cfo_to_np = round(cfps / eps, 6) if (cfps is not None and eps is not None and eps > 1e-6) else None

                debt_pct = _num(bal.get("DEBT_ASSET_RATIO"))
                debt_ratio = round(debt_pct / 100.0, 6) if (debt_pct is not None and 0.0 <= debt_pct <= 250.0) else None
                if debt_ratio is None:
                    ta = _num(bal.get("TOTAL_ASSETS"))
                    tl = _num(bal.get("TOTAL_LIABILITIES"))
                    if ta is not None and tl is not None and ta > 0 and 0.0 <= tl / ta <= 2.5:
                        debt_ratio = round(tl / ta, 6)
                curr_pct = _num(bal.get("CURRENT_RATIO"))
                curr_ratio = round(curr_pct / 100.0, 6) if (curr_pct is not None and curr_pct >= 0.0) else None

                records.append(dict(
                    instrument_id=inst,
                    report_period=stat,
                    disclosed_at=pub,
                    source="eastmoney_public",
                    roe=round(roe_pct / 100.0, 6) if roe_pct is not None else None,
                    np_margin=np_margin,
                    gp_margin=round(gp_pct / 100.0, 6) if gp_pct is not None else None,
                    net_profit=net_p,
                    eps_ttm=eps,
                    revenue=rev,
                    net_profit_yoy=round(ni_yoy_pct / 100.0, 6) if ni_yoy_pct is not None else None,
                    revenue_yoy=round(rev_yoy_pct / 100.0, 6) if rev_yoy_pct is not None else None,
                    equity_yoy=None,
                    debt_to_assets=debt_ratio,
                    current_ratio=curr_ratio,
                    cfo_to_np=cfo_to_np,
                    cfo_to_or=None,
                ))

            if records:
                written = save_quarter_rows(year, quarter, records, merge=True)
                quarters_written += 1
                synced_rows += written
                details[q_label] = written

    import pit_lake_engine
    pit_lake_engine.invalidate_cross_section_cache()
    return dict(
        source="eastmoney_public",
        quarters_written=quarters_written,
        synced_rows=synced_rows,
        skipped=skipped,
        details=details,
    )


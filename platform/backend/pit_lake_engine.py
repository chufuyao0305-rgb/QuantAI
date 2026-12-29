"""Columnar analytical engine (DuckDB + Polars + PyArrow fallback) and incremental
full-market sync orchestrator for the local PIT Parquet data lake.

Capabilities:
- High-speed cross-sectional snapshot computation across all cached A-share instruments
  using DuckDB SQL / Polars vectorized window operations (with PyArrow fallback).
- Strict point-in-time (as_of) semantics: bars `date <= as_of`, valuations `date <= as_of`,
  fundamentals `disclosed_at <= as_of`, listing/delisting guard.
- Resumable incremental universe sync (`missing_ranges` per instrument, bounded batches,
  per-instrument fault isolation, worker lease renewal).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
import json
import math
import os
from pathlib import Path
import threading
import time
from typing import Callable

import pyarrow.parquet as pq

import pit_lake

_CS_CACHE_TTL = float(os.environ.get("QUANTAI_LAKE_CACHE_TTL_SEC", "3600"))
_cs_lock = threading.Lock()
_cs_cache: dict[tuple, tuple[float, dict]] = {}
_SIG_TTL = float(os.environ.get("QUANTAI_LAKE_SIG_TTL_SEC", "5"))
_sig_lock = threading.Lock()
_sig_cache: dict[str, tuple[float, int, tuple[int, int]]] = {}


def _select_partition_files(
    directory: Path,
    prefix: str,
    *,
    min_ymd: str | None = None,
    max_ymd: str | None = None,
    max_recent: int | None = None,
) -> list[str]:
    """Prune daily full-market partition Parquet files by filename date (`<prefix>YYYYMMDD.parquet`).

    Always preserves any non-partitioned per-instrument Parquet files in `directory` so unit
    fixtures and legacy single-stock files stay 100% intact.
    """
    expected_len = len(prefix) + 8 + len(".parquet")
    other_files: list[str] = []
    dated_files: list[tuple[str, str]] = []
    try:
        with os.scandir(directory) as it:
            for entry in it:
                name = entry.name
                if not name.endswith(".parquet"):
                    continue
                full = str(directory / name).replace("\\", "/")
                if name.startswith(prefix) and len(name) == expected_len:
                    ymd = name[len(prefix): len(prefix) + 8]
                    if ymd.isdigit():
                        if min_ymd is not None and ymd < min_ymd:
                            continue
                        if max_ymd is not None and ymd > max_ymd:
                            continue
                        dated_files.append((ymd, full))
                        continue
                other_files.append(full)
    except OSError:
        return []
    dated_files.sort(key=lambda item: item[0])
    if max_recent is not None and len(dated_files) > max_recent:
        dated_files = dated_files[-max_recent:]
    return other_files + [path for _, path in dated_files]


def _duckdb_parquet_source(directory: Path, files: list[str]) -> str:
    """Format a DuckDB `read_parquet(...)` first-argument SQL literal."""
    if not files:
        glob_path = str(directory / "*.parquet").replace("\\", "/").replace("'", "''")
        return f"'{glob_path}'"
    quoted = ",".join("'" + p.replace("'", "''") + "'" for p in files)
    return f"[{quoted}]"


def _bars_signature(bars_dir: Path) -> tuple[int, int]:
    """O(files) signature (count, max_mtime_ns) so cross-process writes auto-invalidate.

    Memoized for a short TTL: scanning thousands of files per request under thread
    concurrency causes GIL convoys that dwarf the cached cross-section itself.
    """
    if _SIG_TTL <= 0:
        return _scan_bars_signature(bars_dir)
    key = str(bars_dir)
    with _sig_lock:
        gen = pit_lake.write_generation
        hit = _sig_cache.get(key)
        if hit is not None and hit[1] == gen and time.monotonic() - hit[0] < _SIG_TTL:
            return hit[2]
        sig = _scan_bars_signature(bars_dir)
        _sig_cache[key] = (time.monotonic(), gen, sig)
        return sig


def _scan_bars_signature(bars_dir: Path) -> tuple[int, int]:
    try:
        cnt = 0
        max_mt = 0
        with os.scandir(bars_dir) as it:
            for entry in it:
                if entry.name.endswith(".parquet"):
                    cnt += 1
                    mt = entry.stat().st_mtime_ns
                    if mt > max_mt:
                        max_mt = mt
        return (cnt, max_mt)
    except OSError:
        return (0, 0)


def _lake_signature(root: Path) -> tuple[tuple[int, int], tuple[int, int], tuple[int, int]]:
    """Combined (bars, valuations, fundamentals) signature so updates auto-invalidate caches."""
    return (
        _bars_signature(root / "bars"),
        _bars_signature(root / "valuations"),
        _bars_signature(root / "fundamentals"),
    )


def _latest_tdx_day(bars_dir: Path) -> date | None:
    """Return latest trading date present among full-market `_tdx_day_YYYYMMDD.parquet` partitions."""
    best: date | None = None
    try:
        with os.scandir(bars_dir) as it:
            for entry in it:
                name = entry.name
                if name.startswith("_tdx_day_") and name.endswith(".parquet") and len(name) == 25:
                    ymd = name[9:17]
                    if ymd.isdigit():
                        try:
                            d = date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8]))
                        except ValueError:
                            continue
                        if best is None or d > best:
                            best = d
    except OSError:
        return None
    return best


def save_snapshot_valuations(snap: list[dict], trade_date: str | date, *, overwrite: bool = True) -> int:
    """Persist full-market Tencent snapshot PE/PB into a PIT daily valuation partition."""
    if not snap:
        return 0
    iso = trade_date.isoformat() if isinstance(trade_date, date) else str(trade_date)[:10]
    ymd = iso.replace("-", "")
    if len(ymd) != 8 or not ymd.isdigit():
        return 0
    val_dir = pit_lake.lake_root() / "valuations"
    target = val_dir / f"_snapshot_val_{ymd}.parquet"
    if not overwrite and target.exists() and target.stat().st_size > 0:
        return 0
    rows: list[dict] = []
    for item in snap:
        inst = str(item.get("instrument_id") or "")
        if not inst:
            continue
        pe = _clean_num(item.get("pe_ttm"))
        pb = _clean_num(item.get("pb") if item.get("pb") is not None else item.get("pb_mrq"))
        if pe is None and pb is None:
            continue
        name = str(item.get("name") or "")
        rows.append(dict(
            instrument_id=inst,
            date=iso,
            close=_clean_num(item.get("price") if item.get("price") is not None else item.get("close")),
            pe_ttm=pe,
            pb_mrq=pb,
            is_st=("ST" in name.upper()),
            tradestatus="0" if item.get("suspended") else "1",
            source="tencent_snapshot",
        ))
    if not rows:
        return 0
    val_dir.mkdir(parents=True, exist_ok=True)
    pit_lake._write_parquet(target, rows)
    invalidate_cross_section_cache()
    return len(rows)


def invalidate_cross_section_cache() -> None:
    """Clear in-process TTL cache for lake cross-section queries and overview."""
    with _cs_lock:
        _cs_cache.clear()
    with _sig_lock:
        _sig_cache.clear()
    try:
        import market_overview

        market_overview.invalidate_overview_cache()
    except Exception:
        pass

try:
    import duckdb  # type: ignore
except ImportError:  # pragma: no cover
    duckdb = None

try:
    import polars as pl  # type: ignore
except ImportError:  # pragma: no cover
    pl = None


def engine_capabilities() -> dict:
    return dict(
        duckdb=getattr(duckdb, "__version__", None) if duckdb is not None else None,
        polars=getattr(pl, "__version__", None) if pl is not None else None,
        primary="duckdb+polars" if (duckdb is not None and pl is not None) else (
            "duckdb" if duckdb is not None else ("polars" if pl is not None else "pyarrow")
        ),
    )


def _exchange_of(instrument: str) -> str:
    parts = str(instrument).split(":")
    if len(parts) == 3 and parts[0] == "CN":
        return parts[1]
    if str(instrument).upper().endswith(".SH"):
        return "SH"
    if str(instrument).upper().endswith(".SZ"):
        return "SZ"
    if str(instrument).upper().endswith(".BJ"):
        return "BJ"
    return "UNKNOWN"


def _load_meta_map(root: Path) -> dict[str, dict]:
    meta_dir = root / "meta"
    out: dict[str, dict] = {}
    if not meta_dir.exists():
        return out
    bulk = meta_dir / "_market_meta.json"
    if bulk.exists():
        try:
            data = json.loads(bulk.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for k, v in data.items():
                    if isinstance(v, dict):
                        out[str(k)] = dict(v)
        except (ValueError, OSError):
            pass
    for path in meta_dir.glob("*.json"):
        if path.name == "_market_meta.json":
            continue
        try:
            m = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        inst = m.get("instrument")
        if inst:
            base = out.get(str(inst), {})
            base.update(m)
            out[str(inst)] = base
    return out


def _load_adj_events_polars(root: Path):
    """Load hfq adjustment events as a sorted Polars DataFrame `(instrument_id, date, hfq_factor)` if available."""
    if pl is None:
        return None
    adj_path = root / "reference" / "adj_events.parquet"
    if not adj_path.exists():
        return None
    try:
        ev = pl.read_parquet(adj_path, columns=["instrument_id", "ex_date", "hfq_factor"])
        if ev.height == 0:
            return None
        return (
            ev.with_columns(
                pl.col("instrument_id").cast(pl.Utf8),
                pl.col("ex_date").cast(pl.Utf8).str.slice(0, 10).alias("date"),
                pl.col("hfq_factor").cast(pl.Float64),
            )
            .select(["instrument_id", "date", "hfq_factor"])
            .sort(["instrument_id", "date"])
        )
    except Exception:
        return None


def _effective_trade_date(root: Path, as_of_iso: str) -> str:
    """Snap `as_of_iso` to the latest trading session `<= as_of_iso` when reference calendar exists."""
    cal_path = root / "reference" / "calendar.parquet"
    if not cal_path.exists():
        return as_of_iso
    try:
        import bisect
        import pit_lake_reference
        cal = pit_lake_reference.load_calendar()
        if not cal:
            return as_of_iso
        idx = bisect.bisect_right(cal, as_of_iso)
        return cal[idx - 1] if idx > 0 else as_of_iso
    except Exception:
        return as_of_iso


def _compute_metrics_polars(
    bars_df,
    as_of_iso: str,
    meta_map: dict[str, dict],
    val_map: dict[str, dict],
    fund_map: dict[str, dict],
    industry_lookup: Callable[[str, str], str | None] | None = None,
    *,
    adj_events_df=None,
    effective_trade_iso: str | None = None,
) -> list[dict]:
    """Vectorized cross-sectional factor computation using Polars (with hfq-adjusted returns/technicals)."""
    assert pl is not None
    if bars_df.height == 0:
        return []

    cols_to_cast = [
        pl.col("date").cast(pl.Utf8).str.slice(0, 10).alias("date"),
        pl.col("instrument_id").cast(pl.Utf8),
        pl.col("open").cast(pl.Float64),
        pl.col("high").cast(pl.Float64),
        pl.col("low").cast(pl.Float64),
        pl.col("close").cast(pl.Float64),
        pl.col("volume").cast(pl.Float64),
    ]
    if "amount" in bars_df.columns:
        cols_to_cast.append(pl.col("amount").cast(pl.Float64))
    has_prio = "_source_prio" in bars_df.columns
    if has_prio:
        cols_to_cast.append(pl.col("_source_prio").cast(pl.Int32))
    df = (
        bars_df.with_columns(*cols_to_cast)
        # TDX day packages carry suspended symbols as open/high/low=0 with the prior close.
        .filter(
            (pl.col("date") <= as_of_iso)
            & (pl.col("close") > 0)
            & (pl.col("open").is_null() | (pl.col("open") > 0))
        )
    )
    if df.height == 0:
        return []
    # Deterministic deduplication: TDX official daily partitions (_source_prio=2) win over per-stock files (1).
    if has_prio:
        df = df.sort(["instrument_id", "date", "_source_prio"]).unique(
            subset=["instrument_id", "date"], keep="last"
        ).sort(["instrument_id", "date"])
    else:
        df = df.unique(subset=["instrument_id", "date"], keep="last").sort(["instrument_id", "date"])

    # Apply point-in-time backward-adjust (hfq) factor for causal return / MA / RSI / volatility calculation
    # so ex-dividend/split days do not inject artificial return crashes. Raw `close` is preserved for display.
    if adj_events_df is not None and adj_events_df.height > 0:
        df = df.join_asof(
            adj_events_df,
            on="date",
            by="instrument_id",
            strategy="backward",
        ).with_columns(
            (pl.col("close") * pl.col("hfq_factor").fill_null(1.0)).alias("_adj_close")
        )
    else:
        df = df.with_columns(pl.col("close").alias("_adj_close"))

    # Compute rolling technical indicators per instrument strictly causally on adjusted close.
    df = df.with_columns(
        (pl.col("_adj_close") / pl.col("_adj_close").shift(1).over("instrument_id") - 1.0).alias("return_1"),
        (pl.col("_adj_close") / pl.col("_adj_close").shift(5).over("instrument_id") - 1.0).alias("return_5"),
        (pl.col("_adj_close") / pl.col("_adj_close").shift(20).over("instrument_id") - 1.0).alias("return_20"),
        pl.col("_adj_close").rolling_mean(window_size=5).over("instrument_id").alias("ma_5"),
        pl.col("_adj_close").rolling_mean(window_size=20).over("instrument_id").alias("ma_20"),
        pl.col("volume").rolling_mean(window_size=5).over("instrument_id").alias("vol_ma_5"),
        (pl.col("_adj_close") - pl.col("_adj_close").shift(1).over("instrument_id")).alias("_diff"),
    ).with_columns(
        pl.col("return_1").rolling_std(window_size=5).over("instrument_id").alias("volatility_5"),
        (pl.col("volume") / pl.col("vol_ma_5")).alias("volume_ratio_5"),
        (pl.col("ma_5") / pl.col("ma_20") - 1.0).alias("ma_ratio_5_20"),
        pl.when(pl.col("_diff") > 0).then(pl.col("_diff")).otherwise(0.0).alias("_gain"),
        pl.when(pl.col("_diff") < 0).then(-pl.col("_diff")).otherwise(0.0).alias("_loss"),
    ).with_columns(
        pl.col("_gain").rolling_mean(window_size=14).over("instrument_id").alias("_avg_gain"),
        pl.col("_loss").rolling_mean(window_size=14).over("instrument_id").alias("_avg_loss"),
    ).with_columns(
        pl.when(pl.col("_avg_loss") > 1e-12)
        .then(100.0 - 100.0 / (1.0 + pl.col("_avg_gain") / pl.col("_avg_loss")))
        .when(pl.col("_avg_gain") > 0)
        .then(100.0)
        .otherwise(None)
        .alias("rsi_14"),
    )

    # Latest row per instrument up to as_of_iso.
    latest = df.group_by("instrument_id", maintain_order=True).last()
    rows = latest.to_dicts()
    return _attach_metadata(
        rows, as_of_iso, meta_map, val_map, fund_map, industry_lookup,
        effective_trade_iso=effective_trade_iso or as_of_iso,
    )


def _compute_metrics_python(
    raw_rows: list[dict],
    as_of_iso: str,
    meta_map: dict[str, dict],
    val_map: dict[str, dict],
    fund_map: dict[str, dict],
    industry_lookup: Callable[[str, str], str | None] | None = None,
) -> list[dict]:
    """Pure-Python fallback when DuckDB/Polars are unavailable."""
    by_inst: dict[str, list[dict]] = defaultdict(list)
    for r in raw_rows:
        d = str(r.get("date") or "")[:10]
        if not d or d > as_of_iso:
            continue
        close = r.get("close")
        if close is None or float(close) <= 0:
            continue
        if r.get("open") is not None and float(r["open"]) <= 0:
            continue
        by_inst[str(r["instrument_id"])].append(dict(
            instrument_id=str(r["instrument_id"]),
            date=d,
            open=float(r.get("open", close)),
            high=float(r.get("high", close)),
            low=float(r.get("low", close)),
            close=float(close),
            volume=float(r.get("volume", 0.0) or 0.0),
            amount=float(r["amount"]) if r.get("amount") is not None else None,
            day_name=r.get("name"),
        ))

    latest_rows: list[dict] = []
    for inst, series in sorted(by_inst.items()):
        series.sort(key=lambda x: x["date"])
        n = len(series)
        last = series[-1]
        closes = [x["close"] for x in series]
        vols = [x["volume"] for x in series]
        ret1 = (closes[-1] / closes[-2] - 1.0) if n >= 2 else None
        ret5 = (closes[-1] / closes[-6] - 1.0) if n >= 6 else None
        ret20 = (closes[-1] / closes[-21] - 1.0) if n >= 21 else None
        ma5 = sum(closes[-5:]) / 5.0 if n >= 5 else None
        ma20 = sum(closes[-20:]) / 20.0 if n >= 20 else None
        ma_ratio = (ma5 / ma20 - 1.0) if (ma5 is not None and ma20 and ma20 > 0) else None
        vol_ma5 = sum(vols[-5:]) / 5.0 if n >= 5 else None
        vol_ratio = (vols[-1] / vol_ma5) if (vol_ma5 and vol_ma5 > 0) else None

        vol5 = None
        if n >= 6:
            r5 = [closes[i] / closes[i - 1] - 1.0 for i in range(n - 5, n)]
            m = sum(r5) / len(r5)
            vol5 = math.sqrt(sum((x - m) ** 2 for x in r5) / (len(r5) - 1))

        rsi14 = None
        if n >= 15:
            diffs = [closes[i] - closes[i - 1] for i in range(n - 14, n)]
            avg_g = sum(max(d, 0.0) for d in diffs) / 14.0
            avg_l = sum(max(-d, 0.0) for d in diffs) / 14.0
            rsi14 = (100.0 - 100.0 / (1.0 + avg_g / avg_l)) if avg_l > 1e-12 else (100.0 if avg_g > 0 else None)

        latest_rows.append(dict(
            instrument_id=inst,
            date=last["date"],
            open=last["open"],
            high=last["high"],
            low=last["low"],
            close=last["close"],
            volume=last["volume"],
            amount=last.get("amount"),
            day_name=last.get("day_name"),
            return_1=ret1,
            return_5=ret5,
            return_20=ret20,
            ma_5=ma5,
            ma_20=ma20,
            ma_ratio_5_20=ma_ratio,
            volatility_5=vol5,
            volume_ratio_5=vol_ratio,
            rsi_14=rsi14,
        ))

    return _attach_metadata(latest_rows, as_of_iso, meta_map, val_map, fund_map, industry_lookup)


def _clean_num(val) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return round(f, 6) if math.isfinite(f) else None


def _attach_metadata(
    latest_rows: list[dict],
    as_of_iso: str,
    meta_map: dict[str, dict],
    val_map: dict[str, dict],
    fund_map: dict[str, dict],
    industry_lookup: Callable[[str, str], str | None] | None,
    *,
    effective_trade_iso: str | None = None,
) -> list[dict]:
    trade_anchor = effective_trade_iso or as_of_iso
    out: list[dict] = []
    for row in latest_rows:
        inst = str(row["instrument_id"])
        meta = meta_map.get(inst, {})
        listing = meta.get("listing_date")
        delisting = meta.get("delisting_date")
        if listing and str(listing)[:10] > as_of_iso:
            continue
        if delisting and str(delisting)[:10] <= as_of_iso:
            continue

        val = val_map.get(inst, {})
        fund = fund_map.get(inst, {})
        day_name = row.get("day_name")
        is_st = bool(val.get("is_st")) or ("ST" in str(day_name or meta.get("name") or "").upper())
        # Suspended if latest bar date lags behind the effective trading session or explicit tradestatus == 0.
        tradestatus = val.get("tradestatus")
        suspended = (str(tradestatus) == "0") or (str(row["date"])[:10] < trade_anchor)
        amount = row.get("amount")
        if amount is None and row.get("close") and row.get("volume"):
            amount = float(row["close"]) * float(row["volume"])

        industry = meta.get("industry")
        if (not industry or str(industry).strip().upper() == "UNKNOWN") and industry_lookup is not None:
            try:
                industry = industry_lookup(inst, as_of_iso)
            except Exception:
                industry = None

        out.append(dict(
            instrument_id=inst,
            name=meta.get("name") or "",
            exchange=_exchange_of(inst),
            industry=industry or "UNKNOWN",
            trade_date=str(row["date"])[:10],
            close=_clean_num(row.get("close")),
            open=_clean_num(row.get("open")),
            high=_clean_num(row.get("high")),
            low=_clean_num(row.get("low")),
            volume=_clean_num(row.get("volume")),
            turnover=_clean_num(amount),
            return_1=_clean_num(row.get("return_1")),
            return_5=_clean_num(row.get("return_5")),
            return_20=_clean_num(row.get("return_20")),
            ma_5=_clean_num(row.get("ma_5")),
            ma_20=_clean_num(row.get("ma_20")),
            ma_ratio_5_20=_clean_num(row.get("ma_ratio_5_20")),
            volatility_5=_clean_num(row.get("volatility_5")),
            volume_ratio_5=_clean_num(row.get("volume_ratio_5")),
            rsi_14=_clean_num(row.get("rsi_14")),
            pe_ttm=_clean_num(val.get("pe_ttm")),
            pb_mrq=_clean_num(val.get("pb_mrq")),
            ps_ttm=_clean_num(val.get("ps_ttm")),
            pcf_ncf_ttm=_clean_num(val.get("pcf_ncf_ttm")),
            roe=_clean_num(fund.get("roe")),
            np_margin=_clean_num(fund.get("np_margin")),
            gp_margin=_clean_num(fund.get("gp_margin")),
            net_profit_yoy=_clean_num(fund.get("net_profit_yoy")),
            debt_to_assets=_clean_num(fund.get("debt_to_assets")),
            cfo_to_np=_clean_num(fund.get("cfo_to_np")),
            fundamental_report_period=fund.get("report_period"),
            fundamental_disclosed_at=fund.get("disclosed_at"),
            is_st=is_st,
            suspended=suspended,
            listing_date=listing,
        ))
    out.sort(key=lambda r: r["instrument_id"])
    return out


def _read_latest_valuations_duckdb(val_dir: Path, as_of_iso: str, instruments: set[str] | None) -> dict[str, dict]:
    if not val_dir.exists() or not any(val_dir.glob("*.parquet")):
        return {}
    if duckdb is not None:
        as_of_ymd = as_of_iso.replace("-", "")[:8]
        # Prune to latest 30 daily full-market partitions <= as_of (plus any per-stock files)
        # instead of scanning & window-sorting 5+ years of daily snapshots on every cold query.
        selected = _select_partition_files(val_dir, "_snapshot_val_", max_ymd=as_of_ymd, max_recent=30)
        source_sql = _duckdb_parquet_source(val_dir, selected)
        con = duckdb.connect()
        try:
            schema_rows = con.execute(
                f"DESCRIBE SELECT * FROM read_parquet({source_sql}, union_by_name=true)"
            ).fetchall()
            cols_set = {str(r[0]) for r in schema_rows}
            if "instrument_id" in cols_set and "instrument" in cols_set:
                inst_expr = "COALESCE(instrument_id, instrument)"
            elif "instrument_id" in cols_set:
                inst_expr = "instrument_id"
            elif "instrument" in cols_set:
                inst_expr = "instrument"
            else:
                return {}
            where = "WHERE CAST(date AS VARCHAR) <= ?"
            params: list = [as_of_iso]
            if instruments:
                placeholders = ",".join("?" for _ in instruments)
                where += f" AND {inst_expr} IN ({placeholders})"
                params.extend(sorted(instruments))
            sql = f"""
                SELECT * EXCLUDE (rn) FROM (
                    SELECT *, {inst_expr} AS _inst_id,
                           ROW_NUMBER() OVER (PARTITION BY {inst_expr} ORDER BY date DESC) AS rn
                    FROM read_parquet({source_sql}, union_by_name=true)
                    {where}
                ) WHERE rn = 1
            """
            cur = con.execute(sql, params)
            cols = [d[0] for d in cur.description]
            id_idx = cols.index("_inst_id")
            out_duck: dict[str, dict] = {}
            for r in cur.fetchall():
                key = str(r[id_idx] or "")
                if key:
                    rec = dict(zip(cols, r))
                    rec["instrument_id"] = key
                    out_duck[key] = rec
            return out_duck
        except Exception:
            pass
        finally:
            con.close()

    # Fallback via PyArrow per file
    out: dict[str, dict] = {}
    for p in val_dir.glob("*.parquet"):
        try:
            rows = pq.read_table(p).to_pylist()
        except Exception:
            continue
        by_inst: dict[str, dict] = {}
        for r in rows:
            d_str = str(r.get("date") or "")[:10]
            if d_str > as_of_iso:
                continue
            inst = str(r.get("instrument_id") or r.get("instrument") or "")
            if not inst or (instruments is not None and inst not in instruments):
                continue
            prev = by_inst.get(inst)
            if prev is None or d_str >= str(prev.get("date") or "")[:10]:
                by_inst[inst] = r
        for inst, rec in by_inst.items():
            prev = out.get(inst)
            if prev is None or str(rec.get("date") or "")[:10] >= str(prev.get("date") or "")[:10]:
                out[inst] = rec
    return out


def _read_latest_fundamentals_pit(fund_dir: Path, as_of_iso: str, instruments: set[str] | None) -> dict[str, dict]:
    """Compute latest PIT quarterly fundamentals strictly respecting `disclosed_at <= as_of_iso`.

    Reads partitioned quarterly files (`_q_*.parquet`) via `pit_fundamentals_lake` (DuckDB)
    and merges any legacy per-instrument `income` Parquet files for full backward compatibility.
    """
    import pit_fundamentals_lake

    out: dict[str, dict] = pit_fundamentals_lake.read_latest_pit(as_of_iso, instruments)
    if not fund_dir.exists():
        return out
    for p in fund_dir.glob("*.parquet"):
        if p.name.startswith("_q_"):
            continue
        try:
            rows = pq.read_table(p).to_pylist()
        except Exception:
            continue
        income_rows = [
            r for r in rows
            if r.get("kind") == "income"
            and r.get("disclosed_at")
            and str(r["disclosed_at"])[:10] <= as_of_iso
            and r.get("net_profit") is not None
        ]
        if not income_rows:
            continue
        inst = str(income_rows[0].get("instrument_id") or "")
        if not inst or (instruments is not None and inst not in instruments):
            continue
        # Deduplicate restatements by report_period keeping the latest disclosed_at <= as_of_iso.
        by_period: dict[str, dict] = {}
        for r in income_rows:
            rp = str(r.get("report_period") or "")[:10]
            prev = by_period.get(rp)
            if prev is None or str(r["disclosed_at"])[:10] > str(prev["disclosed_at"])[:10]:
                by_period[rp] = r
        periods = sorted(by_period.keys(), reverse=True)
        latest = by_period[periods[0]]
        latest_rp = periods[0]
        yoy = None
        try:
            prev_year_rp = f"{int(latest_rp[:4]) - 1}{latest_rp[4:]}"
            prior = by_period.get(prev_year_rp)
            if prior and prior.get("net_profit") and abs(float(prior["net_profit"])) > 1e-6:
                yoy = (float(latest["net_profit"]) - float(prior["net_profit"])) / abs(float(prior["net_profit"]))
        except (ValueError, TypeError):
            yoy = None
        existing = out.get(inst)
        if existing is None or latest_rp > str(existing.get("report_period") or ""):
            out[inst] = dict(
                report_period=latest_rp,
                disclosed_at=str(latest["disclosed_at"])[:10],
                net_profit=float(latest["net_profit"]),
                net_profit_yoy=yoy,
            )
    return out


def clear_cross_section_cache() -> None:
    with _cs_lock:
        _cs_cache.clear()


def query_lake_cross_section(
    as_of: str | date | None = None,
    instruments: list[str] | None = None,
    lookback_days: int = 60,
    industry_lookup: Callable[[str, str], str | None] | None = None,
    include_fundamentals: bool = True,
) -> dict:
    """Query the local PIT Parquet lake and compute cross-sectional metrics as of `as_of`."""
    root = pit_lake.lake_root()
    effective_lookup = industry_lookup
    if effective_lookup is None:
        try:
            import official_market_data as omd
            effective_lookup = omd.get_cached_industry_lookup()
        except Exception:
            effective_lookup = None
    sig = _lake_signature(root)
    as_of_key = as_of.isoformat() if isinstance(as_of, date) else (str(as_of)[:10] if as_of else None)
    inst_key = tuple(sorted(str(x) for x in instruments)) if instruments else None
    cache_key = (
        str(root), sig, as_of_key, inst_key, int(lookback_days),
        id(effective_lookup) if effective_lookup is not None else 0,
        bool(include_fundamentals),
    )
    if _CS_CACHE_TTL > 0:
        with _cs_lock:
            cached = _cs_cache.get(cache_key)
            if cached is not None and (time.monotonic() - cached[0]) < _CS_CACHE_TTL:
                return cached[1]
            # Single-flight compute under lock so concurrent cold requests don't stampede DuckDB
            result = _compute_lake_cross_section(
                root=root,
                as_of=as_of,
                instruments=instruments,
                lookback_days=lookback_days,
                industry_lookup=effective_lookup,
                include_fundamentals=include_fundamentals,
            )
            if len(_cs_cache) > 64:
                _cs_cache.clear()
            _cs_cache[cache_key] = (time.monotonic(), result)
            return result
    return _compute_lake_cross_section(
        root=root,
        as_of=as_of,
        instruments=instruments,
        lookback_days=lookback_days,
        industry_lookup=effective_lookup,
        include_fundamentals=include_fundamentals,
    )


def _compute_lake_cross_section(
    *,
    root: Path,
    as_of: str | date | None = None,
    instruments: list[str] | None = None,
    lookback_days: int = 60,
    industry_lookup: Callable[[str, str], str | None] | None = None,
    include_fundamentals: bool = True,
) -> dict:
    bars_dir = root / "bars"
    caps = engine_capabilities()

    if not bars_dir.exists() or not any(bars_dir.glob("*.parquet")):
        return dict(
            engine=caps["primary"],
            as_of=as_of.isoformat() if isinstance(as_of, date) else (as_of or date.today().isoformat()),
            total_scanned=0,
            items=[],
        )

    inst_set = {str(x) for x in instruments} if instruments else None
    meta_map = _load_meta_map(root)

    # Determine effective as_of date: for full-market queries, anchor on the latest
    # full-market TDX daily partition so a few on-demand per-stock bars cannot advance
    # as_of and falsely mark the other 5,500+ instruments as suspended.
    if as_of is not None:
        as_of_date = as_of if isinstance(as_of, date) else date.fromisoformat(str(as_of)[:10])
    else:
        tdx_latest = _latest_tdx_day(bars_dir) if inst_set is None else None
        if tdx_latest is not None:
            as_of_date = tdx_latest
        else:
            max_dates = [m.get("bars_max") for m in meta_map.values() if m.get("bars_max")]
            as_of_date = date.fromisoformat(max(max_dates)) if max_dates else date.today()
    as_of_iso = as_of_date.isoformat()
    min_iso = (as_of_date - timedelta(days=max(lookback_days, 45))).isoformat()

    val_map = _read_latest_valuations_duckdb(root / "valuations", as_of_iso, inst_set)
    fund_map = _read_latest_fundamentals_pit(root / "fundamentals", as_of_iso, inst_set) if include_fundamentals else {}
    effective_trade_iso = _effective_trade_date(root, as_of_iso)

    min_ymd = min_iso.replace("-", "")[:8]
    as_of_ymd = as_of_iso.replace("-", "")[:8]
    selected_bars = _select_partition_files(bars_dir, "_tdx_day_", min_ymd=min_ymd, max_ymd=as_of_ymd)
    bars_source_sql = _duckdb_parquet_source(bars_dir, selected_bars)

    if duckdb is not None and pl is not None:
        con = duckdb.connect()
        try:
            schema_rows = con.execute(
                f"DESCRIBE SELECT * FROM read_parquet({bars_source_sql}, union_by_name=true)"
            ).fetchall()
            cols = {str(r[0]) for r in schema_rows}
            if "instrument_id" in cols and "instrument" in cols:
                inst_expr = "COALESCE(instrument_id, instrument)"
            elif "instrument_id" in cols:
                inst_expr = "instrument_id"
            elif "instrument" in cols:
                inst_expr = "instrument"
            else:
                inst_expr = "CAST(NULL AS VARCHAR)"

            if "volume" in cols and "volume_shares" in cols:
                vol_expr = "COALESCE(volume, volume_shares)"
            elif "volume" in cols:
                vol_expr = "volume"
            elif "volume_shares" in cols:
                vol_expr = "volume_shares"
            else:
                vol_expr = "CAST(NULL AS DOUBLE)"

            if "amount" in cols and "amount_cny" in cols:
                amt_expr = "COALESCE(amount, amount_cny)"
            elif "amount" in cols:
                amt_expr = "amount"
            elif "amount_cny" in cols:
                amt_expr = "amount_cny"
            else:
                amt_expr = "CAST(NULL AS DOUBLE)"

            name_expr = "CAST(name AS VARCHAR)" if "name" in cols else "CAST(NULL AS VARCHAR)"
            where = "WHERE CAST(date AS VARCHAR) >= ? AND CAST(date AS VARCHAR) <= ?"
            params: list = [min_iso, as_of_iso]
            if inst_set:
                placeholders = ",".join("?" for _ in inst_set)
                where += f" AND {inst_expr} IN ({placeholders})"
                params.extend(sorted(inst_set))
            sql = f"""
                SELECT
                    {inst_expr} AS instrument_id,
                    date,
                    open,
                    high,
                    low,
                    close,
                    {vol_expr} AS volume,
                    {amt_expr} AS amount,
                    {name_expr} AS day_name,
                    CASE WHEN filename LIKE '%_tdx_day_%' THEN 2 ELSE 1 END AS _source_prio
                FROM read_parquet({bars_source_sql}, union_by_name=true, filename=true)
                {where}
            """
            arrow_tbl = con.sql(sql, params=params).to_arrow_table()
            bars_df = pl.from_arrow(arrow_tbl)
            adj_df = _load_adj_events_polars(root)
            items = _compute_metrics_polars(
                bars_df, as_of_iso, meta_map, val_map, fund_map, industry_lookup,
                adj_events_df=adj_df, effective_trade_iso=effective_trade_iso,
            )
            return dict(
                engine="duckdb+polars",
                as_of=as_of_iso,
                total_scanned=len(items),
                items=items,
            )
        finally:
            con.close()

    # Fallback: PyArrow / Python
    raw_rows: list[dict] = []
    for p in bars_dir.glob("*.parquet"):
        try:
            rows = pq.read_table(p).to_pylist()
        except Exception:
            continue
        for r in rows:
            inst = str(r.get("instrument_id") or r.get("instrument") or "")
            if inst_set is not None and inst not in inst_set:
                continue
            d = str(r.get("date") or "")[:10]
            if min_iso <= d <= as_of_iso:
                item = dict(r)
                item["instrument_id"] = inst
                if "volume" not in item and "volume_shares" in item:
                    item["volume"] = item["volume_shares"]
                if "amount" not in item and "amount_cny" in item:
                    item["amount"] = item["amount_cny"]
                raw_rows.append(item)

    items = _compute_metrics_python(raw_rows, as_of_iso, meta_map, val_map, fund_map, industry_lookup)
    return dict(
        engine=caps["primary"],
        as_of=as_of_iso,
        total_scanned=len(items),
        items=items,
    )


def cross_section_from_rows(
    bars: list[dict],
    valuations: list[dict] | None = None,
    fundamentals: list[dict] | None = None,
    as_of: str | date | None = None,
    meta_map: dict[str, dict] | None = None,
    industry_lookup: Callable[[str, str], str | None] | None = None,
    *,
    adj_events_df=None,
) -> dict:
    """Compute cross-sectional metrics from in-memory rows (e.g. a frozen `pit_dataset`)."""
    caps = engine_capabilities()
    if not bars:
        return dict(
            engine=caps["primary"],
            as_of=as_of.isoformat() if isinstance(as_of, date) else (as_of or date.today().isoformat()),
            total_scanned=0,
            items=[],
        )
    if as_of is not None:
        as_of_iso = as_of.isoformat() if isinstance(as_of, date) else str(as_of)[:10]
    else:
        as_of_iso = max(str(r.get("date") or "")[:10] for r in bars)

    val_map: dict[str, dict] = {}
    for v in (valuations or []):
        d = str(v.get("date") or "")[:10]
        if not d or d > as_of_iso:
            continue
        inst = str(v.get("instrument_id") or "")
        prev = val_map.get(inst)
        if prev is None or d > str(prev.get("date") or "")[:10]:
            val_map[inst] = v

    # NOTE: 兼容两类 PIT 财报输入：旧 income 长表（仅含 net_profit）与季报宽表（含 roe/负债率/现金流等），
    # 均严格按 disclosed_at <= as_of_iso 去重重述，确保与 query_lake_cross_section 口径一致。
    fund_map: dict[str, dict] = {}
    by_inst_fund: dict[str, list[dict]] = defaultdict(list)
    for f in (fundamentals or []):
        disc = str(f.get("disclosed_at") or "")[:10]
        rp = str(f.get("report_period") or "")[:10]
        inst = str(f.get("instrument_id") or "")
        if not inst or not disc or not rp or disc > as_of_iso:
            continue
        kind = f.get("kind")
        if kind is not None and kind != "income" and f.get("roe") is None and f.get("debt_to_assets") is None and f.get("cfo_to_np") is None:
            continue
        by_inst_fund[inst].append(f)

    wide_keys = ("roe", "np_margin", "gp_margin", "net_profit_yoy", "revenue_yoy", "debt_to_assets", "cfo_to_np", "net_profit")
    for inst, rows_f in by_inst_fund.items():
        by_period: dict[str, dict] = {}
        for r in rows_f:
            rp = str(r.get("report_period") or "")[:10]
            disc = str(r.get("disclosed_at") or "")[:10]
            prev = by_period.get(rp)
            if prev is None or disc > str(prev.get("disclosed_at") or "")[:10]:
                by_period[rp] = r
            elif disc == str(prev.get("disclosed_at") or "")[:10]:
                merged = dict(prev)
                for k, v in r.items():
                    if v is not None:
                        merged[k] = v
                by_period[rp] = merged
        periods = sorted(by_period.keys(), reverse=True)
        latest = by_period[periods[0]]
        latest_rp = periods[0]
        rec: dict = dict(report_period=latest_rp, disclosed_at=str(latest.get("disclosed_at") or "")[:10])
        for k in wide_keys:
            if latest.get(k) is not None:
                rec[k] = latest[k]
        if rec.get("net_profit_yoy") is None and latest.get("net_profit") is not None:
            try:
                prior = by_period.get(f"{int(latest_rp[:4]) - 1}{latest_rp[4:]}")
                if prior and prior.get("net_profit") and abs(float(prior["net_profit"])) > 1e-6:
                    rec["net_profit_yoy"] = (float(latest["net_profit"]) - float(prior["net_profit"])) / abs(float(prior["net_profit"]))
            except (ValueError, TypeError):
                pass
        fund_map[inst] = rec

    if pl is not None:
        normalized = [
            dict(
                instrument_id=str(r["instrument_id"]),
                date=str(r["date"])[:10],
                open=float(r.get("open", r["close"])),
                high=float(r.get("high", r["close"])),
                low=float(r.get("low", r["close"])),
                close=float(r["close"]),
                volume=float(r.get("volume", 0.0) or 0.0),
                amount=float(r["amount"]) if r.get("amount") is not None else None,
            )
            for r in bars
            if r.get("close") is not None and float(r["close"]) > 0
        ]
        if normalized:
            items = _compute_metrics_polars(
                pl.DataFrame(normalized), as_of_iso, meta_map or {}, val_map, fund_map, industry_lookup,
                adj_events_df=adj_events_df,
            )
            return dict(engine="polars", as_of=as_of_iso, total_scanned=len(items), items=items)

    items = _compute_metrics_python(bars, as_of_iso, meta_map or {}, val_map, fund_map, industry_lookup)
    return dict(engine=caps["primary"], as_of=as_of_iso, total_scanned=len(items), items=items)


def _combined_bar_meta(inst: str, bulk_meta: dict[str, dict]) -> dict:
    """Merge bulk `_market_meta.json` and per-instrument meta for gap planning."""
    base = dict(bulk_meta.get(inst) or {})
    per = pit_lake.read_meta(inst)
    if per:
        base.update(per)
    return base


def build_sync_plan(
    codes: list[str],
    start_date: date,
    end_date: date,
) -> dict:
    """Inspect the local PIT lake and compute per-instrument incremental missing ranges."""
    bulk_meta = _load_meta_map(pit_lake.lake_root())
    plan_items = []
    up_to_date = 0
    needs_sync = 0
    seen: set[str] = set()
    for raw_code in codes:
        code = pit_lake.canonical_instrument_id(raw_code)
        if not code or code in seen:
            continue
        seen.add(code)
        meta = _combined_bar_meta(code, bulk_meta)
        gaps = pit_lake.missing_ranges(
            meta.get("bars_min"),
            meta.get("bars_max"),
            start_date,
            end_date,
            covered_ranges=meta.get("bars_ranges"),
        )
        if not gaps:
            up_to_date += 1
        else:
            needs_sync += 1
        plan_items.append(dict(
            instrument_id=code,
            input_code=raw_code,
            cached_min=meta.get("bars_min"),
            cached_max=meta.get("bars_max"),
            missing_ranges=[[a.isoformat(), b.isoformat()] for a, b in gaps],
        ))
    return dict(
        total=len(plan_items),
        up_to_date=up_to_date,
        needs_sync=needs_sync,
        start_date=start_date.isoformat(),
        end_date=end_date.isoformat(),
        items=plan_items,
    )


def sync_universe_incremental(
    codes: list[str],
    start_date: date,
    end_date: date,
    *,
    fetch_bars: Callable[[str, date, date], list[dict]] | None = None,
    check_live: Callable[[], bool] | None = None,
    max_instruments: int = 500,
) -> dict:
    """Incrementally sync missing bar ranges into the local PIT Parquet lake.

    - Normalizes all codes to canonical `CN:EX:CODE` before reading/writing to prevent split keys.
    - Strictly respects `missing_ranges` (including multi-segment `bars_ranges`) so cached history is never re-fetched.
    - Does NOT falsify coverage when an upstream fetch returns zero rows.
    - Isolates per-instrument network/parse errors so a single failure never aborts the batch.
    - Calls `check_live()` between instruments so worker leases stay healthy.
    """
    normalized = [pit_lake.canonical_instrument_id(c) for c in codes if str(c or "").strip()]
    bounded = list(dict.fromkeys(normalized))[:max(1, min(int(max_instruments), 5000))]
    if fetch_bars is None:
        import astock_market

        def _default_fetch(inst: str, s: date, e: date) -> list[dict]:
            parts = inst.split(":")
            raw_code = f"{parts[2]}.{parts[1]}" if len(parts) == 3 and parts[0] == "CN" else inst
            rows = astock_market.tencent_daily(raw_code, s, e, adjust="")
            out: list[dict] = []
            for r in rows:
                item = dict(r, instrument_id=inst)
                if "volume" not in item and "volume_shares" in item:
                    item["volume"] = item["volume_shares"]
                if "amount" not in item and "amount_cny" in item:
                    item["amount"] = item["amount_cny"]
                out.append(item)
            return out

        fetch_bars = _default_fetch

    bulk_meta = _load_meta_map(pit_lake.lake_root())
    synced = 0
    skipped = 0
    empty_count = 0
    failed: list[dict] = []
    rows_written = 0

    for inst in bounded:
        if check_live is not None and not check_live():
            raise ValueError("LAKE_SYNC_STOPPED")
        meta = _combined_bar_meta(inst, bulk_meta)
        gaps = pit_lake.missing_ranges(
            meta.get("bars_min"),
            meta.get("bars_max"),
            start_date,
            end_date,
            covered_ranges=meta.get("bars_ranges"),
        )
        if not gaps:
            skipped += 1
            continue
        try:
            inst_rows: list[dict] = []
            for gap_start, gap_end in gaps:
                fetched = fetch_bars(inst, gap_start, gap_end) or []
                for row in fetched:
                    row["instrument_id"] = inst
                inst_rows.extend(fetched)
            if inst_rows:
                pit_lake.merge_bars(inst, inst_rows, start_date, end_date)
                rows_written += len(inst_rows)
                synced += 1
            else:
                empty_count += 1
        except Exception as exc:
            failed.append(dict(instrument_id=inst, error=str(exc)[:160]))

    if rows_written > 0:
        invalidate_cross_section_cache()

    return dict(
        engine=engine_capabilities()["primary"],
        requested=len(bounded),
        synced=synced,
        skipped_up_to_date=skipped,
        empty_count=empty_count,
        failed_count=len(failed),
        failed=failed[:50],
        rows_written=rows_written,
        start_date=start_date.isoformat(),
        end_date=end_date.isoformat(),
    )


TDX_DAY_COLUMNS = frozenset({"name", "prev_close"})


def _tdx_day_current(path: Path) -> bool:
    """Day partitions written before `name`/`prev_close` were kept must be re-ingested."""
    try:
        return TDX_DAY_COLUMNS <= set(pq.read_schema(path).names)
    except Exception:
        return False


def sync_market_tdx_range(
    start_date: date,
    end_date: date,
    *,
    refresh_meta: bool = True,
    force: bool = False,
    a_shares_only: bool = True,
    check_live: Callable[[], bool] | None = None,
    download_workers: int = 1,
    progress: Callable[[str], None] | None = None,
) -> dict:
    """Full-market (5,500+ A-share) incremental sync via Tongdaxin official post-close daily zip packages.

    - Stores one immutable Parquet file per trading day (`bars/_tdx_day_YYYYMMDD.parquet`),
      avoiding 5,500 per-stock HTTP calls and making checkpoint resume automatic.
    - Optionally refreshes bulk stock names/suspension metadata via Tencent `market_snapshot('all')`
      into `meta/_market_meta.json`.
    """
    import time
    import astock_market

    t0 = time.monotonic()
    root = pit_lake.lake_root()
    bars_dir = root / "bars"
    meta_dir = root / "meta"
    bars_dir.mkdir(parents=True, exist_ok=True)
    meta_dir.mkdir(parents=True, exist_ok=True)

    bulk_path = meta_dir / "_market_meta.json"
    bulk_meta: dict[str, dict] = {}
    if bulk_path.exists():
        try:
            loaded = json.loads(bulk_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                bulk_meta = loaded
        except (ValueError, OSError):
            bulk_meta = {}

    meta_refreshed = 0
    meta_error: str | None = None
    snap: list[dict] = []
    if refresh_meta:
        try:
            snap = astock_market.market_snapshot("all")
            for item in snap:
                inst = item["instrument_id"]
                cur = bulk_meta.get(inst, {})
                cur["instrument"] = inst
                if item.get("name"):
                    cur["name"] = item["name"]
                cur["suspended"] = bool(item.get("suspended"))
                bulk_meta[inst] = cur
            meta_refreshed = len(snap)
        except Exception as exc:
            meta_error = str(exc)[:160]
        try:
            import official_market_data as omd
            age = omd.sw_history_age_days()
            if age is None or age >= 7.0:
                omd.fetch_sw_industry_history()
            if bulk_meta:
                omd.sync_missing_industries(list(bulk_meta.keys()), max_fetch=30)
        except Exception:
            pass

    synced_days: list[str] = []
    skipped_cached: list[str] = []
    skipped_holidays: list[str] = []
    failed_days: list[dict] = []
    total_rows = 0
    max_synced_iso: str | None = None

    pending: list[date] = []
    day = start_date
    while day <= end_date:
        if day.weekday() < 5:
            iso = day.isoformat()
            day_path = bars_dir / f"_tdx_day_{iso.replace('-', '')}.parquet"
            if day_path.exists() and day_path.stat().st_size > 0 and not force and _tdx_day_current(day_path):
                skipped_cached.append(iso)
                if max_synced_iso is None or iso > max_synced_iso:
                    max_synced_iso = iso
            else:
                pending.append(day)
        day += timedelta(days=1)

    def _fetch(d: date):
        try:
            return d, astock_market.tdx_daily_package(d, a_shares_only=a_shares_only), None
        except Exception as exc:
            return d, None, exc

    workers = max(1, min(int(download_workers), 8))
    if workers == 1:
        fetched = (_fetch(d) for d in pending)
        pool = None
    else:
        from concurrent.futures import ThreadPoolExecutor
        pool = ThreadPoolExecutor(max_workers=workers)
        fetched = pool.map(_fetch, pending)

    for day, rows, fetch_error in fetched:
        if check_live is not None and not check_live():
            break
        iso = day.isoformat()
        ymd = iso.replace("-", "")
        day_path = bars_dir / f"_tdx_day_{ymd}.parquet"
        try:
            if fetch_error is not None:
                raise fetch_error
            if rows is None:
                skipped_holidays.append(iso)
            elif rows:
                pit_lake._write_parquet(day_path, [
                    dict(
                        instrument_id=r["instrument_id"],
                        date=r["date"],
                        name=r.get("name"),
                        prev_close=r.get("prev_close"),
                        open=r["open"],
                        high=r["high"],
                        low=r["low"],
                        close=r["close"],
                        volume=r["volume"],
                        amount=r["amount"],
                    )
                    for r in rows
                ])
                total_rows += len(rows)
                synced_days.append(iso)
                if max_synced_iso is None or iso > max_synced_iso:
                    max_synced_iso = iso
                for r in rows:
                    inst = r["instrument_id"]
                    cur = bulk_meta.get(inst, {"instrument": inst})
                    if r.get("name") and not cur.get("name"):
                        cur["name"] = r["name"]
                    prev_max = cur.get("bars_max")
                    if prev_max is None or iso > prev_max:
                        cur["bars_max"] = iso
                    prev_min = cur.get("bars_min")
                    if prev_min is None or iso < prev_min:
                        cur["bars_min"] = iso
                    bulk_meta[inst] = cur
        except Exception as exc:
            failed_days.append(dict(date=iso, error=str(exc)[:180]))
        if progress is not None:
            progress(iso)
    if pool is not None:
        pool.shutdown(wait=False, cancel_futures=True)

    valuations_written = 0
    moneyflow_written = 0
    if snap:
        val_date = max_synced_iso or (_latest_tdx_day(bars_dir).isoformat() if _latest_tdx_day(bars_dir) else None)
        if val_date is not None:
            try:
                from datetime import datetime as _dt
                from zoneinfo import ZoneInfo as _ZI
                today_iso = _dt.now(_ZI("Asia/Shanghai")).date().isoformat()
                # Strict PIT anti-lookahead guard: live Tencent snapshot PE/PB reflects *today*;
                # NEVER write today's live valuation into a historical trade_date partition.
                import pit_moneyflow_lake
                session = date.fromisoformat(val_date)
                same_session = val_date == today_iso or (
                    session == _latest_tdx_day(bars_dir)
                    and pit_moneyflow_lake._snapshot_matches_session(snap, session))
                if same_session:
                    valuations_written = save_snapshot_valuations(
                        snap, val_date, overwrite=val_date == today_iso,
                    )
                    moneyflow_written = pit_moneyflow_lake.save_moneyflow_snapshot(snap, session)
            except OSError:
                valuations_written = 0

    if bulk_meta:
        with pit_lake._write_lock:
            pit_lake._atomic_write_bytes(
                bulk_path,
                json.dumps(bulk_meta, ensure_ascii=False).encode("utf-8"),
            )
    reference_rebuilt = False
    if total_rows > 0:
        try:
            import pit_lake_reference
            pit_lake_reference.build()
            reference_rebuilt = True
        except Exception:
            reference_rebuilt = False

    if total_rows > 0 or meta_refreshed or valuations_written:
        invalidate_cross_section_cache()

    return dict(
        engine=engine_capabilities()["primary"],
        source="tdx_daily_package+tencent_snapshot",
        start_date=start_date.isoformat(),
        end_date=end_date.isoformat(),
        synced_days=synced_days,
        skipped_cached=skipped_cached,
        skipped_holidays=skipped_holidays,
        failed_days=failed_days,
        total_rows_written=total_rows,
        meta_refreshed=meta_refreshed,
        meta_total=len(bulk_meta),
        meta_error=meta_error,
        valuations_written=valuations_written,
        moneyflow_written=moneyflow_written,
        reference_rebuilt=reference_rebuilt,
        latest_trade_date=max_synced_iso,
        elapsed_sec=round(time.monotonic() - t0, 2),
    )


def lake_health_report() -> dict:
    """Comprehensive quality & freshness diagnostics for the local PIT Parquet data lake."""
    from datetime import datetime as _dt
    from zoneinfo import ZoneInfo as _ZI
    import pit_lake_reference
    import pit_fundamentals_lake
    import pit_moneyflow_lake
    import official_market_data as omd
    import official_constituents as oc

    st = pit_lake.stats()
    ref = pit_lake_reference.load_manifest()
    fund_st = pit_fundamentals_lake.status()
    mf_st = pit_moneyflow_lake.status()
    today_cn = _dt.now(_ZI("Asia/Shanghai")).date()

    issues: list[dict] = []
    latest_tdx = st.get("tdx_latest_date")
    freshness_days: int | None = None
    if latest_tdx:
        try:
            freshness_days = (today_cn - date.fromisoformat(latest_tdx)).days
            if freshness_days > 5:
                issues.append(dict(
                    severity="warning",
                    code="STALE_DAILY_BARS",
                    message=f"全市场日线最新交易日为 {latest_tdx}，已滞后 {freshness_days} 个自然日，建议执行全市场日包增量同步。",
                ))
        except ValueError:
            pass
    elif st.get("total_bar_rows", 0) == 0:
        issues.append(dict(
            severity="error",
            code="EMPTY_BARS_LAKE",
            message="数据湖尚无任何日线行情数据，请先执行全市场日包同步或单股增量同步。",
        ))

    if st.get("tdx_day_files", 0) > 0 and ref is None:
        issues.append(dict(
            severity="warning",
            code="REFERENCE_NOT_BUILT",
            message="已存在全市场日包，但尚未构建交易日历/复权因子/ST参考表（reference），建议执行重建参考表。",
        ))
    elif ref and int(ref.get("adj_ratio_anomalies_dropped", 0)) > 0:
        issues.append(dict(
            severity="info",
            code="ADJ_ANOMALIES_DROPPED",
            message=f"复权因子推导已自动过滤 {ref['adj_ratio_anomalies_dropped']} 条异常除权比记录。",
        ))

    if st.get("non_canonical_bar_files", 0) > 0:
        issues.append(dict(
            severity="warning",
            code="NON_CANONICAL_KEYS",
            message=f"检测到 {st['non_canonical_bar_files']} 个非规范命名（非 CN:EX:CODE）的单股 Parquet 文件，可能与全市场日包产生重复键。",
        ))

    if not fund_st.get("available"):
        issues.append(dict(
            severity="info",
            code="NO_QUARTERLY_FUNDAMENTALS",
            message="尚未同步全市场 PIT 季度财报（_q_*.parquet），基本面选股与回测将缺少财务指标。",
        ))

    if st.get("valuation_snapshot_files", 0) == 0 and st.get("total_valuation_rows", 0) == 0:
        issues.append(dict(
            severity="info",
            code="NO_VALUATIONS",
            message="尚无每日估值分区（PE/PB），估值因子与估值选股将缺少数据。",
        ))

    benchmarks_summary: list[dict] = []
    for code, bname in omd.SUPPORTED_BENCHMARKS.items():
        daily_rows = omd.load_benchmark_daily(code)
        latest_daily = daily_rows[-1]["date"] if daily_rows else None
        weight_dates = oc.list_weight_snapshots(code)
        benchmarks_summary.append(dict(
            index_code=code,
            name=bname,
            daily_rows=len(daily_rows),
            latest_daily=latest_daily,
            weight_snapshots=len(weight_dates),
            latest_weight_date=weight_dates[-1] if weight_dates else None,
        ))
    missing_bm = [b["index_code"] for b in benchmarks_summary if b["daily_rows"] == 0]
    if missing_bm:
        issues.append(dict(
            severity="info",
            code="MISSING_BENCHMARKS",
            message=f"基准指数 {', '.join(missing_bm)} 尚未同步日线行情，回测对比与归因可能不完整。",
        ))

    if not mf_st.get("available"):
        issues.append(dict(
            severity="info",
            code="NO_MONEYFLOW_LAKE",
            message="尚未同步全市场主力资金流与融资融券分区，可在下方一键触发同步。",
        ))

    if any(i["severity"] == "error" for i in issues):
        overall = "error"
    elif any(i["severity"] == "warning" for i in issues):
        overall = "warning"
    else:
        overall = "healthy"

    return dict(
        status=overall,
        checked_at=today_cn.isoformat(),
        freshness_days=freshness_days,
        latest_trade_date=latest_tdx,
        earliest_trade_date=st.get("tdx_earliest_date"),
        tdx_day_files=st.get("tdx_day_files", 0),
        instrument_count=st.get("instrument_count", 0),
        total_bar_rows=st.get("total_bar_rows", 0),
        valuation_snapshot_files=st.get("valuation_snapshot_files", 0),
        valuation_latest_date=st.get("valuation_latest_date"),
        fundamentals=fund_st,
        moneyflow=mf_st,
        benchmarks=benchmarks_summary,
        reference=ref,
        non_canonical_bar_files=st.get("non_canonical_bar_files", 0),
        issues=issues,
    )

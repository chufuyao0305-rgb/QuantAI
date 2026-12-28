"""Local Parquet point-in-time data lake with incremental per-instrument caching.

Stores immutable, atomically-replaced per-instrument Parquet files under
`QUANTAI_PIT_LAKE_ROOT` (default: `<artifact_root>/_pit_lake`) so large A-share
universes (CSI300 / CSI500 / full market) can sync incrementally, resume cleanly
after interruption, and avoid redundant external network calls.
"""
from datetime import date, timedelta
import json
import os
from pathlib import Path
import threading
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq

import snapshots

# Bumped on every in-process lake write so memoized readers can invalidate immediately.
write_generation = 0
_write_lock = threading.RLock()


def canonical_instrument_id(code: str) -> str:
    """Normalize A-share codes (`000001.SZ`, `SZ000001`, `sz.000001`, `CN:SZ:000001`) to `CN:EX:CODE`."""
    s = str(code or "").strip()
    if not s:
        return s
    up = s.upper()
    if up.startswith("CN:"):
        parts = up.split(":")
        if len(parts) == 3 and parts[1] in ("SH", "SZ", "BJ") and len(parts[2]) == 6 and parts[2].isdigit():
            return f"CN:{parts[1]}:{parts[2]}"
        return up
    if len(up) == 9 and up[6] == "." and up[:6].isdigit() and up[7:] in ("SH", "SZ", "BJ"):
        return f"CN:{up[7:]}:{up[:6]}"
    if len(up) == 9 and up[2] == "." and up[:2] in ("SH", "SZ", "BJ") and up[3:].isdigit():
        return f"CN:{up[:2]}:{up[3:]}"
    if len(up) == 8 and up[:2] in ("SH", "SZ", "BJ") and up[2:].isdigit():
        return f"CN:{up[:2]}:{up[2:]}"
    return s


def lake_root() -> Path:
    custom = os.environ.get("QUANTAI_PIT_LAKE_ROOT", "").strip()
    return Path(custom) if custom else (snapshots.ROOT / "_pit_lake")


def _safe_id(instrument: str) -> str:
    return instrument.replace(":", "_").replace("/", "_")


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    global write_generation
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.{uuid4().hex[:8]}.tmp")
    with tmp.open("wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)
    write_generation += 1


def _write_parquet(path: Path, rows: list[dict]) -> None:
    out = pa.BufferOutputStream()
    pq.write_table(pa.Table.from_pylist(rows), out)
    _atomic_write_bytes(path, out.getvalue().to_pybytes())


def _read_parquet(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return pq.read_table(path).to_pylist()


def _meta_path(instrument: str) -> Path:
    return lake_root() / "meta" / f"{_safe_id(instrument)}.json"


def read_meta(instrument: str) -> dict:
    path = _meta_path(instrument)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}


def write_meta(instrument: str, updates: dict) -> dict:
    with _write_lock:
        meta = read_meta(instrument)
        meta.update(updates)
        meta["instrument"] = instrument
        _atomic_write_bytes(_meta_path(instrument), json.dumps(meta, ensure_ascii=False, sort_keys=True).encode("utf-8"))
        return meta


def bars_path(instrument: str) -> Path:
    return lake_root() / "bars" / f"{_safe_id(instrument)}.parquet"


def fundamentals_path(instrument: str) -> Path:
    return lake_root() / "fundamentals" / f"{_safe_id(instrument)}.parquet"


def valuations_path(instrument: str) -> Path:
    return lake_root() / "valuations" / f"{_safe_id(instrument)}.parquet"


def factors_path(instrument: str) -> Path:
    return lake_root() / "factors" / f"{_safe_id(instrument)}.json"


def _merge_date_ranges(ranges: list[tuple[date, date]]) -> list[tuple[date, date]]:
    """Merge overlapping or adjacent (<= 1 calendar day gap) date intervals."""
    if not ranges:
        return []
    ordered = sorted((a, b) for a, b in ranges if a <= b)
    merged: list[tuple[date, date]] = [ordered[0]]
    for a, b in ordered[1:]:
        pa_d, pb_d = merged[-1]
        if a <= pb_d + timedelta(days=1):
            merged[-1] = (pa_d, max(pb_d, b))
        else:
            merged.append((a, b))
    return merged


def _parse_ranges(raw_ranges, fallback_min: str | None, fallback_max: str | None) -> list[tuple[date, date]]:
    parsed: list[tuple[date, date]] = []
    if isinstance(raw_ranges, list):
        for item in raw_ranges:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                try:
                    a = date.fromisoformat(str(item[0])[:10])
                    b = date.fromisoformat(str(item[1])[:10])
                    if a <= b:
                        parsed.append((a, b))
                except ValueError:
                    continue
    if parsed:
        return _merge_date_ranges(parsed)
    if fallback_min and fallback_max:
        try:
            a = date.fromisoformat(fallback_min)
            b = date.fromisoformat(fallback_max)
            if a <= b:
                return [(a, b)]
        except ValueError:
            pass
    return []


def _window_covered(meta: dict, min_key: str, max_key: str, start: date, end: date, ranges_key: str | None = None) -> bool:
    intervals = _parse_ranges(meta.get(ranges_key) if ranges_key else None, meta.get(min_key), meta.get(max_key))
    if not intervals:
        return False
    return any(a <= start and b >= end for a, b in intervals)


def missing_ranges(
    cached_min: str | None,
    cached_max: str | None,
    start: date,
    end: date,
    *,
    covered_ranges: list[list[str]] | None = None,
) -> list[tuple[date, date]]:
    """Return missing (start, end) sub-windows not yet covered by cached intervals."""
    if start > end:
        return []
    intervals = _parse_ranges(covered_ranges, cached_min, cached_max)
    if not intervals:
        return [(start, end)]
    gaps: list[tuple[date, date]] = []
    cursor = start
    for a, b in intervals:
        if b < cursor:
            continue
        if a > end:
            break
        if a > cursor:
            gaps.append((cursor, min(end, a - timedelta(days=1))))
        cursor = max(cursor, b + timedelta(days=1))
        if cursor > end:
            break
    if cursor <= end:
        gaps.append((cursor, end))
    return [(a, b) for a, b in gaps if a <= b]


def load_bars(instrument: str, start: date, end: date) -> list[dict] | None:
    """Return cached bars for `[start, end]` if that requested window is covered, else `None`."""
    meta = read_meta(instrument)
    if not _window_covered(meta, "bars_min", "bars_max", start, end, ranges_key="bars_ranges"):
        return None
    s_iso, e_iso = start.isoformat(), end.isoformat()
    rows = _read_parquet(bars_path(instrument))
    return [r for r in rows if s_iso <= str(r["date"])[:10] <= e_iso]


def merge_bars(instrument: str, new_rows: list[dict], covered_start: date, covered_end: date) -> list[dict]:
    """Merge `new_rows` into cached Parquet bars (deduped by date) and expand covered ranges."""
    with _write_lock:
        existing = _read_parquet(bars_path(instrument))
        by_date = {str(r["date"])[:10]: r for r in existing}
        for row in new_rows:
            by_date[str(row["date"])[:10]] = row
        merged = [by_date[d] for d in sorted(by_date)]
        if merged:
            _write_parquet(bars_path(instrument), merged)
        meta = read_meta(instrument)
        intervals = _parse_ranges(meta.get("bars_ranges"), meta.get("bars_min"), meta.get("bars_max"))
        if covered_start <= covered_end:
            intervals.append((covered_start, covered_end))
        merged_intervals = _merge_date_ranges(intervals)
        new_min = merged_intervals[0][0] if merged_intervals else covered_start
        new_max = merged_intervals[-1][1] if merged_intervals else covered_end
        write_meta(instrument, dict(
            bars_min=new_min.isoformat(),
            bars_max=new_max.isoformat(),
            bars_ranges=[[a.isoformat(), b.isoformat()] for a, b in merged_intervals],
            bar_rows=len(merged),
        ))
        return merged


def load_factors(instrument: str, as_of: date) -> dict | None:
    meta = read_meta(instrument)
    fetched = meta.get("factors_fetched_on")
    if not fetched or date.fromisoformat(fetched) < as_of:
        return None
    path = factors_path(instrument)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None


def save_factors(instrument: str, factors: dict, fetched_on: date) -> None:
    _atomic_write_bytes(
        factors_path(instrument),
        json.dumps(factors, ensure_ascii=False, sort_keys=True).encode("utf-8"),
    )
    write_meta(instrument, dict(factors_fetched_on=fetched_on.isoformat()))


def load_fundamentals(instrument: str, as_of: date) -> list[dict] | None:
    meta = read_meta(instrument)
    fetched = meta.get("fundamentals_fetched_on")
    if not fetched or date.fromisoformat(fetched) < as_of:
        return None
    return _read_parquet(fundamentals_path(instrument))


def merge_fundamentals(instrument: str, new_rows: list[dict], fetched_on: date) -> list[dict]:
    existing = _read_parquet(fundamentals_path(instrument))
    by_key = {
        (r.get("kind"), r.get("report_period"), r.get("disclosed_at")): r
        for r in existing
    }
    for row in new_rows:
        by_key[(row.get("kind"), row.get("report_period"), row.get("disclosed_at"))] = row
    merged = sorted(
        by_key.values(),
        key=lambda r: (str(r.get("kind") or ""), str(r.get("report_period") or ""), str(r.get("disclosed_at") or "")),
    )
    if merged:
        _write_parquet(fundamentals_path(instrument), merged)
    write_meta(instrument, dict(
        fundamentals_fetched_on=fetched_on.isoformat(),
        fundamental_rows=len(merged),
    ))
    return merged


def load_valuations(instrument: str, start: date, end: date) -> tuple[list[dict], dict] | None:
    meta = read_meta(instrument)
    if not _window_covered(meta, "val_min", "val_max", start, end):
        return None
    s_iso, e_iso = start.isoformat(), end.isoformat()
    rows = _read_parquet(valuations_path(instrument))
    filtered = [r for r in rows if s_iso <= str(r["date"])[:10] <= e_iso]
    basic = dict(
        name=meta.get("name", ""),
        listed=meta.get("listed", True),
        ipo_date=date.fromisoformat(meta["listing_date"]) if meta.get("listing_date") else None,
        out_date=date.fromisoformat(meta["delisting_date"]) if meta.get("delisting_date") else None,
    )
    return filtered, basic


def merge_valuations(
    instrument: str,
    new_rows: list[dict],
    covered_start: date,
    covered_end: date,
    basic: dict | None = None,
) -> list[dict]:
    existing = _read_parquet(valuations_path(instrument))
    by_date = {str(r["date"])[:10]: r for r in existing}
    for row in new_rows:
        by_date[str(row["date"])[:10]] = row
    merged = [by_date[d] for d in sorted(by_date)]
    if merged:
        _write_parquet(valuations_path(instrument), merged)
    meta = read_meta(instrument)
    old_min = date.fromisoformat(meta["val_min"]) if meta.get("val_min") else covered_start
    old_max = date.fromisoformat(meta["val_max"]) if meta.get("val_max") else covered_end
    updates = dict(
        val_min=min(old_min, covered_start).isoformat(),
        val_max=max(old_max, covered_end).isoformat(),
        valuation_rows=len(merged),
    )
    if basic:
        if basic.get("name"):
            updates["name"] = basic["name"]
        if basic.get("listed") is not None:
            updates["listed"] = bool(basic["listed"])
        if basic.get("ipo_date"):
            updates["listing_date"] = basic["ipo_date"].isoformat() if isinstance(basic["ipo_date"], date) else str(basic["ipo_date"])
        if basic.get("out_date"):
            updates["delisting_date"] = basic["out_date"].isoformat() if isinstance(basic["out_date"], date) else str(basic["out_date"])
    write_meta(instrument, updates)
    return merged


def load_listing_date(instrument: str) -> tuple[bool, date | None]:
    meta = read_meta(instrument)
    if "listing_date_checked" not in meta and "listing_date" not in meta:
        return False, None
    val = meta.get("listing_date")
    return True, (date.fromisoformat(val) if val else None)


def save_listing_date(instrument: str, value: date | None) -> None:
    write_meta(instrument, dict(
        listing_date=value.isoformat() if value else None,
        listing_date_checked=True,
    ))


def stats() -> dict:
    """Summarize local Parquet PIT lake coverage and disk footprint accurately across all partitions."""
    root = lake_root()
    meta_dir = root / "meta"
    bars_dir = root / "bars"
    val_dir = root / "valuations"
    fund_dir = root / "fundamentals"

    by_inst: dict[str, dict] = {}
    stock_bar_rows = 0
    stock_fund_rows = 0
    stock_val_rows = 0

    bulk_path = meta_dir / "_market_meta.json"
    if bulk_path.exists():
        try:
            bulk = json.loads(bulk_path.read_text(encoding="utf-8"))
            if isinstance(bulk, dict):
                for inst_key, m in bulk.items():
                    if isinstance(m, dict):
                        inst = str(m.get("instrument") or inst_key)
                        by_inst[inst] = dict(
                            instrument=inst,
                            bars_min=m.get("bars_min"),
                            bars_max=m.get("bars_max"),
                            bar_rows=int(m.get("bar_rows", 0)),
                            fundamental_rows=int(m.get("fundamental_rows", 0)),
                            valuation_rows=int(m.get("valuation_rows", 0)),
                            listing_date=m.get("listing_date"),
                            delisting_date=m.get("delisting_date"),
                        )
        except (ValueError, OSError):
            pass

    if meta_dir.exists():
        for path in sorted(meta_dir.glob("*.json")):
            if path.name == "_market_meta.json":
                continue
            try:
                m = json.loads(path.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            if not isinstance(m, dict):
                continue
            inst = m.get("instrument")
            if not inst:
                continue
            b_rows = int(m.get("bar_rows", 0))
            f_rows = int(m.get("fundamental_rows", 0))
            v_rows = int(m.get("valuation_rows", 0))
            stock_bar_rows += b_rows
            stock_fund_rows += f_rows
            stock_val_rows += v_rows
            existing = by_inst.get(str(inst), {})
            by_inst[str(inst)] = dict(
                instrument=str(inst),
                bars_min=m.get("bars_min") or existing.get("bars_min"),
                bars_max=m.get("bars_max") or existing.get("bars_max"),
                bar_rows=max(b_rows, int(existing.get("bar_rows", 0))),
                fundamental_rows=max(f_rows, int(existing.get("fundamental_rows", 0))),
                valuation_rows=max(v_rows, int(existing.get("valuation_rows", 0))),
                listing_date=m.get("listing_date") or existing.get("listing_date"),
                delisting_date=m.get("delisting_date") or existing.get("delisting_date"),
            )

    def _parquet_rows(path: Path) -> int:
        try:
            return int(pq.read_metadata(path).num_rows)
        except Exception:
            return 0

    tdx_day_files = 0
    tdx_bar_rows = 0
    tdx_dates: list[str] = []
    stock_bar_files = 0
    non_canonical_bar_files = 0
    if bars_dir.exists():
        for p in bars_dir.glob("*.parquet"):
            name = p.name
            if name.startswith("_tdx_day_") and len(name) == 25:
                tdx_day_files += 1
                tdx_bar_rows += _parquet_rows(p)
                ymd = name[9:17]
                if ymd.isdigit():
                    tdx_dates.append(f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}")
            else:
                stock_bar_files += 1
                stem = p.stem
                if not stem.startswith("CN_"):
                    non_canonical_bar_files += 1

    val_snapshot_files = 0
    val_snapshot_rows = 0
    val_dates: list[str] = []
    if val_dir.exists():
        for p in val_dir.glob("*.parquet"):
            name = p.name
            if name.startswith("_snapshot_val_") and len(name) == 30:
                val_snapshot_files += 1
                val_snapshot_rows += _parquet_rows(p)
                ymd = name[14:22]
                if ymd.isdigit():
                    val_dates.append(f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}")

    fund_quarter_files = 0
    fund_quarter_rows = 0
    fund_quarters: list[str] = []
    if fund_dir.exists():
        for p in sorted(fund_dir.glob("_q_*.parquet")):
            fund_quarter_files += 1
            fund_quarter_rows += _parquet_rows(p)
            fund_quarters.append(p.stem.replace("_q_", ""))

    total_bytes = 0
    if root.exists():
        for p in root.rglob("*"):
            if p.is_file():
                try:
                    total_bytes += p.stat().st_size
                except OSError:
                    pass

    instruments = [by_inst[k] for k in sorted(by_inst)]
    return dict(
        lake_root=str(root),
        instrument_count=len(instruments),
        total_bar_rows=stock_bar_rows + tdx_bar_rows,
        stock_bar_rows=stock_bar_rows,
        stock_bar_files=stock_bar_files,
        tdx_day_files=tdx_day_files,
        tdx_bar_rows=tdx_bar_rows,
        tdx_earliest_date=min(tdx_dates) if tdx_dates else None,
        tdx_latest_date=max(tdx_dates) if tdx_dates else None,
        total_fundamental_rows=stock_fund_rows + fund_quarter_rows,
        fundamental_quarter_files=fund_quarter_files,
        fundamental_quarters=fund_quarters,
        total_valuation_rows=stock_val_rows + val_snapshot_rows,
        valuation_snapshot_files=val_snapshot_files,
        valuation_latest_date=max(val_dates) if val_dates else None,
        non_canonical_bar_files=non_canonical_bar_files,
        total_bytes=total_bytes,
        instruments=instruments[:200],
    )

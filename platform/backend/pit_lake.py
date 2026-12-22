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

import pyarrow as pa
import pyarrow.parquet as pq

import snapshots

# Bumped on every in-process lake write so memoized readers can invalidate immediately.
write_generation = 0


def lake_root() -> Path:
    custom = os.environ.get("QUANTAI_PIT_LAKE_ROOT", "").strip()
    return Path(custom) if custom else (snapshots.ROOT / "_pit_lake")


def _safe_id(instrument: str) -> str:
    return instrument.replace(":", "_").replace("/", "_")


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    global write_generation
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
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


def _window_covered(meta: dict, min_key: str, max_key: str, start: date, end: date) -> bool:
    c_min, c_max = meta.get(min_key), meta.get(max_key)
    if not c_min or not c_max:
        return False
    try:
        return date.fromisoformat(c_min) <= start and date.fromisoformat(c_max) >= end
    except ValueError:
        return False


def missing_ranges(cached_min: str | None, cached_max: str | None, start: date, end: date) -> list[tuple[date, date]]:
    """Return missing (start, end) sub-windows not yet covered by `[cached_min, cached_max]`."""
    if not cached_min or not cached_max:
        return [(start, end)]
    try:
        c_min = date.fromisoformat(cached_min)
        c_max = date.fromisoformat(cached_max)
    except ValueError:
        return [(start, end)]
    gaps = []
    if start < c_min:
        gaps.append((start, min(end, c_min - timedelta(days=1))))
    if end > c_max:
        gaps.append((max(start, c_max + timedelta(days=1)), end))
    return [(a, b) for a, b in gaps if a <= b]


def load_bars(instrument: str, start: date, end: date) -> list[dict] | None:
    """Return cached bars for `[start, end]` if that requested window is covered, else `None`."""
    meta = read_meta(instrument)
    if not _window_covered(meta, "bars_min", "bars_max", start, end):
        return None
    s_iso, e_iso = start.isoformat(), end.isoformat()
    rows = _read_parquet(bars_path(instrument))
    return [r for r in rows if s_iso <= str(r["date"])[:10] <= e_iso]


def merge_bars(instrument: str, new_rows: list[dict], covered_start: date, covered_end: date) -> list[dict]:
    """Merge `new_rows` into cached Parquet bars (deduped by date) and expand covered range."""
    existing = _read_parquet(bars_path(instrument))
    by_date = {str(r["date"])[:10]: r for r in existing}
    for row in new_rows:
        by_date[str(row["date"])[:10]] = row
    merged = [by_date[d] for d in sorted(by_date)]
    if merged:
        _write_parquet(bars_path(instrument), merged)
    meta = read_meta(instrument)
    old_min = date.fromisoformat(meta["bars_min"]) if meta.get("bars_min") else covered_start
    old_max = date.fromisoformat(meta["bars_max"]) if meta.get("bars_max") else covered_end
    write_meta(instrument, dict(
        bars_min=min(old_min, covered_start).isoformat(),
        bars_max=max(old_max, covered_end).isoformat(),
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
    """Summarize local Parquet PIT lake coverage and disk footprint."""
    root = lake_root()
    meta_dir = root / "meta"
    instruments = []
    total_bars = 0
    total_funds = 0
    total_vals = 0
    if meta_dir.exists():
        for path in sorted(meta_dir.glob("*.json")):
            try:
                m = json.loads(path.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            total_bars += int(m.get("bar_rows", 0))
            total_funds += int(m.get("fundamental_rows", 0))
            total_vals += int(m.get("valuation_rows", 0))
            instruments.append(dict(
                instrument=m.get("instrument"),
                bars_min=m.get("bars_min"),
                bars_max=m.get("bars_max"),
                bar_rows=int(m.get("bar_rows", 0)),
                fundamental_rows=int(m.get("fundamental_rows", 0)),
                valuation_rows=int(m.get("valuation_rows", 0)),
                listing_date=m.get("listing_date"),
                delisting_date=m.get("delisting_date"),
            ))
    total_bytes = 0
    if root.exists():
        for p in root.rglob("*"):
            if p.is_file():
                try:
                    total_bytes += p.stat().st_size
                except OSError:
                    pass
    return dict(
        lake_root=str(root),
        instrument_count=len(instruments),
        total_bar_rows=total_bars,
        total_fundamental_rows=total_funds,
        total_valuation_rows=total_vals,
        total_bytes=total_bytes,
        instruments=instruments[:200],
    )

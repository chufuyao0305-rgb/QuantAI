"""Asynchronous, mutex-guarded background job runner for PIT Data Lake operations.

Prevents long-running full-market syncs (TDX daily packages, Eastmoney quarterly
fundamentals, industry backfill, benchmark sync, reference rebuild) from blocking
FastAPI request handlers or racing on Parquet/meta writes.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import threading
import time
from typing import Any, Callable
from uuid import uuid4

import pit_lake

VALID_KINDS = (
    "sync_market",
    "sync_universe",
    "sync_fundamentals",
    "sync_industries",
    "sync_benchmarks",
    "sync_catalog",
    "rebuild_reference",
    "sync_moneyflow",
    "backfill_history",
)

_lock = threading.Lock()
_running_keys: set[tuple[str, str]] = set()
_MAX_HISTORY = 50


def _jobs_path() -> Path:
    return pit_lake.lake_root() / "_jobs.json"


def _load_jobs() -> list[dict]:
    path = _jobs_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (ValueError, OSError):
        return []


def _save_jobs(items: list[dict]) -> None:
    pit_lake._atomic_write_bytes(
        _jobs_path(),
        json.dumps(items[:_MAX_HISTORY], ensure_ascii=False).encode("utf-8"),
    )


def list_jobs(space_id: str, limit: int = 20) -> list[dict]:
    with _lock:
        items = [j for j in _load_jobs() if j.get("workspace_id") == space_id]
        return items[:max(1, min(limit, _MAX_HISTORY))]


def _update_job(job_id: str, **updates) -> None:
    with _lock:
        items = _load_jobs()
        for item in items:
            if item.get("job_id") == job_id:
                item.update(updates)
                break
        _save_jobs(items)


def _execute_kind(kind: str, params: dict, *, db_callback: Callable[[], Any] | None = None) -> dict:
    import pit_lake_engine
    import pit_lake_reference
    import pit_fundamentals_lake

    if kind == "sync_market":
        start_d = date.fromisoformat(str(params["start_date"]))
        end_d = date.fromisoformat(str(params["end_date"]))
        res = pit_lake_engine.sync_market_tdx_range(
            start_d,
            end_d,
            refresh_meta=bool(params.get("refresh_meta", True)),
            force=bool(params.get("force", False)),
            download_workers=min(max(int(params.get("workers", 2)), 1), 4),
        )
        if db_callback is not None:
            try:
                res["catalog_sync"] = db_callback()
            except Exception:
                pass
        return dict(
            synced_days=len(res.get("synced_days") or []),
            skipped_cached=len(res.get("skipped_cached") or []),
            skipped_holidays=len(res.get("skipped_holidays") or []),
            failed_days=len(res.get("failed_days") or []),
            total_rows_written=res.get("total_rows_written", 0),
            valuations_written=res.get("valuations_written", 0),
            latest_trade_date=res.get("latest_trade_date"),
            reference_rebuilt=res.get("reference_rebuilt", False),
        )

    if kind == "sync_universe":
        codes = list(params.get("codes") or [])
        start_d = date.fromisoformat(str(params["start_date"]))
        end_d = date.fromisoformat(str(params["end_date"]))
        res = pit_lake_engine.sync_universe_incremental(codes, start_d, end_d)
        return dict(
            requested=res.get("requested", 0),
            synced=res.get("synced", 0),
            skipped_up_to_date=res.get("skipped_up_to_date", 0),
            empty_count=res.get("empty_count", 0),
            failed_count=res.get("failed_count", 0),
            rows_written=res.get("rows_written", 0),
        )

    if kind == "sync_fundamentals":
        start_year = int(params.get("start_year", 2022))
        end_year = int(params.get("end_year", date.today().year))
        force = bool(params.get("force", False))
        today = date.today()
        quarters: list[tuple[int, int]] = []
        for y in range(start_year, end_year + 1):
            for q in (1, 2, 3, 4):
                q_end = date(y, q * 3, 31 if q in (1, 4) else 30)
                if q_end <= today:
                    quarters.append((y, q))
        return pit_fundamentals_lake.sync_quarters_eastmoney(quarters, force=force)

    if kind == "sync_industries":
        import market_overview
        import official_market_data as omd

        refresh_sw = bool(params.get("refresh_sw", False))
        max_fetch = min(max(int(params.get("max_fetch", 80)), 0), 300)
        sw_refreshed = False
        if refresh_sw or not omd.load_sw_history():
            omd.fetch_sw_industry_history()
            sw_refreshed = True
        panel = pit_lake_engine.query_lake_cross_section()
        symbols = [str(x["instrument_id"]) for x in (panel.get("items") or []) if x.get("instrument_id")]
        res = omd.sync_missing_industries(symbols, max_fetch=max_fetch)
        catalog_updated = 0
        if db_callback is not None:
            try:
                catalog_updated = int(db_callback() or 0)
            except Exception:
                catalog_updated = 0
        pit_lake_engine.clear_cross_section_cache()
        market_overview.clear_cache()
        return dict(sw_refreshed=sw_refreshed, catalog_updated=catalog_updated, **res)

    if kind == "sync_benchmarks":
        import official_constituents as oc
        import official_market_data as omd

        index_code = str(params.get("index_code") or "000300")
        end_d = date.fromisoformat(str(params["end_date"])) if params.get("end_date") else date.today()
        start_d = end_d - timedelta(days=90)
        try:
            daily = omd.refresh_benchmark_daily(index_code, start_d.isoformat(), end_d.isoformat())
        except Exception:
            daily = []
        res = oc.sync_benchmark_sector_inputs(
            index_code,
            end_date=end_d.isoformat(),
            sleep_seconds=0.05,
            prefer_lake=bool(params.get("prefer_lake", True)),
        )
        res["benchmark_daily_rows"] = len(daily)
        return res

    if kind == "sync_catalog":
        if db_callback is None:
            raise ValueError("CATALOG_CALLBACK_MISSING")
        return db_callback()

    if kind == "rebuild_reference":
        manifest = pit_lake_reference.build()
        pit_lake_engine.invalidate_cross_section_cache()
        return manifest

    if kind == "sync_moneyflow":
        import pit_moneyflow_lake
        td = date.fromisoformat(str(params["trade_date"])) if params.get("trade_date") else None
        margin_res: dict[str, Any] = dict(rows_written=0, error=None)
        try:
            mf_res = pit_moneyflow_lake.sync_daily_moneyflow(td)
        except ValueError as exc:
            if str(exc) != "MONEYFLOW_SESSION_MISMATCH" or not bool(params.get("include_margin", True)):
                raise
            mf_res = dict(trade_date=None, rows_written=0, error=str(exc))
        if bool(params.get("include_margin", True)):
            try:
                margin_res = pit_moneyflow_lake.sync_margin_data(td)
            except Exception as exc:
                margin_res = dict(rows_written=0, error=str(exc)[:180])
        return dict(
            moneyflow=mf_res,
            margin=margin_res,
            moneyflow_rows=mf_res.get("rows_written", 0),
            margin_rows=margin_res.get("rows_written", 0),
            trade_date=mf_res.get("trade_date"),
        )

    if kind == "backfill_history":
        import official_constituents as oc
        start_d = date.fromisoformat(str(params.get("start_date") or "2015-01-01"))
        end_d = date.fromisoformat(str(params.get("end_date") or "2021-12-31"))
        codes = [str(c).strip() for c in (params.get("codes") or []) if str(c).strip()]
        universe_preset = str(params.get("preset") or "000300")
        max_instruments = min(max(int(params.get("max_instruments", 60)), 1), 500)
        if not codes:
            snap_dates = oc.list_weight_snapshots(universe_preset)
            if snap_dates:
                snap = oc.load_weight_snapshot(universe_preset, snap_dates[-1])
                if snap and isinstance(snap.get("constituents"), list):
                    codes = [str(c.get("code") or c.get("symbol") or "") for c in snap["constituents"] if c.get("code") or c.get("symbol")]
            if not codes:
                panel = pit_lake_engine.query_lake_cross_section()
                codes = [str(x["instrument_id"]) for x in (panel.get("items") or [])[:max_instruments] if x.get("instrument_id")]
        codes = codes[:max_instruments]
        res = pit_lake_engine.sync_universe_incremental(
            codes,
            start_d,
            end_d,
            max_instruments=max_instruments,
        )
        return dict(
            preset=universe_preset,
            start_date=start_d.isoformat(),
            end_date=end_d.isoformat(),
            requested=res.get("requested", 0),
            synced=res.get("synced", 0),
            skipped_up_to_date=res.get("skipped_up_to_date", 0),
            failed_count=res.get("failed_count", 0),
            rows_written=res.get("rows_written", 0),
        )

    raise ValueError("INVALID_JOB_KIND")


def submit_job(
    space_id: str,
    user_id: str,
    kind: str,
    params: dict,
    *,
    db_callback: Callable[[], Any] | None = None,
) -> dict:
    """Enqueue an asynchronous data-lake job with per-(workspace, kind) mutex protection."""
    if kind not in VALID_KINDS:
        raise ValueError("INVALID_JOB_KIND")

    run_key = (space_id, kind)
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    job_id = str(uuid4())
    record = dict(
        job_id=job_id,
        workspace_id=space_id,
        user_id=user_id,
        kind=kind,
        params=params,
        status="queued",
        created_at=now_iso,
        started_at=None,
        finished_at=None,
        elapsed_sec=None,
        result=None,
        error=None,
    )

    with _lock:
        if run_key in _running_keys:
            raise RuntimeError("JOB_ALREADY_RUNNING")
        _running_keys.add(run_key)
        items = _load_jobs()
        items.insert(0, record)
        _save_jobs(items)

    def _runner():
        t0 = time.monotonic()
        _update_job(
            job_id,
            status="running",
            started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        try:
            result = _execute_kind(kind, params, db_callback=db_callback)
            _update_job(
                job_id,
                status="succeeded",
                finished_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                elapsed_sec=round(time.monotonic() - t0, 2),
                result=result,
                error=None,
            )
        except Exception as exc:
            _update_job(
                job_id,
                status="failed",
                finished_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                elapsed_sec=round(time.monotonic() - t0, 2),
                error=str(exc)[:300],
            )
        finally:
            with _lock:
                _running_keys.discard(run_key)

    thread = threading.Thread(target=_runner, name=f"pit-lake-job-{kind}", daemon=True)
    thread.start()
    return record

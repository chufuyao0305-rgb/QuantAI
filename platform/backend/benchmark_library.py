"""Traceable multi-benchmark series for A-share research reports.

Index bars come from the recorded Tencent public daily archive
(`fixtures/real_index_benchmarks.json`). CSI 300 / CSI 500 / CSI 1000 and the
SSE Composite are price indices, not total-return series. Missing sessions are
never filled with zeros.
"""
from hashlib import sha256
import json
import math
from pathlib import Path

FIXTURE = Path(__file__).parent / "fixtures" / "real_index_benchmarks.json"
ARCHIVE_SHA256 = "8f240ea6ff5d4c1afcc4e944db76009a58ab179d7415ec5397ff29443f338c27"

CATALOG = (
    dict(code="000300.SH", name="沪深300", kind="index", return_basis="price_index"),
    dict(code="000905.SH", name="中证500", kind="index", return_basis="price_index"),
    dict(code="000852.SH", name="中证1000", kind="index", return_basis="price_index"),
    dict(code="000001.SH", name="上证指数", kind="index", return_basis="price_index"),
    dict(code="equal_weight_universe_close_to_close", name="股票池等权", kind="universe",
         return_basis="equal_weight_close_to_close"),
)

INDEX_CODES = tuple(item["code"] for item in CATALOG if item["kind"] == "index")


def archive_digest(path=None):
    payload = json.loads(Path(path or FIXTURE).read_text(encoding="utf-8"))
    canonical = json.dumps({k: v["bars"] for k, v in payload["indices"].items()},
                           ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(canonical.encode()).hexdigest()


def load(path=None):
    payload = json.loads(Path(path or FIXTURE).read_text(encoding="utf-8"))
    digest = archive_digest(path or FIXTURE)
    if digest != ARCHIVE_SHA256 or payload.get("content_sha256") != ARCHIVE_SHA256:
        raise ValueError("BENCHMARK_ARCHIVE_DIGEST_MISMATCH")
    if payload.get("return_basis") != "price_index":
        raise ValueError("BENCHMARK_RETURN_BASIS_UNEXPECTED")
    return payload


def _finite(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def index_closes(code, archive=None):
    payload = archive or load()
    entry = payload["indices"].get(code)
    if not entry:
        return {}
    closes = {}
    for bar in entry["bars"]:
        close = _finite(bar.get("close"))
        if close is None:
            continue
        closes[str(bar["date"])[:10]] = close
    return closes


def universe_closes(source_bars):
    by_day = {}
    for bar in source_bars or []:
        inst = bar.get("instrument") or bar.get("instrument_id")
        day = str(bar.get("date") or bar.get("datetime"))[:10]
        close = _finite(bar.get("close"))
        if not inst or not day or close is None:
            continue
        by_day.setdefault(day, {})[str(inst)] = close
    return by_day


def _previous_day(calendar, day):
    if day not in calendar:
        return None
    idx = calendar.index(day)
    return calendar[idx - 1] if idx > 0 else None


def align_index(code, sessions, archive=None):
    """Align a price-index close series to strategy session dates.

    The first session needs a previous close on the index calendar. Any missing
    close leaves the series incomplete; callers must not treat gaps as zero.
    """
    payload = archive or load()
    closes = index_closes(code, payload)
    calendar = sorted(closes)
    missing = []
    points = []
    for day in sessions:
        close = closes.get(day)
        prev = _previous_day(calendar, day)
        prev_close = closes.get(prev) if prev else None
        if close is None or prev_close is None:
            missing.append(day)
            points.append(dict(date=day, close=close, previous_date=prev, previous_close=prev_close,
                               session_return=None, reason="BENCHMARK_SESSION_MISSING"))
            continue
        points.append(dict(date=day, close=close, previous_date=prev, previous_close=prev_close,
                           session_return=close / prev_close - 1, reason=None))
    complete = not missing and bool(sessions)
    total = None
    if complete:
        first_prev = points[0]["previous_close"]
        last_close = points[-1]["close"]
        total = last_close / first_prev - 1
    meta = next(item for item in CATALOG if item["code"] == code)
    return dict(
        code=code, name=meta["name"], kind="index", return_basis="price_index",
        total_return_basis="not_available",
        source=payload.get("source"), provider=payload.get("provider"),
        archive_sha256=ARCHIVE_SHA256,
        alignment=dict(start=sessions[0] if sessions else None, end=sessions[-1] if sessions else None,
                       sessions=len(sessions), previous_close_required=True),
        missing=dict(policy="no_zero_fill", dates=missing, count=len(missing)),
        complete=complete, total_return=total, points=points,
        reason=None if complete else ("BENCHMARK_EMPTY_WINDOW" if not sessions else "BENCHMARK_SESSION_MISSING"),
    )


def align_equal_weight(sessions, source_bars, expected_names=None):
    """Equal-weight close-to-close return of the frozen universe. No zero fill."""
    by_day = universe_closes(source_bars)
    calendar = sorted(by_day)
    names = set(expected_names) if expected_names else None
    missing = []
    points = []
    for day in sessions:
        prev = _previous_day(calendar, day)
        today = by_day.get(day) or {}
        yesterday = by_day.get(prev) if prev else {}
        if names is not None:
            today = {k: v for k, v in today.items() if k in names}
            yesterday = {k: v for k, v in yesterday.items() if k in names}
        common = sorted(set(today) & set(yesterday))
        if not prev or not common:
            missing.append(day)
            points.append(dict(date=day, close=None, previous_date=prev, session_return=None,
                               constituents=len(common), reason="BENCHMARK_SESSION_MISSING"))
            continue
        ret = sum(today[name] / yesterday[name] - 1 for name in common) / len(common)
        points.append(dict(date=day, close=None, previous_date=prev, session_return=ret,
                           constituents=len(common), reason=None))
    complete = not missing and bool(sessions)
    total = None
    if complete:
        wealth = 1.0
        for point in points:
            wealth *= 1 + point["session_return"]
        total = wealth - 1
    return dict(
        code="equal_weight_universe_close_to_close", name="股票池等权", kind="universe",
        return_basis="equal_weight_close_to_close", total_return_basis="not_available",
        source="frozen_prediction_universe_closes", provider="registered_pit_snapshot",
        archive_sha256=None,
        alignment=dict(start=sessions[0] if sessions else None, end=sessions[-1] if sessions else None,
                       sessions=len(sessions), previous_close_required=True),
        missing=dict(policy="no_zero_fill", dates=missing, count=len(missing)),
        complete=complete, total_return=total, points=points,
        reason=None if complete else ("BENCHMARK_EMPTY_WINDOW" if not sessions else "BENCHMARK_SESSION_MISSING"),
    )


def attach_all(sessions, source_bars, expected_names=None, archive=None):
    payload = archive or load()
    series = [align_equal_weight(sessions, source_bars, expected_names)]
    for code in INDEX_CODES:
        series.append(align_index(code, sessions, payload))
    return dict(
        default="equal_weight_universe_close_to_close",
        catalog=[dict(item) for item in CATALOG],
        archive=dict(source=payload.get("source"), provider=payload.get("provider"),
                     recorded_at=payload.get("recorded_at"), captured_at=payload.get("captured_at"),
                     start=payload.get("start"), end=payload.get("end"),
                     return_basis=payload.get("return_basis"),
                     restrictions=payload.get("restrictions"),
                     content_sha256=payload.get("content_sha256")),
        series=series,
    )


def lookup(bundle, code):
    for item in bundle.get("series") or []:
        if item.get("code") == code:
            return item
    return None

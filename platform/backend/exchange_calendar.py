"""Traceable, exchange-keyed A-share trading calendar.

Sessions come from an archived baostock `query_trade_dates` capture. Weekdays
and the union of observed bars are never treated as a complete calendar.
"""
from __future__ import annotations

from datetime import date
from hashlib import sha256
import json
from pathlib import Path

FIXTURE = Path(__file__).parent / "fixtures" / "cn_exchange_calendar.json"
EXCHANGES = ("SH", "SZ", "BJ")


def _canonical(payload: dict) -> bytes:
    body = {k: v for k, v in payload.items() if k != "content_sha256"}
    return json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def load(path: Path | None = None) -> dict:
    target = Path(path) if path else FIXTURE
    if not target.is_file():
        raise ValueError("CALENDAR_UNVERIFIED")
    payload = json.loads(target.read_text(encoding="utf-8"))
    digest = sha256(_canonical(payload)).hexdigest()
    if payload.get("content_sha256") != digest:
        raise ValueError("CALENDAR_INTEGRITY_FAILED")
    if payload.get("source") != "baostock.query_trade_dates":
        raise ValueError("CALENDAR_UNVERIFIED")
    exchanges = payload.get("exchanges") or {}
    if any(ex not in exchanges or not exchanges[ex].get("sessions") for ex in EXCHANGES):
        raise ValueError("CALENDAR_UNVERIFIED")
    return payload


def version_id(calendar: dict | None = None) -> str:
    calendar = calendar or load()
    return calendar["content_sha256"]


def sessions(exchange: str, start: str | date | None = None, end: str | date | None = None,
             calendar: dict | None = None) -> list[str]:
    calendar = calendar or load()
    key = str(exchange or "").upper()
    if key not in EXCHANGES:
        raise ValueError("CALENDAR_EXCHANGE_UNKNOWN")
    days = list(calendar["exchanges"][key]["sessions"])
    start_s = str(start)[:10] if start else None
    end_s = str(end)[:10] if end else None
    if start_s:
        days = [d for d in days if d >= start_s]
    if end_s:
        days = [d for d in days if d <= end_s]
    return days


def is_session(exchange: str, day: str | date, calendar: dict | None = None) -> bool:
    calendar = calendar or load()
    key = str(exchange or "").upper()
    if key not in EXCHANGES:
        return False
    return str(day)[:10] in set(calendar["exchanges"][key]["sessions"])


def coverage(start: str | date, end: str | date, calendar: dict | None = None) -> dict:
    calendar = calendar or load()
    start_s, end_s = str(start)[:10], str(end)[:10]
    covered = calendar["start_date"] <= start_s and end_s <= calendar["end_date"]
    counts = {ex: len(sessions(ex, start_s, end_s, calendar)) for ex in EXCHANGES}
    return dict(
        verified=covered,
        version=version_id(calendar),
        source=calendar["source"],
        captured_at=calendar["captured_at"],
        start_date=calendar["start_date"],
        end_date=calendar["end_date"],
        session_counts=counts,
        reason=None if covered else "CALENDAR_RANGE_UNCOVERED",
    )


def exchange_of(instrument: str) -> str:
    parts = str(instrument or "").split(":")
    if len(parts) == 3 and parts[1] in EXCHANGES:
        return parts[1]
    raise ValueError("REAL_A_SHARE_REQUIRED")

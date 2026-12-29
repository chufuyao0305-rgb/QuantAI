"""Intraday market quote SSE stream with automatic PIT-lake fallback.

Streams structured JSON frames (`event: quote`, `event: heartbeat`, `event: done`)
over Server-Sent Events (`text/event-stream`). When live Zhitu token is configured
and `allow_live=True`, fetches on-demand live snapshots; otherwise falls back cleanly
to the latest local PIT-lake close snapshots so UI tickers and offline tests always work.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import time
from typing import Any, Callable, Iterator

import pit_lake_engine

MAX_SYMBOLS = 20
DEFAULT_INTERVAL_SECONDS = 3.0
MIN_INTERVAL_SECONDS = 1.0
MAX_INTERVAL_SECONDS = 30.0
MAX_EVENTS_CAP = 60


def normalize_symbols(raw: str | list[str] | None) -> list[str]:
    if not raw:
        return []
    parts = raw.split(",") if isinstance(raw, str) else raw
    out: list[str] = []
    for item in parts:
        sym = str(item or "").strip().upper()
        if sym and sym not in out:
            out.append(sym)
        if len(out) >= MAX_SYMBOLS:
            break
    return out


def _provider_code_from_symbol(sym: str) -> str | None:
    if sym.startswith("CN:") and len(sym.split(":")) == 3:
        _, exch, code = sym.split(":")
        return f"{code}.{exch}"
    if "." in sym and len(sym.split(".")[0]) == 6:
        return sym
    if len(sym) == 6 and sym.isdigit():
        if sym.startswith(("60", "68", "90")):
            exch = "SH"
        elif sym.startswith(("4", "8", "92")):
            exch = "BJ"
        else:
            exch = "SZ"
        return f"{sym}.{exch}"
    return None


def build_quote_frame(
    symbols: list[str],
    *,
    allow_live: bool = False,
    live_fetcher: Callable[[str], dict[str, Any]] | None = None,
    lake_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Assemble one snapshot frame for the requested symbols."""
    now_iso = datetime.now(timezone.utc).isoformat()
    quotes: list[dict[str, Any]] = []
    mode = "lake_snapshot"

    # Try local PIT lake first as fast baseline / fallback map
    lake_map: dict[str, dict[str, Any]] = {}
    try:
        rows = lake_rows if lake_rows is not None else pit_lake_engine.query_lake_cross_section(
            include_fundamentals=False).get("items", [])
        for row in rows:
            for key in (row.get("code"), row.get("instrument_id"), row.get("symbol")):
                if key:
                    skey = str(key).upper()
                    lake_map[skey] = row
                    pcode = _provider_code_from_symbol(skey)
                    if pcode:
                        lake_map[pcode] = row
    except Exception:
        lake_map = {}

    target_symbols = symbols
    if not target_symbols:
        unique = {str(r.get("instrument_id") or r.get("code")): r for r in lake_map.values()
                  if (r.get("instrument_id") or r.get("code")) and not r.get("suspended")}
        target_symbols = sorted(unique, key=lambda k: (-float(unique[k].get("turnover") or 0), k))[:10]

    batch: dict[str, dict[str, Any]] = {}
    if allow_live and live_fetcher is None and target_symbols:
        import market_data
        try:
            batch = market_data.live_quotes([_provider_code_from_symbol(s) or s for s in target_symbols])
        except Exception:
            batch = {}

    for sym in target_symbols:
        live_row = None
        if allow_live:
            provider_code = _provider_code_from_symbol(sym)
            if provider_code:
                try:
                    if live_fetcher is not None:
                        live_row = live_fetcher(provider_code)
                    else:
                        q = batch.get(market_data.normalize_key(provider_code) or "")
                        if q:
                            live_row = dict(q, previous_close=q["prev_close"], volume_shares=q.get("volume"),
                                            amount_cny=q.get("amount"), provider_code=provider_code,
                                            source_id="tencent_realtime")
                except Exception:
                    live_row = None

        if live_row and live_row.get("price") is not None:
            mode = "live"
            quotes.append(
                {
                    "symbol": sym,
                    "provider_code": live_row.get("provider_code"),
                    "price": live_row.get("price"),
                    "open": live_row.get("open"),
                    "high": live_row.get("high"),
                    "low": live_row.get("low"),
                    "prev_close": live_row.get("previous_close"),
                    "change": live_row.get("change"),
                    "change_pct": live_row.get("change_pct"),
                    "volume": live_row.get("volume_shares"),
                    "amount": live_row.get("amount_cny"),
                    "as_of": live_row.get("as_of"),
                    "source": live_row.get("source_id", "tencent_realtime"),
                    "live": True,
                }
            )
            continue

        cached = lake_map.get(sym)
        if not cached:
            pcode = _provider_code_from_symbol(sym)
            if pcode:
                cached = lake_map.get(pcode)
        if cached:
            close = cached.get("close")
            ret1 = cached.get("return_1") if cached.get("return_1") is not None else cached.get("ret_1d")
            quotes.append(
                {
                    "symbol": sym,
                    "provider_code": cached.get("code") or _provider_code_from_symbol(sym),
                    "price": close,
                    "open": cached.get("open"),
                    "high": cached.get("high"),
                    "low": cached.get("low"),
                    "prev_close": None,
                    "change": None,
                    "change_pct": round(float(ret1) * 100.0, 4) if ret1 is not None else None,
                    "volume": cached.get("volume"),
                    "amount": cached.get("turnover") if cached.get("turnover") is not None else cached.get("amount"),
                    "as_of": cached.get("trade_date") or cached.get("as_of"),
                    "source": "pit_lake",
                    "live": False,
                }
            )

    live_count = sum(1 for q in quotes if q["live"])
    if 0 < live_count < len(quotes):
        mode = "partial_live"
    return {
        "ts": now_iso,
        "mode": mode,
        "live_count": live_count,
        "count": len(quotes),
        "items": quotes,
    }


def format_sse(event: str, payload: dict[str, Any], event_id: int | None = None) -> str:
    lines: list[str] = []
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event}")
    lines.append(f"data: {json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}")
    return "\n".join(lines) + "\n\n"


def stream_quotes(
    symbols: list[str],
    *,
    interval_seconds: float = DEFAULT_INTERVAL_SECONDS,
    max_events: int = 20,
    allow_live: bool = False,
    live_fetcher: Callable[[str], dict[str, Any]] | None = None,
    lake_rows: list[dict[str, Any]] | None = None,
    sleeper: Callable[[float], None] = time.sleep,
) -> Iterator[str]:
    """Bounded SSE generator emitting quote frames and a terminal done frame."""
    bounded_interval = max(MIN_INTERVAL_SECONDS, min(MAX_INTERVAL_SECONDS, float(interval_seconds)))
    bounded_events = max(1, min(MAX_EVENTS_CAP, int(max_events)))
    for seq in range(1, bounded_events + 1):
        frame = build_quote_frame(
            symbols,
            allow_live=allow_live,
            live_fetcher=live_fetcher,
            lake_rows=lake_rows,
        )
        frame["seq"] = seq
        yield format_sse("quote", frame, event_id=seq)
        if seq < bounded_events:
            sleeper(bounded_interval)
    yield format_sse("done", {"events": bounded_events, "ts": datetime.now(timezone.utc).isoformat()})

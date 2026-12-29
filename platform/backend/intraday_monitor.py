"""Lightweight A-share intraday monitor for focus stocks (holdings + watchlist + strategy top picks).

Runs only during A-share continuous trading hours (Mon-Fri 09:30-11:30, 13:00-15:00 Asia/Shanghai)
unless `force=True` is passed. Uses Tencent's fast single-request batch quote endpoint (`qt.gtimg.cn`),
applies per-(workspace, trade_date, instrument_id, event_kind) DB deduplication so each alert fires
at most once per session, and pushes clean WeCom/Feishu Markdown cards via `alert_webhooks`.

Weekday holidays are detected from the quotes themselves: on a closed day every quote still carries
the previous session's timestamp, so the scan reports `market_closed` instead of replaying old moves.

Move thresholds are main-board baselines scaled by each stock's daily price limit (read from the quote),
and moves escalate through tiers (move, deep move, limit) so a slide toward limit-down is not silenced
by the first alert of the day. A watchdog in a separate process reports when scans stop running.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, time as dtime, timedelta
import json
import logging
import re
import threading
from typing import Callable
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from sqlalchemy import text

import alert_webhooks
import news_entity_linker

LOG = logging.getLogger(__name__)
SH_TZ = ZoneInfo("Asia/Shanghai")
QUOTE_MAX_AGE_MINUTES = 10
MAIN_BOARD_LIMIT_PCT = 10.0
DEEP_MOVE_FACTOR = 1.75
# Per direction, higher index = more severe; a tier is pushed only if nothing at or above it fired today.
TIERS = {
    "down": ("drop", "drop_deep", "limit_down"),
    "up": ("surge", "surge_strong", "limit_up"),
}
TIER_OF = {kind: (direction, rank) for direction, kinds in TIERS.items() for rank, kind in enumerate(kinds)}
PRICE_EVENTS = frozenset({"stop_loss", "take_profit", "trailing_stop", "limit_down", "limit_up"})
WATCHDOG_GRACE_MINUTES = 5
WATCHDOG_INTERVAL_SECONDS = 60


class IntradayScanRequest(BaseModel, extra="forbid"):
    drop_pct: float = Field(default=4.0, ge=0.5, le=20.0)
    surge_pct: float = Field(default=5.0, ge=0.5, le=20.0)
    stop_loss_prices: dict[str, float] = Field(default_factory=dict)
    take_profit_prices: dict[str, float] = Field(default_factory=dict)
    auto_cost_stop_loss_pct: float | None = Field(default=None, ge=1.0, le=30.0)
    trailing_stop_pct: float | None = Field(default=None, ge=1.0, le=30.0)
    trailing_lookback_days: int = Field(default=20, ge=5, le=120)
    max_codes: int = Field(default=25, ge=1, le=50)
    push_webhook: bool = True
    force: bool = True


def is_a_share_trading_time(now_cn: datetime | None = None) -> bool:
    """Return True iff `now_cn` falls within A-share trading sessions (Mon-Fri 09:30-11:30, 13:00-15:00 CST)."""
    dt = (now_cn.astimezone(SH_TZ) if now_cn is not None else datetime.now(SH_TZ))
    if dt.weekday() >= 5:
        return False
    t = dt.time()
    morning = dtime(9, 30) <= t <= dtime(11, 30)
    afternoon = dtime(13, 0) <= t <= dtime(15, 0)
    return morning or afternoon


def _inst_to_qt_code(inst_id: str) -> str | None:
    raw = str(inst_id or "").strip().upper()
    m = re.fullmatch(r"CN:(SH|SZ|BJ):(\d{6})", raw)
    if m:
        return f"{m.group(1).lower()}{m.group(2)}"
    m2 = re.fullmatch(r"(\d{6})\.(SH|SZ|BJ)", raw)
    if m2:
        return f"{m2.group(2).lower()}{m2.group(1)}"
    return None


def _qt_to_inst_id(qt_code: str) -> str | None:
    m = re.fullmatch(r"(sh|sz|bj)(\d{6})", str(qt_code or "").strip().lower())
    if not m:
        return None
    return f"CN:{m.group(1).upper()}:{m.group(2)}"


def _to_float(val: str) -> float | None:
    try:
        x = float(val)
        return x if x == x else None
    except (TypeError, ValueError):
        return None


def parse_tencent_qt_payload(raw_text: str) -> list[dict]:
    """Parse `qt.gtimg.cn` semicolon-separated quote lines into structured dicts."""
    quotes: list[dict] = []
    for line in str(raw_text or "").splitlines():
        line = line.strip()
        if not line or "=" not in line:
            continue
        lhs, _, rhs = line.partition("=")
        m_code = re.search(r"v_((?:sh|sz|bj)\d{6})", lhs)
        if not m_code:
            continue
        inst_id = _qt_to_inst_id(m_code.group(1))
        if not inst_id:
            continue
        body = rhs.strip().strip(";").strip('"')
        parts = body.split("~")
        if len(parts) < 38:
            continue
        price = _to_float(parts[3])
        prev_close = _to_float(parts[4])
        change_pct = _to_float(parts[32])
        if price is None or price <= 0:
            continue
        if change_pct is None and prev_close and prev_close > 0:
            change_pct = round((price / prev_close - 1.0) * 100.0, 2)
        stamp = parts[30].strip()
        quote_at = None
        if re.fullmatch(r"\d{14}", stamp):
            try:
                quote_at = datetime.strptime(stamp, "%Y%m%d%H%M%S").replace(tzinfo=SH_TZ).isoformat()
            except ValueError:
                quote_at = None
        quotes.append(dict(
            instrument_id=inst_id,
            name=parts[1].strip(),
            price=round(price, 4),
            prev_close=round(prev_close, 4) if prev_close else None,
            change_pct=round(float(change_pct or 0.0), 2),
            high=_to_float(parts[33]),
            low=_to_float(parts[34]),
            amount_wan=_to_float(parts[37]),
            limit_up=_to_float(parts[47]) if len(parts) > 48 else None,
            limit_down=_to_float(parts[48]) if len(parts) > 48 else None,
            quote_time=stamp,
            quote_at=quote_at,
            open=_to_float(parts[5]),
            volume_shares=(_to_float(parts[6]) or 0.0) * (1 if inst_id.startswith("CN:SH:68") else 100),
            turnover_pct=_to_float(parts[38]) if len(parts) > 38 else None,
            pe_ttm=_to_float(parts[39]) if len(parts) > 39 else None,
            mcap_yi=_to_float(parts[45]) if len(parts) > 45 else None,
            pb=_to_float(parts[46]) if len(parts) > 46 else None,
        ))
    return quotes


def board_limit_pct(quote: dict) -> float:
    """Daily price limit in percent: from the exchange limit price when quoted, else inferred from the code."""
    prev = quote.get("prev_close")
    up = quote.get("limit_up")
    if prev and up and float(prev) > 0 and float(up) > float(prev):
        return float(round((float(up) / float(prev) - 1.0) * 100.0))
    m = re.fullmatch(r"CN:(SH|SZ|BJ):(\d{6})", str(quote.get("instrument_id") or ""))
    if not m:
        return MAIN_BOARD_LIMIT_PCT
    market, digits = m.groups()
    if market == "BJ":
        return 30.0
    if digits.startswith(("300", "301", "688", "689")):
        return 20.0
    return MAIN_BOARD_LIMIT_PCT


def _move_tier(change_pct: float, base_pct: float, limit_pct: float) -> tuple[int, float] | None:
    """Return (rank, threshold_pct) of the highest percentage tier reached, below the limit tier."""
    scale = limit_pct / MAIN_BOARD_LIMIT_PCT
    first = abs(base_pct) * scale
    deep = first * DEEP_MOVE_FACTOR
    move = abs(change_pct)
    if deep < limit_pct - 0.5 and move >= deep:
        return 1, round(deep, 2)
    if move >= first:
        return 0, round(first, 2)
    return None


_HIGHS_CACHE: dict[tuple[str, str, int], float | None] = {}
_HIGHS_LOCK = threading.Lock()


def _fetch_prior_high(inst_id: str, today: str, lookback_days: int, timeout: int = 6) -> float | None:
    """Highest forward-adjusted daily high over the last `lookback_days` sessions before `today`."""
    code = _inst_to_qt_code(inst_id)
    if not code:
        return None
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={code},day,,,{lookback_days + 1},qfq"
    req = Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/", "Connection": "close"})
    with urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode("utf-8", errors="replace"))
    data = (body.get("data") or {}).get(code) or {}
    bars = data.get("qfqday") or data.get("day") or []
    highs = [float(b[3]) for b in bars if len(b) > 3 and str(b[0]) < today]
    return max(highs[-lookback_days:]) if highs else None


def fetch_prior_highs(instrument_ids: list[str], today: str, lookback_days: int) -> dict[str, float]:
    """Prior-session highs for trailing stops, cached per process for the trading day."""
    missing = [i for i in instrument_ids if (i, today, lookback_days) not in _HIGHS_CACHE]

    def one(inst: str) -> tuple[str, float | None]:
        try:
            return inst, _fetch_prior_high(inst, today, lookback_days)
        except Exception as exc:  # noqa: BLE001
            LOG.warning("Trailing-stop history unavailable for %s: %s", inst, exc)
            return inst, None

    if missing:
        with ThreadPoolExecutor(max_workers=min(8, len(missing))) as pool:
            fetched = list(pool.map(one, missing))
        with _HIGHS_LOCK:
            for key in [k for k in _HIGHS_CACHE if k[1] != today]:
                del _HIGHS_CACHE[key]
            for inst, high in fetched:
                if high is not None:
                    _HIGHS_CACHE[(inst, today, lookback_days)] = high
    return {i: h for i in instrument_ids if (h := _HIGHS_CACHE.get((i, today, lookback_days))) is not None}


def split_fresh_quotes(quotes: list[dict], now_cn: datetime, *, max_age_minutes: int | None = None) -> tuple[list[dict], list[dict]]:
    """Split quotes into (fresh, stale): fresh ones are stamped today and, when given, within max_age_minutes."""
    now_cn = now_cn.astimezone(SH_TZ)
    fresh: list[dict] = []
    stale: list[dict] = []
    for q in quotes:
        at = datetime.fromisoformat(q["quote_at"]).astimezone(SH_TZ) if q.get("quote_at") else None
        if (
            at is None
            or at.date() != now_cn.date()
            or (max_age_minutes is not None and now_cn - at > timedelta(minutes=max_age_minutes))
        ):
            stale.append(q)
        else:
            fresh.append(q)
    return fresh, stale


def fetch_realtime_quotes(instrument_ids: list[str], timeout: int = 10) -> list[dict]:
    """Fetch batch real-time A-share quotes in one fast HTTP call via Tencent `qt.gtimg.cn`."""
    qt_codes: list[str] = []
    seen: set[str] = set()
    for inst in instrument_ids or []:
        qc = _inst_to_qt_code(inst)
        if qc and qc not in seen:
            seen.add(qc)
            qt_codes.append(qc)
    if not qt_codes:
        return []
    url = "https://qt.gtimg.cn/q=" + ",".join(qt_codes[:50])
    req = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Referer": "https://gu.qq.com/",
            "Connection": "close",
        },
    )
    with urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("gbk", errors="replace")
    return parse_tencent_qt_payload(raw)


def _normalize_price_map(raw: dict[str, float] | None) -> dict[str, float]:
    out: dict[str, float] = {}
    for k, v in (raw or {}).items():
        if not v or float(v) <= 0:
            continue
        rk = str(k).strip().upper()
        if re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", rk):
            digits, mkt = rk.split(".")
            rk = f"CN:{mkt}:{digits}"
        out[rk] = float(v)
    return out


LIVE_COMPARABLE_HFQ_BASE = "first_session_nominal"


def paper_prices_comparable_to_live(snapshot: dict | None) -> bool:
    """True when paper marks can be compared with live unadjusted quotes."""
    snap = snapshot or {}
    if snap.get("synthetic", True):
        return False
    if (snap.get("mode") or "replay") != "forward":
        return False
    basis = str(snap.get("price_basis") or "raw")
    if basis == "raw":
        return True
    return basis == "hfq" and snap.get("hfq_base") == LIVE_COMPARABLE_HFQ_BASE


def paper_book_as_of(snapshot: dict | None, session: int) -> str | None:
    dates = (snapshot or {}).get("dates") or []
    if not isinstance(session, int) or session < 0 or session >= len(dates):
        return None
    return str(dates[session])[:10]


def paper_book_covers_live_session(snapshot: dict | None, session: int, trade_date: str) -> bool:
    """Replay books only count when the session is today or the prior snapshot session."""
    dates = [str(d)[:10] for d in ((snapshot or {}).get("dates") or [])]
    as_of = paper_book_as_of(snapshot, session)
    day = str(trade_date or "")[:10]
    if not as_of or not day:
        return False
    if as_of == day:
        return True
    if day in dates:
        idx = dates.index(day)
        return idx > 0 and as_of == dates[idx - 1]
    return False


def cost_basis_from_ledger(rows) -> dict[str, dict]:
    """Weighted-average cost of remaining holdings from one account's ledger rows."""
    from collections import defaultdict
    from decimal import Decimal as D

    held: dict[str, int] = defaultdict(int)
    avg: dict[str, D] = {}
    for r in rows:
        p = (r.payload if hasattr(r, "payload") else r) or {}
        inst = p.get("instrument")
        q_delta = int(p.get("quantity_delta") or 0)
        c_delta = D(str(p.get("cash_delta") or 0))
        if not inst or q_delta == 0:
            continue
        prev_q = held[inst]
        new_q = prev_q + q_delta
        if q_delta > 0 and new_q > 0:
            avg[inst] = (avg.get(inst, D(0)) * prev_q + abs(c_delta)) / D(new_q)
        held[inst] = new_q
        if new_q <= 0:
            avg.pop(inst, None)
    out: dict[str, dict] = {}
    for inst, q in held.items():
        if q > 0 and avg.get(inst, D(0)) > 0:
            out[inst] = dict(instrument_id=inst, quantity=q, avg_cost=round(float(avg[inst]), 4))
    return out


def resolve_paper_cost_basis(db, workspace_id, owner_id, trade_date: str | None = None) -> dict[str, dict]:
    """Cost basis from the newest paper account whose prices match live quotes and cover this session.

    Unrebased HFQ, synthetic books, and historical replay sessions are ignored so a
    September fill price is never compared with today's unadjusted quote. Accounts
    are not blended: mixed price bases previously inflated average cost.
    """
    day = str(trade_date or datetime.now(SH_TZ).date().isoformat())[:10]
    accts = db.execute(
        text("""
            SELECT id, name, session, snapshot
            FROM paper_accounts
            WHERE workspace_id=:s AND owner_id=:u
            ORDER BY created_at DESC
        """),
        dict(s=workspace_id, u=owner_id),
    ).all()
    for acct in accts:
        snapshot = acct.snapshot or {}
        if isinstance(snapshot, str):
            snapshot = json.loads(snapshot)
        if not paper_prices_comparable_to_live(snapshot):
            continue
        if not paper_book_covers_live_session(snapshot, int(acct.session or 0), day):
            continue
        rows = db.execute(
            text("SELECT payload FROM paper_ledger WHERE account_id=:id ORDER BY seq"),
            dict(id=acct.id),
        ).all()
        return cost_basis_from_ledger(rows)
    return {}


def list_intraday_logs(db, workspace_id, limit: int = 50) -> list[dict]:
    rows = db.execute(
        text("""
            SELECT id, trade_date, instrument_id, event_kind, name, industry,
                   price, change_pct, threshold, webhook_results, created_at
            FROM intraday_alert_logs
            WHERE workspace_id=:s
            ORDER BY created_at DESC, id DESC
            LIMIT :lim
        """),
        dict(s=workspace_id, lim=max(1, min(int(limit), 200))),
    ).all()
    items = []
    for r in rows:
        wh = r.webhook_results if isinstance(r.webhook_results, list) else json.loads(r.webhook_results or "[]")
        items.append(dict(
            id=str(r.id),
            trade_date=r.trade_date.isoformat() if r.trade_date else None,
            instrument_id=r.instrument_id,
            event_kind=r.event_kind,
            name=r.name or "",
            industry=r.industry or "",
            price=float(r.price) if r.price is not None else None,
            change_pct=float(r.change_pct) if r.change_pct is not None else None,
            threshold=float(r.threshold) if r.threshold is not None else None,
            webhook_ok=any(bool(x.get("ok")) for x in wh),
            triggered_at=r.created_at.isoformat() if r.created_at else None,
        ))
    return items


def collect_monitor_instruments(
    db,
    workspace_id,
    owner_id,
    *,
    stop_loss_prices: dict[str, float] | None = None,
    take_profit_prices: dict[str, float] | None = None,
    max_codes: int = 25,
) -> list[str]:
    """Collect unique canonical instrument IDs from holdings, watchlists, latest daily signals, and stop/TP overrides."""
    out: list[str] = []
    seen: set[str] = set()

    def _add(inst: str | None) -> None:
        raw = str(inst or "").strip().upper()
        if re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", raw):
            digits, mkt = raw.split(".")
            raw = f"CN:{mkt}:{digits}"
        if re.fullmatch(r"CN:(SH|SZ|BJ):\d{6}", raw) and raw not in seen and len(out) < max_codes:
            seen.add(raw)
            out.append(raw)

    for k in (stop_loss_prices or {}).keys():
        _add(k)
    for k in (take_profit_prices or {}).keys():
        _add(k)
    for code in news_entity_linker.collect_focus_codes(db, workspace_id, owner_id, max_codes=max_codes):
        _add(code)
    return out


def detect_anomalies(
    quotes: list[dict],
    *,
    drop_pct: float = 4.0,
    surge_pct: float = 5.0,
    stop_loss_prices: dict[str, float] | None = None,
    take_profit_prices: dict[str, float] | None = None,
    industry_lookup: Callable[[str, str | None], str | None] | None = None,
    trailing_stop_pct: float | None = None,
    prior_highs: dict[str, float] | None = None,
) -> list[dict]:
    """Evaluate quotes against board-scaled move tiers, limit prices, stop-loss/take-profit and trailing stops.

    Per stock and direction only the most severe tier reached is returned. Trailing stops apply to
    instruments present in `prior_highs`; the peak is the higher of that and today's high.
    """
    sl_map = _normalize_price_map(stop_loss_prices)
    tp_map = _normalize_price_map(take_profit_prices)
    hits: list[dict] = []
    for q in quotes:
        inst = q["instrument_id"]
        price = float(q["price"])
        chg = float(q["change_pct"])
        ind = ""
        if industry_lookup is not None:
            try:
                ind = str(industry_lookup(inst, None) or "")
            except Exception:
                ind = ""
        base = dict(
            instrument_id=inst,
            name=q.get("name") or "",
            industry=ind,
            price=price,
            prev_close=q.get("prev_close"),
            change_pct=chg,
            amount_wan=q.get("amount_wan"),
            limit_pct=board_limit_pct(q),
        )
        sl = sl_map.get(inst)
        if sl is not None and price <= sl:
            hits.append(dict(base, event_kind="stop_loss", threshold=round(sl, 4)))
        tp = tp_map.get(inst)
        if tp is not None and price >= tp:
            hits.append(dict(base, event_kind="take_profit", threshold=round(tp, 4)))
        if trailing_stop_pct and prior_highs and inst in prior_highs:
            peak = max(float(prior_highs[inst]), float(q.get("high") or 0.0), price)
            stop = round(peak * (1.0 - float(trailing_stop_pct) / 100.0), 4)
            if price <= stop:
                hits.append(dict(base, event_kind="trailing_stop", threshold=stop, peak=round(peak, 4),
                                 trailing_pct=float(trailing_stop_pct)))
        limit_up, limit_down = q.get("limit_up"), q.get("limit_down")
        if limit_down and price <= float(limit_down) + 1e-6:
            hits.append(dict(base, event_kind="limit_down", threshold=round(float(limit_down), 4)))
        elif limit_up and price >= float(limit_up) - 1e-6:
            hits.append(dict(base, event_kind="limit_up", threshold=round(float(limit_up), 4)))
        elif chg < 0 and (tier := _move_tier(chg, drop_pct, base["limit_pct"])):
            rank, pct = tier
            hits.append(dict(base, event_kind=TIERS["down"][rank], threshold=-pct))
        elif chg > 0 and (tier := _move_tier(chg, surge_pct, base["limit_pct"])):
            rank, pct = tier
            hits.append(dict(base, event_kind=TIERS["up"][rank], threshold=pct))
    return hits


def escalating_only(hits: list[dict], logged: set[tuple[str, str]]) -> list[dict]:
    """Drop tiered hits already covered today by an equal or more severe tier in the same direction."""
    out = []
    for hit in hits:
        tier = TIER_OF.get(hit["event_kind"])
        if tier is not None:
            direction, rank = tier
            if any((hit["instrument_id"], kind) in logged for kind in TIERS[direction][rank:]):
                continue
        out.append(hit)
    return out


def run_scan(
    db,
    space,
    user,
    *,
    drop_pct: float = 4.0,
    surge_pct: float = 5.0,
    stop_loss_prices: dict[str, float] | None = None,
    take_profit_prices: dict[str, float] | None = None,
    auto_cost_stop_loss_pct: float | None = None,
    trailing_stop_pct: float | None = None,
    trailing_lookback_days: int = 20,
    max_codes: int = 25,
    push_webhook: bool = True,
    force: bool = False,
    now_cn: datetime | None = None,
    quote_fetcher: Callable[[list[str]], list[dict]] | None = None,
    highs_fetcher: Callable[[list[str], str, int], dict[str, float]] | None = None,
    opener=None,
) -> dict:
    """Scan focus stocks during A-share trading hours, dedup alerts per trade day, and push to webhooks."""
    dt_cn = (now_cn.astimezone(SH_TZ) if now_cn is not None else datetime.now(SH_TZ))
    if not force and not is_a_share_trading_time(dt_cn):
        return dict(
            status="outside_trading_hours",
            scanned_at=dt_cn.isoformat(),
            monitored_count=0,
            quotes=[],
            triggered=[],
            new_alerts=[],
            webhook_results=[],
        )

    today = dt_cn.date().isoformat()
    merged_sl = _normalize_price_map(stop_loss_prices)
    cost_basis: dict[str, dict] = {}
    if (auto_cost_stop_loss_pct and float(auto_cost_stop_loss_pct) > 0) or trailing_stop_pct:
        try:
            cost_basis = resolve_paper_cost_basis(db, space, user, trade_date=today)
        except Exception as exc:  # noqa: BLE001
            LOG.warning("Paper cost basis unavailable: %s", exc)
    if auto_cost_stop_loss_pct and float(auto_cost_stop_loss_pct) > 0:
        factor = max(0.5, 1.0 - float(auto_cost_stop_loss_pct) / 100.0)
        for inst, info in cost_basis.items():
            if inst not in merged_sl and info.get("avg_cost", 0) > 0:
                merged_sl[inst] = round(float(info["avg_cost"]) * factor, 4)
    # Trailing stops protect positions: paper holdings and stocks the user put explicit lines on.
    trailing_targets = (
        set(cost_basis) | set(_normalize_price_map(stop_loss_prices)) | set(_normalize_price_map(take_profit_prices))
        if trailing_stop_pct else set()
    )

    instruments = collect_monitor_instruments(
        db, space, user,
        stop_loss_prices=merged_sl,
        take_profit_prices=take_profit_prices,
        max_codes=max_codes,
    )
    if not instruments:
        return dict(
            status="no_focus_stocks",
            scanned_at=dt_cn.isoformat(),
            monitored_count=0,
            quotes=[],
            triggered=[],
            new_alerts=[],
            webhook_results=[],
        )

    fetcher = quote_fetcher or fetch_realtime_quotes
    fetched = fetcher(instruments)
    in_session = is_a_share_trading_time(dt_cn)
    quotes, stale = split_fresh_quotes(
        fetched, dt_cn, max_age_minutes=QUOTE_MAX_AGE_MINUTES if in_session else None
    )
    stale_codes = [q["instrument_id"] for q in stale]
    if fetched and not any((q.get("quote_at") or "")[:10] == today for q in fetched):
        return dict(
            status="market_closed",
            scanned_at=dt_cn.isoformat(),
            monitored_count=len(instruments),
            quoted_count=0,
            last_quote_at=max((q.get("quote_at") or "" for q in fetched), default="") or None,
            stale_codes=stale_codes,
            quotes=[],
            triggered=[],
            new_alerts=[],
            webhook_results=[],
        )

    ind_lookup = None
    try:
        import official_market_data as omd
        ind_lookup = omd.get_cached_industry_lookup()
    except Exception:
        ind_lookup = None

    trade_day = dt_cn.date().isoformat()
    prior_highs: dict[str, float] = {}
    trailing_quoted = [q["instrument_id"] for q in quotes if q["instrument_id"] in trailing_targets]
    if trailing_quoted:
        prior_highs = (highs_fetcher or fetch_prior_highs)(trailing_quoted, trade_day, int(trailing_lookback_days))

    triggered = detect_anomalies(
        quotes,
        drop_pct=drop_pct,
        surge_pct=surge_pct,
        stop_loss_prices=merged_sl,
        take_profit_prices=take_profit_prices,
        industry_lookup=ind_lookup,
        trailing_stop_pct=trailing_stop_pct,
        prior_highs=prior_highs,
    )
    logged = {
        (r.instrument_id, r.event_kind)
        for r in db.execute(
            text("SELECT instrument_id, event_kind FROM intraday_alert_logs WHERE workspace_id=:s AND trade_date=CAST(:d AS date)"),
            dict(s=space, d=trade_day),
        )
    }

    new_alerts: list[dict] = []
    for hit in escalating_only(triggered, logged):
        inserted_id = db.scalar(
            text("""
                INSERT INTO intraday_alert_logs
                    (workspace_id, trade_date, instrument_id, event_kind, name, industry,
                     price, change_pct, threshold)
                VALUES
                    (:space, CAST(:tdate AS date), :inst, :ekind, :name, :ind,
                     :price, :chg, :thresh)
                ON CONFLICT (workspace_id, trade_date, instrument_id, event_kind) DO NOTHING
                RETURNING id
            """),
            dict(
                space=space,
                tdate=trade_day,
                inst=hit["instrument_id"],
                ekind=hit["event_kind"],
                name=hit["name"],
                ind=hit["industry"],
                price=hit["price"],
                chg=hit["change_pct"],
                thresh=hit["threshold"],
            ),
        )
        if inserted_id is not None:
            new_alerts.append(dict(hit, log_id=str(inserted_id)))

    webhook_results: list[dict] = []
    if new_alerts and push_webhook:
        webhook_results = alert_webhooks.dispatch_intraday_alerts(
            db, space, new_alerts, scanned_at=dt_cn.strftime("%Y-%m-%d %H:%M"), opener=opener
        )
        wh_json = json.dumps(webhook_results, ensure_ascii=False)
        for item in new_alerts:
            db.execute(
                text("UPDATE intraday_alert_logs SET webhook_results=CAST(:wh AS jsonb) WHERE id=:id"),
                dict(wh=wh_json, id=item["log_id"]),
            )

    return dict(
        status="ok",
        scanned_at=dt_cn.isoformat(),
        trade_date=trade_day,
        monitored_count=len(instruments),
        quoted_count=len(quotes),
        stale_codes=stale_codes,
        quotes=quotes,
        triggered=triggered,
        new_alerts=new_alerts,
        webhook_results=webhook_results,
    )


def find_stalled_monitors(db, now_utc: datetime) -> list[dict]:
    """Enabled intraday schedules whose next run is overdue during a trading session.

    The scheduler advances `next_run_at` on every dispatch (inside or outside trading hours), so an
    overdue value means nothing is dispatching: the coordinator is down or wedged. Failed scans are
    reported separately by the schedule failure alert.
    """
    if not is_a_share_trading_time(now_utc.astimezone(SH_TZ)):
        return []
    rows = db.execute(text("""
        SELECT s.workspace_id, s.next_run_at, s.last_run_at, s.last_outcome,
               (SELECT max(seen_at) FROM process_heartbeats WHERE kind='coordinator') AS coordinator_seen_at
        FROM login_summary_schedules s
        WHERE s.kind='intraday_monitor' AND s.enabled
          AND s.next_run_at < :cutoff
    """), dict(cutoff=now_utc - timedelta(minutes=WATCHDOG_GRACE_MINUTES))).all()
    return [
        dict(
            workspace_id=str(r.workspace_id),
            next_run_at=r.next_run_at,
            last_run_at=r.last_run_at,
            last_outcome=r.last_outcome,
            coordinator_seen_at=r.coordinator_seen_at,
            checked_at=now_utc,
            overdue_minutes=int((now_utc - r.next_run_at).total_seconds() // 60),
        )
        for r in rows
    ]


def watchdog_tick(engine, *, now_utc: datetime | None = None, opener=None) -> list[dict]:
    """Record and push at most one stalled-monitor alert per workspace and trading day."""
    now_utc = now_utc or datetime.now(UTC)
    trade_day = now_utc.astimezone(SH_TZ).date().isoformat()
    with engine.begin() as db:
        stalls = find_stalled_monitors(db, now_utc)
    fired = []
    for stall in stalls:
        alert_webhooks.discard_deferred()
        with engine.begin() as db:
            log_id = db.scalar(text("""
                INSERT INTO intraday_alert_logs
                    (workspace_id, trade_date, instrument_id, event_kind, name, industry, price, change_pct, threshold)
                VALUES (:s, CAST(:d AS date), 'SYSTEM', 'monitor_stalled', '', '', 0, 0, :overdue)
                ON CONFLICT (workspace_id, trade_date, instrument_id, event_kind) DO NOTHING
                RETURNING id
            """), dict(s=stall["workspace_id"], d=trade_day, overdue=stall["overdue_minutes"]))
            if log_id is None:
                continue
            alert_webhooks.defer(
                stall["workspace_id"],
                lambda ch, s=stall: alert_webhooks.format_monitor_stalled_payload(ch, s),
                critical=True,
                label="Monitor watchdog",
            )
        outcomes = alert_webhooks.flush_deferred(engine, opener=opener)
        with engine.begin() as db:
            db.execute(
                text("UPDATE intraday_alert_logs SET webhook_results=CAST(:wh AS jsonb) WHERE id=:id"),
                dict(wh=json.dumps(outcomes, ensure_ascii=False), id=log_id),
            )
        fired.append(dict(stall, log_id=str(log_id), webhook_results=outcomes))
    return fired


def start_watchdog(engine) -> threading.Event:
    """Run the watchdog in a daemon thread of a process other than the coordinator."""
    stop = threading.Event()

    def run():
        while not stop.wait(WATCHDOG_INTERVAL_SECONDS):
            try:
                watchdog_tick(engine)
            except Exception as exc:  # noqa: BLE001
                LOG.warning("Intraday watchdog tick failed: %s", exc)

    threading.Thread(target=run, name="qa-intraday-watchdog", daemon=True).start()
    return stop

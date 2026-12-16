"""Bounded public A-share market data (Tencent/Sina scraping). Scraped, unlicensed, personal use only.

D-048: supplements Zhitu with full-history daily bars (no 366-day cap) and
adjustment factors. No redirects, no retries, bounded bytes; restrictions carry
`scraped_public_unlicensed`.
"""
from datetime import date, timedelta
import json
import math
import re
from urllib.request import Request, HTTPRedirectHandler, build_opener

import snapshots

MAX_BYTES = 4 * 1024 * 1024
WINDOW_BARS = 640


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise snapshots.InvalidSample("ONLINE_REDIRECT")


def _symbol(code):
    """A-share code -> (market-prefixed symbol, bare digits)."""
    code = str(code).strip().upper()
    match = re.fullmatch(r"(\d{6})(?:\.(SH|SZ))?", code)
    if not match:
        raise snapshots.InvalidSample("INVALID_SYMBOL")
    digits = match[1]
    market = match[2] or ("SH" if digits[0] in "69" else "SZ")
    return ("sh" if market == "SH" else "sz") + digits, digits


def _get(url, referer=None):
    headers = {"Accept": "application/json"}
    if referer:
        headers["Referer"] = referer
    try:
        with build_opener(NoRedirect()).open(Request(url, headers=headers), timeout=20) as response:
            raw = response.read(MAX_BYTES + 1)
    except snapshots.InvalidSample:
        raise
    except Exception:
        raise snapshots.InvalidSample("ONLINE_NETWORK_FAILED") from None
    if len(raw) > MAX_BYTES:
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
    return raw


def _num(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value or value in ("-", "--"):
            return None
        try:
            value = float(value)
        except ValueError:
            return None
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _fetch_window(symbol, start, end, count, adjust):
    url = (f"https://ifzq.gtimg.cn/appstock/app/newfqkline/get?"
           f"param={symbol},day,{start},{end},{count},{adjust}")
    raw = _get(url, referer="https://gu.qq.com/")
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeError):
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED") from None
    data = payload.get("data") or {}
    node = data.get(symbol)
    if not isinstance(node, dict):
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
    key = (adjust + "day") if adjust else "day"
    items = node.get(key)
    if items == {"-1": {"9": "1"}}:
        items = []
    if not isinstance(items, list):
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
    return items


def tencent_daily(code, start, end, adjust=""):
    """Tencent daily bars, paginated full history (delisted stocks included).

    adjust: ''(unadjusted raw) / 'qfq' / 'hfq'. Volume unit: STAR market (688/689)
    is shares, the rest is lots (×100).
    """
    symbol, digits = _symbol(code)
    star = digits[:3] in ("688", "689")
    bars = {}
    cursor = end
    while cursor >= start:
        items = _fetch_window(symbol, start.isoformat(), cursor.isoformat(), WINDOW_BARS, adjust)
        if not items:
            break
        min_day = None
        for item in items:
            if not isinstance(item, list) or len(item) < 6:
                raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
            day = item[0]
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
            if day in bars:
                continue
            open_, close, high, low = (_num(item[i]) for i in (1, 2, 3, 4))
            volume = _num(item[5])
            amount = (_num(item[8]) * 10000) if len(item) > 8 and _num(item[8]) is not None else None
            if any(v is None or v <= 0 for v in (open_, close, high, low)) or volume is None or volume <= 0:
                raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
            if not low <= min(open_, close) <= max(open_, close) <= high:
                raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
            shares = int(volume) if star else int(volume) * 100
            bars[day] = dict(date=day, open=open_, high=high, low=low, close=close,
                             volume_shares=shares,
                             amount_cny=round(amount, 2) if amount else None)
            min_day = day if min_day is None or day < min_day else min_day
        if len(items) < WINDOW_BARS or min_day is None or min_day <= start.isoformat():
            break
        cursor = date.fromisoformat(min_day) - timedelta(days=1)
    return [bars[d] for d in sorted(bars) if start.isoformat() <= d <= end.isoformat()]


def sina_adjust_factor(code, kind="qfq"):
    """Sina qfq/hfq adjustment factor series, [{date, factor}] (descending by date)."""
    if kind not in ("qfq", "hfq"):
        raise snapshots.InvalidSample("INVALID_ADJUST")
    symbol, _ = _symbol(code)
    raw = _get(f"https://finance.sina.com.cn/realstock/company/{symbol}/{kind}.js",
               referer="https://finance.sina.com.cn/")
    text = raw.decode("utf-8", "replace")
    brace = text.find("{")
    if brace < 0:
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
    try:
        data, _ = json.JSONDecoder().raw_decode(text[brace:])
    except (ValueError, UnicodeError):
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED") from None
    rows = []
    for item in data.get("data", []):
        day, factor = item.get("d"), item.get("f")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(day)) or _num(factor) is None:
            raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
        rows.append(dict(date=day, factor=float(factor)))
    return rows

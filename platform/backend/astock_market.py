"""Bounded public A-share market data (Tencent/Sina scraping). Scraped, unlicensed, personal use only.

D-048: supplements Zhitu with full-history daily bars (no 366-day cap) and
adjustment factors. No redirects, no retries, bounded bytes; restrictions carry
`scraped_public_unlicensed`.
"""
from datetime import date, datetime, timedelta, timezone
import io
import json
import math
import re
import struct
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, HTTPRedirectHandler, build_opener
import zipfile
import zlib

import snapshots

MAX_BYTES = 4 * 1024 * 1024
TDX_MAX_BYTES = 16 * 1024 * 1024
WINDOW_BARS = 640

TDX_PACKAGE_URL = "https://www.tdx.com.cn/products/data/data/g4day/{ymd}.zip"
TDX_BJ_FIRST_DAY = "20220506"
TDX_MIN_PRICED = {"sh": 10000, "sz": 3000, "bj": 50}

TENCENT_RANK_BASE = "https://proxy.finance.qq.com/cgi/cgi-bin/rank"
TENCENT_SNAPSHOT_BOARDS = {
    "all": ("aStock", None),
    "kcb": ("aStock", "GP-A-KCB"),
    "cyb": ("aStock", "GP-A-CYB"),
    "bj": ("bjs", None),
}
_TENCENT_SNAPSHOT_NUMS = {
    "price": "zxj", "change": "zd", "change_pct": "zdf", "volume_lot": "volume",
    "amount_wan": "turnover", "turnover_pct": "hsl", "volume_ratio": "lb",
    "amplitude_pct": "zf", "pe_ttm": "pe_ttm", "pb": "pn",
    "mcap_yi": "zsz", "float_mcap_yi": "ltsz", "main_net_wan": "zljlr",
    "chg_5d_pct": "zdf_d5", "chg_10d_pct": "zdf_d10", "chg_20d_pct": "zdf_d20",
    "chg_60d_pct": "zdf_d60", "chg_52w_pct": "zdf_w52", "chg_ytd_pct": "zdf_y",
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise snapshots.InvalidSample("ONLINE_REDIRECT")


def _symbol(code):
    """A-share code -> (market-prefixed symbol, bare digits)."""
    code = str(code).strip().upper()
    match = re.fullmatch(r"(\d{6})(?:\.(SH|SZ|BJ))?", code)
    if not match:
        raise snapshots.InvalidSample("INVALID_SYMBOL")
    digits = match[1]
    market = match[2] or ("SH" if digits[0] in "69" else ("BJ" if digits[0] in "48" else "SZ"))
    return market.lower() + digits, digits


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


def _is_a_share(market: str, code: str) -> bool:
    """Filter TDX package rows down to A-share equities (SH 60/68, SZ 00/30, BJ 43/83/87/92)."""
    m = market.lower()
    if m == "sh":
        return code.startswith(("60", "68"))
    if m == "sz":
        return code.startswith(("00", "30"))
    if m == "bj":
        return code.startswith(("43", "83", "87", "92"))
    return False


def _get_binary(url: str, *, referer: str | None = None, max_bytes: int = TDX_MAX_BYTES, timeout: int = 45, allow_404: bool = False):
    headers = {"User-Agent": "Mozilla/5.0"}
    if referer:
        headers["Referer"] = referer
    try:
        with build_opener(NoRedirect()).open(Request(url, headers=headers), timeout=timeout) as response:
            raw = response.read(max_bytes + 1)
    except HTTPError as exc:
        if allow_404 and exc.code == 404:
            return None
        raise snapshots.InvalidSample("ONLINE_NETWORK_FAILED") from None
    except snapshots.InvalidSample:
        raise
    except Exception:
        raise snapshots.InvalidSample("ONLINE_NETWORK_FAILED") from None
    if len(raw) > max_bytes:
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
    return raw


def _tencent_rank_page(path: str, params: dict) -> tuple[int, list[dict]]:
    url = f"{TENCENT_RANK_BASE}/{path}?{urlencode(params)}"
    raw = _get(url, referer="https://stockapp.finance.qq.com/")
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeError):
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED") from None
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict) or payload.get("code") != 0:
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
    total = data.get("total")
    rank_list = data.get("rank_list")
    if not isinstance(total, int) or total < 0 or not isinstance(rank_list, list):
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
    return total, rank_list


def market_snapshot(board: str = "all") -> list[dict]:
    """Full-market A-share real-time snapshot via Tencent public rank API (~5,580 stocks, zero auth).

    Uses 20% overlapping pagination to avoid missing stocks whose price rank shifts mid-scan.
    """
    if board not in TENCENT_SNAPSHOT_BOARDS:
        raise ValueError(f"Unsupported board: {board}")
    source_board, only = TENCENT_SNAPSHOT_BOARDS[board]
    found: dict[str, dict] | None = None
    for _ in range(4):
        cur: dict[str, dict] = {}
        total: int | None = None
        offset = 0
        while total is None or offset < total:
            count, batch = _tencent_rank_page(
                "hs/getBoardRankList",
                {"_appver": "11.17.0", "board_code": source_board, "sort_type": "price",
                 "direct": "down", "offset": offset, "count": 200},
            )
            if count == 0:
                raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
            if not batch or (total is not None and count != total):
                break
            total = count
            for rec in batch:
                sym = str(rec.get("code") or "")
                if sym:
                    cur[sym] = rec
            offset += len(batch) if offset + len(batch) >= total else max(1, len(batch) * 4 // 5)
        else:
            if total is not None and len(cur) == total:
                found = cur
                break
    if found is None:
        raise snapshots.InvalidSample("ONLINE_RESPONSE_INCOMPLETE")

    rows: list[dict] = []
    for symbol in sorted(found):
        rec = found[symbol]
        if only and rec.get("stock_type") != only:
            continue
        m = re.fullmatch(r"(sh|sz|bj)([0-9]{6})", symbol)
        if not m:
            continue
        mkt_upper = m.group(1).upper()
        digits = m.group(2)
        row: dict = {
            "instrument_id": f"CN:{mkt_upper}:{digits}",
            "code": f"{digits}.{mkt_upper}",
            "symbol": symbol,
            "name": str(rec.get("name") or "").strip(),
            "suspended": rec.get("state") == "S",
        }
        for dest, src in _TENCENT_SNAPSHOT_NUMS.items():
            row[dest] = _num(rec.get(src))
        if symbol.startswith("bj"):
            row["main_net_wan"] = None
        rows.append(row)
    return rows


def _tdx_parse_package(content: bytes, ymd: str, *, a_shares_only: bool = True) -> list[dict]:
    """Parse Tongdaxin official daily post-close zip package (.cod 150B + .md1 512B)."""
    archive = zipfile.ZipFile(io.BytesIO(content))
    names = set(archive.namelist())
    iso_day = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:]}"
    rows: list[dict] = []
    for market in ("sh", "sz", "bj"):
        cod_name, md1_name = f"{market}{ymd[2:]}.cod", f"{market}{ymd[2:]}.md1"
        if market == "bj" and ymd < TDX_BJ_FIRST_DAY and cod_name not in names and md1_name not in names:
            continue
        if cod_name not in names or md1_name not in names:
            raise RuntimeError(f"TDX package missing {cod_name}/{md1_name}")
        cod, md1 = archive.read(cod_name), archive.read(md1_name)
        if len(cod) % 150 or len(md1) % 512 or (len(cod) // 150 != len(md1) // 512):
            raise RuntimeError(f"TDX package {market} block alignment mismatch")
        priced = 0
        codes_seen: set[str] = set()
        seqs_seen: set[int] = set()
        mkt_upper = market.upper()
        for offset in range(0, len(cod), 150):
            record = cod[offset:offset + 150]
            code = record[0:6].rstrip(b"\x00 ").decode("ascii", "replace")
            seq = struct.unpack("<H", record[32:34])[0]
            if not re.fullmatch(r"[0-9]{6}", code) or code in codes_seen or seq in seqs_seen:
                raise RuntimeError(f"TDX package {market} invalid/duplicate code {code!r} seq={seq}")
            codes_seen.add(code)
            seqs_seen.add(seq)
            block = md1[seq * 512:(seq + 1) * 512]
            if len(block) != 512:
                raise RuntimeError(f"TDX package {market}{code} block out of range")
            prev_close = struct.unpack("<d", block[4:12])[0]
            open_, high, low, close = struct.unpack("<4d", block[12:44])
            amount = struct.unpack("<d", block[72:80])[0]
            if not all(math.isfinite(v) for v in (prev_close, open_, high, low, close, amount)):
                raise RuntimeError(f"TDX package {market}{code} non-finite numeric value")
            if close <= 0:
                continue
            priced += 1
            if a_shares_only and not _is_a_share(market, code):
                continue
            volume = struct.unpack("<Q", block[56:64])[0]
            raw_name = record[40:72].split(b"\x00")[0]
            name = raw_name.decode("gbk", "replace").strip()
            rows.append({
                "instrument_id": f"CN:{mkt_upper}:{code}",
                "date": iso_day,
                "name": name,
                "prev_close": round(prev_close, 4),
                "open": round(open_, 4),
                "high": round(high, 4),
                "low": round(low, 4),
                "close": round(close, 4),
                "volume": float(volume),
                "amount": round(amount, 2),
            })
        if priced < TDX_MIN_PRICED[market]:
            raise RuntimeError(f"TDX package {market} priced count {priced} < {TDX_MIN_PRICED[market]}")
    return rows


def tdx_daily_package(trade_date: date | str, *, a_shares_only: bool = True) -> list[dict] | None:
    """Download & parse Tongdaxin official post-close daily package for a trading day (~2.7MB zip).

    Returns None when HTTP 404 (non-trading day or package not yet published).
    """
    d_str = trade_date.isoformat() if isinstance(trade_date, date) else str(trade_date)[:10]
    ymd = d_str.replace("-", "")
    if not re.fullmatch(r"\d{8}", ymd):
        raise ValueError(f"Invalid trade_date: {trade_date}")
    url = TDX_PACKAGE_URL.format(ymd=ymd)
    content = _get_binary(url, allow_404=True)
    if content is None:
        return None
    if not content.startswith(b"PK"):
        raise RuntimeError(f"TDX package {url} is not a zip archive")
    try:
        return _tdx_parse_package(content, ymd, a_shares_only=a_shares_only)
    except (zipfile.BadZipFile, zlib.error, EOFError) as exc:
        raise RuntimeError(f"TDX package {url} corrupt: {exc}") from exc


_CN_TZ = timezone(timedelta(hours=8))
_REALTIME_RESTRICTIONS = [
    "provider_snapshot_not_proof_of_freshness",
    "not_point_in_time",
    "scraped_public_unlicensed",
    "personal_only",
]


def _normalize_realtime_code(code: str) -> tuple[str, str, str]:
    """Accept '000001.SZ' or 'CN:SZ:000001' -> (tencent_symbol, provider_code, bare_digits)."""
    raw = str(code or "").strip().upper()
    if raw.startswith("CN:") and len(raw.split(":")) == 3:
        _, mkt, digits = raw.split(":")
        raw = f"{digits}.{mkt}"
    tx_sym, digits = _symbol(raw)
    mkt_upper = tx_sym[:2].upper()
    return tx_sym, f"{digits}.{mkt_upper}", digits


def tencent_realtime_quote(code: str) -> dict:
    """On-demand single-security Tencent live quote snapshot (SH/SZ/BJ)."""
    tx_sym, provider_code, digits = _normalize_realtime_code(code)
    url = f"https://qt.gtimg.cn/q={tx_sym}"
    raw = _get(url, referer="https://gu.qq.com/")
    text_body = raw.decode("gbk", "replace")
    m = re.search(r'="([^"]*)"', text_body)
    if not m or not m.group(1):
        raise snapshots.InvalidSample("REALTIME_SCHEMA_INVALID")
    parts = m.group(1).split("~")
    if len(parts) < 38:
        raise snapshots.InvalidSample("REALTIME_SCHEMA_INVALID")

    price = _num(parts[3])
    prev_close = _num(parts[4])
    open_ = _num(parts[5])
    vol_raw = _num(parts[6])
    high = _num(parts[33])
    low = _num(parts[34])
    amt_wan = _num(parts[37])
    stamp = str(parts[30] or "").strip()

    if prev_close is None or prev_close <= 0 or price is None or price < 0:
        raise snapshots.InvalidSample("REALTIME_SCHEMA_INVALID")
    if not re.fullmatch(r"\d{14}", stamp):
        raise snapshots.InvalidSample("REALTIME_SCHEMA_INVALID")
    as_of = datetime.strptime(stamp, "%Y%m%d%H%M%S").replace(tzinfo=_CN_TZ)

    # Suspended or pre-open quotes report open == 0 and volume == 0.
    trading = price > 0 and (open_ is not None and open_ > 0)
    if trading:
        if high is None or low is None or high <= 0 or low <= 0:
            raise snapshots.InvalidSample("REALTIME_SCHEMA_INVALID")

    star = digits[:3] in ("688", "689")
    if vol_raw is not None and vol_raw > 0:
        volume_shares = int(round(vol_raw)) if star else int(round(vol_raw * 100))
        volume_unit = "shares" if star else "lot_100_shares"
    else:
        volume_shares = 0 if trading else None
        volume_unit = "shares" if star else "lot_100_shares"

    amount_cny = round(amt_wan * 10000.0, 2) if amt_wan is not None and amt_wan >= 0 else 0.0
    eff_price = price if trading else None
    return dict(
        provider_code=provider_code,
        source_id="tencent_realtime",
        currency="CNY",
        trading=trading,
        price=eff_price,
        open=open_ if trading else None,
        high=high if trading else None,
        low=low if trading else None,
        previous_close=prev_close,
        change=round(eff_price - prev_close, 4) if eff_price is not None else None,
        change_pct=round((eff_price / prev_close - 1) * 100, 4) if eff_price is not None else None,
        volume_shares=volume_shares,
        provider_volume_unit=volume_unit,
        amount_cny=amount_cny,
        as_of=as_of.isoformat(),
        timestamp_basis="provider_local_time_assumed_Asia/Shanghai",
        retrieved_at=datetime.now(timezone.utc).isoformat(),
        restrictions=list(_REALTIME_RESTRICTIONS),
    )


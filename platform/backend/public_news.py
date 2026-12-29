"""Bounded public news fetchers (D-049). Scraped, unlicensed, personal use only.

Sources: cninfo announcements, Eastmoney per-stock news, CLS telegraph and
Wallstreetcn 7x24 lives. Only title, short summary and the original link are
kept. No retries, no redirects, bounded response size; any schema surprise is
rejected instead of guessed.
"""
from datetime import datetime, timezone, timedelta
import hashlib
import html
import json
import re
from urllib.parse import urlencode
from urllib.request import Request, HTTPRedirectHandler, build_opener

MAX_BYTES = 4 * 1024 * 1024
MAX_ITEMS = 50
MAX_BATCH_CODES = 50
# Flash bodies run to a few hundred characters (sample of 60 CLS/WSCN items: max 341); the bound only guards
# against unexpectedly long upstream text.
SUMMARY_CHARS = 800
LEAD_CHARS = 60
TZ = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
SOURCES = ("cninfo", "eastmoney", "cls", "wallstreetcn")
PER_STOCK = ("cninfo", "eastmoney")


class Rejected(ValueError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise Rejected("NEWS_REDIRECT")


def _get(url, headers, data=None):
    request = Request(url, data=data, headers=dict({"User-Agent": UA}, **headers))
    try:
        with build_opener(NoRedirect()).open(request, timeout=15) as response:
            raw = response.read(MAX_BYTES + 1)
    except Rejected:
        raise
    except Exception:
        raise Rejected("NEWS_NETWORK_FAILED") from None
    if len(raw) > MAX_BYTES:
        raise Rejected("NEWS_RESPONSE_REJECTED")
    return raw


def _json(raw):
    try:
        return json.loads(raw)
    except (ValueError, UnicodeError):
        raise Rejected("NEWS_RESPONSE_REJECTED") from None


def _clean(value, limit=None):
    if not isinstance(value, str):
        return ""
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", value))).strip()
    return text[:limit] if limit else text


def _stamp(value):
    """Provider local time (Asia/Shanghai) or epoch seconds/milliseconds -> aware ISO string."""
    if isinstance(value, bool):
        raise Rejected("NEWS_SCHEMA_INVALID")
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 10_000_000_000 else value
        return datetime.fromtimestamp(seconds, TZ).isoformat()
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}(:\d{2})?", value.strip()):
        text = value.strip()
        parsed = datetime.strptime(text, "%Y-%m-%d %H:%M:%S" if text.count(":") == 2 else "%Y-%m-%d %H:%M")
        return parsed.replace(tzinfo=TZ).isoformat()
    raise Rejected("NEWS_SCHEMA_INVALID")


def _row(source, external_id, title, summary, url, published_at, instruments):
    if not title or not re.fullmatch(r"https://[^\s]+", url or ""):
        raise Rejected("NEWS_SCHEMA_INVALID")
    return dict(source_id=source, external_id=str(external_id), title=title, summary=summary or None,
                url=url, published_at=published_at, instruments=instruments)


def _identity(code):
    match = re.fullmatch(r"(\d{6})\.(SH|SZ)", code or "")
    if not match:
        raise Rejected("NEWS_INVALID_SYMBOL")
    return match[1], match[2], f"CN:{match[2]}:{match[1]}"


_CNINFO_ORG_CACHE: dict[str, object] = {"ts": 0.0, "by_code": {}}
DIRECTORY_FILE = "cninfo_stock_list.json"
DIRECTORY_MIN_ROWS = 1000
DIRECTORY_FILE_TTL = 24 * 3600.0


def _directory_path():
    import official_market_data

    return official_market_data._reference_dir() / DIRECTORY_FILE


def _load_directory_file(max_age: float | None):
    import time

    try:
        path = _directory_path()
        if not path.exists() or (max_age is not None and time.time() - path.stat().st_mtime > max_age):
            return {}
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): v for k, v in rows.items() if isinstance(v, dict) and v.get("org")} if isinstance(rows, dict) else {}


def _save_directory_file(by_code):
    if len(by_code) < DIRECTORY_MIN_ROWS:
        return
    try:
        path = _directory_path()
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(by_code, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def stock_directory(allow_remote=True):
    """CNINFO A-share directory {digits: {org, name, category}}: memory, then local file, then one remote read."""
    import time

    now = time.monotonic()
    by_code: dict[str, dict] = _CNINFO_ORG_CACHE["by_code"]  # type: ignore[assignment]
    if by_code and (now - float(_CNINFO_ORG_CACHE["ts"])) <= 3600.0:
        return by_code
    fresh = _load_directory_file(DIRECTORY_FILE_TTL)
    if not fresh and allow_remote:
        stocks = _json(_get("https://www.cninfo.com.cn/new/data/szse_stock.json",
                            {"Referer": "https://www.cninfo.com.cn/"})).get("stockList")
        if not isinstance(stocks, list):
            raise Rejected("NEWS_RESPONSE_REJECTED")
        fresh = {
            str(s.get("code")): dict(org=str(s.get("orgId")), name=_clean(s.get("zwjc")), category=_clean(s.get("category")))
            for s in stocks
            if isinstance(s, dict) and isinstance(s.get("code"), str) and isinstance(s.get("orgId"), str) and s.get("orgId")
        }
        _save_directory_file(fresh)
    if not fresh:
        fresh = _load_directory_file(None)
    if fresh:
        _CNINFO_ORG_CACHE["by_code"] = fresh
        _CNINFO_ORG_CACHE["ts"] = now
    return fresh


def stock_name(digits, allow_remote=True):
    try:
        entry = stock_directory(allow_remote).get(digits)
    except Exception:  # noqa: BLE001 - the name only sharpens relevance; the code alone still works
        return None
    return (entry or {}).get("name") or None


def _cninfo_org_id(digits: str) -> str:
    org = (stock_directory().get(digits) or {}).get("org")
    if not org:
        raise Rejected("NEWS_SYMBOL_UNKNOWN")
    return org


def cninfo(code, limit, since=None):
    """Latest announcements, newest first; `since` limits them to announcement dates from that day on.

    Evening disclosures carry the next calendar day as their date, so the window ends tomorrow.
    """
    digits, market, instrument = _identity(code)
    org = _cninfo_org_id(digits)
    window = ""
    if since is not None:
        today = datetime.now(TZ).date()
        window = f"{min(since.astimezone(TZ).date(), today).isoformat()}~{(today + timedelta(days=1)).isoformat()}"
    form = urlencode(dict(stock=f"{digits},{org}", tabName="fulltext", pageSize=str(limit), pageNum="1",
                          column="szse" if market == "SZ" else "sse", category="", plate="", seDate=window,
                          searchkey="", secid="", sortName="", sortType="", isHLtitle="true")).encode()
    payload = _json(_get("https://www.cninfo.com.cn/new/hisAnnouncement/query", {
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Referer": "https://www.cninfo.com.cn/new/disclosure", "Origin": "https://www.cninfo.com.cn"}, form))
    items = payload.get("announcements") if isinstance(payload, dict) else None
    if items is None:
        return []
    if not isinstance(items, list):
        raise Rejected("NEWS_RESPONSE_REJECTED")
    rows = []
    for item in items[:limit]:
        if not isinstance(item, dict) or not item.get("announcementId"):
            raise Rejected("NEWS_SCHEMA_INVALID")
        rows.append(_row("cninfo", item["announcementId"], _clean(item.get("announcementTitle")),
                         _clean(item.get("announcementTypeName"), SUMMARY_CHARS),
                         f"https://www.cninfo.com.cn/new/disclosure/detail?annoId={item['announcementId']}",
                         _stamp(item.get("announcementTime")), [instrument]))
    return rows


def eastmoney(code, limit):
    """Per-stock news searched by short name; keeps only articles whose title or lead names the stock.

    A bare-code search mixes in market round-ups (000001 is also the SSE Composite code).
    """
    digits, _, instrument = _identity(code)
    name = stock_name(digits)
    keys = [k for k in (name, digits) if k]
    inner = json.dumps({"uid": "", "keyword": name or digits, "type": ["cmsArticleWebOld"], "client": "web",
                        "clientType": "web", "clientVersion": "curr",
                        "param": {"cmsArticleWebOld": {"searchScope": "default", "sort": "time", "pageIndex": 1,
                                                       "pageSize": limit, "preTag": "", "postTag": ""}}},
                       separators=(",", ":"))
    raw = _get("https://search-api-web.eastmoney.com/search/jsonp?" + urlencode(dict(cb="jQuery_news", param=inner)),
               {"Referer": "https://so.eastmoney.com/"}).decode("utf-8", "replace")
    if "(" not in raw or ")" not in raw:
        raise Rejected("NEWS_RESPONSE_REJECTED")
    payload = _json(raw[raw.index("(") + 1:raw.rindex(")")])
    items = (payload.get("result") or {}).get("cmsArticleWebOld") if isinstance(payload, dict) else None
    if items is None:
        return []
    if not isinstance(items, list):
        raise Rejected("NEWS_RESPONSE_REJECTED")
    rows = []
    for item in items[:limit]:
        if not isinstance(item, dict):
            raise Rejected("NEWS_SCHEMA_INVALID")
        url = item.get("url") or ""
        url = "https://" + url[len("http://"):] if url.startswith("http://") else url
        title = _clean(item.get("title"))
        summary = _clean(item.get("content"), SUMMARY_CHARS)
        if not any(k in title or k in summary[:LEAD_CHARS] for k in keys):
            continue
        rows.append(_row("eastmoney", item.get("code") or url, title, summary, url, _stamp(item.get("date")), [instrument]))
    return rows


def cls(limit):
    params = {"appName": "CailianpressWeb", "os": "web", "sv": "7.7.5", "last_time": "", "refresh_type": "1",
              "rn": str(limit)}
    query = "&".join(f"{key}={params[key]}" for key in sorted(params))
    sign = hashlib.md5(hashlib.sha1(query.encode()).hexdigest().encode()).hexdigest()
    payload = _json(_get(f"https://www.cls.cn/v1/roll/get_roll_list?{query}&sign={sign}",
                         {"Referer": "https://www.cls.cn/"}))
    if not isinstance(payload, dict) or payload.get("errno") != 0:
        raise Rejected("NEWS_RESPONSE_REJECTED")
    items = (payload.get("data") or {}).get("roll_data")
    if not isinstance(items, list):
        raise Rejected("NEWS_RESPONSE_REJECTED")
    rows = []
    for item in items[:limit]:
        if not isinstance(item, dict) or not item.get("id"):
            raise Rejected("NEWS_SCHEMA_INVALID")
        body = _clean(item.get("content") or item.get("brief"))
        title = _clean(item.get("title")) or body[:60]
        rows.append(_row("cls", item["id"], title, body[:SUMMARY_CHARS],
                         item.get("shareurl") or f"https://www.cls.cn/detail/{item['id']}",
                         _stamp(item.get("ctime")), []))
    return rows


def wallstreetcn(limit):
    payload = _json(_get("https://api-one-wscn.awtmt.com/apiv1/content/lives?" +
                         urlencode(dict(channel="a-stock-channel", limit=limit)),
                         {"Referer": "https://wallstreetcn.com/"}))
    if not isinstance(payload, dict) or payload.get("code") != 20000 or not isinstance(payload.get("data"), dict):
        raise Rejected("NEWS_RESPONSE_REJECTED")
    items = payload["data"].get("items")
    if not isinstance(items, list):
        raise Rejected("NEWS_RESPONSE_REJECTED")
    rows = []
    for item in items[:limit]:
        if not isinstance(item, dict) or not item.get("id"):
            raise Rejected("NEWS_SCHEMA_INVALID")
        body = _clean(item.get("content_text"))
        title = _clean(item.get("title")) or body[:60]
        rows.append(_row("wallstreetcn", item["id"], title, body[:SUMMARY_CHARS],
                         item.get("uri") or f"https://wallstreetcn.com/livenews/{item['id']}",
                         _stamp(item.get("display_time")), []))
    return rows


def fetch(source, code=None, limit=20):
    if source not in SOURCES or not 1 <= limit <= MAX_ITEMS:
        raise Rejected("NEWS_SOURCE_INVALID")
    if (source in PER_STOCK) != (code is not None):
        raise Rejected("NEWS_SOURCE_INVALID")
    rows = cninfo(code, limit) if source == "cninfo" else eastmoney(code, limit) if source == "eastmoney" \
        else cls(limit) if source == "cls" else wallstreetcn(limit)
    unique = {}
    for row in rows:
        unique.setdefault((row["source_id"], row["url"]), row)
    return list(unique.values())


def cninfo_announcements_batch(codes, limit_per_stock=10, fetcher=None):
    """Fetch bounded CNINFO announcements for multiple A-share codes with event tagging."""
    import news_events

    fetch_fn = fetcher or cninfo
    bounded_limit = max(1, min(MAX_ITEMS, int(limit_per_stock)))
    results = []
    errors = []
    for raw_code in list(dict.fromkeys(codes or []))[:MAX_BATCH_CODES]:
        code = str(raw_code or "").strip().upper()
        try:
            items = fetch_fn(code, bounded_limit)
            for row in items:
                evt = news_events.classify_event(row.get("title", ""), row.get("summary") or "", "cninfo")
                results.append(dict(row, event=evt))
        except Exception as exc:
            errors.append(dict(code=code, error=str(exc)))
    return dict(count=len(results), items=results, errors=errors)

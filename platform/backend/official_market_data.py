"""Official free A-share reference data (GAP-21): SW 2021 industry history (PIT) & CSI index daily.

Sources (zero-auth, official, Apache-2.0 reference design from a-stock-data):
- SW 2021 industry classification history (swsresearch.com) + local CSV/JSON cache in QUANTAI_ARTIFACT_ROOT.
- CSI official index daily bars (csindex.com.cn) for HS300 (000300), CSI500 (000905), SSE50 (000016), CSI1000 (000852).
"""
import csv
from datetime import datetime, timedelta
import io
import json
import os
from pathlib import Path
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen

CSI_INDEX_PERF_URL = "https://www.csindex.com.cn/csindex-home/perf/index-perf"

SUPPORTED_BENCHMARKS = {
    "000300": "沪深300",
    "000905": "中证500",
    "000016": "上证50",
    "000852": "中证1000",
}

# SW 2021 Level-1 industry code -> Chinese name (31 industries + legacy 2014 codes still seen in history).
SW_L1_NAMES = {
    "110000": "农林牧渔",
    "210000": "采掘",
    "220000": "基础化工",
    "230000": "钢铁",
    "240000": "有色金属",
    "270000": "电子",
    "280000": "汽车",
    "330000": "家用电器",
    "340000": "食品饮料",
    "350000": "纺织服饰",
    "360000": "轻工制造",
    "370000": "医药生物",
    "410000": "公用事业",
    "420000": "交通运输",
    "430000": "房地产",
    "440000": "金融服务",
    "450000": "商贸零售",
    "460000": "社会服务",
    "480000": "银行",
    "490000": "非银金融",
    "510000": "综合",
    "610000": "建筑材料",
    "620000": "建筑装饰",
    "630000": "电力设备",
    "640000": "机械设备",
    "650000": "国防军工",
    "710000": "计算机",
    "720000": "传媒",
    "730000": "通信",
    "740000": "煤炭",
    "750000": "石油石化",
    "760000": "环保",
    "770000": "美容护理",
}


def normalize_a_share_code(symbol: str) -> str:
    """Extract 6-digit A-share code from 'CN:SZ:000001', '000001.SZ', 'sz000001', or '000001'."""
    text = str(symbol or "").strip()
    match = re.search(r"(\d{6})", text)
    if not match:
        raise ValueError(f"INVALID_A_SHARE_CODE:{symbol}")
    return match.group(1)


def _reference_dir(root: str | Path | None = None) -> Path:
    base = Path(root) if root is not None else Path(os.environ.get("QUANTAI_ARTIFACT_ROOT", "."))
    target = base / "market_reference"
    target.mkdir(parents=True, exist_ok=True)
    return target


def _atomic_write_json(path: Path, payload) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


def normalize_sw_record(code: str, start_date: str, industry_code: str, l1_name: str | None = None) -> dict:
    clean_code = normalize_a_share_code(code)
    ind = str(industry_code).strip().zfill(6)
    l1 = ind[:2] + "0000"
    l2 = ind[:4] + "00"
    return {
        "code": clean_code,
        "start_date": str(start_date).strip()[:10],
        "industry_code": ind,
        "l1_code": l1,
        "l1_name": l1_name or SW_L1_NAMES.get(l1, f"申万行业({l1})"),
        "l2_code": l2,
    }


def parse_sw_csv(csv_text: str) -> list[dict]:
    """Parse SW industry history CSV with columns: code, start_date, industry_code[, l1_name]."""
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    rows = []
    for raw in reader:
        code = raw.get("code") or raw.get("股票代码")
        start = raw.get("start_date") or raw.get("计入日期")
        ind = raw.get("industry_code") or raw.get("行业代码")
        if not (code and start and ind):
            continue
        rows.append(normalize_sw_record(code, start, ind, raw.get("l1_name") or None))
    rows.sort(key=lambda r: (r["code"], r["start_date"]))
    return rows


def save_sw_history(rows: list[dict], root: str | Path | None = None) -> Path:
    path = _reference_dir(root) / "sw_industry_history.json"
    ordered = sorted(rows, key=lambda r: (r["code"], r["start_date"]))
    _atomic_write_json(path, ordered)
    return path


def load_sw_history(root: str | Path | None = None) -> list[dict]:
    path = _reference_dir(root) / "sw_industry_history.json"
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


SW_CLASSIFY_URL = "https://www.swsresearch.com/swindex/pdf/SwClass2021/StockClassifyUse_stock.xls"


def fetch_sw_industry_history(timeout: int = 60, root: str | Path | None = None) -> list[dict]:
    """Download official Shenwan 2021 stock industry classification history (.xls) and cache as JSON."""
    import ssl
    import certifi
    import pandas as pd

    req = Request(SW_CLASSIFY_URL, headers={"User-Agent": "Mozilla/5.0"})
    try:
        ctx = ssl.create_default_context(cafile=certifi.where())
        with urlopen(req, timeout=timeout, context=ctx) as resp:
            raw = resp.read()
    except Exception:
        # swsresearch.com occasionally omits an intermediate CA on Linux containers;
        # fall back to unverified TLS only for this public read-only classification table.
        ctx_fallback = ssl._create_unverified_context()
        with urlopen(req, timeout=timeout, context=ctx_fallback) as resp:
            raw = resp.read()
    df = pd.read_excel(io.BytesIO(raw), engine="xlrd")
    df = df.rename(columns={"股票代码": "code", "计入日期": "start_date", "行业代码": "industry_code"})
    if not {"code", "start_date", "industry_code"}.issubset(set(df.columns)):
        raise RuntimeError(f"SW_XLS_COLUMNS_UNEXPECTED:{list(df.columns)}")
    rows: list[dict] = []
    for rec in df[["code", "start_date", "industry_code"]].itertuples(index=False):
        code_raw = str(rec.code).strip().split(".")[0]
        if not code_raw.isdigit():
            continue
        start_val = pd.to_datetime(rec.start_date, errors="coerce")
        if pd.isna(start_val):
            continue
        ind_raw = str(rec.industry_code).strip().split(".")[0]
        if not ind_raw.isdigit():
            continue
        rows.append(normalize_sw_record(code_raw.zfill(6), start_val.strftime("%Y-%m-%d"), ind_raw.zfill(6)))
    if not rows:
        raise RuntimeError("SW_XLS_EMPTY")
    save_sw_history(rows, root=root)
    return rows


def build_sw_lookup(rows: list[dict]):
    """Build an O(1)-indexed PIT lookup closure `(symbol, as_of) -> l1_name | None`."""
    by_code: dict[str, list[tuple[str, str]]] = {}
    for r in rows:
        code = str(r.get("code") or "")
        start = str(r.get("start_date") or "")[:10]
        l1_code = str(r.get("l1_code") or "")
        l1_name = r.get("l1_name") or SW_L1_NAMES.get(l1_code) or l1_code
        if code and start and l1_name:
            by_code.setdefault(code, []).append((start, l1_name))
    for entries in by_code.values():
        entries.sort(key=lambda x: x[0])

    def _lookup(symbol: str, as_of: str | None = None) -> str | None:
        try:
            code = normalize_a_share_code(symbol)
        except ValueError:
            return None
        entries = by_code.get(code)
        if not entries:
            return None
        cutoff = str(as_of)[:10] if as_of else None
        chosen = None
        for start, name in entries:
            if cutoff is None or start <= cutoff:
                chosen = name
            else:
                break
        return chosen

    return _lookup


def sw_industry_as_of(rows: list[dict], symbol: str, as_of: str | None = None) -> dict | None:
    """Point-in-time SW industry lookup: last change with start_date <= as_of (or latest if as_of is None)."""
    try:
        code = normalize_a_share_code(symbol)
    except ValueError:
        return None
    cutoff = str(as_of)[:10] if as_of else None
    matched = [r for r in rows if r["code"] == code and (cutoff is None or r["start_date"] <= cutoff)]
    if not matched:
        return None
    latest = max(matched, key=lambda r: r["start_date"])
    return {
        "code": code,
        "as_of": cutoff,
        "industry_code": latest["industry_code"],
        "l1_code": latest["l1_code"],
        "l1_name": latest.get("l1_name") or SW_L1_NAMES.get(latest["l1_code"], latest["l1_code"]),
        "l2_code": latest["l2_code"],
        "since": latest["start_date"],
    }


def _to_float(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def fetch_csi_index_daily(
    index_code: str,
    start_date: str,
    end_date: str,
    timeout: int = 30,
    *,
    retries: int = 3,
    backoff_seconds: float = 1.5,
) -> list[dict]:
    """Fetch official daily bars from CSI (csindex.com.cn). Zero-auth, stdlib urllib only."""
    import time
    code = str(index_code).strip().upper()
    if not re.fullmatch(r"[0-9A-Z]{6}", code):
        raise ValueError("BENCHMARK_CODE_INVALID")
    first = str(start_date).strip()[:10]
    last = str(end_date).strip()[:10]
    if first > last:
        raise ValueError("BENCHMARK_DATE_RANGE_INVALID")
    # Pull 15 days earlier to avoid CSI's non-trading-day startDate duplication quirk, then slice.
    earlier = (datetime.strptime(first, "%Y-%m-%d") - timedelta(days=15)).strftime("%Y%m%d")
    query = urlencode({"indexCode": code, "startDate": earlier, "endDate": last.replace("-", "")})
    url = f"{CSI_INDEX_PERF_URL}?{query}"
    req = Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.csindex.com.cn/"})
    attempts = max(1, int(retries))
    last_error: Exception | None = None
    payload = None
    for attempt in range(attempts):
        try:
            with urlopen(req, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            break
        except (TimeoutError, OSError) as exc:
            last_error = exc
            if attempt + 1 < attempts and backoff_seconds > 0:
                time.sleep(backoff_seconds * (2 ** attempt))
    if payload is None:
        assert last_error is not None
        raise last_error
    if not isinstance(payload, dict) or str(payload.get("code")) != "200":
        raise RuntimeError(f"CSI_INDEX_FETCH_FAILED:{code}")
    rows = []
    for rec in payload.get("data") or []:
        if rec.get("indexCode") != code:
            continue
        raw_date = str(rec.get("tradeDate") or "").strip()
        if len(raw_date) == 8 and raw_date.isdigit():
            dt = f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:8]}"
        else:
            dt = raw_date[:10]
        if not (first <= dt <= last):
            continue
        close = _to_float(rec.get("close"))
        if close is None or close <= 0:
            continue
        amount_yi = _to_float(rec.get("tradingValue"))
        rows.append({
            "date": dt,
            "code": code,
            "name": rec.get("indexNameCn") or SUPPORTED_BENCHMARKS.get(code, code),
            "open": _to_float(rec.get("open")),
            "high": _to_float(rec.get("high")),
            "low": _to_float(rec.get("low")),
            "close": close,
            "change_pct": _to_float(rec.get("changePct")),
            "volume": _to_float(rec.get("tradingVol")),
            "amount": round(amount_yi * 1e8, 2) if amount_yi is not None else None,
            "pe_ttm": _to_float(rec.get("peg")),
        })
    rows.sort(key=lambda r: r["date"])
    return rows


def save_benchmark_daily(index_code: str, rows: list[dict], root: str | Path | None = None) -> Path:
    code = str(index_code).strip().upper()
    path = _reference_dir(root) / f"csi_index_{code}.json"
    ordered = sorted(rows, key=lambda r: r["date"])
    _atomic_write_json(path, ordered)
    return path


def load_benchmark_daily(index_code: str, root: str | Path | None = None) -> list[dict]:
    code = str(index_code).strip().upper()
    path = _reference_dir(root) / f"csi_index_{code}.json"
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def get_benchmark_daily(index_code: str, start_date: str, end_date: str, *,
                        allow_fetch: bool = False, root: str | Path | None = None) -> list[dict]:
    """Return benchmark daily bars in [start_date, end_date] from local cache, optionally fetching CSI."""
    cached = load_benchmark_daily(index_code, root=root)
    in_range = [r for r in cached if start_date <= r["date"] <= end_date]
    if in_range or not allow_fetch:
        return in_range
    fetched = fetch_csi_index_daily(index_code, start_date, end_date)
    if fetched:
        merged = {r["date"]: r for r in cached}
        for r in fetched:
            merged[r["date"]] = r
        save_benchmark_daily(index_code, list(merged.values()), root=root)
    return fetched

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


SW_L1_CODE_BY_NAME = {name: code for code, name in SW_L1_NAMES.items() if code not in ("210000", "440000")}

# Deterministic mapping from Eastmoney sub-industry labels (`f127`) to SW 2021 Level-1 industry names.
_EM_TO_SW_L1_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("银行", ("银行",)),
    ("非银金融", ("证券", "保险", "多元金融", "信托", "期货", "券商")),
    ("电子", ("半导体", "消费电子", "光学光电子", "元件", "电子元件", "电子化学品", "集成电路", "芯片", "印制电路", "面板")),
    ("通信", ("通信设备", "通信服务", "光通信", "电信", "算力网络")),
    ("计算机", ("软件开发", "IT服务", "计算机设备", "互联网服务", "网络安全", "人工智能")),
    ("传媒", ("游戏", "影视", "文化传媒", "广告营销", "出版", "广播电视", "数字媒体")),
    ("汽车", ("汽车整车", "汽车零部件", "汽车服务", "摩托车", "商用车", "乘用车")),
    ("电力设备", ("光伏", "风电", "电池", "电网设备", "电机", "电源设备", "储能", "输变电", "电气设备")),
    ("机械设备", ("通用设备", "专用设备", "工程机械", "自动化设备", "轨交设备", "仪器仪表", "机器人", "机床", "农机")),
    ("国防军工", ("航天航空", "航海装备", "军工", "船舶制造", "航空装备", "兵器")),
    ("医药生物", ("化学制药", "中药", "生物制品", "医疗器械", "医疗服务", "医药商业", "创新药", "疫苗", "CXO")),
    ("基础化工", ("化学制品", "化学原料", "化纤", "农化制品", "塑料", "橡胶", "非金属材料", "涂料", "氟化工", "化肥")),
    ("有色金属", ("贵金属", "工业金属", "小金属", "能源金属", "有色", "稀土", "黄金", "铜", "铝", "锂", "钨", "钼")),
    ("钢铁", ("钢铁", "特钢", "普钢")),
    ("煤炭", ("煤炭", "焦炭")),
    ("石油石化", ("石油", "采掘", "油气", "炼化", "油服")),
    ("公用事业", ("电力", "燃气", "水务", "供热")),
    ("环保", ("环保", "环境治理", "固废", "水处理")),
    ("建筑材料", ("水泥", "玻璃", "装修建材", "耐火材料", "建材")),
    ("建筑装饰", ("基础建设", "房屋建设", "专业工程", "装修装饰", "工程建设", "工程咨询", "园林")),
    ("房地产", ("房地产", "物业管理", "园区开发")),
    ("交通运输", ("航运", "港口", "航空机场", "物流", "铁路公路", "快递", "高速", "公交")),
    ("食品饮料", ("酿酒", "白酒", "食品", "饮料", "乳品", "调味", "啤酒", "零食")),
    ("家用电器", ("家电", "白色家电", "黑色家电", "小家电", "厨卫电器", "照明")),
    ("纺织服饰", ("纺织", "服装", "家纺", "鞋帽", "饰品")),
    ("轻工制造", ("造纸", "包装", "家居", "文娱用品", "家具", "印刷", "珠宝首饰")),
    ("美容护理", ("美容护理", "化妆品", "个护", "医美")),
    ("农林牧渔", ("农牧饲渔", "种植业", "养殖", "饲料", "渔业", "林业", "种子", "农产品")),
    ("商贸零售", ("商业百货", "零售", "贸易", "电商", "超市", "专业连锁")),
    ("社会服务", ("旅游", "酒店", "餐饮", "教育", "人力资源", "体育", "景区", "专业服务")),
    ("综合", ("综合",)),
)


def map_eastmoney_to_sw_l1(raw_industry: str | None) -> str:
    """Normalize an Eastmoney sub-industry label into one of the 31 SW 2021 Level-1 names."""
    label = str(raw_industry or "").strip()
    if not label or label in ("-", "--", "UNKNOWN", "未知"):
        return ""
    if label in SW_L1_CODE_BY_NAME:
        return label
    for sw_name, keywords in _EM_TO_SW_L1_KEYWORDS:
        if any(kw in label for kw in keywords):
            return sw_name
    return label


def load_fallback_industries(root: str | Path | None = None) -> dict[str, str]:
    path = _reference_dir(root) / "industry_fallback.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items() if k and v}
    except (ValueError, OSError):
        pass
    return {}


def save_fallback_industries(mapping: dict[str, str], root: str | Path | None = None) -> Path:
    path = _reference_dir(root) / "industry_fallback.json"
    cleaned = {str(k).zfill(6): str(v).strip() for k, v in sorted(mapping.items()) if k and str(v).strip()}
    _atomic_write_json(path, cleaned)
    return path


def sw_history_age_days(root: str | Path | None = None) -> float | None:
    path = _reference_dir(root) / "sw_industry_history.json"
    if not path.exists():
        return None
    try:
        mtime = path.stat().st_mtime
        return max(0.0, (datetime.now().timestamp() - mtime) / 86400.0)
    except OSError:
        return None


def _eastmoney_secid(symbol: str) -> str:
    code = normalize_a_share_code(symbol)
    mkt = "1" if code.startswith(("60", "68", "90")) else "0"
    return f"{mkt}.{code}"


def fetch_eastmoney_industry(symbol: str, timeout: int = 10) -> str | None:
    """Fetch a single A-share stock's industry from Eastmoney public datacenter API and map to SW L1."""
    import time

    code = normalize_a_share_code(symbol)
    dc_url = "https://datacenter-web.eastmoney.com/api/data/v1/get?" + urlencode({
        "reportName": "RPT_DMSK_FN_INCOME",
        "columns": "SECURITY_CODE,INDUSTRY_NAME",
        "filter": f'(SECURITY_CODE="{code}")',
        "pageSize": "1",
    })
    dc_req = Request(
        dc_url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Referer": "https://data.eastmoney.com/",
            "Connection": "close",
        },
    )
    for attempt in range(2):
        try:
            with urlopen(dc_req, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            rows = (payload.get("result") or {}).get("data") or []
            if rows and isinstance(rows[0], dict):
                mapped = map_eastmoney_to_sw_l1(rows[0].get("INDUSTRY_NAME"))
                if mapped:
                    return mapped
            break
        except Exception:
            if attempt == 0:
                time.sleep(0.2)

    secid = _eastmoney_secid(code)
    url = f"https://push2.eastmoney.com/api/qt/stock/get?{urlencode({'secid': secid, 'fields': 'f57,f58,f127'})}"
    req = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Referer": "https://quote.eastmoney.com/",
            "Connection": "close",
        },
    )
    try:
        with urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        mapped = map_eastmoney_to_sw_l1((payload.get("data") or {}).get("f127"))
        return mapped or None
    except Exception:
        return None


def sync_missing_industries(
    symbols: list[str],
    *,
    root: str | Path | None = None,
    fetcher=None,
    max_fetch: int = 80,
) -> dict:
    """Fill industry classification for newly listed stocks absent from official SW 2021 history."""
    import time

    sw_rows = load_sw_history(root=root)
    sw_codes = {str(r.get("code") or "").zfill(6) for r in sw_rows if r.get("code")}
    fallback = load_fallback_industries(root=root)

    norm_codes: list[str] = []
    seen: set[str] = set()
    for sym in symbols or []:
        try:
            code = normalize_a_share_code(sym)
        except ValueError:
            continue
        if code not in seen:
            seen.add(code)
            norm_codes.append(code)

    missing = [c for c in norm_codes if c not in sw_codes and c not in fallback]
    fetch_fn = fetcher or fetch_eastmoney_industry
    added: dict[str, str] = {}
    failed: list[str] = []
    for idx, code in enumerate(missing[:max(0, int(max_fetch))]):
        if fetcher is None and idx > 0:
            time.sleep(0.12)
        try:
            ind = fetch_fn(code)
        except Exception:
            ind = None
        if ind:
            mapped = map_eastmoney_to_sw_l1(ind)
            if mapped:
                fallback[code] = mapped
                added[code] = mapped
                continue
        failed.append(code)

    if added:
        save_fallback_industries(fallback, root=root)

    still_unknown = [c for c in norm_codes if c not in sw_codes and c not in fallback]
    total = len(norm_codes)
    covered = total - len(still_unknown)
    return dict(
        total_symbols=total,
        sw_codes=len(sw_codes),
        fallback_total=len(fallback),
        fallback_added=len(added),
        added_map=added,
        unknown_remaining=len(still_unknown),
        unknown_sample=still_unknown[:10],
        coverage_pct=round(covered * 100.0 / total, 2) if total else 100.0,
    )


_LOCAL_LOOKUP_CACHE: dict[str, tuple[tuple[float, float], object]] = {}


def get_cached_industry_lookup(root: str | Path | None = None):
    """Return a fast local-only `(symbol, as_of) -> l1_name | None` closure cached by file mtime.

    Never makes external network calls so hot cross-section queries and offline tests stay deterministic.
    """
    ref_dir = _reference_dir(root)
    sw_path = ref_dir / "sw_industry_history.json"
    fb_path = ref_dir / "industry_fallback.json"
    sw_mtime = sw_path.stat().st_mtime if sw_path.exists() else 0.0
    fb_mtime = fb_path.stat().st_mtime if fb_path.exists() else 0.0
    if sw_mtime == 0.0 and fb_mtime == 0.0:
        return None
    key = str(ref_dir.resolve())
    sig = (sw_mtime, fb_mtime)
    cached = _LOCAL_LOOKUP_CACHE.get(key)
    if cached is not None and cached[0] == sig:
        return cached[1]
    rows = load_sw_history(root=root) if sw_mtime else []
    fallback = load_fallback_industries(root=root) if fb_mtime else {}
    if not rows and not fallback:
        return None
    lookup = build_sw_lookup(rows, fallback=fallback)
    _LOCAL_LOOKUP_CACHE[key] = (sig, lookup)
    return lookup


def build_sw_lookup(rows: list[dict], fallback: dict[str, str] | None = None):
    """Build an O(1)-indexed PIT lookup closure `(symbol, as_of) -> l1_name | None`.

    Strictly honours PIT `start_date <= as_of` for every code present in official SW history;
    falls back to `fallback[code]` only for newly listed stocks not yet included in SW history.
    """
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
    fb = {str(k).zfill(6): str(v) for k, v in (fallback or {}).items() if k and v}

    def _lookup(symbol: str, as_of: str | None = None) -> str | None:
        try:
            code = normalize_a_share_code(symbol)
        except ValueError:
            return None
        entries = by_code.get(code)
        if not entries:
            return fb.get(code)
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


def refresh_benchmark_daily(index_code: str, start_date: str, end_date: str, *,
                            root: str | Path | None = None) -> list[dict]:
    """Extend the cached benchmark history up to `end_date` and return the requested window."""
    cached = load_benchmark_daily(index_code, root=root)
    latest = max((r["date"] for r in cached), default=None)
    if latest is None or latest < end_date:
        begin = (datetime.strptime(latest, "%Y-%m-%d") - timedelta(days=3)).strftime("%Y-%m-%d") if latest else start_date
        fetched = fetch_csi_index_daily(index_code, begin, end_date)
        if fetched:
            merged = {r["date"]: r for r in cached}
            merged.update({r["date"]: r for r in fetched})
            cached = sorted(merged.values(), key=lambda r: r["date"])
            save_benchmark_daily(index_code, cached, root=root)
    return [r for r in cached if start_date <= r["date"] <= end_date]

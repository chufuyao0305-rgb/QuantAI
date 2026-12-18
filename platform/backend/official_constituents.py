"""Benchmark constituent inputs for Brinson attribution (GAP-21).

Official / zero-auth sources:
- SW 2021 stock classification history (swsresearch.com `StockClassifyUse_stock.xls`): point-in-time industry changes.
- CSI constituent weights (oss-ch.csindex.com.cn `{code}closeweight.xls`): latest snapshot only, not point-in-time.
- Constituent daily closes (Tencent `newfqkline/get`, unadjusted): rate-limited, so they are synced offline.

Network access happens only in `fetch_*` / `sync_benchmark_sector_inputs`. Attribution reads the local cache.

Limitation: CSI weights are a single latest snapshot (`weight_date`). The cache is only valid for windows that start
on or after `weight_date`; `portfolio_risk._brinson_block` enforces this and fails closed for earlier windows.
"""
from __future__ import annotations

import json
import ssl
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import official_market_data as omd

SW_CLASSIFY_URL = "https://www.swsresearch.com/swindex/pdf/SwClass2021/StockClassifyUse_stock.xls"
CSI_CLOSEWEIGHT_URL = (
    "https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/autofile/closeweight/{code}closeweight.xls"
)
# swsresearch.com serves only its leaf certificate. This public intermediate (GeoTrust G2 TLS CN RSA4096 SHA256 2022 CA1,
# which chains to DigiCert Global Root G2 in the system store) is trusted for that download only; verification stays on.
SW_INTERMEDIATE_CA = Path(__file__).resolve().parent / "certs" / "swsresearch_intermediate_geotrust_g2_tls_cn_rsa4096_2022_ca1.pem"
TENCENT_KLINE_HOSTS = ("https://web.ifzq.gtimg.cn", "https://ifzq.gtimg.cn")
TENCENT_KLINE_PATH = "/appstock/app/newfqkline/get"
MAX_WINDOW_DAYS = 400  # one Tencent request returns at most 640 bars; ~400 calendar days stays well inside that
_SW_REQUIRED_COLUMNS = ("股票代码", "计入日期", "行业代码")


# ---------- low-level helpers ----------

def _http_get(url: str, *, referer: str, timeout: int, context: ssl.SSLContext | None = None) -> bytes:
    req = Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": referer})
    with urlopen(req, timeout=timeout, context=context) as resp:
        return resp.read()


def _sw_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if SW_INTERMEDIATE_CA.exists():
        ctx.load_verify_locations(cafile=str(SW_INTERMEDIATE_CA))
    return ctx


def _read_xls_rows(data: bytes) -> list[list]:
    try:
        import xlrd  # pinned in requirements.lock
    except ImportError as exc:  # pragma: no cover - only when the lock is not installed
        raise RuntimeError("XLRD_NOT_INSTALLED") from exc
    sheet = xlrd.open_workbook(file_contents=data).sheet_by_index(0)
    return [sheet.row_values(r) for r in range(sheet.nrows)]


def excel_serial_to_date(value) -> str:
    serial = float(value)
    if serial < 1:
        raise ValueError(f"EXCEL_DATE_INVALID:{value}")
    return (date(1899, 12, 30) + timedelta(days=int(serial))).isoformat()


def _date_text(value) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return excel_serial_to_date(value)
    text = str(value or "").strip()
    if len(text) == 8 and text.isdigit():
        return f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    datetime.strptime(text[:10], "%Y-%m-%d")  # raises ValueError when malformed
    return text[:10]


def _text(value) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value or "").strip()


# ---------- SW industry history ----------

def parse_sw_classify_table(rows: list[list]) -> list[dict]:
    """Parse SW stock classification rows (header: 股票代码 / 计入日期 / 行业代码 / 更新日期)."""
    if not rows:
        raise ValueError("SW_CLASSIFY_EMPTY")
    header = [_text(c) for c in rows[0]]
    if any(name not in header for name in _SW_REQUIRED_COLUMNS):
        raise ValueError("SW_CLASSIFY_HEADER_CHANGED")
    i_code, i_date, i_ind = (header.index(name) for name in _SW_REQUIRED_COLUMNS)
    width = max(i_code, i_date, i_ind) + 1
    out = []
    for row in rows[1:]:
        if len(row) < width or row[i_date] in ("", None):
            continue
        code, ind = _text(row[i_code]), _text(row[i_ind])
        if not code or not ind:
            continue
        out.append(omd.normalize_sw_record(code, _date_text(row[i_date]), ind))
    out.sort(key=lambda r: (r["code"], r["start_date"]))
    return out


def fetch_sw_classify(timeout: int = 60) -> list[dict]:
    data = _http_get(SW_CLASSIFY_URL, referer="https://www.swsresearch.com/", timeout=timeout, context=_sw_ssl_context())
    return parse_sw_classify_table(_read_xls_rows(data))


# ---------- CSI constituent weights ----------

def parse_csi_closeweight_table(rows: list[list], index_code: str) -> dict:
    """Parse CSI closeweight rows into {index_code, weight_date, constituents: [{code, name, weight_pct}]}."""
    if not rows:
        raise ValueError("CSI_WEIGHT_EMPTY")
    header = [_text(c) for c in rows[0]]

    def col(prefix: str) -> int:
        matches = [i for i, name in enumerate(header) if name.startswith(prefix)]
        if not matches:
            raise ValueError("CSI_WEIGHT_HEADER_CHANGED")
        return matches[0]

    i_date, i_code, i_name, i_w = col("日期"), col("成份券代码"), col("成份券名称"), col("权重")
    width = max(i_date, i_code, i_name, i_w) + 1
    dates, members = set(), {}
    for row in rows[1:]:
        if len(row) < width or not _text(row[i_code]):
            continue
        dates.add(_date_text(_text(row[i_date])))  # CSI dates are YYYYMMDD text, never Excel serials
        code = omd.normalize_a_share_code(_text(row[i_code]))
        members[code] = {"code": code, "name": _text(row[i_name]), "weight_pct": float(row[i_w])}
    if not members:
        raise ValueError("CSI_WEIGHT_EMPTY")
    if len(dates) != 1:
        raise ValueError("CSI_WEIGHT_DATE_AMBIGUOUS")
    total = sum(m["weight_pct"] for m in members.values())
    if not 95.0 <= total <= 105.0:
        raise ValueError(f"CSI_WEIGHT_SUM_INVALID:{round(total, 4)}")
    return {
        "index_code": index_code,
        "weight_date": dates.pop(),
        "constituents": sorted(members.values(), key=lambda m: m["code"]),
    }


def fetch_csi_closeweight(index_code: str, timeout: int = 60) -> dict:
    code = str(index_code).strip()
    if code not in omd.SUPPORTED_BENCHMARKS:
        raise ValueError("BENCHMARK_UNSUPPORTED")
    data = _http_get(CSI_CLOSEWEIGHT_URL.format(code=code), referer="https://www.csindex.com.cn/", timeout=timeout)
    return parse_csi_closeweight_table(_read_xls_rows(data), code)


# ---------- constituent daily closes (Tencent) ----------

def tencent_symbol(code6: str) -> str:
    code = omd.normalize_a_share_code(code6)
    if code.startswith("6"):
        return f"sh{code}"
    if code[0] in ("0", "3"):
        return f"sz{code}"
    raise ValueError(f"BENCHMARK_CONSTITUENT_EXCHANGE_UNSUPPORTED:{code}")


def parse_tencent_closes(payload: dict, symbol: str) -> dict[str, float]:
    """Return {date: unadjusted close} from a Tencent newfqkline day payload (row layout: date, open, close, ...)."""
    if not isinstance(payload, dict) or payload.get("code") not in (0, None):
        raise RuntimeError(f"TENCENT_KLINE_ERROR:{symbol}")
    node = (payload.get("data") or {}).get(symbol)
    if not isinstance(node, dict):
        raise RuntimeError(f"TENCENT_KLINE_FORMAT_CHANGED:{symbol}")
    items = node.get("day", [])
    if not isinstance(items, list):
        raise RuntimeError(f"TENCENT_KLINE_FORMAT_CHANGED:{symbol}")
    closes: dict[str, float] = {}
    for item in items:
        day = _date_text(item[0])
        close = float(item[2])
        if close <= 0:
            raise RuntimeError(f"TENCENT_KLINE_BAD_CLOSE:{symbol}:{day}")
        closes[day] = close
    return closes


def fetch_tencent_closes(code6: str, start_date: str, end_date: str, timeout: int = 20) -> dict[str, float]:
    symbol = tencent_symbol(code6)
    first, last = str(start_date)[:10], str(end_date)[:10]
    if first > last:
        raise ValueError("BENCHMARK_DATE_RANGE_INVALID")
    query = urlencode({"param": f"{symbol},day,{first},{last},640,"}, safe=",")
    last_error: Exception | None = None
    for host in TENCENT_KLINE_HOSTS:
        try:
            raw = _http_get(f"{host}{TENCENT_KLINE_PATH}?{query}", referer="https://gu.qq.com/", timeout=timeout)
            closes = parse_tencent_closes(json.loads(raw.decode("utf-8")), symbol)
            return {d: c for d, c in closes.items() if first <= d <= last}
        except Exception as exc:  # any malformed row / network error: try the next host, keep the cause
            last_error = exc
    raise RuntimeError(f"TENCENT_KLINE_FETCH_FAILED:{code6}") from last_error


# ---------- cache ----------

def _constituents_path(index_code: str, root: str | Path | None) -> Path:
    return omd._reference_dir(root) / f"benchmark_constituents_{str(index_code).strip()}.json"


def save_benchmark_constituents(index_code: str, doc: dict, root: str | Path | None = None) -> Path:
    path = _constituents_path(index_code, root)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)
    return path


def load_benchmark_constituents(index_code: str, root: str | Path | None = None) -> dict | None:
    path = _constituents_path(index_code, root)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


# ---------- sync (offline, explicit) ----------

def build_constituent_doc(index_code: str, weights: dict, sw_rows: list[dict], closes_by_code: dict[str, dict[str, float]],
                          failed: list[str], start_date: str, end_date: str) -> dict:
    """Assemble the cached document: constituents mapped to SW L1 as of the weight date, plus their closes."""
    constituents = []
    for member in weights["constituents"]:
        info = omd.sw_industry_as_of(sw_rows, member["code"], as_of=weights["weight_date"])
        constituents.append({
            "code": member["code"],
            "name": member["name"],
            "weight_pct": member["weight_pct"],
            "l1_code": info["l1_code"] if info else "UNCLASSIFIED",
            "l1_name": info["l1_name"] if info else "未分类",
        })
    return {
        "index_code": index_code,
        "weight_date": weights["weight_date"],
        "window": {"start": start_date, "end": end_date},
        "synced_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "constituents": constituents,
        "closes": closes_by_code,
        "failed_codes": sorted(failed),
    }


def sync_benchmark_sector_inputs(index_code: str, start_date: str, end_date: str, *, root: str | Path | None = None,
                                 sleep_seconds: float = 0.25) -> dict:
    """Fetch CSI weights, SW history and constituent closes; cache them for Brinson. Network-heavy (~300 requests)."""
    code = str(index_code).strip()
    if code not in omd.SUPPORTED_BENCHMARKS:
        raise ValueError("BENCHMARK_UNSUPPORTED")
    first, last = str(start_date)[:10], str(end_date)[:10]
    if first > last:
        raise ValueError("BENCHMARK_DATE_RANGE_INVALID")
    if (datetime.strptime(last, "%Y-%m-%d") - datetime.strptime(first, "%Y-%m-%d")).days > MAX_WINDOW_DAYS:
        raise ValueError("BENCHMARK_SYNC_WINDOW_TOO_LONG")

    weights = fetch_csi_closeweight(code)
    sw_rows = fetch_sw_classify()
    omd.save_sw_history(sw_rows, root=root)

    closes_by_code: dict[str, dict[str, float]] = {}
    failed: list[str] = []
    for index, member in enumerate(weights["constituents"]):
        try:
            closes_by_code[member["code"]] = fetch_tencent_closes(member["code"], first, last)
        except RuntimeError:
            failed.append(member["code"])
        if sleep_seconds and index + 1 < len(weights["constituents"]):
            time.sleep(sleep_seconds)

    doc = build_constituent_doc(code, weights, sw_rows, closes_by_code, failed, first, last)
    path = save_benchmark_constituents(code, doc, root=root)
    return {
        "index_code": code,
        "weight_date": weights["weight_date"],
        "constituents": len(weights["constituents"]),
        "with_closes": len(closes_by_code),
        "failed_codes": failed,
        "path": str(path),
    }

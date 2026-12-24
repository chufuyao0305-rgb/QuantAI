"""Benchmark constituent inputs for Brinson attribution (GAP-21).

Official / zero-auth sources:
- SW 2021 stock classification history (swsresearch.com `StockClassifyUse_stock.xls`): point-in-time industry changes.
- CSI constituent weights (oss-ch.csindex.com.cn `{code}closeweight.xls`): the latest official month-end snapshot.
  CSI publishes no historical weight query, so history is built by syncing one snapshot per month.
- Constituent daily closes (Tencent `newfqkline/get`, unadjusted): rate-limited, so they are synced offline.

Cache layout (QUANTAI_ARTIFACT_ROOT/market_reference/):
- benchmark_weights_{code}_{weight_date}.json: one snapshot per CSI weight date (constituents + SW L1 mapping).
- benchmark_closes_{code}.json: constituent closes accumulated across syncs, with `synced_through`.

Network access happens only in `fetch_*` / `sync_benchmark_sector_inputs`. Attribution reads the cache only.
A snapshot is effective from its weight_date close; attribution windows must start on/after that date and must not
run past the next snapshot (see portfolio_risk._brinson_block).
"""
from __future__ import annotations

import json
import re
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
MAX_SYNC_SPAN_DAYS = 700  # one Tencent request returns at most 640 trading bars (~2.5 years)
_SW_REQUIRED_COLUMNS = ("股票代码", "计入日期", "行业代码")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


# ---------- low-level helpers ----------

def _http_get(
    url: str,
    *,
    referer: str,
    timeout: int,
    context: ssl.SSLContext | None = None,
    retries: int = 3,
    backoff_seconds: float = 1.5,
) -> bytes:
    req = Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": referer})
    attempts = max(1, int(retries))
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            with urlopen(req, timeout=timeout, context=context) as resp:
                return resp.read()
        except (TimeoutError, OSError) as exc:
            last_error = exc
            if attempt + 1 < attempts and backoff_seconds > 0:
                time.sleep(backoff_seconds * (2 ** attempt))
    assert last_error is not None
    raise last_error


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


def _days_between(a: str, b: str) -> int:
    return abs((datetime.strptime(b, "%Y-%m-%d") - datetime.strptime(a, "%Y-%m-%d")).days)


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


# ---------- cache: weight snapshots ----------

def _snapshot_path(index_code: str, weight_date: str, root: str | Path | None) -> Path:
    return omd._reference_dir(root) / f"benchmark_weights_{str(index_code).strip()}_{weight_date}.json"


def save_weight_snapshot(index_code: str, doc: dict, root: str | Path | None = None) -> Path:
    path = _snapshot_path(index_code, doc["weight_date"], root)
    omd._atomic_write_json(path, doc)
    return path


def list_weight_snapshots(index_code: str, root: str | Path | None = None) -> list[str]:
    code = str(index_code).strip()
    prefix, suffix = f"benchmark_weights_{code}_", ".json"
    dates = []
    for path in omd._reference_dir(root).glob(f"{prefix}*{suffix}"):
        candidate = path.name[len(prefix):-len(suffix)]
        if _DATE_RE.fullmatch(candidate):
            dates.append(candidate)
    return sorted(dates)


def load_weight_snapshot(index_code: str, weight_date: str, root: str | Path | None = None) -> dict | None:
    path = _snapshot_path(index_code, weight_date, root)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def select_weight_snapshot(index_code: str, first_date: str, root: str | Path | None = None) -> tuple[dict | None, str | None]:
    """Snapshot effective at first_date (latest weight_date <= first_date), plus the next snapshot date if any."""
    dates = list_weight_snapshots(index_code, root)
    eligible = [d for d in dates if d <= first_date]
    if not eligible:
        return None, dates[0] if dates else None
    chosen = eligible[-1]
    following = next((d for d in dates if d > chosen), None)
    return load_weight_snapshot(index_code, chosen, root), following


# ---------- cache: constituent closes ----------

def _closes_path(index_code: str, root: str | Path | None) -> Path:
    return omd._reference_dir(root) / f"benchmark_closes_{str(index_code).strip()}.json"


def load_benchmark_closes(index_code: str, root: str | Path | None = None) -> dict:
    path = _closes_path(index_code, root)
    if not path.exists():
        return {"index_code": str(index_code).strip(), "synced_through": None, "closes": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def save_benchmark_closes(index_code: str, doc: dict, root: str | Path | None = None) -> Path:
    path = _closes_path(index_code, root)
    omd._atomic_write_json(path, doc)
    return path


# ---------- sync (offline, explicit) ----------

def build_weight_snapshot(index_code: str, weights: dict, sw_rows: list[dict], synced_at: str) -> dict:
    """Constituents mapped to SW L1 as of the CSI weight date (the mapping used for this snapshot's period)."""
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
        "synced_at": synced_at,
        "constituents": constituents,
    }


def _load_lake_closes(members: list[str], start_date: str, end_date: str) -> dict[str, dict[str, float]]:
    """Fast DuckDB bulk read of constituent closes from local PIT Parquet lake to avoid 300+ HTTP calls."""
    try:
        import duckdb
        import pit_lake
    except Exception:
        return {}
    bars_dir = pit_lake.lake_root() / "bars"
    if not bars_dir.exists() or not any(bars_dir.glob("*.parquet")):
        return {}
    glob_path = str(bars_dir / "*.parquet").replace("\\", "/")
    member_set = set(members)
    con = duckdb.connect()
    try:
        schema_rows = con.execute(
            f"DESCRIBE SELECT * FROM read_parquet('{glob_path}', union_by_name=true)"
        ).fetchall()
        cols = {str(r[0]) for r in schema_rows}
        if "instrument_id" in cols and "instrument" in cols:
            inst_expr = "COALESCE(instrument_id, instrument)"
        elif "instrument_id" in cols:
            inst_expr = "instrument_id"
        elif "instrument" in cols:
            inst_expr = "instrument"
        else:
            return {}
        rows = con.execute(
            f"""
            SELECT {inst_expr} AS inst, CAST(date AS VARCHAR) AS d, close
            FROM read_parquet('{glob_path}', union_by_name=true)
            WHERE CAST(date AS VARCHAR) >= ? AND CAST(date AS VARCHAR) <= ? AND close > 0
            """,
            [start_date, end_date],
        ).fetchall()
    except Exception:
        return {}
    finally:
        con.close()
    out: dict[str, dict[str, float]] = {}
    for inst, d, close in rows:
        if not inst or close is None:
            continue
        code6 = str(inst).split(":")[-1].split(".")[0].zfill(6)
        if code6 in member_set:
            out.setdefault(code6, {})[str(d)[:10]] = float(close)
    return out


def sync_benchmark_sector_inputs(index_code: str, *, end_date: str | None = None, root: str | Path | None = None,
                                 sleep_seconds: float = 0.25, prefer_lake: bool = True) -> dict:
    """Save the current CSI weight snapshot and extend constituent closes up to end_date.

    Reuses the local PIT Parquet lake when available so 300/500 constituent closes hydrate in <1s,
    falling back to Tencent only for missing dates.
    """
    code = str(index_code).strip()
    if code not in omd.SUPPORTED_BENCHMARKS:
        raise ValueError("BENCHMARK_UNSUPPORTED")
    end = str(end_date or date.today().isoformat())[:10]
    datetime.strptime(end, "%Y-%m-%d")

    weights = fetch_csi_closeweight(code)
    sw_rows = omd.load_sw_history(root=root)
    if not sw_rows:
        try:
            sw_rows = omd.fetch_sw_industry_history(root=root)
        except Exception:
            sw_rows = fetch_sw_classify()
            omd.save_sw_history(sw_rows, root=root)
    snapshot = build_weight_snapshot(code, weights, sw_rows, datetime.now().strftime("%Y-%m-%dT%H:%M:%S"))
    save_weight_snapshot(code, snapshot, root=root)

    snapshot_dates = list_weight_snapshots(code, root)
    earliest = snapshot_dates[0]
    cache = load_benchmark_closes(code, root)
    closes_by_code: dict[str, dict[str, float]] = cache.get("closes") or {}
    members = [c["code"] for c in snapshot["constituents"]]

    lake_hits = 0
    if prefer_lake:
        lake_closes = _load_lake_closes(members, earliest, end)
        for member_code, series in lake_closes.items():
            if series:
                existing = closes_by_code.get(member_code, {})
                existing.update(series)
                closes_by_code[member_code] = existing
                lake_hits += 1

    failed: list[str] = []
    http_fetches = 0
    for index, member_code in enumerate(members):
        existing = closes_by_code.get(member_code, {})
        if existing:
            start = (datetime.strptime(max(existing), "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
        else:
            start = earliest
        if start <= end and (not prefer_lake or not existing or _days_between(start, end) > 4):
            if _days_between(start, end) > MAX_SYNC_SPAN_DAYS:
                raise ValueError("BENCHMARK_SYNC_SPAN_TOO_LONG")
            try:
                existing.update(fetch_tencent_closes(member_code, start, end))
                http_fetches += 1
            except RuntimeError:
                failed.append(member_code)
            if sleep_seconds and index + 1 < len(members):
                time.sleep(sleep_seconds)
        if existing:
            closes_by_code[member_code] = existing

    cache.update({"index_code": code, "synced_through": end, "closes": closes_by_code, "failed_codes": sorted(failed)})
    save_benchmark_closes(code, cache, root=root)
    return {
        "index_code": code,
        "weight_date": snapshot["weight_date"],
        "snapshot_dates": snapshot_dates,
        "constituents": len(members),
        "with_closes": sum(1 for m in members if closes_by_code.get(m)),
        "lake_hits": lake_hits,
        "http_fetches": http_fetches,
        "synced_through": end,
        "failed_codes": sorted(failed),
    }

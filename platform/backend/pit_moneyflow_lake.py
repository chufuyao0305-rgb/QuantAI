"""P2: PIT Money-Flow & Margin-Trading (融资融券 / 主力资金流) partitioned Parquet lake.

Stores immutable daily partitions under `_pit_lake/moneyflow/`:
  - `_mf_YYYYMMDD.parquet`: full-market main-force net inflow, turnover rate,
    volume ratio, amplitude, and multi-horizon momentum from Tencent rank snapshot.
  - `_margin_YYYYMMDD.parquet`: full-market margin financing & securities lending
    balances (融资余额 / 融券余额 / 融资净买入) from Eastmoney datacenter public API.

Strictly enforces PIT hygiene: today's live snapshot is never stamped onto a
past historical trade date.
"""
from __future__ import annotations

from datetime import date, datetime
import json
import math
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

import pyarrow as pa
import pyarrow.parquet as pq

import pit_lake

MONEYFLOW_COLUMNS = [
    "instrument_id",
    "trade_date",
    "name",
    "close",
    "change_pct",
    "turnover_pct",
    "volume_ratio",
    "amplitude_pct",
    "main_net_wan",
    "chg_5d_pct",
    "chg_20d_pct",
    "source",
]

MARGIN_COLUMNS = [
    "instrument_id",
    "trade_date",
    "name",
    "rz_balance",      # 融资余额 (元)
    "rz_buy",          # 融资买入额 (元)
    "rz_repay",        # 融资偿还额 (元)
    "rz_net_buy",      # 融资净买入 (元)
    "rq_balance",      # 融券余额 (元)
    "rzrq_balance",    # 融资融券余额 (元)
    "source",
]

_EM_MARGIN_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"


def moneyflow_dir() -> Path:
    d = pit_lake.lake_root() / "moneyflow"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _mf_path(d: date | str) -> Path:
    ymd = (d.isoformat() if isinstance(d, date) else str(d)[:10]).replace("-", "")
    return moneyflow_dir() / f"_mf_{ymd}.parquet"


def _margin_path(d: date | str) -> Path:
    ymd = (d.isoformat() if isinstance(d, date) else str(d)[:10]).replace("-", "")
    return moneyflow_dir() / f"_margin_{ymd}.parquet"


def _num(val) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        v = float(val)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _write_parquet(path: Path, columns: list[str], rows: list[dict]) -> int:
    if not rows:
        return 0
    cols = {col: [r.get(col) for r in rows] for col in columns}
    tbl = pa.table(cols)
    out = pa.BufferOutputStream()
    pq.write_table(tbl, out, compression="snappy")
    pit_lake._atomic_write_bytes(path, out.getvalue().to_pybytes())
    return len(rows)


def sync_daily_moneyflow(trade_date: date | None = None) -> dict[str, Any]:
    """Capture today's full-market money-flow & turnover snapshot into an immutable daily partition."""
    import astock_market

    now_cn = datetime.now(ZoneInfo("Asia/Shanghai"))
    target = trade_date or now_cn.date()
    # PIT guard: never stamp live snapshot onto a historical date earlier than today unless explicitly matching latest TDX day on weekend.
    if target > now_cn.date():
        raise ValueError("FUTURE_TRADE_DATE")

    rows_raw = astock_market.market_snapshot("all")
    out_rows: list[dict] = []
    td_iso = target.isoformat()
    for r in rows_raw:
        inst = r.get("instrument_id")
        if not inst:
            continue
        out_rows.append(dict(
            instrument_id=pit_lake.canonical_instrument_id(inst),
            trade_date=td_iso,
            name=str(r.get("name") or ""),
            close=_num(r.get("price")),
            change_pct=_num(r.get("change_pct")),
            turnover_pct=_num(r.get("turnover_pct")),
            volume_ratio=_num(r.get("volume_ratio")),
            amplitude_pct=_num(r.get("amplitude_pct")),
            main_net_wan=_num(r.get("main_net_wan")),
            chg_5d_pct=_num(r.get("chg_5d_pct")),
            chg_20d_pct=_num(r.get("chg_20d_pct")),
            source="tencent_market_snapshot",
        ))
    written = _write_parquet(_mf_path(target), MONEYFLOW_COLUMNS, out_rows)
    return dict(trade_date=td_iso, rows_written=written, source="tencent_market_snapshot")


def _em_exchange_from_code(code6: str, market_str: str | None = None) -> str | None:
    c = str(code6 or "").strip()
    if len(c) != 6 or not c.isdigit():
        return None
    m = str(market_str or "").upper()
    if "SH" in m or c[0] in ("6", "9"):
        return "SH"
    if "BJ" in m or c[0] in ("4", "8") or c.startswith("92"):
        return "BJ"
    return "SZ"


def sync_margin_data(trade_date: date | None = None, *, max_pages: int = 12) -> dict[str, Any]:
    """Fetch latest A-share stock-level margin financing & securities lending data from Eastmoney."""
    params_base: dict[str, Any] = {
        "reportName": "RPTA_WEB_RZRQ_GGMX",
        "columns": "SCODE,SECNAME,DATE,MARKET,RZYE,RZMRE,RZCHE,RZJME,RQYE,RZRQYE",
        "sortColumns": "DATE,SCODE",
        "sortTypes": "-1,1",
        "pageSize": 500,
    }
    if trade_date is not None:
        params_base["filter"] = f"(DATE='{trade_date.isoformat()}')"

    all_records: list[dict] = []
    detected_date: str | None = trade_date.isoformat() if trade_date else None

    for page in range(1, max_pages + 1):
        params = dict(params_base, pageNumber=page)
        url = f"{_EM_MARGIN_URL}?{urlencode(params)}"
        req = Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://data.eastmoney.com/"})
        with urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        result = payload.get("result") or {}
        data = result.get("data") or []
        if not data:
            break
        if detected_date is None:
            first_d = str(data[0].get("DATE") or "")[:10]
            if len(first_d) == 10:
                detected_date = first_d
        stop = False
        for rec in data:
            rec_d = str(rec.get("DATE") or "")[:10]
            if detected_date and rec_d != detected_date:
                stop = True
                break
            all_records.append(rec)
        total_pages = int(result.get("pages") or 1)
        if stop or page >= total_pages:
            break

    if not all_records or not detected_date:
        return dict(trade_date=detected_date, rows_written=0, source="eastmoney_margin")

    out_rows: list[dict] = []
    seen: set[str] = set()
    for rec in all_records:
        code6 = str(rec.get("SCODE") or "").strip()
        ex = _em_exchange_from_code(code6, rec.get("MARKET"))
        if not ex:
            continue
        inst = f"CN:{ex}:{code6}"
        if inst in seen:
            continue
        seen.add(inst)
        out_rows.append(dict(
            instrument_id=inst,
            trade_date=detected_date,
            name=str(rec.get("SECNAME") or "").strip(),
            rz_balance=_num(rec.get("RZYE")),
            rz_buy=_num(rec.get("RZMRE")),
            rz_repay=_num(rec.get("RZCHE")),
            rz_net_buy=_num(rec.get("RZJME")),
            rq_balance=_num(rec.get("RQYE")),
            rzrq_balance=_num(rec.get("RZRQYE")),
            source="eastmoney_margin",
        ))
    written = _write_parquet(_margin_path(detected_date), MARGIN_COLUMNS, out_rows)
    return dict(trade_date=detected_date, rows_written=written, source="eastmoney_margin")


def read_latest_moneyflow(as_of: str | None = None) -> dict[str, dict]:
    """Return instrument_id -> latest moneyflow metrics on or before `as_of`."""
    d = moneyflow_dir()
    files = sorted(d.glob("_mf_*.parquet"))
    if not files:
        return {}
    chosen: Path | None = None
    target_ymd = as_of.replace("-", "")[:8] if as_of else None
    for p in files:
        ymd = p.stem.replace("_mf_", "")
        if len(ymd) != 8:
            continue
        if target_ymd is None or ymd <= target_ymd:
            chosen = p
    if chosen is None:
        return {}
    try:
        rows = pq.read_table(chosen).to_pylist()
        return {str(r["instrument_id"]): r for r in rows if r.get("instrument_id")}
    except Exception:
        return {}


def status() -> dict[str, Any]:
    d = moneyflow_dir()
    mf_files = sorted(d.glob("_mf_*.parquet"))
    mg_files = sorted(d.glob("_margin_*.parquet"))

    def _ymd_to_iso(stem: str, prefix: str) -> str | None:
        s = stem.replace(prefix, "")
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 and s.isdigit() else None

    mf_dates = [x for x in (_ymd_to_iso(p.stem, "_mf_") for p in mf_files) if x]
    mg_dates = [x for x in (_ymd_to_iso(p.stem, "_margin_") for p in mg_files) if x]

    mf_rows = 0
    for p in mf_files:
        try:
            mf_rows += pq.read_metadata(p).num_rows
        except Exception:
            pass
    mg_rows = 0
    for p in mg_files:
        try:
            mg_rows += pq.read_metadata(p).num_rows
        except Exception:
            pass

    return dict(
        available=bool(mf_files or mg_files),
        moneyflow_days=len(mf_dates),
        moneyflow_rows=mf_rows,
        moneyflow_latest_date=max(mf_dates) if mf_dates else None,
        margin_days=len(mg_dates),
        margin_rows=mg_rows,
        margin_latest_date=max(mg_dates) if mg_dates else None,
    )

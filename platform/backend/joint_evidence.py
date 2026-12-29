"""Point-in-time (PIT) multi-dimensional evidence bundle builder for joint screening.

Strictly enforces zero look-ahead bias:
- Price & technical metrics use bars with `date <= as_of`
- Valuations use records with `date <= as_of`
- Fundamentals & anomaly flags use quarterly filings with `disclosed_at <= as_of`
- News headlines (when DB is provided) use items with `available_at <= as_of 15:00+08:00`

All fields are compact, JSON-serializable, and bounded to keep LLM prompts efficient
and free of raw injection payloads.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
import logging
import math
from typing import Iterable

from sqlalchemy import text

LOG = logging.getLogger("quantai.joint_evidence")
TZ_CN = timezone(timedelta(hours=8))


def _num(value, digits: int = 4) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    return round(f, digits)


def compute_tech_summary(bars: list[dict], as_of_iso: str) -> dict:
    """Compute causal technical summary strictly from bars with `date <= as_of_iso`."""
    valid = [
        b for b in (bars or [])
        if str(b.get("date") or "")[:10] <= as_of_iso
        and b.get("close") is not None
        and float(b["close"]) > 0
    ]
    valid.sort(key=lambda b: str(b["date"])[:10])
    n = len(valid)
    if n == 0:
        return dict(bars_count=0)

    closes = [float(b["close"]) for b in valid]
    highs = [float(b.get("high") or b["close"]) for b in valid]
    lows = [float(b.get("low") or b["close"]) for b in valid]
    vols = [float(b.get("volume") or 0.0) for b in valid]

    def _ret(lookback: int) -> float | None:
        if n <= lookback or closes[-1 - lookback] <= 0:
            return None
        return _num(closes[-1] / closes[-1 - lookback] - 1.0, 5)

    # MA5 / MA20 deviation
    ma5_vs_ma20 = None
    if n >= 20:
        ma5 = sum(closes[-5:]) / 5.0
        ma20 = sum(closes[-20:]) / 20.0
        if ma20 > 0:
            ma5_vs_ma20 = _num(ma5 / ma20 - 1.0, 5)

    # Annualized 20D realized volatility
    vol_20d = None
    if n >= 21:
        rets = [
            closes[i] / closes[i - 1] - 1.0
            for i in range(n - 20, n)
            if closes[i - 1] > 0
        ]
        if len(rets) >= 5:
            mean_r = sum(rets) / len(rets)
            var_r = sum((r - mean_r) ** 2 for r in rets) / (len(rets) - 1)
            vol_20d = _num(math.sqrt(max(var_r, 0.0) * 252.0), 4)

    # 60D max drawdown & close position within 60D range
    win_start = max(0, n - 60)
    win_closes = closes[win_start:]
    win_high = max(highs[win_start:])
    win_low = min(lows[win_start:])
    peak = win_closes[0]
    mdd = 0.0
    for c in win_closes:
        if c > peak:
            peak = c
        if peak > 0:
            dd = c / peak - 1.0
            if dd < mdd:
                mdd = dd
    price_pos_60d = _num((closes[-1] - win_low) / (win_high - win_low), 4) if win_high > win_low else 0.5

    # 5D volume ratio
    vol_ratio_5d = None
    if n >= 5:
        vma5 = sum(vols[-5:]) / 5.0
        if vma5 > 0:
            vol_ratio_5d = _num(vols[-1] / vma5, 3)

    # RSI(14) SMA
    rsi_14 = None
    if n >= 15:
        diffs = [closes[i] - closes[i - 1] for i in range(n - 14, n)]
        avg_g = sum(max(d, 0.0) for d in diffs) / 14.0
        avg_l = sum(max(-d, 0.0) for d in diffs) / 14.0
        if avg_l > 1e-12:
            rsi_14 = _num(100.0 - 100.0 / (1.0 + avg_g / avg_l), 2)
        elif avg_g > 0:
            rsi_14 = 100.0

    return dict(
        bars_count=n,
        return_5d=_ret(5),
        return_20d=_ret(20),
        return_60d=_ret(60),
        ma5_vs_ma20=ma5_vs_ma20,
        volatility_20d=vol_20d,
        max_drawdown_60d=_num(mdd, 5),
        price_pos_60d=price_pos_60d,
        volume_ratio_5d=vol_ratio_5d,
        rsi_14=rsi_14,
    )


def load_lake_pit_context(instruments: Iterable[str], as_of_iso: str) -> dict[str, dict]:
    """Load PIT-bounded valuation, fundamental, anomaly, and metadata context from local lake.

    Gracefully returns partial/empty entries when local lake partitions are unavailable
    (e.g., isolated unit test workspaces).
    """
    inst_set = {str(x).strip() for x in instruments if str(x or "").strip()}
    if not inst_set:
        return {}
    out: dict[str, dict] = {inst: {} for inst in inst_set}
    try:
        import pit_lake
        import pit_lake_engine

        root = pit_lake.lake_root()
        if not root.exists():
            return out

        meta_map = pit_lake_engine._load_meta_map(root)
        val_map = pit_lake_engine._read_latest_valuations_duckdb(root / "valuations", as_of_iso, inst_set)
        for inst in inst_set:
            meta = meta_map.get(inst) or {}
            ind = meta.get("industry")
            if ind and str(ind).strip().upper() != "UNKNOWN":
                out[inst]["industry"] = str(ind).strip()[:40]
            name = meta.get("name")
            if name:
                out[inst]["name"] = str(name).strip()[:40]
            v = val_map.get(inst)
            if v:
                out[inst]["valuation"] = dict(
                    date=str(v.get("date") or "")[:10],
                    pe_ttm=_num(v.get("pe_ttm"), 3),
                    pb_mrq=_num(v.get("pb_mrq"), 3),
                    ps_ttm=_num(v.get("ps_ttm"), 3),
                    pcf_ncf_ttm=_num(v.get("pcf_ncf_ttm"), 3),
                    is_st=bool(v.get("is_st")) or ("ST" in str(name or "").upper()),
                    suspended=(str(v.get("tradestatus")) == "0"),
                )
    except Exception as exc:  # noqa: BLE001
        LOG.debug("PIT lake valuation/meta lookup skipped: %s", exc)

    try:
        import fundamental_anomalies

        grouped = fundamental_anomalies._load_recent_quarter_rows(as_of_iso, inst_set)
        scan = fundamental_anomalies.detect_anomalies_from_rows(
            grouped, as_of=as_of_iso, only_risks=False, limit=max(len(inst_set), 20)
        )
        anom_map = {x["instrument_id"]: x for x in scan.get("items") or []}
        for inst in inst_set:
            rows = [
                r for r in (grouped.get(inst) or [])
                if str(r.get("disclosed_at") or "")[:10] <= as_of_iso and r.get("report_period")
            ]
            if not rows:
                continue
            rows.sort(
                key=lambda r: (str(r.get("report_period"))[:10], str(r.get("disclosed_at"))[:10]),
                reverse=True,
            )
            latest = rows[0]
            out[inst]["fundamentals"] = dict(
                report_period=str(latest.get("report_period"))[:10],
                disclosed_at=str(latest.get("disclosed_at"))[:10],
                roe=_num(latest.get("roe"), 4),
                np_margin=_num(latest.get("np_margin"), 4),
                gp_margin=_num(latest.get("gp_margin"), 4),
                net_profit_yoy=_num(latest.get("net_profit_yoy"), 4),
                revenue_yoy=_num(latest.get("revenue_yoy"), 4),
                debt_to_assets=_num(latest.get("debt_to_assets"), 4),
                cfo_to_np=_num(latest.get("cfo_to_np"), 3),
            )
            an = anom_map.get(inst)
            if an:
                out[inst]["anomaly_flags"] = dict(
                    level=an["level"],
                    risk_count=an["risk_count"],
                    flags=[
                        dict(code=f["code"], severity=f["severity"], label=str(f["label"])[:60])
                        for f in (an.get("flags") or [])[:4]
                    ],
                )
            else:
                out[inst]["anomaly_flags"] = dict(level="clean", risk_count=0, flags=[])
    except Exception as exc:  # noqa: BLE001
        LOG.debug("PIT fundamentals/anomalies lookup skipped: %s", exc)

    return out


def load_news_context(db, space, instruments: Iterable[str], as_of_day: date) -> dict[str, list[dict]]:
    """Fetch up to 3 PIT-valid recent news headlines per instrument from `news_items`."""
    inst_set = {str(x).strip() for x in instruments if str(x or "").strip()}
    if db is None or space is None or not inst_set:
        return {}
    cutoff_iso = datetime.combine(as_of_day, time(15), TZ_CN).isoformat()
    min_day_iso = (as_of_day - timedelta(days=30)).isoformat()
    out: dict[str, list[dict]] = {inst: [] for inst in inst_set}
    try:
        rows = db.execute(
            text(
                "SELECT content, annotation FROM news_items "
                "WHERE workspace_id=:space "
                "AND COALESCE(content->>'available_at', content->>'published_at', '') <= :cutoff "
                "AND COALESCE(content->>'available_at', content->>'published_at', '') >= :min_day "
                "ORDER BY COALESCE(content->>'available_at', content->>'published_at', '') DESC "
                "LIMIT 120"
            ),
            dict(space=space, cutoff=cutoff_iso, min_day=min_day_iso),
        ).all()
        for r in rows:
            content = r.content if isinstance(r.content, dict) else {}
            annotation = r.annotation if isinstance(r.annotation, dict) else {}
            matched = set()
            for field in (content.get("instruments"), content.get("symbols"), annotation.get("instruments")):
                if isinstance(field, list):
                    for item in field:
                        code = str(item or "").strip()
                        if code in inst_set:
                            matched.add(code)
            raw_inst = content.get("instrument_id")
            if isinstance(raw_inst, str) and raw_inst.strip() in inst_set:
                matched.add(raw_inst.strip())
            if not matched:
                continue
            title = str(content.get("title") or "").strip()[:100]
            if not title:
                continue
            entry = dict(
                title=title,
                published_at=str(content.get("published_at") or content.get("available_at") or "")[:19],
                sentiment=str(annotation.get("sentiment") or "")[:16] or None,
            )
            for code in matched:
                if len(out[code]) < 3:
                    out[code].append(entry)
    except Exception as exc:  # noqa: BLE001
        LOG.debug("PIT news lookup skipped: %s", exc)
    return {k: v for k, v in out.items() if v}


def build_rich_evidence_bundle(
    instrument: str,
    as_of_iso: str,
    bars_history: list[dict],
    pit_ctx: dict | None = None,
    news_items: list[dict] | None = None,
) -> dict:
    """Assemble compact PIT multi-dimensional evidence bundle for one candidate."""
    ctx = pit_ctx or {}
    return dict(
        profile="pit_rich_v2",
        tech_summary=compute_tech_summary(bars_history, as_of_iso),
        industry=ctx.get("industry"),
        name=ctx.get("name"),
        valuation=ctx.get("valuation"),
        fundamentals=ctx.get("fundamentals"),
        anomaly_flags=ctx.get("anomaly_flags"),
        recent_news=news_items[:3] if news_items else [],
    )

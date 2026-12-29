"""Point-in-time (PIT) quarterly financial anomaly scanner & multi-stock fundamental comparator.

Strictly enforces `disclosed_at <= as_of` over the local 5-year quarterly PIT fundamentals lake
(`pit_fundamentals_lake`), detecting:
- High/Medium risk anomalies: ROE plunge, net profit slump, cash-flow divergence,
  leverage spike, and margin erosion.
- Positive inflection signals: ROE breakout and cash-backed profit surge.

Also powers multi-instrument side-by-side fundamental comparison with optional DeepSeek
Chinese synthesis (strictly budget-guarded with deterministic offline fallback).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
import logging
import math
from typing import Iterable

import pyarrow.parquet as pq

import pit_fundamentals_lake

LOG = logging.getLogger("quantai.fundamental_anomalies")

_COMPARE_SYSTEM_PROMPT = (
    "你是严谨的 A 股基本面量化研究员。基于提供的多只 A 股 PIT 财报对比数据（均为截至指定日期已公告真实财务指标），"
    "请严格输出 JSON 对象，包含 3 个中文字段：\n"
    "1. verdict: 60字以内的核心对比结论（点明财务质量领先者与主要短板，禁止编造任何未给出的数字）；\n"
    "2. leader_code: 综合财务质量相对占优的股票代码（从输入列表中选）；\n"
    "3. risk_alerts: 数组（最多 3 条，每条 <=50 字），指出需重点核查的财报红旗或现金流/负债风险。\n"
    "严禁输出 Markdown 代码块，仅输出合法 JSON。"
)


def _num(v) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def detect_anomalies_from_rows(
    rows_by_inst: dict[str, list[dict]],
    *,
    as_of: str,
    only_risks: bool = False,
    limit: int = 50,
) -> dict:
    """Detect PIT financial anomalies from pre-grouped rows `{instrument_id: [quarter_rows]}`.

    Each row must have `report_period` and `disclosed_at`. Rows with `disclosed_at > as_of`
    are strictly filtered out to guarantee zero look-ahead bias.
    """
    items: list[dict] = []
    scanned = 0
    high_cnt = 0
    med_cnt = 0
    pos_cnt = 0

    for inst, raw_rows in sorted(rows_by_inst.items()):
        # Keep only records disclosed on or before as_of, deduplicated by latest disclosure per report_period
        by_period: dict[str, dict] = {}
        for r in raw_rows:
            disc = str(r.get("disclosed_at") or "")[:10]
            rp = str(r.get("report_period") or "")[:10]
            if not disc or not rp or disc > as_of:
                continue
            prev = by_period.get(rp)
            if prev is None or disc > str(prev.get("disclosed_at") or "")[:10]:
                by_period[rp] = r
        if not by_period:
            continue
        scanned += 1
        periods = sorted(by_period.keys(), reverse=True)
        latest = by_period[periods[0]]
        prior = by_period[periods[1]] if len(periods) >= 2 else None

        roe = _num(latest.get("roe"))
        prev_roe = _num(prior.get("roe")) if prior else None
        np_yoy = _num(latest.get("net_profit_yoy"))
        net_profit = _num(latest.get("net_profit"))
        cfo_to_np = _num(latest.get("cfo_to_np"))
        debt = _num(latest.get("debt_to_assets"))
        prev_debt = _num(prior.get("debt_to_assets")) if prior else None
        np_margin = _num(latest.get("np_margin"))
        prev_np_margin = _num(prior.get("np_margin")) if prior else None

        flags: list[dict] = []

        # 1. ROE plunge or negative ROE
        if roe is not None and (roe < 0 or (prev_roe is not None and (roe - prev_roe) <= -0.05)):
            sev = "high" if roe < 0 or (prev_roe is not None and (roe - prev_roe) <= -0.08) else "medium"
            delta_txt = f"（环比 {(roe - prev_roe) * 100:+.1f}pp）" if prev_roe is not None else ""
            flags.append(dict(
                code="ROE_PLUNGE",
                severity=sev,
                label=f"ROE 承压 {roe * 100:.1f}%{delta_txt}",
            ))

        # 2. Net profit YoY slump
        if np_yoy is not None and np_yoy <= -0.30:
            flags.append(dict(
                code="PROFIT_SLUMP",
                severity="high" if np_yoy <= -0.50 else "medium",
                label=f"归母净利同比骤降 {np_yoy * 100:.1f}%",
            ))

        # 3. Cash flow vs earnings divergence
        if net_profit is not None and net_profit > 0 and cfo_to_np is not None and cfo_to_np < 0.30:
            flags.append(dict(
                code="CASHFLOW_DIVERGENCE",
                severity="high" if cfo_to_np < 0.0 else "medium",
                label=f"盈利现金流背离 (CFO/NP={cfo_to_np:.2f})",
            ))

        # 4. Leverage spike
        if debt is not None and (debt >= 0.75 or (prev_debt is not None and (debt - prev_debt) >= 0.08)):
            delta_txt = f"（环比 +{(debt - prev_debt) * 100:.1f}pp）" if prev_debt is not None and (debt - prev_debt) >= 0.08 else ""
            flags.append(dict(
                code="LEVERAGE_SPIKE",
                severity="high" if debt >= 0.85 else "medium",
                label=f"高负债风险 {debt * 100:.1f}%{delta_txt}",
            ))

        # 5. Net margin erosion
        if np_margin is not None and prev_np_margin is not None and (np_margin - prev_np_margin) <= -0.05:
            flags.append(dict(
                code="MARGIN_EROSION",
                severity="medium",
                label=f"净利率下滑 {(np_margin - prev_np_margin) * 100:.1f}pp",
            ))

        # Positive inflection signals (if not risk-only)
        if not only_risks:
            if roe is not None and roe >= 0.15 and prev_roe is not None and (roe - prev_roe) >= 0.02:
                flags.append(dict(
                    code="ROE_BREAKOUT",
                    severity="positive",
                    label=f"高 ROE 改善 {roe * 100:.1f}% (+{(roe - prev_roe) * 100:.1f}pp)",
                ))
            if np_yoy is not None and np_yoy >= 0.50 and (cfo_to_np is None or cfo_to_np >= 0.80):
                flags.append(dict(
                    code="PROFIT_SURGE",
                    severity="positive",
                    label=f"高增高现金流 (净利同比 +{np_yoy * 100:.1f}%)",
                ))

        if not flags:
            continue

        severities = {f["severity"] for f in flags}
        if "high" in severities:
            level = "high"
            high_cnt += 1
        elif "medium" in severities:
            level = "medium"
            med_cnt += 1
        else:
            level = "positive"
            pos_cnt += 1

        if only_risks and level == "positive":
            continue

        items.append(dict(
            instrument_id=inst,
            report_period=periods[0],
            disclosed_at=str(latest.get("disclosed_at"))[:10],
            level=level,
            risk_count=sum(1 for f in flags if f["severity"] in ("high", "medium")),
            flags=flags,
            metrics=dict(
                roe=round(roe, 4) if roe is not None else None,
                net_profit_yoy=round(np_yoy, 4) if np_yoy is not None else None,
                debt_to_assets=round(debt, 4) if debt is not None else None,
                cfo_to_np=round(cfo_to_np, 4) if cfo_to_np is not None else None,
                np_margin=round(np_margin, 4) if np_margin is not None else None,
            ),
        ))

    rank_order = {"high": 0, "medium": 1, "positive": 2}
    items.sort(key=lambda x: (rank_order[x["level"]], -x["risk_count"], x["instrument_id"]))
    return dict(
        as_of=as_of,
        scanned_instruments=scanned,
        summary=dict(high=high_cnt, medium=med_cnt, positive=pos_cnt, total_flagged=len(items)),
        items=items[: max(1, min(int(limit), 200))],
    )


def _quarter_end_iso(path) -> str | None:
    """Parse `_q_YYYYQ#.parquet` into its report period end date (YYYY-MM-DD)."""
    stem = path.stem
    if not stem.startswith("_q_") or len(stem) != 9 or stem[7] != "Q":
        return None
    year_s, q_s = stem[3:7], stem[8]
    if not (year_s.isdigit() and q_s in ("1", "2", "3", "4")):
        return None
    ends = {"1": "03-31", "2": "06-30", "3": "09-30", "4": "12-31"}
    return f"{year_s}-{ends[q_s]}"


def _load_recent_quarter_rows(as_of_iso: str, instruments: set[str] | None = None) -> dict[str, list[dict]]:
    """Read quarterly PIT Parquet partitions up to `as_of_iso` and group by instrument_id."""
    fdir = pit_fundamentals_lake.fundamentals_dir()
    if not fdir.exists():
        return {}
    # NOTE: 必须先按报告期结束日 <= as_of_iso 过滤再截取最近 8 个季度分区，
    # 否则查询历史 as_of 时会只读到磁盘最新分区而静默丢失历史季报。
    eligible: list[tuple[str, object]] = []
    other: list = []
    for p in fdir.glob("_q_*.parquet"):
        q_end = _quarter_end_iso(p)
        if q_end is None:
            other.append(p)
        elif q_end <= as_of_iso:
            eligible.append((q_end, p))
    eligible.sort(key=lambda item: item[0], reverse=True)
    files = [p for _, p in eligible[:8]] + other
    grouped: dict[str, list[dict]] = defaultdict(list)
    for p in files:
        try:
            rows = pq.read_table(p).to_pylist()
        except Exception:
            continue
        for r in rows:
            inst = str(r.get("instrument_id") or "")
            if not inst:
                continue
            if instruments is not None and inst not in instruments:
                continue
            disc = str(r.get("disclosed_at") or "")[:10]
            if disc and disc <= as_of_iso:
                grouped[inst].append(r)
    return grouped


def scan_lake_anomalies(
    *,
    as_of: str | None = None,
    instruments: Iterable[str] | None = None,
    only_risks: bool = False,
    limit: int = 50,
) -> dict:
    """Scan local PIT fundamentals lake for financial anomalies strictly respecting `disclosed_at <= as_of`."""
    as_of_iso = str(as_of)[:10] if as_of else date.today().isoformat()
    inst_set = {str(x).strip() for x in instruments if str(x).strip()} if instruments else None
    grouped = _load_recent_quarter_rows(as_of_iso, inst_set)
    return detect_anomalies_from_rows(grouped, as_of=as_of_iso, only_risks=only_risks, limit=limit)


def _offline_compare_summary(entries: list[dict]) -> dict:
    valid = [e for e in entries if e.get("found")]
    if not valid:
        return dict(
            mode="offline_fallback",
            verdict="所选标的在截至日期尚无已公告的 PIT 季报记录。",
            leader_code=None,
            risk_alerts=[],
        )
    # Deterministic quality rank: higher ROE, higher cfo_to_np, lower debt_to_assets, fewer risk flags
    def _score(e: dict) -> float:
        m = e.get("metrics") or {}
        roe = float(m.get("roe") or 0.0)
        debt = float(m.get("debt_to_assets") or 0.5)
        cfo = float(m.get("cfo_to_np") or 0.5)
        risk_pen = 0.05 * int(e.get("risk_count") or 0)
        return roe * 2.0 + min(max(cfo, -1.0), 2.0) * 0.1 - debt * 0.2 - risk_pen

    ranked = sorted(valid, key=_score, reverse=True)
    leader = ranked[0]
    lm = leader.get("metrics") or {}
    roe_txt = f"ROE {lm['roe'] * 100:.1f}%" if lm.get("roe") is not None else "财务稳健"
    debt_txt = f"负债率 {lm['debt_to_assets'] * 100:.1f}%" if lm.get("debt_to_assets") is not None else ""
    verdict = f"横向对比 {len(valid)} 只标的，{leader['instrument_id']} 综合财务质量占优（{roe_txt}{('、' + debt_txt) if debt_txt else ''}）。"
    alerts = []
    for e in valid:
        high_flags = [f["label"] for f in (e.get("flags") or []) if f.get("severity") in ("high", "medium")]
        if high_flags:
            alerts.append(f"{e['instrument_id']}：{'、'.join(high_flags[:2])}")
    return dict(
        mode="offline_fallback",
        verdict=verdict,
        leader_code=leader["instrument_id"],
        risk_alerts=alerts[:3],
    )


def compare_instruments_fundamentals(
    instruments: list[str],
    *,
    as_of: str | None = None,
    include_ai_summary: bool = False,
    db=None,
    rows_override: dict[str, list[dict]] | None = None,
    space=None,
    user=None,
) -> dict:
    """Compare 2..6 instruments side-by-side on PIT fundamentals + anomaly flags + optional DeepSeek synthesis."""
    cleaned = []
    seen = set()
    for raw in instruments or []:
        code = str(raw or "").strip()
        if code and code not in seen:
            seen.add(code)
            cleaned.append(code)
    if len(cleaned) < 2:
        raise ValueError("AT_LEAST_TWO_INSTRUMENTS_REQUIRED")
    if len(cleaned) > 6:
        raise ValueError("TOO_MANY_INSTRUMENTS")

    as_of_iso = str(as_of)[:10] if as_of else date.today().isoformat()
    grouped = rows_override if rows_override is not None else _load_recent_quarter_rows(as_of_iso, set(cleaned))
    scan = detect_anomalies_from_rows(grouped, as_of=as_of_iso, only_risks=False, limit=20)
    anom_map = {x["instrument_id"]: x for x in scan["items"]}

    entries: list[dict] = []
    for inst in cleaned:
        raw_rows = [
            r for r in (grouped.get(inst) or [])
            if str(r.get("disclosed_at") or "")[:10] <= as_of_iso and r.get("report_period")
        ]
        if not raw_rows:
            entries.append(dict(instrument_id=inst, found=False, metrics={}, flags=[], risk_count=0))
            continue
        raw_rows.sort(key=lambda r: (str(r.get("report_period"))[:10], str(r.get("disclosed_at"))[:10]), reverse=True)
        latest = raw_rows[0]
        an = anom_map.get(inst)
        entries.append(dict(
            instrument_id=inst,
            found=True,
            report_period=str(latest.get("report_period"))[:10],
            disclosed_at=str(latest.get("disclosed_at"))[:10],
            level=an["level"] if an else "clean",
            risk_count=an["risk_count"] if an else 0,
            flags=an["flags"] if an else [],
            metrics=dict(
                roe=_num(latest.get("roe")),
                np_margin=_num(latest.get("np_margin")),
                gp_margin=_num(latest.get("gp_margin")),
                net_profit_yoy=_num(latest.get("net_profit_yoy")),
                revenue_yoy=_num(latest.get("revenue_yoy")),
                debt_to_assets=_num(latest.get("debt_to_assets")),
                cfo_to_np=_num(latest.get("cfo_to_np")),
            ),
        ))

    ai_summary = None
    if include_ai_summary:
        try:
            import strategy_ai_draft
            compact = dict(
                as_of=as_of_iso,
                instruments=[
                    dict(
                        code=e["instrument_id"],
                        report_period=e.get("report_period"),
                        metrics=e.get("metrics"),
                        flags=[f["label"] for f in (e.get("flags") or [])],
                    )
                    for e in entries if e.get("found")
                ],
            )
            parsed, usage, cost = strategy_ai_draft._call_deepseek_json(
                _COMPARE_SYSTEM_PROMPT, compact, db=db, space=space, user=user, source="fundamental_compare"
            )
            verdict = str(parsed.get("verdict") or "").strip()
            if not verdict:
                raise ValueError("AI_EMPTY_VERDICT")
            ai_summary = dict(
                mode="deepseek_live",
                verdict=verdict[:90],
                leader_code=str(parsed.get("leader_code") or "").strip() or None,
                risk_alerts=[str(x).strip()[:70] for x in (parsed.get("risk_alerts") or []) if str(x).strip()][:3],
                usage=usage,
                cost_cny=cost,
            )
        except Exception as exc:  # noqa: BLE001
            LOG.info("Fundamental compare AI live summary fell back to offline rules: %s", exc)
            ai_summary = _offline_compare_summary(entries)
            ai_summary["fallback_reason"] = str(exc)[:80]

    return dict(
        as_of=as_of_iso,
        count=len(entries),
        items=entries,
        ai_summary=ai_summary,
    )

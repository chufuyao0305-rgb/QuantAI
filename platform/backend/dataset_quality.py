"""Classify PIT coverage against the exchange calendar and emit a quality report."""
from __future__ import annotations

from datetime import date, datetime
import math

import exchange_calendar

STATUS_READY = "ready"
STATUS_LIMITED = "limited"
STATUS_BLOCKED = "blocked"

ALLOWED = {
    STATUS_READY: ["register", "train", "factor_eval", "predict_backtest", "monitor", "replay"],
    STATUS_LIMITED: ["register", "inspect_quality"],
    STATUS_BLOCKED: ["inspect_quality"],
}


def _day(value) -> str:
    return str(value)[:10]


def _as_date(value):
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    return date.fromisoformat(_day(value))


def _valid_bar(bar: dict) -> bool:
    try:
        prices = [float(bar[k]) for k in ("open", "high", "low", "close")]
        volume = float(bar.get("volume_shares", bar.get("volume") or 0))
    except (TypeError, ValueError, KeyError):
        return False
    return all(math.isfinite(v) and v > 0 for v in prices) and volume > 0 and volume.is_integer()


def halt_index(evidence_rows: list[dict] | None) -> dict:
    index = {}
    for row in evidence_rows or []:
        inst = row.get("instrument") or row.get("instrument_id")
        day = _day(row.get("date"))
        status = str(row.get("tradestatus", row.get("trade_status", "")))
        if inst and day and status == "0":
            index[(inst, day)] = dict(source=row.get("source") or "baostock.tradestatus", tradestatus="0")
    return index


def classify_dataset(dataset: dict, *, halt_evidence: list[dict] | None = None,
                     filings: list[dict] | None = None, calendar: dict | None = None) -> dict:
    gaps = []
    try:
        calendar = calendar or exchange_calendar.load()
        calendar_ok = True
        calendar_reason = None
        calendar_version = exchange_calendar.version_id(calendar)
    except ValueError as error:
        calendar = None
        calendar_ok = False
        calendar_reason = str(error)
        calendar_version = None

    universe = dataset.get("universe") or {}
    delisting = dataset.get("delisting") or {}
    bars = list(dataset.get("bars") or [])
    start = _day((dataset.get("manifest") or {}).get("start_date") or min((_day(b["date"]) for b in bars), default=""))
    end = _day((dataset.get("manifest") or {}).get("end_date") or max((_day(b["date"]) for b in bars), default=""))

    seen = {}
    duplicates = []
    anomalies = []
    for bar in bars:
        inst = bar.get("instrument") or bar.get("instrument_id")
        key = (inst, _day(bar.get("date")))
        if key in seen:
            duplicates.append(dict(instrument_id=inst, date=key[1], kind="duplicate"))
        seen[key] = bar
        if not _valid_bar(bar) and str(bar.get("tradestatus", "1")) != "0":
            anomalies.append(dict(instrument_id=inst, date=key[1], kind="anomaly"))

    halts = halt_index(halt_evidence)
    # TDX halt rows: present in the session package with tradestatus 0. Missing rows are not halts.
    for bar in bars:
        inst = bar.get("instrument") or bar.get("instrument_id")
        if str(bar.get("tradestatus", "")) == "0":
            halts[(inst, _day(bar.get("date")))] = dict(source=bar.get("halt_source") or "bar.tradestatus",
                                                       tradestatus="0")

    expected = 0
    valid = 0
    confirmed_halts = 0
    unexplained = []
    non_trading = 0
    pre_listing = 0
    post_delisting = 0
    classifications = []

    instruments = sorted(universe)
    if calendar_ok and start and end:
        for inst in instruments:
            exchange = exchange_calendar.exchange_of(inst)
            listed = _as_date(universe.get(inst))
            delisted = _as_date(delisting.get(inst))
            for day in exchange_calendar.sessions(exchange, start, end, calendar):
                day_d = date.fromisoformat(day)
                if listed and day_d < listed:
                    pre_listing += 1
                    classifications.append(dict(instrument_id=inst, date=day, kind="pre_listing"))
                    continue
                if delisted and day_d > delisted:
                    post_delisting += 1
                    classifications.append(dict(instrument_id=inst, date=day, kind="post_delisting"))
                    continue
                expected += 1
                bar = seen.get((inst, day))
                halt = halts.get((inst, day))
                if halt:
                    confirmed_halts += 1
                    classifications.append(dict(instrument_id=inst, date=day, kind="confirmed_halt",
                                                evidence=halt))
                    if bar and _valid_bar(bar):
                        anomalies.append(dict(instrument_id=inst, date=day, kind="halt_with_tradable_bar"))
                    continue
                if bar and _valid_bar(bar):
                    valid += 1
                    classifications.append(dict(instrument_id=inst, date=day, kind="trading"))
                    continue
                if bar and not _valid_bar(bar):
                    unexplained.append(dict(instrument_id=inst, date=day, kind="anomaly_or_missing"))
                    classifications.append(dict(instrument_id=inst, date=day, kind="anomaly"))
                    continue
                unexplained.append(dict(instrument_id=inst, date=day, kind="missing"))
                classifications.append(dict(instrument_id=inst, date=day, kind="missing"))
            # Bars on non-session dates
            for (bar_inst, day), bar in seen.items():
                if bar_inst != inst:
                    continue
                if not exchange_calendar.is_session(exchange, day, calendar):
                    non_trading += 1
                    classifications.append(dict(instrument_id=inst, date=day, kind="non_trading_day"))
    else:
        # Without a verified calendar, observed-date unions cannot prove completeness.
        unexplained.append(dict(kind="calendar_unverified", reason=calendar_reason or "CALENDAR_UNVERIFIED"))

    completeness = None if expected == 0 else valid / expected
    filing_days = {_day(r.get("disclosed_at")) for r in (filings or dataset.get("fundamentals") or [])
                   if r.get("disclosed_at")}
    factors = (dataset.get("manifest") or {}).get("adjust_factors") or {}
    adj_covered = sum(1 for inst in instruments if (factors.get(inst) or {}).get("hfq") or (factors.get(inst) or {}).get("qfq"))
    coverage = dict(
        calendar=dict(verified=calendar_ok, version=calendar_version, reason=calendar_reason,
                      expected_sessions=len(exchange_calendar.sessions("SH", start, end, calendar)) if calendar_ok and start and end else None),
        filings=dict(disclosed_dates=len(filing_days), instruments=len(instruments),
                     coverage=None if not instruments else (1.0 if filing_days else 0.0),
                     reason=None if filing_days else "FILINGS_ABSENT_OR_UNCHECKED"),
        adjustment=dict(covered=adj_covered, instruments=len(instruments),
                        coverage=None if not instruments else adj_covered / len(instruments)),
    )

    reasons = []
    if not calendar_ok:
        reasons.append(calendar_reason or "CALENDAR_UNVERIFIED")
    if duplicates:
        reasons.append("DUPLICATE_BARS")
    if unexplained:
        reasons.append("UNEXPLAINED_GAPS")
    if anomalies:
        reasons.append("ANOMALOUS_BARS")

    if reasons:
        status = STATUS_BLOCKED
    elif confirmed_halts:
        status = STATUS_LIMITED
    else:
        status = STATUS_READY

    suggestions = []
    if not calendar_ok:
        suggestions.append("补充可追溯的交易所交易日历后再核验完整率。")
    if unexplained:
        suggestions.append("按缺口明细补齐真实行情或提供停牌证据，不得用缺行推断停牌。")
    if confirmed_halts:
        suggestions.append("确认停牌日已排除出训练、因子和成交输入；持仓估值若沿用昨价须标记价格日期。")
    if coverage["adjustment"]["coverage"] not in (None, 1.0):
        suggestions.append("补齐复权因子后再使用复权价格口径。")

    return dict(
        status=status,
        allowed_operations=list(ALLOWED[status]),
        expected_records=expected,
        valid_records=valid,
        confirmed_halts=confirmed_halts,
        unexplained_gaps=len([g for g in unexplained if g.get("kind") != "calendar_unverified"]),
        anomalies=len(anomalies) + len(duplicates),
        completeness=completeness,
        completeness_label="不可计算" if expected == 0 else completeness,
        denominator_excludes=["non_trading_day", "pre_listing", "post_delisting", "confirmed_halt"],
        counts=dict(non_trading=non_trading, pre_listing=pre_listing, post_delisting=post_delisting,
                    duplicates=len(duplicates)),
        gaps=unexplained[:200],
        halt_days=[c for c in classifications if c["kind"] == "confirmed_halt"][:200],
        duplicates=duplicates[:50],
        anomalies_detail=(anomalies + duplicates)[:50],
        coverage=coverage,
        reasons=reasons,
        suggestions=suggestions,
        calendar_version=calendar_version,
        start_date=start,
        end_date=end,
        instruments=instruments,
    )


def tradable_bars(dataset: dict, quality: dict | None = None, halt_evidence: list[dict] | None = None) -> list[dict]:
    quality = quality or classify_dataset(dataset, halt_evidence=halt_evidence)
    halted = {(h["instrument_id"], h["date"]) for h in quality.get("halt_days") or []}
    rows = []
    for bar in dataset.get("bars") or []:
        inst = bar.get("instrument") or bar.get("instrument_id")
        day = _day(bar.get("date"))
        if (inst, day) in halted:
            continue
        if _valid_bar(bar):
            rows.append(bar)
    return rows


def require_complete(quality: dict, operation: str) -> None:
    if operation not in quality.get("allowed_operations", []):
        if quality.get("status") == STATUS_LIMITED:
            raise ValueError("DATASET_QUALITY_LIMITED")
        if "UNEXPLAINED_GAPS" in (quality.get("reasons") or []):
            raise ValueError("INCOMPLETE_PIT_PANEL")
        raise ValueError((quality.get("reasons") or ["DATASET_QUALITY_BLOCKED"])[0])

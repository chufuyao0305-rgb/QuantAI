"""Pre-trade risk screening for daily strategy signals and rebalance candidates.

Cross-checks each candidate stock against:
1. Recent workspace news/CNINFO announcements (default past 7 calendar days) for regulatory,
   earnings warning, reduction, litigation, pledge, or delisting red flags.
2. Fundamental cross-section anomalies (ST flag, negative PE_TTM, negative ROE, excessive leverage).
"""
from __future__ import annotations

from datetime import date, timedelta
import json
import re

from sqlalchemy import text

HIGH_RISK_RULES: tuple[tuple[str, str], ...] = (
    ("立案调查", "立案调查"),
    ("退市", "退市风险"),
    ("风险警示", "风险警示"),
    ("财务造假", "财务造假"),
    ("业绩预亏", "业绩预亏"),
    ("业绩首亏", "业绩首亏"),
    ("净利润亏损", "业绩亏损"),
    ("大幅下降", "业绩大降"),
    ("违约", "债务违约"),
    ("债务逾期", "债务逾期"),
    ("行政处罚", "行政处罚"),
    ("监管处罚", "监管处罚"),
    ("强制退市", "强制退市"),
)

MEDIUM_RISK_RULES: tuple[tuple[str, str], ...] = (
    ("减持", "股东减持"),
    ("问询函", "交易所问询"),
    ("关注函", "监管关注函"),
    ("监管函", "监管函"),
    ("警示函", "警示函"),
    ("诉讼", "涉诉风险"),
    ("仲裁", "涉仲裁"),
    ("股权冻结", "股权冻结"),
    ("司法冻结", "司法冻结"),
    ("高比例质押", "高质押"),
    ("业绩下修", "业绩下修"),
    ("商誉减值", "商誉减值"),
    ("停牌", "停牌提示"),
)

HIGH_LEVERAGE_EXEMPT_INDUSTRIES = frozenset({"银行", "非银金融"})


def _short_code(inst_id: str | None) -> str:
    raw = str(inst_id or "").strip().upper()
    if raw.startswith(("CN:SH:", "CN:SZ:", "CN:BJ:")):
        return raw.split(":", 2)[2]
    m = re.fullmatch(r"(\d{6})\.(SH|SZ|BJ)", raw)
    if m:
        return m.group(1)
    return raw


def evaluate_text_risk(title: str, summary: str = "") -> tuple[str | None, list[str]]:
    """Classify a single news/announcement title+summary into (level, tags)."""
    blob = f"{title or ''} {summary or ''}"
    high_tags: list[str] = []
    med_tags: list[str] = []
    for kw, tag in HIGH_RISK_RULES:
        if kw in blob and tag not in high_tags:
            high_tags.append(tag)
    for kw, tag in MEDIUM_RISK_RULES:
        if kw in blob and tag not in med_tags:
            med_tags.append(tag)
    if high_tags:
        return "high", high_tags + med_tags[:2]
    if med_tags:
        return "medium", med_tags[:3]
    return None, []


def evaluate_fundamental_risk(signal: dict) -> tuple[str | None, list[str]]:
    """Check fundamental red flags on a candidate signal row."""
    high_tags: list[str] = []
    med_tags: list[str] = []
    if signal.get("is_st"):
        high_tags.append("ST风险股")
    pe = signal.get("pe_ttm")
    if pe is not None and float(pe) < 0:
        high_tags.append("TTM亏损")
    roe = signal.get("roe")
    if roe is not None and float(roe) < 0:
        high_tags.append("ROE为负")
    dta = signal.get("debt_to_assets")
    ind = str(signal.get("industry") or "").strip()
    if dta is not None and float(dta) > 0.85 and ind not in HIGH_LEVERAGE_EXEMPT_INDUSTRIES:
        med_tags.append(f"高负债({float(dta) * 100:.0f}%)")
    if high_tags:
        return "high", high_tags + med_tags
    if med_tags:
        return "medium", med_tags
    return None, []


def screen_candidates(
    signals: list[dict],
    recent_news: list[dict],
) -> dict[str, dict]:
    """Pure screening combining recent news rows and fundamental indicators.

    Returns `{instrument_id: {"level": "high"|"medium", "tags": [...], "headlines": [...]}}`
    only for candidates that triggered at least one risk flag.
    """
    sig_by_id = {str(s["instrument_id"]): s for s in signals if s.get("instrument_id")}
    code_to_ids: dict[str, list[str]] = {}
    for inst in sig_by_id:
        code_to_ids.setdefault(_short_code(inst), []).append(inst)

    acc: dict[str, dict] = {}

    def _merge(inst: str, level: str, tags: list[str], headline: str | None = None) -> None:
        cur = acc.setdefault(inst, dict(level="medium", tags=[], headlines=[]))
        if level == "high":
            cur["level"] = "high"
        for t in tags:
            if t not in cur["tags"]:
                cur["tags"].append(t)
        if headline and headline not in cur["headlines"] and len(cur["headlines"]) < 3:
            cur["headlines"].append(headline)

    # 1. Fundamental flags
    for inst, sig in sig_by_id.items():
        lvl, tags = evaluate_fundamental_risk(sig)
        if lvl and tags:
            _merge(inst, lvl, tags)

    # 2. Recent news & CNINFO announcements
    for item in recent_news:
        title = str(item.get("title") or "").strip()
        summary = str(item.get("summary") or "").strip()
        lvl, tags = evaluate_text_risk(title, summary)
        if not lvl or not tags:
            continue
        matched_ids: set[str] = set()
        raw_insts = item.get("instruments") or []
        if isinstance(raw_insts, str):
            try:
                raw_insts = json.loads(raw_insts)
            except Exception:
                raw_insts = []
        for x in raw_insts:
            sx = str(x or "").strip().upper()
            if sx in sig_by_id:
                matched_ids.add(sx)
            else:
                for cand in code_to_ids.get(_short_code(sx), []):
                    matched_ids.add(cand)
        # Fallback: direct 6-digit code mention in title
        for code, insts in code_to_ids.items():
            if len(code) == 6 and code in title:
                matched_ids.update(insts)
        for inst in matched_ids:
            pub = str(item.get("published_at") or "")[:10]
            hl = f"[{pub}] {title[:42]}" if pub else title[:42]
            _merge(inst, lvl, tags, hl)

    for info in acc.values():
        info["tags"] = info["tags"][:5]
    return acc


def screen_signals_from_db(
    db,
    space,
    signals: list[dict],
    *,
    as_of: str | None = None,
    lookback_days: int = 7,
) -> dict[str, dict]:
    """Query recent workspace news_items (JSONB content + annotation) and run `screen_candidates`."""
    if not signals:
        return {}
    ref_day = date.fromisoformat(as_of[:10]) if as_of else date.today()
    since_dt = (ref_day - timedelta(days=max(1, int(lookback_days)))).isoformat()
    recent_news: list[dict] = []
    try:
        with db.begin_nested():
            rows = db.execute(
                text("""
                    SELECT content, annotation, created_at
                    FROM news_items
                    WHERE workspace_id = :s
                      AND created_at >= CAST(:since AS timestamptz)
                    ORDER BY created_at DESC
                    LIMIT 600
                """),
                dict(s=space, since=since_dt),
            ).all()
        for r in rows:
            c = r.content if isinstance(r.content, dict) else json.loads(r.content or "{}")
            ann = r.annotation if isinstance(r.annotation, dict) else json.loads(r.annotation or "{}")
            pub = c.get("published_at") or (r.created_at.isoformat() if r.created_at else "")
            recent_news.append(dict(
                title=c.get("title") or "",
                summary=c.get("summary") or "",
                instruments=ann.get("instruments") or [],
                published_at=str(pub),
            ))
    except Exception:
        recent_news = []
    return screen_candidates(signals, recent_news)

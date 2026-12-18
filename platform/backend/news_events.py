"""Structured announcement & financial news event extraction (Sub-module 2.3).

Deterministic, zero-external-call financial NLP event classifier tailored for
CNINFO (巨潮资讯) A-share announcements and financial telegraph streams.
Outputs structured event_type, sentiment, confidence, impact_level and matched
keywords so both UI topic views and AI agents can consume auditable signals.
"""
from __future__ import annotations

from collections import Counter
import re
from typing import Any

EVENT_RULES: list[tuple[str, str, tuple[str, ...]]] = [
    (
        "risk_regulatory",
        "high",
        (
            "立案调查", "行政处罚", "警示函", "监管函", "问询函", "退市风险", "风险提示",
            "被实施ST", "*ST", "违约", "诉讼", "仲裁", "冻结", "失信", "纪律处分", "减值",
        ),
    ),
    (
        "earnings",
        "high",
        (
            "业绩预告", "业绩快报", "年度报告", "半年度报告", "季度报告", "年报", "季报",
            "净利润", "营业收入", "扭亏为盈", "预增", "预减", "预亏", "业绩修正", "盈喜", "盈警",
        ),
    ),
    (
        "ma_restructure",
        "high",
        (
            "重大资产重组", "并购", "收购", "定增", "非公开发行", "向特定对象发行", "可转债",
            "股权转让", "资产出售", "吸收合并", "借壳", "控制权变更",
        ),
    ),
    (
        "buyback",
        "medium",
        ("回购股份", "股份回购", "回购方案", "注销股份", "回购进展", "集中竞价回购"),
    ),
    (
        "dividend",
        "medium",
        ("利润分配", "权益分派", "分红", "派发现金", "每10股派", "送转", "转增股本", "特别分红"),
    ),
    (
        "stake_change",
        "medium",
        ("增持", "减持", "举牌", "大宗交易", "股权质押", "解除质押", "董监高买卖", "股东持股变动"),
    ),
    (
        "contract_order",
        "medium",
        ("中标", "重大合同", "战略合作", "签署协议", "获批", "注册批件", "投产", "扩产", "订单", "项目获批"),
    ),
]

POSITIVE_TERMS: tuple[str, ...] = (
    "预增", "增长", "扭亏为盈", "超预期", "中标", "获批", "回购", "增持", "分红", "派发",
    "重大合同", "战略合作", "突破", "创新高", "上调", "投产", "盈利", "expansion approved", "positive",
)
NEGATIVE_TERMS: tuple[str, ...] = (
    "立案调查", "行政处罚", "警示函", "问询函", "退市", "违约", "预减", "预亏", "亏损",
    "下滑", "减持", "质押", "冻结", "诉讼", "延期", "减值", "下调", "风险提示", "delay", "negative",
)

EVENT_LABELS_ZH: dict[str, str] = {
    "earnings": "业绩/财报",
    "dividend": "分红派息",
    "buyback": "股份回购",
    "stake_change": "增减持/质押",
    "ma_restructure": "并购重组/再融资",
    "contract_order": "重大合同/获批",
    "risk_regulatory": "监管/风险警示",
    "general": "常规披露/快讯",
}

EVENT_LABELS_EN: dict[str, str] = {
    "earnings": "Earnings",
    "dividend": "Dividend",
    "buyback": "Buyback",
    "stake_change": "Stake Change",
    "ma_restructure": "M&A / Financing",
    "contract_order": "Contract / Approval",
    "risk_regulatory": "Regulatory / Risk",
    "general": "General",
}


def _extract_text(item: dict[str, Any]) -> tuple[str, str, str]:
    title = item.get("title") or ""
    summary = item.get("summary") or ""
    source_id = str(item.get("source_id") or "")
    content = item.get("content")
    if isinstance(content, dict):
        t_obj = content.get("title")
        s_obj = content.get("summary")
        if isinstance(t_obj, dict):
            title = title or t_obj.get("zh") or t_obj.get("en") or ""
        elif isinstance(t_obj, str):
            title = title or t_obj
        if isinstance(s_obj, dict):
            summary = summary or s_obj.get("zh") or s_obj.get("en") or ""
        elif isinstance(s_obj, str):
            summary = summary or s_obj
        source_id = source_id or str(content.get("provider") or "")
    if not source_id and isinstance(item.get("sources"), list) and item["sources"]:
        first = item["sources"][0]
        if isinstance(first, dict):
            source_id = str(first.get("source_id") or "")
    return str(title).strip(), str(summary).strip(), source_id.lower()


def classify_event(title: str, summary: str = "", source_id: str = "") -> dict[str, Any]:
    """Classify one financial news/announcement record into structured event & sentiment."""
    combined = f"{title} {summary}".strip()
    lower = combined.lower()

    event_type = "general"
    impact_level = "low"
    event_hits: list[str] = []
    for kind, impact, keywords in EVENT_RULES:
        hits = [kw for kw in keywords if kw.lower() in lower]
        if hits:
            event_type = kind
            impact_level = impact
            event_hits = hits[:5]
            break

    pos_hits = [kw for kw in POSITIVE_TERMS if kw.lower() in lower]
    neg_hits = [kw for kw in NEGATIVE_TERMS if kw.lower() in lower]

    if pos_hits and neg_hits:
        sentiment = "mixed"
        confidence = min(0.92, 0.58 + 0.06 * (len(pos_hits) + len(neg_hits)))
    elif pos_hits:
        sentiment = "positive"
        confidence = min(0.96, 0.65 + 0.08 * len(pos_hits))
    elif neg_hits:
        sentiment = "negative"
        confidence = min(0.96, 0.65 + 0.08 * len(neg_hits))
    else:
        sentiment = "neutral"
        confidence = 0.55

    # Extract percentage magnitude if mentioned (e.g. "+35.2%", "增长50%")
    pct_match = re.search(r"([+-]?\d+(?:\.\d+)?)\s*%", combined)
    magnitude_pct = float(pct_match.group(1)) if pct_match else None

    is_announcement = source_id == "cninfo" or ("公告" in title)
    return {
        "event_type": event_type,
        "event_label_zh": EVENT_LABELS_ZH[event_type],
        "event_label_en": EVENT_LABELS_EN[event_type],
        "sentiment": sentiment,
        "confidence": round(confidence, 3),
        "impact_level": impact_level,
        "is_announcement": is_announcement,
        "magnitude_pct": magnitude_pct,
        "matched_keywords": list(dict.fromkeys([*event_hits, *pos_hits[:3], *neg_hits[:3]])),
    }


def extract_events_batch(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Run batch structured event extraction and return item enrichments + distribution."""
    enriched: list[dict[str, Any]] = []
    by_event: Counter[str] = Counter()
    by_sentiment: Counter[str] = Counter()
    by_impact: Counter[str] = Counter()

    for idx, raw in enumerate(items):
        title, summary, source_id = _extract_text(raw)
        evt = classify_event(title, summary, source_id)
        by_event[evt["event_type"]] += 1
        by_sentiment[evt["sentiment"]] += 1
        by_impact[evt["impact_level"]] += 1
        enriched.append(
            {
                "id": str(raw.get("id") or f"item-{idx}"),
                "title": title,
                "source_id": source_id or None,
                "instruments": raw.get("instruments")
                or (raw.get("content", {}).get("instruments") if isinstance(raw.get("content"), dict) else []),
                **evt,
            }
        )

    event_breakdown = [
        {
            "event_type": kind,
            "label_zh": EVENT_LABELS_ZH.get(kind, kind),
            "label_en": EVENT_LABELS_EN.get(kind, kind),
            "count": count,
        }
        for kind, count in by_event.most_common()
    ]
    return {
        "total": len(enriched),
        "items": enriched,
        "summary": {
            "by_event": event_breakdown,
            "by_sentiment": dict(by_sentiment),
            "by_impact": dict(by_impact),
            "high_impact_count": by_impact.get("high", 0),
        },
    }

"""Structured announcement & financial news event extraction (Sub-module 2.3).

Deterministic, zero-external-call financial NLP for CNINFO (巨潮资讯) A-share
announcements and financial telegraph streams. One lexicon drives both the
stored news annotation (`cn-finance-v3`) and the topic/event views, so the
sentiment shown on a list and the extracted event never disagree.

Outputs event_type, label (positive/negative/mixed/neutral/unassessed), a
bounded integer score in [-100, 100], impact level and the matched terms so
UI views, alert rules and AI agents consume the same auditable signal.
"""
from __future__ import annotations

from collections import Counter
from hashlib import sha256
import json
import re
from typing import Any

# Stored annotations are re-derived with the tables of their own version during integrity checks, so the
# tables below are frozen as v2; new vocabulary belongs to a new version (see V3_* further down).
# Ordered by priority: the first matching rule decides the event type.
EVENT_RULES: list[tuple[str, str, tuple[str, ...]]] = [
    (
        "risk_regulatory",
        "high",
        (
            "立案调查", "立案", "行政处罚", "处罚", "警示函", "监管函", "问询函", "关注函", "监管措施", "责令改正",
            "通报批评", "公开谴责", "纪律处分", "退市风险", "终止上市", "暂停上市", "风险提示",
            "被实施ST", "*ST", "违约", "债务逾期", "诉讼", "仲裁", "冻结", "失信", "被执行",
            "违规担保", "资金占用", "无法表示意见", "保留意见", "减值",
        ),
    ),
    (
        "earnings",
        "high",
        (
            "业绩预告", "业绩快报", "年度报告", "半年度报告", "季度报告", "年报", "季报",
            "净利润", "营业收入", "扭亏为盈", "预增", "预减", "预亏", "首亏", "续亏", "增亏",
            "略增", "续盈", "业绩修正", "盈喜", "盈警", "经营数据", "经营情况", "销量", "产销",
        ),
    ),
    (
        "ma_restructure",
        "high",
        (
            "重大资产重组", "发行股份购买资产", "募集配套资金", "要约收购", "并购", "收购", "定增",
            "非公开发行", "向特定对象发行", "可转债", "配股", "股权转让", "协议转让", "资产出售",
            "吸收合并", "借壳", "分拆上市", "资产注入", "控制权变更",
        ),
    ),
    (
        "buyback",
        "medium",
        ("回购股份", "股份回购", "回购方案", "回购进展", "集中竞价回购", "注销股份", "回购"),
    ),
    (
        "dividend",
        "medium",
        ("利润分配", "权益分派", "分红", "派发现金", "每10股派", "送转", "转增股本", "特别分红"),
    ),
    (
        "stake_change",
        "medium",
        ("增持", "减持", "举牌", "大宗交易", "股权质押", "解除质押", "质押", "董监高买卖", "股东持股变动", "持股比例"),
    ),
    (
        "contract_order",
        "medium",
        (
            "中标", "中选", "重大合同", "战略合作", "签署协议", "签订合同", "获批", "注册批件",
            "上市许可", "一致性评价", "临床试验", "投产", "扩产", "订单", "项目获批", "投建", "投资建设",
        ),
    ),
    (
        "macro_policy",
        "medium",
        (
            "国务院", "人民银行", "央行", "证监会", "发改委", "财政部", "商务部", "工信部", "外汇局",
            "降准", "降息", "LPR", "MLF", "逆回购", "专项债", "关税", "货币政策", "财政政策",
            "CPI", "PPI", "PMI", "GDP", "社融",
        ),
    ),
    (
        "governance",
        "low",
        (
            "股东大会", "董事会决议", "监事会决议", "董事会", "监事会", "独立董事", "公司章程",
            "选举", "聘任", "辞职", "法律意见书", "核查意见", "提示性公告", "更正公告", "补充公告",
            "投资者关系活动", "业绩说明会", "会议通知", "内部控制", "社会责任报告", "ESG",
            "会计政策", "薪酬", "重大事项", "评估报告", "关联交易", "募集资金", "信息披露",
        ),
    ),
]

POSITIVE_TERMS: dict[str, float] = {
    "扭亏为盈": 2.0, "扭亏": 2.0, "预增": 2.0, "大幅增长": 2.0, "净利润增长": 2.0, "超预期": 2.0,
    "同比增长": 1.0, "增长": 1.0, "略增": 1.0, "续盈": 1.0, "创新高": 1.5, "中标": 1.5, "中选": 1.0,
    "获批": 1.5, "获得批准": 1.5, "注册批件": 1.5, "上市许可": 1.5, "通过一致性评价": 1.5,
    "回购": 1.0, "增持": 1.5, "分红": 1.0, "派发现金": 1.0, "特别分红": 1.5, "重大合同": 1.5,
    "战略合作": 1.0, "签署": 0.5, "签订": 0.5, "突破": 1.0, "上调": 1.0, "投产": 1.0, "扩产": 1.0,
    "盈利": 0.5, "解除质押": 1.0, "降准": 1.0, "降息": 1.0, "利好": 1.5, "涨停": 1.0, "提振": 1.0,
    "回暖": 1.0, "订单": 0.5, "投建": 1.0, "投资建设": 1.0, "走强": 1.0, "大涨": 1.5, "领涨": 1.0,
}
NEGATIVE_TERMS: dict[str, float] = {
    "立案调查": 3.0, "立案": 2.5, "行政处罚": 2.5, "警示函": 2.0, "监管函": 1.5, "问询函": 1.0, "关注函": 1.0,
    "公开谴责": 2.5, "退市": 3.0, "风险提示": 1.5, "违约": 2.5, "债务逾期": 2.5, "逾期": 2.0,
    "预减": 2.0, "预亏": 2.5, "首亏": 2.5, "续亏": 2.0, "增亏": 2.5, "亏损": 1.5, "下滑": 1.5,
    "下降": 1.0, "减持": 1.5, "质押": 0.5, "冻结": 2.0, "诉讼": 1.5, "仲裁": 1.0, "延期": 1.0,
    "终止": 1.5, "取消": 1.0, "减值": 1.5, "下调": 1.0, "下修": 1.0, "失信": 2.5, "违规": 2.0,
    "处罚": 2.0, "被执行": 1.5, "暴跌": 1.5, "跌停": 1.5, "利空": 1.5, "停产": 1.5, "召回": 1.5,
    "事故": 1.5, "制裁": 1.5, "加征关税": 1.5, "无法表示意见": 3.0, "保留意见": 2.0,
    "下挫": 1.5, "普跌": 1.5, "大跌": 1.5, "走低": 1.0, "下跌": 1.0, "跌超": 1.0, "跌近": 1.0, "飘绿": 0.5,
    "净流出": 1.0, "袭击": 1.0, "空袭": 1.5, "军事打击": 1.5,
}
# A negator right before a term flips it at reduced weight ("不存在违规", "未能中标").
NEGATORS: tuple[str, ...] = (
    "不存在", "未发现", "不会", "不再", "未能", "尚未", "并未", "暂不", "否认", "没有", "难以", "无需",
    "不", "未", "无",
)
# Reversal verbs turn a following positive term fully negative ("终止回购", "取消分红").
REVERSALS: tuple[str, ...] = ("终止", "取消", "暂停", "放弃", "撤回")
# Common words that start with a negator character but do not negate.
NEGATOR_FALSE_FRIENDS: tuple[str, ...] = (
    "不断", "不少", "不错", "不仅", "不同", "不久", "不锈钢", "不得不", "未来", "无锡", "无论", "无人机", "无线",
)
NEGATION_WINDOW = 4
NEGATED_WEIGHT = 0.5
LABEL_THRESHOLD = 0.75
MIXED_RATIO = 0.6
TERM_OCCURRENCE_CAP = 2

EVENT_LABELS_ZH: dict[str, str] = {
    "earnings": "业绩/财报",
    "dividend": "分红派息",
    "buyback": "股份回购",
    "stake_change": "增减持/质押",
    "ma_restructure": "并购重组/再融资",
    "contract_order": "重大合同/获批",
    "risk_regulatory": "监管/风险警示",
    "macro_policy": "宏观/政策",
    "governance": "公司治理/常规披露",
    "general": "其他快讯",
}

EVENT_LABELS_EN: dict[str, str] = {
    "earnings": "Earnings",
    "dividend": "Dividend",
    "buyback": "Buyback",
    "stake_change": "Stake Change",
    "ma_restructure": "M&A / Financing",
    "contract_order": "Contract / Approval",
    "risk_regulatory": "Regulatory / Risk",
    "macro_policy": "Macro / Policy",
    "governance": "Governance / Routine",
    "general": "Other",
}

EVENT_TYPES: tuple[str, ...] = tuple(kind for kind, _, _ in EVENT_RULES) + ("general",)
LABELS: tuple[str, ...] = ("positive", "negative", "mixed", "neutral", "unassessed")
_IMPACT_DOWN = {"high": "medium", "medium": "low", "low": "low"}

LEXICON = dict(
    events=[[kind, impact, list(words)] for kind, impact, words in EVENT_RULES],
    positive=POSITIVE_TERMS, negative=NEGATIVE_TERMS, negators=list(NEGATORS), reversals=list(REVERSALS),
    false_friends=list(NEGATOR_FALSE_FRIENDS),
    params=dict(window=NEGATION_WINDOW, negated=NEGATED_WEIGHT, threshold=LABEL_THRESHOLD, mixed=MIXED_RATIO,
                cap=TERM_OCCURRENCE_CAP),
)
LEXICON_SHA256 = sha256(json.dumps(LEXICON, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()

# v3: "拟投资9.2亿元建设…" style capex announcements, and no "high" impact for events that are not linked to any
# A-share instrument (e.g. internal matters of unlisted companies); market-wide macro news keeps its level.
V3_EVENT_PATTERNS: dict[str, tuple[str, ...]] = {
    "contract_order": (r"投资(?:总额)?(?:约|不超过|合计)?\d+(?:\.\d+)?(?:亿|万)元?(?:人民币)?(?:用于|在[^，。；]{1,12})?(?:建设|新建|扩建|投建)",),
}
V3_POSITIVE_PATTERNS: dict[str, float] = {V3_EVENT_PATTERNS["contract_order"][0]: 1.0}
V3_UNLINKED_IMPACT = "low"
V3_UNLINKED_EXEMPT: tuple[str, ...] = ("macro_policy",)
LEXICON_V3 = dict(LEXICON, event_patterns={k: list(v) for k, v in V3_EVENT_PATTERNS.items()},
                  positive_patterns=V3_POSITIVE_PATTERNS,
                  unlinked=dict(impact=V3_UNLINKED_IMPACT, exempt=list(V3_UNLINKED_EXEMPT)))
LEXICON_V3_SHA256 = sha256(json.dumps(LEXICON_V3, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
VERSIONS: tuple[str, ...] = ("v2", "v3")
CURRENT_VERSION = "v3"
_EVENT_PATTERNS = {kind: tuple(re.compile(p) for p in patterns) for kind, patterns in V3_EVENT_PATTERNS.items()}
_POSITIVE_PATTERNS = tuple((re.compile(p), w) for p, w in V3_POSITIVE_PATTERNS.items())


def lexicon_sha256(version: str = CURRENT_VERSION) -> str:
    return LEXICON_V3_SHA256 if version == "v3" else LEXICON_SHA256


_SENTIMENT = {**{t: w for t, w in POSITIVE_TERMS.items()}, **{t: -w for t, w in NEGATIVE_TERMS.items()}}
_SENTIMENT_ORDER = sorted(_SENTIMENT, key=len, reverse=True)
_CLAUSE_BREAK = re.compile(r"[，。；：、,;:!?！？\s]")
_PCT = re.compile(r"([+-]?\d+(?:\.\d+)?)\s*%")


def _negated(text: str, start: int) -> bool:
    window = text[max(0, start - NEGATION_WINDOW):start]
    breaks = [m.end() for m in _CLAUSE_BREAK.finditer(window)]
    if breaks:
        window = window[breaks[-1]:]
    offset = start - len(window)
    for negator in NEGATORS:
        index = window.rfind(negator)
        if index < 0:
            continue
        absolute = offset + index
        if any(text.startswith(friend, absolute) for friend in NEGATOR_FALSE_FRIENDS):
            continue
        return True
    return False


def _reversed(text: str, start: int) -> bool:
    window = text[max(0, start - NEGATION_WINDOW):start]
    breaks = [m.end() for m in _CLAUSE_BREAK.finditer(window)]
    if breaks:
        window = window[breaks[-1]:]
    return any(verb in window for verb in REVERSALS)


def _sentiment(text: str, version: str = CURRENT_VERSION) -> tuple[float, float, list[str], list[str], int]:
    """Longest-match-first scan; matched spans are masked so "解除质押" never also counts "质押"."""
    taken = [False] * len(text)
    counts: Counter[str] = Counter()
    positive = negative = 0.0
    matched: set[str] = set()
    negated_terms: set[str] = set()
    occurrences = 0

    def take(term: str, start: int, end: int, weight: float) -> None:
        nonlocal positive, negative, occurrences
        for i in range(start, end):
            taken[i] = True
        occurrences += 1
        counts[term] += 1
        if counts[term] > TERM_OCCURRENCE_CAP:
            return
        if weight > 0 and _reversed(text, start):
            weight = -weight
            negated_terms.add(term)
        elif _negated(text, start):
            weight = -weight * NEGATED_WEIGHT
            negated_terms.add(term)
        if weight > 0:
            positive += weight
        else:
            negative += -weight
        matched.add(term)

    if version == "v3":
        for pattern, weight in _POSITIVE_PATTERNS:
            for m in pattern.finditer(text):
                if not any(taken[m.start():m.end()]):
                    take(m.group(0), m.start(), m.end(), weight)
    for term in _SENTIMENT_ORDER:
        start = text.find(term)
        while start >= 0:
            end = start + len(term)
            if not any(taken[start:end]):
                take(term, start, end, _SENTIMENT[term])
            start = text.find(term, end)
    return positive, negative, sorted(matched), sorted(negated_terms), occurrences


def analyze(title: str, summary: str = "", source_id: str = "", *, version: str = CURRENT_VERSION,
            linked: bool | None = None) -> dict[str, Any]:
    """Single deterministic analysis shared by stored annotations and event views.

    `linked` tells whether the item is linked to an A-share instrument; None (unknown) applies no v3 impact cap.
    """
    if version not in VERSIONS:
        raise ValueError(f"unknown lexicon version {version}")
    title = str(title or "").strip()
    summary = str(summary or "").strip()
    combined = f"{title} {summary}".strip()
    lower = combined.lower()

    event_type, impact_level, event_terms = "general", "low", []
    for kind, impact, keywords in EVENT_RULES:
        hits = [kw for kw in keywords if kw.lower() in lower]
        if version == "v3":
            hits += [m.group(0) for p in _EVENT_PATTERNS.get(kind, ()) for m in [p.search(combined)] if m]
        if hits:
            event_type, impact_level, event_terms = kind, impact, hits[:5]
            break

    pct_match = _PCT.search(combined)
    magnitude_pct = float(pct_match.group(1)) if pct_match else None
    if event_type in ("ma_restructure", "buyback") and "进展" in title:
        impact_level = _IMPACT_DOWN[impact_level]
    if event_type == "earnings" and magnitude_pct is not None and abs(magnitude_pct) < 10:
        impact_level = "medium"
    if version == "v3" and linked is False and event_type not in V3_UNLINKED_EXEMPT:
        impact_level = V3_UNLINKED_IMPACT

    positive, negative, terms, negated_terms, occurrences = _sentiment(combined, version)
    net = positive - negative
    score = int(round(100 * net / (positive + negative + 1))) if positive or negative else 0
    if positive >= 1 and negative >= 1 and min(positive, negative) / max(positive, negative) >= MIXED_RATIO:
        label = "mixed"
    elif net >= LABEL_THRESHOLD:
        label = "positive"
    elif net <= -LABEL_THRESHOLD:
        label = "negative"
    elif terms or event_type != "general":
        label = "neutral"
    else:
        label = "unassessed"

    hits = len(terms)
    confidence = 0.5 if label == "unassessed" else round(min(0.95, 0.55 + 0.1 * hits), 2)
    source = str(source_id or "").lower()
    return {
        "event_type": event_type,
        "event_label_zh": EVENT_LABELS_ZH[event_type],
        "event_label_en": EVENT_LABELS_EN[event_type],
        "label": label,
        "score": score,
        "confidence": confidence,
        "impact_level": impact_level,
        "is_announcement": source == "cninfo" or "公告" in title,
        "magnitude_pct": magnitude_pct,
        "event_terms": event_terms,
        "sentiment_terms": terms,
        "negated_terms": negated_terms,
        "occurrences": occurrences,
    }


def classify_event(title: str, summary: str = "", source_id: str = "") -> dict[str, Any]:
    """Classify one financial news/announcement record into structured event & sentiment."""
    result = analyze(title, summary, source_id)
    sentiment = result["label"] if result["label"] != "unassessed" else "neutral"
    return {
        "event_type": result["event_type"],
        "event_label_zh": result["event_label_zh"],
        "event_label_en": result["event_label_en"],
        "sentiment": sentiment,
        "label": result["label"],
        "score": result["score"],
        "confidence": result["confidence"],
        "impact_level": result["impact_level"],
        "is_announcement": result["is_announcement"],
        "magnitude_pct": result["magnitude_pct"],
        "matched_keywords": list(dict.fromkeys([*result["event_terms"], *result["sentiment_terms"]]))[:8],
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

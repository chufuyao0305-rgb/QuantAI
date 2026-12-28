"""Cross-source near-duplicate detection for public flash news (deterministic, no external calls).

The same event is often wired by CLS and Wallstreetcn within minutes using different wording.
Titles are normalised (wire prefixes, punctuation, width) and compared by character-bigram
containment; a match within the time window attaches the new link as another source of the
existing item instead of creating a second item.
"""
from __future__ import annotations

from datetime import timedelta
import re
import unicodedata

WINDOW = timedelta(hours=6)
THRESHOLD = 0.6
SAME_SUBJECT_THRESHOLD = 0.5
MIN_BIGRAMS = 6
TEXT_CHARS = 80
CANDIDATE_LIMIT = 400

# A leading 【headline】 is the CLS headline itself: keep its text, drop the brackets.
_HEADLINE = re.compile(r"^[【\[]([^】\]]{2,60})[】\]]")
_PREFIXES = (
    re.compile(r"^(?:财联社|华尔街见闻|新华社|央视新闻|证券时报|上证报|中证报)?\d{1,2}月\d{1,2}日(?:电|讯)?[，,：:\s]*"),
    re.compile(r"^(?:财联社|华尔街见闻)(?:电|讯|消息)?[，,：:\s]*"),
    re.compile(r"^据[^，,]{1,20}(?:报道|消息)[，,]"),
)
_NOISE = re.compile(r"[\W_]+", re.UNICODE)
_SUBJECT = re.compile(r"^([\u4e00-\u9fa5A-Za-z0-9*]{2,12})[：:]")
_FACT = re.compile(r"(\d+(?:\.\d+)?)\s*(亿|万|%)")


def _strip(text: str) -> str:
    value = unicodedata.normalize("NFKC", str(text or "")).strip()
    value = _HEADLINE.sub(lambda m: m.group(1) + " ", value, count=1).strip()
    for pattern in _PREFIXES:
        value = pattern.sub("", value, count=1).strip()
    return value


def normalize(text: str) -> str:
    return _NOISE.sub("", _strip(text)).lower()[:TEXT_CHARS]


def bigrams(text: str) -> set[str]:
    value = normalize(text)
    return {value[i:i + 2] for i in range(len(value) - 1)}


def similarity(left: set[str], right: set[str]) -> float:
    if len(left) < MIN_BIGRAMS or len(right) < MIN_BIGRAMS:
        return 0.0
    return len(left & right) / min(len(left), len(right))


def subject(text: str) -> str | None:
    """Company or agency lead such as "桐昆股份：" in a flash headline."""
    match = _SUBJECT.match(_strip(text))
    return match.group(1) if match else None


def facts(text: str) -> set[str]:
    """Amounts and ratios with a unit ("76.61亿", "15%"), the hardest part of a headline to reword."""
    return {f"{float(n):g}{unit}" for n, unit in _FACT.findall(unicodedata.normalize("NFKC", str(text or "")))}


def best_match(title: str, candidates):
    """candidates: iterable of (item_id, title). Returns (item_id, score) when a match clears its threshold.

    Headlines sharing the same "主体：" lead clear a lower threshold, since rewording is the only difference;
    with the same lead, one shared amount or ratio is enough even when one wire lists every party in the title.
    """
    probe = bigrams(title)
    lead = subject(title)
    numbers = facts(title)
    best = (None, 0.0)
    for identifier, other in candidates:
        score = similarity(probe, bigrams(other))
        same_lead = bool(lead) and lead == subject(other)
        if same_lead and numbers & facts(other):
            score = max(score, SAME_SUBJECT_THRESHOLD)
        needed = SAME_SUBJECT_THRESHOLD if same_lead else THRESHOLD
        if score >= needed and score > best[1]:
            best = (identifier, score)
    return best

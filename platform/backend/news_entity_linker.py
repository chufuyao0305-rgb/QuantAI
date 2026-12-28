"""Deterministic A-share entity linker & focus-stock collector for public news.

Maps free-text Chinese financial headlines/summaries (e.g. CLS telegraph or
Wallstreetcn 7x24 lives) to canonical instrument IDs (`CN:SH:600519`,
`CN:SZ:300502`, `CN:BJ:920982`) using the local instruments catalog and PIT
lake reference table, without external API calls.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any

from sqlalchemy import text

LOG = logging.getLogger(__name__)

_CACHE: dict[str, Any] = {"ts": 0.0, "code_to_id": {}, "name_to_id": {}, "long_re": None, "short_names": set()}
_CACHE_TTL_SECONDS = 600.0

# 2-char names that are common generic Chinese words and must NEVER match casually.
_AMBIGUOUS_2CHAR: frozenset[str] = frozenset({
    "中国", "中华", "北方", "南方", "东方", "西部", "中原", "中南", "华北", "华东", "华南",
    "建设", "交通", "招商", "平安", "中信", "华泰", "长城", "中兴", "民生", "光大", "兴业",
    "浦发", "华夏", "国泰", "银河", "申万", "中金", "广发", "海通", "国信", "方正", "东吴",
    "长江", "黄河", "海螺", "太阳", "阳光", "白云", "红旗", "胜利", "前进", "光明", "新华",
    "时代", "未来", "科技", "信息", "电子", "能源", "电力", "航空", "铁路", "公路", "医药",
    "生物", "环保", "材料", "化工", "机械", "汽车", "地产", "金融", "银行", "证券", "保险",
    "信托", "传媒", "文化", "旅游", "食品", "饮料", "农业", "商业", "贸易", "物流", "通信",
    "网络", "软件", "智能", "数字", "新材", "控股", "集团", "股份", "实业", "发展", "投资",
    "资本", "产业", "国际", "全球", "世界", "人民", "国家", "中央", "北京", "上海", "深圳",
    "广州", "天津", "重庆", "江苏", "浙江", "广东", "山东", "四川", "湖北", "湖南", "河南",
    "河北", "福建", "安徽", "江西", "辽宁", "吉林", "陕西", "山西", "云南", "贵州", "海南",
    "新疆", "西藏", "青海", "甘肃", "宁夏", "广西", "内蒙", "厦门", "青岛", "宁波", "大连",
    "苏州", "杭州", "南京", "武汉", "成都", "西安", "长沙", "郑州", "合肥", "济南", "福州",
    "昆明", "贵阳", "南昌", "太原", "兰州", "银川", "西宁", "海口", "拉萨", "珠海", "佛山",
    "东莞", "无锡", "常州", "南通", "温州", "嘉兴", "绍兴", "金华", "台州", "烟台", "潍坊",
})

# 3+ char stock short names that are also common generic industry nouns; require company context.
_AMBIGUOUS_LONG: frozenset[str] = frozenset({
    "机器人", "新材料", "新能源", "半导体", "大数据", "云计算", "区块链", "人工智能",
    "生物股份", "中国软件", "中国电子",
})

_EXPLICIT_CODE_RE = re.compile(
    r"(?:CN:(SH|SZ|BJ):(\d{6})|(?<!\d)(\d{6})\.(SH|SZ|BJ)(?!\w)|(?<![\d.])((?:60|68)\d{4}|(?:00|30)\d{4})(?!\d))"
)
_PREFIX_STRIP_RE = re.compile(r"^(?:\*?ST|S\*ST|SST|S|XD|XR|DR|N|C|U|W)+", re.IGNORECASE)


def _normalize_instrument_id(exchange: str, symbol: str) -> str | None:
    sym = str(symbol or "").strip().upper()
    if sym.startswith(("CN:SH:", "CN:SZ:", "CN:BJ:")):
        return sym
    digits = re.sub(r"\D", "", sym)
    if len(digits) != 6:
        return None
    ex = str(exchange or "").strip().upper()
    if ex in ("SH", "SSE", "XSHG", "CN:SH"):
        mkt = "SH"
    elif ex in ("SZ", "SZSE", "XSHE", "CN:SZ"):
        mkt = "SZ"
    elif ex in ("BJ", "BSE", "CN:BJ"):
        mkt = "BJ"
    elif digits.startswith(("60", "68")):
        mkt = "SH"
    elif digits.startswith(("00", "30")):
        mkt = "SZ"
    elif digits.startswith(("4", "8", "92")):
        mkt = "BJ"
    else:
        return None
    return f"CN:{mkt}:{digits}"


def _clean_name(raw_name: str) -> str:
    s = re.sub(r"\s+", "", str(raw_name or "").strip())
    if not s:
        return ""
    # Strip trailing market/status tags like "-U", "-W", "(退市)"
    s = re.sub(r"(?:-[UW]+|\(.*?\)|（.*?）)$", "", s)
    s = _PREFIX_STRIP_RE.sub("", s)
    return s.strip()


def _load_entries_from_lake() -> list[tuple[str, str]]:
    try:
        import pit_lake_engine

        ref_path = pit_lake_engine.lake_root() / "reference" / "instruments.parquet"
        if not ref_path.exists():
            return []
        import polars as pl

        df = pl.read_parquet(ref_path)
        id_col = "instrument_id" if "instrument_id" in df.columns else ("instrument" if "instrument" in df.columns else None)
        name_col = "name" if "name" in df.columns else None
        if not id_col or not name_col:
            return []
        out: list[tuple[str, str]] = []
        for row in df.select([id_col, name_col]).iter_rows():
            inst_id = _normalize_instrument_id("", str(row[0] or ""))
            nm = str(row[1] or "").strip()
            if inst_id and nm:
                out.append((inst_id, nm))
        return out
    except Exception as exc:  # noqa: BLE001
        LOG.debug("Lake instruments load skipped: %s", exc)
        return []


def _load_entries_from_db(db, workspace_id=None) -> list[tuple[str, str]]:
    if db is None:
        return []
    try:
        if workspace_id is not None:
            rows = db.execute(
                text("""
                    SELECT exchange, local_symbol, name
                    FROM instruments
                    WHERE workspace_id = :space AND name <> '' AND status <> 'delisted'
                """),
                dict(space=workspace_id),
            ).all()
        else:
            rows = db.execute(
                text("""
                    SELECT DISTINCT exchange, local_symbol, name
                    FROM instruments
                    WHERE name <> '' AND status <> 'delisted'
                """)
            ).all()
        out: list[tuple[str, str]] = []
        for row in rows:
            inst_id = _normalize_instrument_id(row.exchange, row.local_symbol)
            if inst_id and row.name:
                out.append((inst_id, str(row.name).strip()))
        return out
    except Exception as exc:  # noqa: BLE001
        LOG.debug("DB instruments load skipped: %s", exc)
        return []


def _load_entries_from_directory(allow_remote: bool) -> list[tuple[str, str]]:
    """CNINFO A-share directory (local file cache, optionally one remote read) as a last-resort catalog."""
    try:
        import public_news

        directory = public_news.stock_directory(allow_remote=allow_remote)
    except Exception as exc:  # noqa: BLE001
        LOG.debug("CNINFO directory load skipped: %s", exc)
        return []
    out: list[tuple[str, str]] = []
    for digits, entry in directory.items():
        if entry.get("category") not in (None, "", "A股"):
            continue
        inst_id = _normalize_instrument_id("", digits)
        name = str(entry.get("name") or "").strip()
        if inst_id and name:
            out.append((inst_id, name))
    return out


def compile_catalog(entries: list[tuple[str, str]]) -> dict[str, Any]:
    """Build deterministic lookup tables and compiled regex from (instrument_id, name) pairs."""
    code_to_id: dict[str, str] = {}
    name_to_id: dict[str, str] = {}
    id_to_name: dict[str, str] = {}
    long_names: list[str] = []
    short_names: set[str] = set()

    for inst_id, raw_name in entries:
        norm_id = _normalize_instrument_id("", inst_id)
        if not norm_id:
            continue
        digits = norm_id.split(":", 2)[2]
        code_to_id.setdefault(digits, norm_id)
        id_to_name.setdefault(norm_id, str(raw_name).strip())
        cleaned = _clean_name(raw_name)
        if len(cleaned) >= 3 and cleaned not in _AMBIGUOUS_LONG:
            if cleaned not in name_to_id:
                name_to_id[cleaned] = norm_id
                long_names.append(cleaned)
        elif (len(cleaned) == 2 and cleaned not in _AMBIGUOUS_2CHAR) or cleaned in _AMBIGUOUS_LONG:
            if cleaned not in name_to_id:
                name_to_id[cleaned] = norm_id
                short_names.add(cleaned)

    # Sort descending by length so longer names take priority over substrings (e.g. 中国石油 before 中国)
    long_names.sort(key=len, reverse=True)
    long_re = re.compile("|".join(re.escape(n) for n in long_names)) if long_names else None
    return dict(
        code_to_id=code_to_id,
        name_to_id=name_to_id,
        id_to_name=id_to_name,
        long_re=long_re,
        short_names=short_names,
    )


def get_catalog(db=None, workspace_id=None, *, force_refresh: bool = False, allow_remote: bool = False) -> dict[str, Any]:
    """Lake reference + workspace instruments, topped up from the CNINFO directory.

    `allow_remote` permits one bounded CNINFO directory read when no local copy exists; read paths keep it off.
    """
    now = time.monotonic()
    if (
        not force_refresh
        and _CACHE["code_to_id"]
        and (now - _CACHE["ts"]) < _CACHE_TTL_SECONDS
    ):
        return _CACHE

    entries = _load_entries_from_lake()
    entries.extend(_load_entries_from_db(db, workspace_id))
    entries.extend(_load_entries_from_directory(allow_remote))
    compiled = compile_catalog(entries)
    if compiled["code_to_id"]:
        _CACHE.update(compiled)
        _CACHE["ts"] = now
    return compiled


def instrument_names(instruments, db=None, workspace_id=None) -> dict[str, str]:
    """Best-effort display names for canonical instrument ids; unknown ids are omitted."""
    id_to_name = get_catalog(db=db, workspace_id=workspace_id).get("id_to_name") or {}
    return {inst: id_to_name[inst] for inst in dict.fromkeys(instruments or []) if inst in id_to_name}


def extract_instruments(
    title: str,
    summary: str = "",
    *,
    existing: list[str] | None = None,
    catalog: dict[str, Any] | None = None,
    db=None,
    workspace_id=None,
    max_matches: int = 8,
) -> list[str]:
    """Extract canonical A-share instrument IDs referenced in news title/summary."""
    found: list[str] = []
    seen: set[str] = set()

    def _add(inst_id: str | None) -> None:
        if inst_id and inst_id not in seen and len(found) < max_matches:
            seen.add(inst_id)
            found.append(inst_id)

    for item in existing or []:
        _add(_normalize_instrument_id("", item) or item)

    cat = catalog if catalog is not None else get_catalog(db=db, workspace_id=workspace_id)
    code_to_id: dict[str, str] = cat.get("code_to_id") or {}
    name_to_id: dict[str, str] = cat.get("name_to_id") or {}
    long_re = cat.get("long_re")
    short_names: set[str] = cat.get("short_names") or set()

    head = str(title or "")
    body = str(summary or "")
    combined = f"{head}\n{body}" if body else head
    if not combined.strip():
        return found

    # 1. Explicit stock codes (CN:SH:600519 / 600519.SH / 6-digit A-share code verified against catalog)
    for m in _EXPLICIT_CODE_RE.finditer(combined):
        if m.group(1) and m.group(2):
            _add(f"CN:{m.group(1)}:{m.group(2)}")
        elif m.group(3) and m.group(4):
            _add(f"CN:{m.group(4)}:{m.group(3)}")
        elif m.group(5):
            digits = m.group(5)
            if digits in code_to_id:
                _add(code_to_id[digits])

    # 2. 3+ char A-share stock short names (high precision in Chinese financial news)
    if long_re is not None:
        for m in long_re.finditer(combined):
            _add(name_to_id.get(m.group(0)))

    # 3. 2-char non-ambiguous names or generic 3-char names (e.g. "机器人") ONLY in clear company lead contexts
    #    e.g. "茅台：..." / "【机器人】" / "机器人("
    if short_names:
        for m in re.finditer(r"(?:^|[【\[(\s，。、；])([\u4e00-\u9fa5]{2,4})(?=[：:（(】\]])", head):
            cand = m.group(1)
            if cand in short_names:
                _add(name_to_id.get(cand))

    return found


def instrument_id_to_cninfo_code(inst_id: str) -> str | None:
    """Convert `CN:SH:600519` -> `600519.SH` (SH/SZ only, as required by CNINFO)."""
    m = re.fullmatch(r"CN:(SH|SZ):(\d{6})", str(inst_id or "").strip().upper())
    if not m:
        return None
    return f"{m.group(2)}.{m.group(1)}"


def collect_focus_codes(db, workspace_id, owner_id, max_codes: int = 15) -> list[str]:
    """Gather unique SH/SZ focus stock codes from:
    1) Active paper account holdings (`paper_lots.remaining > 0`),
    2) User watchlists (`watchlist_items`),
    3) Latest daily post-close strategy signal digest (`daily_signal_digests`).
    """
    codes: list[str] = []
    seen: set[str] = set()

    def _push(inst_id: str | None) -> None:
        code = instrument_id_to_cninfo_code(inst_id or "")
        if code and code not in seen and len(codes) < max_codes:
            seen.add(code)
            codes.append(code)

    # 1. Paper holdings
    try:
        lot_rows = db.execute(
            text("""
                SELECT DISTINCT l.instrument
                FROM paper_lots l
                JOIN paper_accounts a ON a.id = l.account_id
                WHERE a.workspace_id = :space AND a.owner_id = :user AND l.remaining > 0
                ORDER BY l.instrument
            """),
            dict(space=workspace_id, user=owner_id),
        ).all()
        for r in lot_rows:
            _push(r.instrument)
    except Exception as exc:  # noqa: BLE001
        LOG.debug("Focus holdings query skipped: %s", exc)

    # 2. Watchlist members
    try:
        wl_rows = db.execute(
            text("""
                SELECT DISTINCT i.exchange, i.local_symbol
                FROM watchlist_items wi
                JOIN watchlists w ON w.id = wi.watchlist_id
                JOIN instruments i ON i.id = wi.instrument_id AND i.workspace_id = wi.workspace_id
                WHERE w.workspace_id = :space AND w.owner_id = :user
                ORDER BY i.exchange, i.local_symbol
            """),
            dict(space=workspace_id, user=owner_id),
        ).all()
        for r in wl_rows:
            _push(_normalize_instrument_id(r.exchange, r.local_symbol))
    except Exception as exc:  # noqa: BLE001
        LOG.debug("Focus watchlist query skipped: %s", exc)

    # 3. Latest daily signal digest candidates
    try:
        dig_rows = db.execute(
            text("""
                SELECT signals FROM daily_signal_digests
                WHERE workspace_id = :space
                ORDER BY as_of DESC, created_at DESC
                LIMIT 3
            """),
            dict(space=workspace_id),
        ).all()
        for r in dig_rows:
            sigs = r.signals if isinstance(r.signals, list) else []
            for s in sigs:
                if isinstance(s, dict):
                    _push(s.get("instrument_id"))
    except Exception as exc:  # noqa: BLE001
        LOG.debug("Focus digest query skipped: %s", exc)

    return codes

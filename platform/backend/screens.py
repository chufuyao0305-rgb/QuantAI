"""Rule-based and full-market multi-factor cross-sectional screening engine.

Modes:
- `rule` (default): backward-compatible deterministic single-snapshot or synthetic universe screen.
- `cross_section`: real A-share multi-condition & multi-factor cross-sectional screen powered by
  `pit_lake_engine` (DuckDB + Polars over local PIT Parquet lake or a frozen `pit_dataset`).
"""
from __future__ import annotations

from collections import Counter
from hashlib import sha256
import json
import math
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text

import pit_lake_engine
import snapshots
import synthetic_universe

ALLOWED_FACTORS = frozenset({
    "return_1", "return_5", "return_20", "ma_ratio_5_20",
    "volatility_5", "volume_ratio_5", "rsi_14",
    "pe_ttm", "pb_mrq", "ps_ttm", "pcf_ncf_ttm",
    "roe", "np_margin", "gp_margin", "net_profit_yoy", "debt_to_assets", "cfo_to_np",
    "turnover",
})


class Screen(BaseModel, extra="forbid"):
    # Legacy rule-screen parameters (kept 100% compatible)
    mode: Literal["rule", "cross_section"] = "rule"
    dataset_version_id: UUID | None = None
    min_momentum: float = Field(default=0.0, ge=-1.0, le=1.0)
    min_volume: int = Field(default=0, ge=0)

    # Full-market cross-sectional multi-factor parameters (`mode == 'cross_section'`)
    source: Literal["pit_lake", "pit_dataset"] = "pit_lake"
    pit_dataset_id: UUID | None = None
    as_of: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    exchanges: list[Literal["SH", "SZ", "BJ"]] | None = None
    industries: list[str] | None = None
    exclude_st: bool = True
    exclude_suspended: bool = True
    require_positive_valuation: bool = False

    pe_ttm_min: float | None = None
    pe_ttm_max: float | None = None
    pb_mrq_min: float | None = None
    pb_mrq_max: float | None = None
    ps_ttm_min: float | None = None
    ps_ttm_max: float | None = None
    pcf_ncf_ttm_min: float | None = None
    pcf_ncf_ttm_max: float | None = None
    roe_min: float | None = None
    net_profit_yoy_min: float | None = None
    debt_to_assets_max: float | None = None
    cfo_to_np_min: float | None = None

    min_return_5: float | None = None
    max_return_5: float | None = None
    min_return_20: float | None = None
    max_return_20: float | None = None
    max_volatility_5: float | None = None
    min_volume_ratio_5: float | None = None
    min_turnover: float | None = None
    rsi_14_min: float | None = None
    rsi_14_max: float | None = None

    factor_weights: dict[str, float] | None = None
    standardize: Literal["rank", "zscore"] = "rank"
    winsorize: Literal["none", "mad", "percentile"] = "mad"
    industry_neutral: bool = False
    max_per_industry: int | None = Field(default=None, ge=1, le=50)
    top_n: int = Field(default=30, ge=1, le=500)

    @field_validator("factor_weights")
    @classmethod
    def _validate_weights(cls, value: dict[str, float] | None) -> dict[str, float] | None:
        if value is None:
            return None
        if not value:
            raise ValueError("factor_weights must not be empty")
        cleaned: dict[str, float] = {}
        for k, v in value.items():
            if k not in ALLOWED_FACTORS:
                raise ValueError(f"unsupported factor: {k}")
            fv = float(v)
            if not math.isfinite(fv):
                raise ValueError(f"non-finite weight for {k}")
            cleaned[k] = fv
        return cleaned


def _in_range(val: float | None, low: float | None, high: float | None) -> bool:
    if low is None and high is None:
        return True
    if val is None or not math.isfinite(val):
        return False
    if low is not None and val < low:
        return False
    if high is not None and val > high:
        return False
    return True


def _median(vals: list[float]) -> float:
    s = sorted(vals)
    n = len(s)
    mid = n // 2
    if n % 2 == 1:
        return s[mid]
    return (s[mid - 1] + s[mid]) / 2.0


def _winsorize_pairs(pairs: list[tuple[str, float]], method: str) -> list[tuple[str, float]]:
    """Clip extreme cross-sectional outliers before standardization."""
    if method == "none" or len(pairs) < 5:
        return pairs
    vals = [v for _, v in pairs]
    if method == "mad":
        med = _median(vals)
        abs_dev = [abs(v - med) for v in vals]
        mad = _median(abs_dev)
        if mad <= 1e-12:
            return pairs
        bound = 3.0 * 1.4826 * mad
        lo, hi = med - bound, med + bound
        return [(inst, min(max(v, lo), hi)) for inst, v in pairs]
    if method == "percentile":
        s = sorted(vals)
        n = len(s)
        lo_idx = max(0, int(n * 0.025))
        hi_idx = min(n - 1, int(math.ceil(n * 0.975)) - 1)
        lo, hi = s[lo_idx], s[hi_idx]
        return [(inst, min(max(v, lo), hi)) for inst, v in pairs]
    return pairs


def _standardize_pairs(pairs: list[tuple[str, float]], method: str, winsorize: str) -> dict[str, float]:
    if not pairs:
        return {}
    clipped = _winsorize_pairs(pairs, winsorize)
    if method == "zscore":
        vals = [v for _, v in clipped]
        mean = sum(vals) / len(vals)
        var = sum((v - mean) ** 2 for v in vals) / max(len(vals) - 1, 1)
        std = math.sqrt(var)
        if std <= 1e-12:
            return {inst: 0.0 for inst, _ in clipped}
        return {inst: (v - mean) / std for inst, v in clipped}

    # Rank percentile in [0, 1] (average rank on ties)
    indexed = sorted(clipped, key=lambda kv: kv[1])
    n = len(indexed)
    if n == 1:
        return {indexed[0][0]: 0.5}
    out: dict[str, float] = {}
    i = 0
    while i < n:
        j = i
        while j + 1 < n and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg_rank = (i + j) / 2.0
        pct = avg_rank / (n - 1)
        for k in range(i, j + 1):
            out[indexed[k][0]] = pct
        i = j + 1
    return out


def _standardize_values(
    items: list[dict],
    factor: str,
    method: str,
    winsorize: str = "mad",
    industry_neutral: bool = False,
) -> dict[str, float]:
    """Cross-sectional (or within-industry) rank percentile / z-score standardization."""
    pairs = [
        (r["instrument_id"], float(r[factor]))
        for r in items
        if r.get(factor) is not None and math.isfinite(float(r[factor]))
    ]
    if not pairs:
        return {}
    if not industry_neutral:
        return _standardize_pairs(pairs, method, winsorize)

    # Industry neutralization: standardize within each industry having >= 3 valid peers,
    # otherwise fall back to full cross-section standardized scores to avoid degenerate ties.
    full_scores = _standardize_pairs(pairs, method, winsorize)
    ind_map = {r["instrument_id"]: (r.get("industry") or "UNKNOWN") for r in items}
    buckets: dict[str, list[tuple[str, float]]] = {}
    for inst, v in pairs:
        buckets.setdefault(ind_map.get(inst, "UNKNOWN"), []).append((inst, v))
    out: dict[str, float] = dict(full_scores)
    for ind, grp in buckets.items():
        if ind != "UNKNOWN" and len(grp) >= 3:
            out.update(_standardize_pairs(grp, method, winsorize))
    return out


def execute_cross_section(items: list[dict], rules: dict) -> tuple[list[dict], int]:
    """Apply multi-condition filters, winsorization, optional industry neutralization, and scoring."""
    exchanges = set(rules.get("exchanges") or [])
    industries = set(rules.get("industries") or [])
    exclude_st = bool(rules.get("exclude_st", True))
    exclude_suspended = bool(rules.get("exclude_suspended", True))
    require_pos_val = bool(rules.get("require_positive_valuation", False))
    min_vol = float(rules.get("min_volume") or 0)

    filtered: list[dict] = []
    for row in items:
        if exclude_st and row.get("is_st"):
            continue
        if exclude_suspended and row.get("suspended"):
            continue
        if exchanges and row.get("exchange") not in exchanges:
            continue
        if industries and row.get("industry") not in industries:
            continue
        if require_pos_val:
            pe = row.get("pe_ttm")
            pb = row.get("pb_mrq")
            if (pe is not None and (not math.isfinite(float(pe)) or float(pe) <= 0)):
                continue
            if (pb is not None and (not math.isfinite(float(pb)) or float(pb) <= 0)):
                continue
        if min_vol > 0 and (row.get("volume") is None or float(row["volume"]) < min_vol):
            continue
        if not _in_range(row.get("pe_ttm"), rules.get("pe_ttm_min"), rules.get("pe_ttm_max")):
            continue
        if not _in_range(row.get("pb_mrq"), rules.get("pb_mrq_min"), rules.get("pb_mrq_max")):
            continue
        if not _in_range(row.get("ps_ttm"), rules.get("ps_ttm_min"), rules.get("ps_ttm_max")):
            continue
        if not _in_range(row.get("pcf_ncf_ttm"), rules.get("pcf_ncf_ttm_min"), rules.get("pcf_ncf_ttm_max")):
            continue
        if not _in_range(row.get("roe"), rules.get("roe_min"), None):
            continue
        if not _in_range(row.get("net_profit_yoy"), rules.get("net_profit_yoy_min"), None):
            continue
        if not _in_range(row.get("debt_to_assets"), None, rules.get("debt_to_assets_max")):
            continue
        if not _in_range(row.get("cfo_to_np"), rules.get("cfo_to_np_min"), None):
            continue
        if not _in_range(row.get("return_5"), rules.get("min_return_5"), rules.get("max_return_5")):
            continue
        if not _in_range(row.get("return_20"), rules.get("min_return_20"), rules.get("max_return_20")):
            continue
        if not _in_range(row.get("volatility_5"), None, rules.get("max_volatility_5")):
            continue
        if not _in_range(row.get("volume_ratio_5"), rules.get("min_volume_ratio_5"), None):
            continue
        if not _in_range(row.get("turnover"), rules.get("min_turnover"), None):
            continue
        if not _in_range(row.get("rsi_14"), rules.get("rsi_14_min"), rules.get("rsi_14_max")):
            continue
        filtered.append(row)

    matched_count = len(filtered)
    if not filtered:
        return [], 0

    weights: dict[str, float] = rules.get("factor_weights") or {"return_20": 1.0}
    method = rules.get("standardize") or "rank"
    winsorize = rules.get("winsorize") or "mad"
    industry_neutral = bool(rules.get("industry_neutral", False))
    std_tables = {
        f: _standardize_values(filtered, f, method, winsorize=winsorize, industry_neutral=industry_neutral)
        for f in weights
    }
    weight_abs_sum = sum(abs(float(w)) for w in weights.values()) or 1.0

    scored: list[dict] = []
    for row in filtered:
        inst = row["instrument_id"]
        factor_scores: dict[str, float | None] = {}
        total = 0.0
        covered = 0.0
        for f, w in weights.items():
            s = std_tables[f].get(inst)
            factor_scores[f] = round(s, 4) if s is not None else None
            if s is not None:
                total += float(w) * s
                covered += abs(float(w))
        composite = round(total / covered, 6) if covered > 0 else 0.0
        scored.append(dict(
            row,
            composite_score=composite,
            factor_coverage=round(covered / weight_abs_sum, 4),
            factor_scores=factor_scores,
        ))

    scored.sort(key=lambda r: (-r["composite_score"], r["instrument_id"]))
    top_n = int(rules.get("top_n") or 30)
    max_per_ind = rules.get("max_per_industry")
    if max_per_ind is not None and int(max_per_ind) > 0:
        cap = int(max_per_ind)
        counts: Counter[str] = Counter()
        picked: list[dict] = []
        for r in scored:
            ind = str(r.get("industry") or "UNKNOWN")
            if counts[ind] >= cap:
                continue
            counts[ind] += 1
            picked.append(r)
            if len(picked) >= top_n:
                break
        return picked, matched_count
    return scored[:top_n], matched_count


def industry_distribution(candidates: list[dict]) -> list[dict]:
    """Summarize industry counts across selected candidates."""
    counts = Counter(str(c.get("industry") or "UNKNOWN") for c in candidates)
    return [dict(industry=ind, count=cnt) for ind, cnt in counts.most_common()]


def lake_meta(as_of: str | None = None) -> dict:
    """Return available industries and latest date from local PIT lake."""
    import market_overview
    panel = pit_lake_engine.query_lake_cross_section(
        as_of=as_of,
        industry_lookup=market_overview._get_sw_lookup(),
        include_fundamentals=False,
    )
    inds = sorted({
        str(r["industry"])
        for r in panel["items"]
        if r.get("industry") and str(r["industry"]).upper() != "UNKNOWN"
    })
    return dict(
        engine=panel["engine"],
        as_of=panel["as_of"],
        total_scanned=panel["total_scanned"],
        industries=inds,
    )


def preview(db, space, body: Screen) -> dict:
    """Dry-run cross-section screening without creating an async task."""
    if body.mode != "cross_section":
        raise ValueError("PREVIEW_CROSS_SECTION_ONLY")
    rules = body.model_dump(mode="json")
    source = rules.get("source") or "pit_lake"
    as_of = rules.get("as_of")
    if source == "pit_dataset":
        if body.pit_dataset_id is None:
            raise ValueError("PIT_DATASET_REQUIRED")
        import pit_backtest
        import pit_lake
        ds = pit_backtest.load(db, space, str(rules["pit_dataset_id"]))
        adj_df = pit_lake_engine._load_adj_events_polars(pit_lake.lake_root())
        panel = pit_lake_engine.cross_section_from_rows(
            ds["bars"], ds.get("valuations"), ds.get("fundamentals"), as_of=as_of, adj_events_df=adj_df
        )
    else:
        import market_overview
        panel = pit_lake_engine.query_lake_cross_section(
            as_of=as_of,
            industry_lookup=market_overview._get_sw_lookup(),
        )
    candidates, matched = execute_cross_section(panel["items"], rules)
    return dict(
        engine=panel["engine"],
        source=source,
        as_of=panel["as_of"],
        total_scanned=panel["total_scanned"],
        matched_count=matched,
        total=len(candidates),
        industry_distribution=industry_distribution(candidates),
        top_preview=[
            dict(
                instrument_id=c["instrument_id"],
                name=c.get("name") or "",
                industry=c.get("industry") or "UNKNOWN",
                composite_score=c.get("composite_score"),
                factor_coverage=c.get("factor_coverage"),
                pe_ttm=c.get("pe_ttm"),
                roe=c.get("roe"),
            )
            for c in candidates[:5]
        ],
    )


def submit(db, space, user, key, body: Screen):
    config = body.model_dump(mode="json")
    if body.mode == "rule" and body.dataset_version_id:
        row, manifest, _ = evidence(db, space, body.dataset_version_id)
        config["dataset_sha256"] = row.sha256
    if body.mode == "cross_section" and body.source == "pit_dataset" and body.pit_dataset_id is None:
        raise ValueError("PIT_DATASET_REQUIRED")
    fingerprint = sha256(json.dumps(config, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    existing = db.execute(text("""SELECT t.id,t.input_hash FROM tasks t
        WHERE t.workspace_id=:space AND t.owner_id=:user AND t.operation='screen'
          AND t.idempotency_key=:key"""), dict(space=space, user=user, key=key)).first()
    if existing:
        if existing.input_hash != fingerprint:
            raise ValueError("IDEMPOTENCY_CONFLICT")
        return str(existing.id), False
    task = db.scalar(text("""INSERT INTO tasks(workspace_id,owner_id,operation,days,input_hash,idempotency_key)
        VALUES (:space,:user,'screen',NULL,:fingerprint,:key) RETURNING id"""),
        dict(space=space, user=user, key=key, fingerprint=fingerprint))
    db.execute(text("INSERT INTO screens VALUES (:task,CAST(:config AS jsonb))"),
               dict(task=task, config=json.dumps(config)))
    import tasks as tasks_mod
    tasks_mod.enqueue(db, task, 1)
    return str(task), True


def result(db, task):
    row = db.execute(text("SELECT config FROM screens WHERE task_id=:id"), dict(id=task)).one()
    rules = row.config

    if rules.get("mode") == "cross_section":
        space = db.scalar(text("SELECT workspace_id FROM tasks WHERE id=:id"), dict(id=task))
        source = rules.get("source") or "pit_lake"
        as_of = rules.get("as_of")
        if source == "pit_dataset":
            import pit_backtest
            import pit_lake
            ds = pit_backtest.load(db, space, str(rules["pit_dataset_id"]))
            adj_df = pit_lake_engine._load_adj_events_polars(pit_lake.lake_root())
            panel = pit_lake_engine.cross_section_from_rows(
                ds["bars"], ds.get("valuations"), ds.get("fundamentals"), as_of=as_of, adj_events_df=adj_df
            )
        else:
            import market_overview
            panel = pit_lake_engine.query_lake_cross_section(
                as_of=as_of,
                industry_lookup=market_overview._get_sw_lookup(),
            )

        candidates, matched = execute_cross_section(panel["items"], rules)
        return dict(
            kind="cross_section_screen",
            schema_version=3,
            synthetic=False,
            engine=panel["engine"],
            source=source,
            rules=rules,
            as_of=panel["as_of"],
            total_scanned=panel["total_scanned"],
            matched_count=matched,
            total=len(candidates),
            industry_distribution=industry_distribution(candidates),
            candidates=candidates,
            external_calls=0,
            risks=["NOT_INVESTMENT_ADVICE"],
            uncertainties=["LOCAL_LAKE_COVERAGE_BOUNDED"] if source == "pit_lake" else [],
        )

    if rules.get("dataset_version_id"):
        space = db.scalar(text("SELECT workspace_id FROM tasks WHERE id=:id"), dict(id=task))
        row, manifest, data = evidence(db, space, rules["dataset_version_id"])
        if row.sha256 != rules["dataset_sha256"]:
            raise ValueError("SCREEN_EVIDENCE_CHANGED")
        import io
        import pyarrow.parquet as pq
        bars = sorted(pq.read_table(io.BytesIO(data)).to_pylist(), key=lambda r: r["date"])
        latest = bars[-1]
        momentum = latest["raw_close"] / bars[-2]["raw_close"] - 1
        candidates = []
        if momentum > rules["min_momentum"] and latest["volume_shares"] > rules["min_volume"]:
            candidates.append(dict(instrument_id=str(row.instrument_id), symbol=manifest["instrument"],
                dataset_version_id=str(row.id), dataset_sha256=row.sha256,
                close=latest["raw_close"], momentum=momentum, volume=latest["volume_shares"]))
        return dict(kind="rule_screen", schema_version=2, synthetic=True, rules=rules,
                    as_of=manifest["end_date"], total=len(candidates), candidates=candidates, external_calls=0,
                    risks=["SYNTHETIC_ONLY", "SINGLE_SNAPSHOT_UNIVERSE"],
                    uncertainties=["HISTORICAL_AVAILABILITY_UNVERIFIED"])

    rows = synthetic_universe.ohlcv()
    by_instrument = {}
    for r in rows:
        by_instrument.setdefault(r["instrument_id"], []).append(r)
    for series in by_instrument.values():
        series.sort(key=lambda r: r["date"])
    as_of = max(r["date"] for r in rows)
    candidates = []
    for symbol, series in sorted(by_instrument.items()):
        latest = series[-1]
        momentum = synthetic_universe.momentum(series, 1)
        if momentum is None or momentum <= rules["min_momentum"] or latest["volume"] <= rules["min_volume"]:
            continue
        candidates.append(dict(instrument_id=symbol, close=latest["close"],
                               momentum=round(momentum, 6), volume=latest["volume"]))
    return dict(kind="rule_screen", schema_version=1, synthetic=True,
                rules=rules, as_of=as_of, total=len(candidates), candidates=candidates,
                external_calls=0,
                risks=["SYNTHETIC_ONLY", "NOT_INVESTMENT_ADVICE"],
                uncertainties=["HISTORICAL_AVAILABILITY_UNVERIFIED"])


def evidence(db, space, snapshot_id):
    row = db.execute(text(snapshots.QUERY + " AND s.id=:id AND s.source_id='fixture'"),
                     dict(space=space, id=snapshot_id)).first()
    if row is None or row.instrument_id is None:
        raise ValueError("SCREEN_EVIDENCE_MISSING")
    manifest, data = snapshots.verified(row)
    return row, manifest, data

"""P0 screening contract: invalid input, coverage gating, ranking and preview consistency.

Uses local constructed fixtures only. Does not open a database or call external services.
"""
from math import isfinite

import pytest
from pydantic import ValidationError

import screens


def _row(instrument_id, pe, pb, ret, **extra):
    item = dict(
        instrument_id=instrument_id,
        name=instrument_id,
        exchange="SH",
        industry="测试",
        close=10.0,
        volume=100,
        pe_ttm=pe,
        pb_mrq=pb,
        return_20=ret,
        is_st=False,
        suspended=False,
    )
    item.update(extra)
    return item


ABC_ITEMS = [
    _row("A", 10, 2, 0.10),
    _row("B", 20, None, 0.20),
    _row("C", 30, 4, 0.15),
]

ABC_RULES = dict(
    pe_ttm_min=0,
    pe_ttm_max=40,
    exclude_st=True,
    exclude_suspended=True,
    require_positive_valuation=False,
    factor_weights={"pe_ttm": -0.45, "pb_mrq": -0.25, "return_20": 0.30},
    standardize="rank",
    winsorize="mad",
    top_n=10,
)


def _ids(cands):
    return [c["instrument_id"] for c in cands]


def test_legacy_missing_pb_renormalizes_and_can_rank_first():
    """Omitted coverage keeps the previous renormalization口径 for compatibility."""
    cands, matched = screens.execute_cross_section(ABC_ITEMS, dict(ABC_RULES))
    assert matched == 3
    assert _ids(cands)[0] == "B"
    by_id = {c["instrument_id"]: c for c in cands}
    assert by_id["B"]["factor_coverage"] == pytest.approx(0.75, abs=1e-4)
    assert by_id["A"]["composite_score"] == pytest.approx(0.0, abs=1e-6)
    assert by_id["B"]["composite_score"] == pytest.approx(0.10, abs=1e-6)
    assert by_id["C"]["composite_score"] == pytest.approx(-0.55, abs=1e-6)


def test_new_workbench_default_full_coverage_excludes_missing_pb():
    rules = dict(ABC_RULES, min_factor_coverage=1.0)
    detail = screens.execute_cross_section_detailed(ABC_ITEMS, rules)
    assert detail["matched_count"] == 3
    assert detail["eligible_count"] == 2
    assert detail["coverage_excluded_count"] == 1
    assert _ids(detail["candidates"]) == ["A", "C"]
    assert detail["total"] == 2


def test_relax_coverage_to_75_percent_keeps_b_with_warning():
    rules = dict(ABC_RULES, min_factor_coverage=0.75)
    detail = screens.execute_cross_section_detailed(ABC_ITEMS, rules)
    assert _ids(detail["candidates"]) == ["B", "A", "C"]
    b = detail["candidates"][0]
    assert "pb_mrq" in (b.get("missing_factors") or [])
    assert b.get("factor_coverage") == pytest.approx(0.75, abs=1e-9)
    assert b.get("coverage_warning")


def test_coverage_threshold_uses_unrounded_value():
    rules = dict(ABC_RULES, min_factor_coverage=0.7501)
    detail = screens.execute_cross_section_detailed(ABC_ITEMS, rules)
    assert "B" not in _ids(detail["candidates"])
    assert _ids(detail["candidates"]) == ["A", "C"]


def test_all_factors_missing_with_zero_threshold_is_excluded():
    items = ABC_ITEMS + [_row("D", None, None, None)]
    rules = dict(ABC_RULES, min_factor_coverage=0.0, pe_ttm_min=None, pe_ttm_max=None)
    # D has no PE so a PE interval would drop it before scoring; use no PE bounds.
    rules["pe_ttm_min"] = None
    rules["pe_ttm_max"] = None
    detail = screens.execute_cross_section_detailed(items, rules)
    assert "D" not in _ids(detail["candidates"])
    assert all(c["instrument_id"] != "D" for c in detail["candidates"])


def test_true_zero_standardized_score_counts_as_covered():
    items = [
        _row("X", 10, 1, 0.0),
        _row("Y", 10, 1, 0.0),
        _row("Z", 10, 1, 0.0),
    ]
    rules = dict(
        factor_weights={"pe_ttm": 1.0},
        standardize="zscore",
        winsorize="none",
        min_factor_coverage=1.0,
        top_n=10,
        exclude_st=True,
        exclude_suspended=True,
    )
    detail = screens.execute_cross_section_detailed(items, rules)
    assert detail["eligible_count"] == 3
    assert all(c["factor_coverage"] == pytest.approx(1.0) for c in detail["candidates"])
    assert all(c["factor_scores"]["pe_ttm"] == pytest.approx(0.0) for c in detail["candidates"])
    assert _ids(detail["candidates"]) == ["X", "Y", "Z"]


def test_industry_cap_and_stable_tie_break():
    items = [
        _row("B2", 10, 1, 0.1, industry="银行"),
        _row("A1", 10, 1, 0.1, industry="银行"),
        _row("C3", 20, 2, 0.2, industry="食品"),
    ]
    rules = dict(
        factor_weights={"pe_ttm": -1.0},
        standardize="rank",
        winsorize="none",
        min_factor_coverage=1.0,
        max_per_industry=1,
        top_n=5,
        exclude_st=True,
        exclude_suspended=True,
    )
    detail = screens.execute_cross_section_detailed(items, rules)
    assert detail["matched_count"] == 3
    ids = _ids(detail["candidates"])
    assert ids[0] == "A1"
    assert set(ids) == {"A1", "C3"}


def test_execute_cross_section_tuple_compat():
    cands, matched = screens.execute_cross_section(ABC_ITEMS, dict(ABC_RULES, min_factor_coverage=1.0))
    assert matched == 3
    assert _ids(cands) == ["A", "C"]


def test_reject_all_zero_weights_empty_unknown_and_nonfinite():
    with pytest.raises(ValidationError):
        screens.Screen(mode="cross_section", factor_weights={})
    with pytest.raises(ValidationError):
        screens.Screen(mode="cross_section", factor_weights={"pe_ttm": 0.0, "pb_mrq": 0.0})
    with pytest.raises(ValidationError):
        screens.Screen(mode="cross_section", factor_weights={"not_a_factor": 1.0})
    with pytest.raises(ValidationError):
        screens.Screen(mode="cross_section", factor_weights={"pe_ttm": float("nan")})
    with pytest.raises(ValidationError):
        screens.Screen(mode="cross_section", factor_weights={"pe_ttm": float("inf")})
    # Single zero weight remains legal; computation drops that factor.
    ok = screens.Screen(mode="cross_section", factor_weights={"pe_ttm": 0.0, "return_20": 1.0})
    assert ok.factor_weights["pe_ttm"] == 0.0
    # Negative weights remain legal.
    neg = screens.Screen(mode="cross_section", factor_weights={"pe_ttm": -0.45})
    assert neg.factor_weights["pe_ttm"] == -0.45
    # Omitted weights keep the legacy default at execution time.
    omitted = screens.Screen(mode="cross_section")
    assert omitted.factor_weights is None


def test_reject_inverted_ranges_and_keep_zero_bounds():
    with pytest.raises(ValidationError):
        screens.Screen(mode="cross_section", pe_ttm_min=40, pe_ttm_max=0)
    with pytest.raises(ValidationError):
        screens.Screen(mode="cross_section", rsi_14_min=80, rsi_14_max=20)
    ok = screens.Screen(mode="cross_section", pe_ttm_min=0, pe_ttm_max=40)
    assert ok.pe_ttm_min == 0
    assert ok.pe_ttm_max == 40
    half = screens.Screen(mode="cross_section", pe_ttm_min=0, pe_ttm_max=None)
    assert half.pe_ttm_min == 0 and half.pe_ttm_max is None


def test_min_factor_coverage_bounds():
    ok = screens.Screen(mode="cross_section", min_factor_coverage=1.0)
    assert ok.min_factor_coverage == 1.0
    omitted = screens.Screen(mode="cross_section")
    assert omitted.min_factor_coverage is None
    with pytest.raises(ValidationError):
        screens.Screen(mode="cross_section", min_factor_coverage=1.01)
    with pytest.raises(ValidationError):
        screens.Screen(mode="cross_section", min_factor_coverage=-0.01)
    with pytest.raises(ValidationError):
        screens.Screen(mode="cross_section", min_factor_coverage=float("nan"))


def test_omitted_coverage_does_not_change_legacy_fingerprint_payload():
    body = screens.Screen(mode="cross_section", factor_weights={"return_20": 1.0}, top_n=10)
    payload = screens.fingerprint_payload(body)
    assert "min_factor_coverage" not in payload
    with_cov = screens.Screen(
        mode="cross_section", factor_weights={"return_20": 1.0}, top_n=10, min_factor_coverage=1.0
    )
    assert screens.fingerprint_payload(with_cov)["min_factor_coverage"] == 1.0


def test_model_dump_omitted_coverage_keeps_legacy_ranking():
    body = screens.Screen(
        mode="cross_section",
        pe_ttm_min=0,
        pe_ttm_max=40,
        factor_weights={"pe_ttm": -0.45, "pb_mrq": -0.25, "return_20": 0.30},
        standardize="rank",
        winsorize="mad",
        top_n=10,
    )
    rules = body.model_dump(mode="json")
    assert rules.get("min_factor_coverage") is None
    detail = screens.execute_cross_section_detailed(ABC_ITEMS, rules)
    assert detail["scoring_policy"] == "legacy_renormalize_v1"
    assert _ids(detail["candidates"])[0] == "B"


def test_preview_and_execute_share_ranking_on_fixture():
    rules = dict(ABC_RULES, min_factor_coverage=1.0)
    detail = screens.execute_cross_section_detailed(ABC_ITEMS, rules)
    preview_top = [c["instrument_id"] for c in detail["candidates"][:5]]
    formal, _ = screens.execute_cross_section(ABC_ITEMS, rules)
    assert preview_top == _ids(formal)[:5]


def test_contribution_sums_match_composite_unrounded():
    rules = dict(ABC_RULES, min_factor_coverage=0.75)
    detail = screens.execute_cross_section_detailed(ABC_ITEMS, rules)
    for row in detail["candidates"]:
        contribs = row.get("factor_contributions") or {}
        total = sum(v for v in contribs.values() if v is not None)
        assert total == pytest.approx(row["composite_score_raw"], abs=1e-9)
        assert isfinite(row["composite_score"])


def test_coverage_adjust_does_not_change_standardization_sample():
    rules_full = dict(ABC_RULES, min_factor_coverage=1.0)
    rules_relax = dict(ABC_RULES, min_factor_coverage=0.75)
    full = {c["instrument_id"]: c for c in screens.execute_cross_section_detailed(ABC_ITEMS, rules_full)["candidates"]}
    relax = {c["instrument_id"]: c for c in screens.execute_cross_section_detailed(ABC_ITEMS, rules_relax)["candidates"]}
    assert full["A"]["factor_scores"]["pe_ttm"] == relax["A"]["factor_scores"]["pe_ttm"]
    assert full["C"]["factor_scores"]["return_20"] == relax["C"]["factor_scores"]["return_20"]


def test_positive_valuation_drops_known_non_positive_and_keeps_missing():
    items = [
        _row("NEG", -5, 1, 0.1),
        _row("ZERO", 0, 1, 0.1),
        _row("MISS", None, 1, 0.1),
        _row("OK", 10, 1, 0.1),
    ]
    rules = dict(
        require_positive_valuation=True,
        factor_weights={"return_20": 1.0},
        min_factor_coverage=1.0,
        top_n=10,
        exclude_st=True,
        exclude_suspended=True,
        standardize="rank",
        winsorize="none",
    )
    detail = screens.execute_cross_section_detailed(items, rules)
    ids = set(_ids(detail["candidates"]))
    assert "NEG" not in ids and "ZERO" not in ids
    assert "OK" in ids
    # Missing PE is not treated as non-positive; interval/coverage handle absence.
    assert "MISS" in ids

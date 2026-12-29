"""Unit tests for P2 screening funnel upgrades:
- MAD / percentile winsorization & outlier robustness for Z-Score
- Industry neutralization & `max_per_industry` concentration cap
- `require_positive_valuation` filtering negative PE/PB stocks
- `screen_task_id` as joint screening source (`_screen_task_frozen`)
- `portfolios.draft_source` decoupling `synthetic_symbol_identity_v1` for real CN drafts
"""
from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

import joint_screens
import portfolios
import screens
from strategy_versions import digest


def _sample_items():
    return [
        # Bank industry (3 stocks)
        dict(instrument_id="CN:SH:600000", name="浦发银行", exchange="SH", industry="银行", close=9.0, pe_ttm=5.0, pb_mrq=0.5, return_20=0.02, is_st=False, suspended=False),
        dict(instrument_id="CN:SZ:000001", name="平安银行", exchange="SZ", industry="银行", close=11.0, pe_ttm=6.0, pb_mrq=0.6, return_20=0.04, is_st=False, suspended=False),
        dict(instrument_id="CN:SH:600036", name="招商银行", exchange="SH", industry="银行", close=35.0, pe_ttm=7.0, pb_mrq=0.9, return_20=0.06, is_st=False, suspended=False),
        # Consumer industry (3 stocks) + extreme outlier PE
        dict(instrument_id="CN:SH:600519", name="贵州茅台", exchange="SH", industry="食品饮料", close=1500.0, pe_ttm=22.0, pb_mrq=7.0, return_20=0.03, is_st=False, suspended=False),
        dict(instrument_id="CN:SZ:000858", name="五粮液", exchange="SZ", industry="食品饮料", close=140.0, pe_ttm=18.0, pb_mrq=4.5, return_20=0.01, is_st=False, suspended=False),
        dict(instrument_id="CN:SH:600887", name="伊利股份", exchange="SH", industry="食品饮料", close=28.0, pe_ttm=5000.0, pb_mrq=3.2, return_20=0.05, is_st=False, suspended=False),
        # Loss-making stock with negative PE
        dict(instrument_id="CN:SZ:000002", name="亏损样例", exchange="SZ", industry="房地产", close=8.0, pe_ttm=-12.0, pb_mrq=0.8, return_20=0.01, is_st=False, suspended=False),
    ]


def test_winsorize_mad_and_negative_valuation_guard():
    items = _sample_items()
    # require_positive_valuation drops negative PE loss-maker
    c_pos, m_pos = screens.execute_cross_section(
        items,
        dict(
            require_positive_valuation=True,
            factor_weights={"pe_ttm": -1.0},
            standardize="zscore",
            winsorize="mad",
            top_n=10,
        ),
    )
    assert m_pos == 6
    assert all(c["instrument_id"] != "CN:SZ:000002" for c in c_pos)
    # Without winsorize, 5000 PE pulls every normal PE stock's z-score near 0; with MAD, normal peers stay well separated
    c_raw, _ = screens.execute_cross_section(
        items,
        dict(
            require_positive_valuation=True,
            factor_weights={"pe_ttm": -1.0},
            standardize="zscore",
            winsorize="none",
            top_n=10,
        ),
    )
    gap_mad = next(x["composite_score"] for x in c_pos if x["instrument_id"] == "CN:SH:600000") - next(
        x["composite_score"] for x in c_pos if x["instrument_id"] == "CN:SH:600519"
    )
    gap_raw = next(x["composite_score"] for x in c_raw if x["instrument_id"] == "CN:SH:600000") - next(
        x["composite_score"] for x in c_raw if x["instrument_id"] == "CN:SH:600519"
    )
    assert gap_mad > gap_raw


def test_industry_neutral_and_max_per_industry_cap():
    items = _sample_items()[:-1]  # 3 banks + 3 food&bev
    capped, matched = screens.execute_cross_section(
        items,
        dict(
            factor_weights={"pe_ttm": -1.0},
            standardize="rank",
            industry_neutral=True,
            max_per_industry=1,
            top_n=5,
        ),
    )
    assert matched == 6
    assert len(capped) == 2
    inds = {c["industry"] for c in capped}
    assert inds == {"银行", "食品饮料"}
    dist = screens.industry_distribution(capped)
    assert len(dist) == 2 and all(d["count"] == 1 for d in dist)


def test_joint_input_three_way_source_and_screen_task_frozen():
    base = dict(mapping_version_id=uuid4(), model_config_version_id=uuid4(), as_of=date(2026, 12, 17))
    with pytest.raises(ValidationError):
        joint_screens.Input(prediction_id=uuid4(), screen_task_id=uuid4(), **base)
    task_id = uuid4()
    req = joint_screens.Input(
        screen_task_id=task_id,
        evidence_profile="pit_rich_v2",
        blind_eval=True,
        candidate_limit=2,
        **base,
    )
    payload = dict(
        kind="cross_section_screen",
        as_of="2026-12-17",
        total=3,
        matched_count=10,
        candidates=[
            dict(instrument_id="CN:SH:600519", name="贵州茅台", industry="食品饮料", close=1500.0, composite_score=0.92, factor_coverage=1.0),
            dict(instrument_id="CN:SZ:000001", name="平安银行", industry="银行", close=11.0, composite_score=0.75, factor_coverage=1.0),
            dict(instrument_id="CN:SZ:000858", name="五粮液", industry="食品饮料", close=140.0, composite_score=0.61, factor_coverage=0.8),
        ],
    )

    class FakeResult:
        def __init__(self, row):
            self._row = row
        def first(self):
            return self._row

    class FakeDB:
        def __init__(self, row):
            self._row = row
        def execute(self, *_args, **_kwargs):
            return FakeResult(self._row)

    row = SimpleNamespace(id=task_id, status="succeeded", payload=payload, sha256=digest(payload))
    source, candidates = joint_screens._screen_task_frozen(FakeDB(row), uuid4(), req, include_external_pit=False)
    assert source["source_kind"] == "screen_cross_section"
    assert source["screen_task_id"] == str(task_id)
    assert len(candidates) == 3
    assert [c["selected"] for c in candidates] == [True, True, False]
    assert candidates[0]["evidence"]["evidence_bundle"]["profile"] == "pit_rich_v2"
    assert candidates[0]["evidence"]["evidence_bundle"]["industry"] == "食品饮料"
    assert candidates[0]["evidence"]["bars"][-1]["date"] == "2026-12-17"


def test_portfolios_draft_source_uses_canonical_policy_for_real_cn_drafts(monkeypatch):
    draft_id = uuid4()
    fake_draft = dict(
        id=str(draft_id),
        parent_task_id=str(uuid4()),
        report_sha256="abc",
        source_kind="screen_cross_section",
        screen_task_id=str(uuid4()),
        prediction_id=None,
        as_of="2026-12-17",
        mapping=dict(sha256="mhash"),
        instruments=["CN:SH:600519", "CN:SZ:000001"],
    )
    monkeypatch.setattr(portfolios.joint_screens, "read_draft", lambda *_: fake_draft)
    body = portfolios.Target(
        weights={"CN:SH:600519": "0.5"},
        source_draft_id=draft_id,
        excluded_instruments=["CN:SZ:000001"],
        acknowledge_cross_dataset=True,
    )
    src = portfolios.draft_source(None, uuid4(), uuid4(), body, account_symbols={"CN:SH:600519"})
    assert src["mapping_policy"] == "canonical_cn_symbol_v1"
    assert src["source_kind"] == "screen_cross_section"
    assert src["screen_task_id"] == fake_draft["screen_task_id"]
    assert src["prediction_id"] is None

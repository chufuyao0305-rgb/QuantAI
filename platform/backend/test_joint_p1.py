"""Unit tests for P1 joint screening upgrades:
- PIT multi-dimensional evidence bundle (`pit_rich_v2`)
- Backward-compatible Input/Mapping serialization
- Confidence-gated fusion and risk veto (`risk_gate`)
- Deduplicated divergence stats with cross-sectional excess returns & promotion/veto buckets
"""
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from types import SimpleNamespace
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import joint_evidence
import joint_screens
from strategy_versions import digest


def _make_bars(instrument: str, count: int, start: date = date(2026, 8, 3)):
    rows = []
    cur = start
    price = 100.0
    while len(rows) < count:
        if cur.weekday() < 5:
            drift = 0.01 if len(rows) % 3 != 0 else -0.02
            open_p = round(price, 4)
            close_p = round(price * (1.0 + drift), 4)
            rows.append(dict(
                instrument_id=instrument,
                date=cur.isoformat(),
                open=open_p,
                high=round(max(open_p, close_p) * 1.01, 4),
                low=round(min(open_p, close_p) * 0.99, 4),
                close=close_p,
                volume=10000.0 + len(rows) * 100.0,
                amount=1_000_000.0,
            ))
            price = close_p
        cur += timedelta(days=1)
    return rows


def test_tech_summary_strict_pit_and_rich_bundle():
    bars = _make_bars("CN:SH:600519", 70)
    as_of = bars[64]["date"]
    # Future bars after as_of must be strictly excluded even with extreme spikes
    poisoned = list(bars)
    for b in poisoned[65:]:
        b["close"] = 999999.0

    summary = joint_evidence.compute_tech_summary(poisoned, as_of)
    assert summary["bars_count"] == 65
    assert summary["return_5d"] is not None
    assert summary["return_20d"] is not None
    assert summary["return_60d"] is not None
    assert summary["volatility_20d"] is not None and summary["volatility_20d"] > 0
    assert summary["max_drawdown_60d"] is not None and summary["max_drawdown_60d"] <= 0
    assert 0.0 <= summary["price_pos_60d"] <= 1.0
    assert summary["rsi_14"] is not None and 0.0 <= summary["rsi_14"] <= 100.0
    # Ensure future 999999 spike never leaked
    assert abs(summary["return_5d"]) < 0.5

    bundle = joint_evidence.build_rich_evidence_bundle(
        "CN:SH:600519",
        as_of,
        poisoned,
        pit_ctx=dict(
            industry="食品饮料",
            valuation=dict(pe_ttm=22.5, pb_mrq=7.1),
            fundamentals=dict(roe=0.25, debt_to_assets=0.18),
            anomaly_flags=dict(level="clean", risk_count=0, flags=[]),
        ),
        news_items=[dict(title="季报预增公告", published_at=as_of, sentiment="positive")],
    )
    assert bundle["profile"] == "pit_rich_v2"
    assert bundle["industry"] == "食品饮料"
    assert bundle["valuation"]["pe_ttm"] == 22.5
    assert len(bundle["recent_news"]) == 1


def test_backward_compatible_input_and_mapping_models():
    legacy_req = joint_screens.Input(
        prediction_id=uuid4(),
        mapping_version_id=uuid4(),
        model_config_version_id=uuid4(),
        as_of=date(2026, 12, 17),
    )
    dumped = legacy_req.model_dump(mode="json", exclude_none=True)
    assert "evidence_profile" not in dumped
    assert "blind_eval" not in dumped

    legacy_map = joint_screens.Mapping(name="Legacy linear")
    md = legacy_map.model_dump(mode="json", exclude_none=True)
    assert "fusion_mode" not in md


def test_compute_fusion_score_linear_and_risk_gate():
    # Linear keeps exact legacy formula
    lin = joint_screens.compute_fusion_score(
        80.0, Decimal("50"), dict(quant_weight="0.8")
    )
    assert lin["fusion_mode"] == "linear"
    assert lin["joint_score"] == pytest.approx(74.0)
    assert lin["risk_veto"] is None

    gate_cfg = dict(
        quant_weight="0.7",
        fusion_mode="risk_gate",
        veto_ai_threshold=35,
        veto_penalty="0.35",
        confidence_gating=True,
    )
    # Confidence scaling: low confidence AI opinion has smaller effective weight than high confidence
    low_c = joint_screens.compute_fusion_score(
        90.0, Decimal("30"), gate_cfg, ai_stance="bearish", confidence="low", ai_score_value=30.0
    )
    high_c = joint_screens.compute_fusion_score(
        90.0, Decimal("30"), gate_cfg, ai_stance="bearish", confidence="high", ai_score_value=30.0
    )
    assert low_c["effective_ai_weight"] < high_c["effective_ai_weight"]
    # Low confidence low score must NOT trigger hard veto
    assert low_c["risk_veto"] is None
    # High confidence low score MUST trigger ai_low_score_veto and heavily penalize score
    assert high_c["risk_veto"] == "ai_low_score_veto"
    assert high_c["joint_score"] < high_c["pre_veto_score"]

    # High fundamental anomaly + bearish AI triggers dual veto
    dual = joint_screens.compute_fusion_score(
        90.0, Decimal("45"), gate_cfg,
        ai_stance="bearish", confidence="medium", anomaly_level="high", ai_score_value=45.0,
    )
    assert dual["risk_veto"] == "fundamental_and_ai_veto"
    assert dual["joint_score"] < dual["pre_veto_score"] * 0.65


def test_lake_research_frozen_pit_rich_v2_keeps_4_bars_and_adds_bundle(tmp_path):
    task_id = uuid4()
    hist = _make_bars("SH600519", 30)
    as_of = hist[-1]["date"]
    bar_rows = [
        dict(
            instrument="SH600519",
            date=date.fromisoformat(b["date"]),
            open=b["open"], high=b["high"], low=b["low"],
            close=b["close"], volume=b["volume"], amount=b["amount"],
        )
        for b in hist
    ]
    pred_rows = [dict(datetime=datetime.fromisoformat(as_of), instrument="SH600519", score=0.88, label=0.02)]
    in_dir = tmp_path / "input"
    out_dir = tmp_path / "output"
    in_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(pred_rows), out_dir / "predictions.parquet")
    pq.write_table(pa.Table.from_pylist(bar_rows), in_dir / "bars.parquet")
    pred_sha = sha256((out_dir / "predictions.parquet").read_bytes()).hexdigest()

    payload = dict(
        oos=dict(days=30, rank_ic_mean=0.04, rank_icir=0.25, ic_positive_ratio=0.55),
        backtest=dict(end=as_of, net=dict(total_return=0.1), benchmark=dict(total_return=0.05)),
        reconciliation=dict(passed=True, equity_max_rel_diff=0.0),
        windows=[dict(index=0, test=[hist[0]["date"], as_of], top_features=[dict(feature="ROC20", gain=100.0)])],
        artifacts={"predictions.parquet": dict(sha256=pred_sha, bytes=1)},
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

    row = SimpleNamespace(
        id=task_id, status="succeeded", config=dict(start_date=hist[0]["date"], end_date=as_of, universe_size=1),
        artifact_dir=str(tmp_path), payload=payload,
    )
    body = joint_screens.Input(
        lake_research_task_id=task_id,
        mapping_version_id=uuid4(),
        model_config_version_id=uuid4(),
        as_of=date.fromisoformat(as_of),
        candidate_limit=1,
        evidence_profile="pit_rich_v2",
        blind_eval=True,
    )
    _, candidates = joint_screens._lake_research_frozen(FakeDB(row), uuid4(), body, include_external_pit=False)
    ev = candidates[0]["evidence"]
    assert len(ev["bars"]) == 4
    assert ev["evidence_bundle"]["profile"] == "pit_rich_v2"
    assert ev["evidence_bundle"]["tech_summary"]["bars_count"] == 30


def test_divergence_stats_dedup_excess_and_promotion_veto_buckets(monkeypatch):
    def _make_run_payload(run_id, as_of, cands):
        return dict(
            mode="deepseek_live",
            as_of=as_of,
            candidates=cands,
        )

    cands_latest = [
        dict(instrument="CN:SH:600519", ai_status="evaluated", quant_rank=1, joint_rank=4, quant_score=99.0, ai_score=25.0, joint_score=40.0, quant_stance="bullish", ai_stance="bearish", divergence="divergent", confidence="high", risk_veto="ai_low_score_veto"),
        dict(instrument="CN:SZ:000001", ai_status="evaluated", quant_rank=2, joint_rank=1, quant_score=98.0, ai_score=85.0, joint_score=92.0, quant_stance="bullish", ai_stance="bullish", divergence="aligned", confidence="high"),
        dict(instrument="CN:SZ:000858", ai_status="evaluated", quant_rank=3, joint_rank=2, quant_score=97.0, ai_score=80.0, joint_score=89.0, quant_stance="bullish", ai_stance="bullish", divergence="aligned", confidence="medium"),
        dict(instrument="CN:SZ:300750", ai_status="evaluated", quant_rank=4, joint_rank=3, quant_score=96.0, ai_score=90.0, joint_score=88.0, quant_stance="bullish", ai_stance="bullish", divergence="aligned", confidence="high"),
    ]
    p1 = _make_run_payload("r1", "2026-06-01", cands_latest)
    # Duplicate older run for same date & instruments should be deduplicated
    p2 = _make_run_payload("r2", "2026-06-01", cands_latest)

    rows = [
        SimpleNamespace(id="r1", created_at=None, payload=p1, sha256=digest(p1)),
        SimpleNamespace(id="r2", created_at=None, payload=p2, sha256=digest(p2)),
    ]

    class FakeQueryResult:
        def __init__(self, data):
            self._data = data
        def all(self):
            return self._data

    class FakeDB:
        def execute(self, *_args, **_kwargs):
            return FakeQueryResult(rows)

    # Synthetic forward series: 600519 drops -10%, 300750 rises +20%, others flat
    def fake_series(instruments, min_d, max_d):
        out = {}
        for inst in instruments:
            if inst == "CN:SH:600519":
                pts = [(date(2026, 6, 1) + timedelta(days=i)).isoformat() for i in range(25)]
                out[inst] = [(d, 100.0 if i == 0 else 90.0) for i, d in enumerate(pts)]
            elif inst == "CN:SZ:300750":
                pts = [(date(2026, 6, 1) + timedelta(days=i)).isoformat() for i in range(25)]
                out[inst] = [(d, 100.0 if i == 0 else 120.0) for i, d in enumerate(pts)]
            else:
                pts = [(date(2026, 6, 1) + timedelta(days=i)).isoformat() for i in range(25)]
                out[inst] = [(d, 100.0) for d in pts]
        return True, out

    monkeypatch.setattr(joint_screens, "_load_lake_hfq_series", fake_series)
    stats = joint_screens.divergence_stats(FakeDB(), uuid4(), uuid4(), mode="deepseek_live")
    assert stats["raw_sample_count"] == 8
    assert stats["sample_count"] == 4
    # Equal-weight baseline: (-0.10 + 0 + 0 + 0.20) / 4 = +0.025
    assert stats["overall"]["avg_fwd_20d"] == pytest.approx(0.025)
    assert stats["overall"]["avg_excess_20d"] == pytest.approx(0.0)
    assert stats["rank_comparison"]["ai_promoted"]["count"] == 1
    assert stats["rank_comparison"]["ai_promoted"]["avg_fwd_20d"] == pytest.approx(0.20)
    assert stats["rank_comparison"]["ai_demoted"]["count"] == 1
    assert stats["rank_comparison"]["ai_demoted"]["avg_fwd_20d"] == pytest.approx(-0.10)
    assert stats["veto_comparison"]["vetoed"]["count"] == 1
    assert stats["veto_comparison"]["vetoed"]["avg_fwd_20d"] == pytest.approx(-0.10)
    assert stats["veto_comparison"]["passed"]["count"] == 3

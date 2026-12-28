"""Unit tests for lake_research-backed AI + Quant joint screening."""
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from types import SimpleNamespace
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pydantic import ValidationError

import joint_screens
from strategy_versions import digest


def _write_lake_artifacts(base, pred_rows, bar_rows):
    in_dir = base / 'input'
    out_dir = base / 'output'
    in_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(pred_rows), out_dir / 'predictions.parquet')
    pq.write_table(pa.Table.from_pylist(bar_rows), in_dir / 'bars.parquet')
    return sha256((out_dir / 'predictions.parquet').read_bytes()).hexdigest()


def test_input_source_mutual_exclusivity():
    base = dict(
        mapping_version_id=uuid4(),
        model_config_version_id=uuid4(),
        as_of=date(2026, 12, 17),
    )
    with pytest.raises(ValidationError):
        joint_screens.Input(**base)
    with pytest.raises(ValidationError):
        joint_screens.Input(prediction_id=uuid4(), lake_research_task_id=uuid4(), **base)
    ok_lake = joint_screens.Input(lake_research_task_id=uuid4(), **base)
    assert ok_lake.lake_research_task_id is not None
    assert ok_lake.prediction_id is None
    assert 'prediction_id' not in ok_lake.model_dump(mode='json', exclude_none=True)


def test_lake_research_frozen_builds_pit_evidence_and_detects_tamper(tmp_path):
    task_id = uuid4()
    pred_rows = [
        dict(datetime=datetime(2026, 12, 17), instrument='SH600519', score=0.92, label=0.03),
        dict(datetime=datetime(2026, 12, 17), instrument='SZ000001', score=0.61, label=0.01),
        dict(datetime=datetime(2026, 12, 17), instrument='BJ430047', score=-0.15, label=-0.02),
    ]
    bar_rows = []
    for inst, base_px in [('SH600519', 1500.0), ('SZ000001', 12.0), ('BJ430047', 18.0)]:
        for d in ['2026-12-12', '2026-12-15', '2026-12-16', '2026-12-17', '2026-12-18']:
            bar_rows.append(dict(
                instrument=inst, date=date.fromisoformat(d),
                open=base_px, high=base_px * 1.02, low=base_px * 0.99,
                close=base_px * 1.01, volume=10000.0, amount=1000000.0,
            ))
    pred_sha = _write_lake_artifacts(tmp_path, pred_rows, bar_rows)
    payload = dict(
        oos=dict(days=830, rank_ic_mean=0.052863, rank_icir=0.3223, ic_positive_ratio=0.5656),
        backtest=dict(
            end='2026-12-17',
            net=dict(total_return=-0.223589, annualized_return=-0.037405, max_drawdown=-0.501647),
            benchmark=dict(total_return=-0.088585),
        ),
        reconciliation=dict(passed=True, equity_max_rel_diff=1.2e-8),
        windows=[dict(
            index=13, test=['2026-10-01', '2026-12-17'],
            top_features=[dict(feature='RESI5', gain=1234.5), dict(feature='WVMA10', gain=987.6)],
        )],
        artifacts={'predictions.parquet': dict(sha256=pred_sha, bytes=123)},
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
        id=task_id, status='succeeded', config=dict(start_date='2022-01-04', end_date='2026-12-17', universe_size=1500),
        artifact_dir=str(tmp_path), payload=payload,
    )
    body = joint_screens.Input(
        lake_research_task_id=task_id,
        mapping_version_id=uuid4(),
        model_config_version_id=uuid4(),
        as_of=date(2026, 12, 17),
        candidate_limit=2,
    )
    source, candidates = joint_screens._lake_research_frozen(FakeDB(row), uuid4(), body)
    assert source['source_kind'] == 'lake_research'
    assert source['universe_size'] == 3
    assert [c['instrument'] for c in candidates] == ['CN:SH:600519', 'CN:SZ:000001', 'CN:BJ:430047']
    assert [c['selected'] for c in candidates] == [True, True, False]
    top = candidates[0]
    assert top['quant_rank'] == 1 and top['quant_score'] == 100.0
    # Future bar 2026-12-18 must never leak into evidence.bars
    assert [b['date'] for b in top['evidence']['bars']] == ['2026-12-12', '2026-12-15', '2026-12-16', '2026-12-17']
    ev = top['evidence']['quant_context']['lake_research_evidence']
    assert ev['oos_rank_ic_mean'] == 0.052863
    assert ev['reconciliation_passed'] is True
    assert ev['excess_return'] == round(-0.223589 - (-0.088585), 6)
    assert ev['top_features'][0]['feature'] == 'RESI5'

    # Validate the live output contract with CN:SH:600519 evidence
    from engines.tradingagents import COMMIT
    ev_hash = digest(top['evidence'])
    answer = json.dumps(dict(
        schema_version=1, instrument='CN:SH:600519', as_of='2026-12-17',
        label='up_session', evidence_sha256=ev_hash, assessment='Closed above the open.',
        citations=[dict(
            snapshot_version=top['evidence']['snapshot_version'],
            instrument='CN:SH:600519', date='2026-12-17',
            fields=['open', 'close'], evidence_sha256=ev_hash,
        )],
    ))
    validated = joint_screens.validate_output(
        top['evidence'],
        dict(commit=COMMIT, transport_calls=1, external_calls=1, answer=answer, mode='deepseek_live',
             estimated_peak_amount='0.01'),
    )
    assert validated['synthetic'] is False and validated['external_calls'] == 1

    # Tampering predictions.parquet must raise JOINT_PREDICTION_LINEAGE_INVALID
    (tmp_path / 'output' / 'predictions.parquet').write_bytes(b'tampered')
    with pytest.raises(ValueError, match='JOINT_PREDICTION_LINEAGE_INVALID'):
        joint_screens._lake_research_frozen(FakeDB(row), uuid4(), body)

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
    import real_bars
    day = real_bars.training_rows(1)[0]['date']
    base = dict(
        mapping_version_id=uuid4(),
        model_config_version_id=uuid4(),
        as_of=date.fromisoformat(day),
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
    import real_bars
    entries = list(real_bars.load()['instruments'].values())[:3]
    days = sorted(set.intersection(*[{b['date'] for b in e['bars']} for e in entries]))
    i = next(i for i in range(3, len(days)-1) if any(
        b['date']==days[i] and b['close']>b['open'] for e in entries for b in e['bars']))
    day = days[i]
    pred_rows, bar_rows, scores = [], [], {}
    for entry in entries:
        data = {b['date']:b for b in entry['bars']}
        today, tomorrow = data[day], data[days[i+1]]
        code = today['instrument']
        inst = code[3:].replace(':','')
        scores[code] = today['close']/today['open']-1
        pred_rows.append(dict(datetime=datetime.fromisoformat(day), instrument=inst, score=scores[code],
                              label=tomorrow['close']/tomorrow['open']-1))
        for d in days[i-3:i+2]:
            b = data[d]
            bar_rows.append(dict(instrument=inst, date=date.fromisoformat(d), open=b['open'], high=b['high'],
                                 low=b['low'], close=b['close'], volume=b['volume_shares'], amount=b['amount_cny']))
    pred_sha = _write_lake_artifacts(tmp_path, pred_rows, bar_rows)
    payload = dict(windows=[dict(index=0, test=[day,day])],
                   artifacts={'predictions.parquet': dict(sha256=pred_sha,
                              bytes=(tmp_path/'output'/'predictions.parquet').stat().st_size)})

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
        id=task_id, status='succeeded', config=dict(start_date=days[i-3], end_date=day, universe_size=len(entries)),
        artifact_dir=str(tmp_path), payload=payload,
    )
    body = joint_screens.Input(
        lake_research_task_id=task_id,
        mapping_version_id=uuid4(),
        model_config_version_id=uuid4(),
        as_of=date.fromisoformat(day),
        candidate_limit=2,
    )
    source, candidates = joint_screens._lake_research_frozen(FakeDB(row), uuid4(), body)
    assert source['source_kind'] == 'lake_research'
    assert source['universe_size'] == 3
    assert [c['instrument'] for c in candidates] == sorted(scores, key=scores.get, reverse=True)
    assert [c['selected'] for c in candidates] == [True, True, False]
    top = candidates[0]
    assert top['quant_rank'] == 1 and top['quant_score'] == 100.0
    assert [b['date'] for b in top['evidence']['bars']] == days[i-3:i+1]
    ev = top['evidence']['quant_context']['lake_research_evidence']
    assert ev['oos_rank_ic_mean'] is None and ev['excess_return'] is None
    assert ev['top_features'] == []

    from engines.tradingagents import COMMIT
    ev_hash = digest(top['evidence'])
    answer = json.dumps(dict(
        schema_version=1, instrument=top['instrument'], as_of=day,
        label='up_session', evidence_sha256=ev_hash, assessment='Closed above the open.',
        citations=[dict(
            snapshot_version=top['evidence']['snapshot_version'],
            instrument=top['instrument'], date=day,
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

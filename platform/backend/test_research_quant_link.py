from uuid import uuid4

from test_identity import client, engine, sign_in
from test_snapshots import online_snapshot


def test_quant_link_requires_explicit_stance():
    import quant_research_links as ql

    for answer in ('不建议买入', '并不看空', 'not bullish', 'bearish', '{"stance":"invalid"}'):
        assert ql.structured_stance(answer) is None
    assert ql.structured_stance('{"stance":"neutral"}') == 'neutral'
    assert ql.structured_stance('综合研判\n{"stance":"bearish"}') == 'bearish'
    assert ql.structured_stance('{"stance":"bullish"}\n反方观点') is None
    assert ql.canonical_instrument(None, 'SH600519') == 'CN:SH:600519'
    assert ql.canonical_instrument(None, 'CN:SZ:000001') == 'CN:SZ:000001'
    assert ql.canonical_instrument('XSHG', '600519') == 'CN:SH:600519'
    assert ql.canonical_instrument('XSHE', '000001') == 'CN:SZ:000001'


def test_analysis_report_links_real_pit_quant_prediction(client, monkeypatch, tmp_path):
    import quant_research_links as ql
    import real_bars
    import snapshots
    import worker

    monkeypatch.setattr(snapshots, 'ROOT', tmp_path)
    monkeypatch.setenv('QUANTAI_PIT_LAKE_ROOT', str(tmp_path / 'pit-lake'))
    monkeypatch.setattr(worker.live_budget, 'CONTEXT_TOKENS', 4096)
    space, _ = sign_in(client)

    with engine.begin() as db:
        pit_id, session_count = real_bars.pit_dataset(db, space, sessions=125)
    assert session_count == 125
    created = client.post('/api/v1/datasets', json=dict(
        name='AI link dataset', kind='pit_real',
        config=dict(pit_dataset_id=pit_id, prefer_adjust='raw')))
    assert created.status_code == 201, created.text
    dataset = created.json()['data']
    assert dataset['config']['sessions'] == 125
    training = client.post('/api/v1/trainings', headers={'Idempotency-Key': str(uuid4())}, json=dict(
        dataset_id=dataset['id'], project='AI link', model_type='ridge',
        segments=dict(train=[3, 90], valid=[91, 105], test=[110, 123])))
    assert training.status_code == 202, training.text
    train_task = training.json()['data']['task_id']
    worker.execute.run(train_task, 1)
    rows = client.get('/api/v1/trainings?compact=true').json()['data']['items']
    trained = next(item for item in rows if item['task_id'] == train_task)
    assert trained['status'] == 'succeeded', trained.get('error_code')
    prediction_id = trained['result']['windows'][0]['prediction_id']
    scores = client.get('/api/v1/predictions/' + prediction_id + '/scores').json()['data']
    # The trainer needs a trailing calendar session after its test window, so
    # match the AI evidence cutoff to the latest real prediction date it emitted.
    cutoff = max(s['date'] for s in scores['items'] if s['instrument'] == 'CN:SH:600519')
    assert cutoff < '2024-12-31'

    original_load = real_bars.load

    def truncated_load():
        data = original_load()
        for entry in data['instruments'].values():
            entry['bars'] = [b for b in entry['bars'] if b['date'] <= cutoff]
        return data

    monkeypatch.setattr(real_bars, 'load', truncated_load)
    snapshot_id = online_snapshot(client, monkeypatch, space)['result']['snapshot_id']
    snapshot = client.get('/api/v1/snapshots/' + snapshot_id).json()['data']
    as_of = snapshot['manifest']['end_date']
    assert as_of == cutoff
    matching = [s for s in scores['items'] if s['date'] == as_of and s['instrument'] == 'CN:SH:600519']
    assert matching and matching[0]['available_at'].startswith(as_of)

    model = client.post('/api/v1/model-configs', json=dict(name='Quant link model')).json()['data']
    assert client.put('/api/v1/budgets', json=dict(monthly_limit='10', concurrency=1, expected_version=0)).status_code == 200
    body = dict(instrument_id=snapshot['instrument_id'], dataset_version_id=snapshot_id,
                model_config_version_id=model['id'], as_of=as_of)

    def submit(payload):
        precheck = client.post('/api/v1/analyses/precheck', json=payload)
        assert precheck.status_code == 200, precheck.text
        response = client.post('/api/v1/analyses', headers={'Idempotency-Key': str(uuid4())},
                               json={**payload, 'precheck_token': precheck.json()['data']['precheck_token']})
        assert response.status_code == 202, response.text
        return response.json()['data']['task_id']

    task_id = submit(body)
    worker.execute.run(task_id, 1)
    detail = client.get('/api/v1/tasks/' + task_id).json()['data']
    assert detail['status'] == 'succeeded', detail
    report = detail['result']
    link = report['quant_link']
    assert link['available'] is True
    assert link['rule'] == ql.QUANT_RULE
    assert link['instrument'] == 'CN:SH:600519' and link['as_of'] == as_of
    primary = link['primary']
    assert primary['prediction_id'] == prediction_id
    assert primary['model_type'] == 'ridge'
    assert primary['dataset_version_id'] == dataset['id']
    assert primary['dataset_name'] == 'AI link dataset'
    assert primary['snapshot_version']
    assert primary['feature_version']
    assert primary['available_at'].startswith(as_of)
    assert isinstance(primary['raw_score'], float)
    assert primary['universe_size'] == 5 and 1 <= primary['quant_rank'] <= 5
    assert 0.0 <= primary['quant_score'] <= 100.0
    assert primary['quant_stance'] is None and link['quant_stance'] is None
    assert link['sources'] and link['sources'][0] == primary
    assert link['restrictions'] == ['POINT_IN_TIME_BOUNDED', 'NOT_INVESTMENT_ADVICE']
    # The deterministic test double report has no directional words: no fabricated divergence.
    assert link['ai_stance'] is None and link['divergence'] is None
    assert 'AI_STANCE_DERIVED_FROM_REPORT_TEXT' not in report['uncertainties']
    import trainings
    with monkeypatch.context() as patch:
        for bad in (True, None):
            patch.setattr(trainings, 'prediction_scores', lambda *args: {**scores, 'synthetic': bad})
            with engine.begin() as db:
                assert not ql.build(db, space, snapshot['instrument_id'], as_of)['available']
    # Replay must not query today's prediction store.
    original = ql.build
    monkeypatch.setattr(ql, 'build', lambda *a: (_ for _ in ()).throw(AssertionError('not frozen')))
    replay_id = submit({**body, 'mode': 'replay'})
    worker.execute.run(replay_id, 1)
    replay_detail = client.get('/api/v1/tasks/' + replay_id).json()['data']
    assert replay_detail['status'] == 'succeeded', replay_detail
    assert replay_detail['result']['external_calls'] == 0
    assert replay_detail['result']['quant_link'] == link

    monkeypatch.setattr(ql, 'build', original)
    # Point-in-time boundary: an earlier date outside the frozen prediction window has no link.
    with engine.begin() as db:
        earlier = ql.build(db, space, snapshot['instrument_id'], '2024-07-05', 'bullish view')
        other = ql.build(db, str(uuid4()), snapshot['instrument_id'], as_of, 'bullish view')
    assert earlier['available'] is False and earlier['primary'] is None
    assert earlier['instrument'] == 'CN:SH:600519'
    assert other['available'] is False and other['instrument'] is None


def test_pit_rank_filters_entire_universe_before_ranking():
    import quant_research_links as ql
    day = '2024-12-27'
    a = dict(instrument='CN:SH:600519', date=day, score=-1, available_at=day)
    b = {**a, 'instrument': 'CN:SZ:000001', 'score': 1}
    rank = lambda items: ql.relative_rank(ql.eligible_cross_section(items, day), a['instrument'])
    assert rank([a]) == (None, None)
    for stamp in (None, '', 'invalid', '2024-12-28', '2024-12-27T16:01:00Z'):
        assert rank([a, {**b, 'available_at': stamp}]) == (None, None)
    assert rank([a, b]) == (2, 0)
    assert rank([a, {**b, 'score': -1}]) == (1.5, 50)
    assert rank([a, {**b, 'score': -2}]) == (1, 100)

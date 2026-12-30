from uuid import uuid4

from test_identity import client, sign_in, engine
import worker


def post(c, path, data):
    return c.post('/api/v1/'+path, json=data, headers={'Idempotency-Key':str(uuid4())})


def execute(c, response):
    assert response.status_code == 202, response.text
    task = response.json()['data']['task_id']
    worker.execute.run(task, 1)
    row = c.get('/api/v1/tasks/'+task).json()['data']
    assert row['status'] == 'succeeded', row.get('error_code')
    return row['result']


def test_mining_tuning_and_replay(client):
    sign_in(client)
    ds = post(client, 'datasets', dict(name='Controls', kind='synthetic_multi',
              config=dict(securities=8, sessions=60, seed=23))).json()['data']
    assert client.put('/api/v1/budgets', json=dict(monthly_limit='50', concurrency=2, expected_version=0)).status_code == 200
    proposals = post(client,'factor-discovery',dict(mode='live', goal='volume'))
    assert proposals.status_code == 200, proposals.text
    ideas = [dict(family=i['family'], window=i['window']) for i in proposals.json()['data']['ideas']]
    config = dict(dataset_id=ds['id'],segments=dict(train=[3,28],valid=[29,40],test=[41,58]),
                  model_type='ridge', optimize=True, candidates=ideas,
                  composite=dict(weights={'return_3':1,'intraday':-1}),
                  custom_expressions=dict(size_signal='Log(volume+1)'))
    assert post(client,'trainings',dict(config,candidates=[dict(family='arbitrary',window=5)])).status_code == 422
    result = execute(client,post(client,'trainings',config))
    assert result['lineage']['mining']['winner'] in ('momentum_5','pressure_3')
    assert 'research_composite' in result['lineage']['features']
    assert sum(m['days'] for m in result['regimes'].values()) == result['combined_oos']['days']
    tuning = result['windows'][0]['tuning']
    assert len(tuning['trials']) == 3 and tuning['parameter']=='alpha'
    assert tuning['selected'] == max(tuning['trials'],key=lambda t:t['rank_ic_mean'])['value']
    report = execute(client,post(client,'prediction-backtests',dict(prediction_id=result['prediction_id'])))
    assert report['feature_version'] == result['lineage']['feature_version']


def test_frozen_pit_monitor(client, monkeypatch):
    import real_bars
    import model_monitors
    from sqlalchemy import text
    space, _ = sign_in(client)
    data = real_bars.load()
    symbols = list(data['instruments'])[:4]

    def register(name):
        with engine.begin() as db:
            pit, _ = real_bars.pit_dataset(db, space, symbols)
        return post(client,'datasets',dict(name=name,kind='pit_real',
                   config=dict(pit_dataset_id=pit,prefer_adjust='raw'))).json()['data']['id']

    import copy
    short = copy.deepcopy(data)
    for entry in short['instruments'].values():
        entry['bars'] = entry['bars'][:60]
    short['end'] = short['instruments'][symbols[0]]['bars'][-1]['date']
    with monkeypatch.context() as m:
        m.setattr(real_bars,'load',lambda:short)
        base = register('Baseline')
    result = execute(client,post(client,'trainings',dict(dataset_id=base,
        segments=dict(train=[3,29],valid=[30,39],test=[40,55]), model_type='lightgbm',
        params=dict(num_boost_round=10,min_data_in_leaf=2,num_leaves=5),optimize=True)))
    model = result['model_id']
    path = 'models/'+model+'/monitor'
    assert post(client,path,dict(enabled=True)).status_code == 200
    assert model_monitors.check_one(engine)
    with engine.begin() as db:
        assert model_monitors.status(db,model)['status']=='waiting'
    extended = register('Extended')
    post(client,path,dict(enabled=True))
    assert model_monitors.check_one(engine)
    with engine.begin() as db:
        state = model_monitors.status(db,model)
        assert state['status'] in ('observed','review'), state
        assert state['report']['dataset_id']==extended
        assert state['report']['start']>state['report']['cutoff']
        assert state['report']['metrics']['days'] < state['report']['sessions']
    assert post(client,'models/'+model+'/review',dict(stage='retired',reason='done',version=0)).status_code==200
    assert post(client,path,dict(enabled=True)).status_code==409
    with engine.begin() as db:
        assert not model_monitors.status(db,model)['enabled']
        assert db.scalar(text('SELECT count(*) FROM model_observations WHERE model_id=:id'),dict(id=model))==1

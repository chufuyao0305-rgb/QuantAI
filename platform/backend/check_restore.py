"""Verify isolated database restore and artifact copy without logging data."""
import os
import sys
from uuid import uuid4
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil
import json
import time
from hashlib import sha256
from sqlalchemy import create_engine, text

source = create_engine(os.environ["QUANTAI_DATABASE_URL"])
assert source.url.database == "qa_test"
if sys.argv[1:] == ['prepare']:
    from bootstrap import create_admin
    import tasks
    import worker
    with source.begin() as db:
        user, space = create_admin(db, 'restore-' + uuid4().hex, os.environ['QUANTAI_TEST_PASSWORD'], 'Recovery fixture')
        task, _ = tasks.submit(db, space, user, uuid4(), None, source='fixture')
    worker.execute.run(str(task), 1)
    import strategies
    import versioned_runs
    import backtest_comparisons
    with source.begin() as db:
        strategy,_=strategies.create(db,space,user,strategies.Strategy(name='Restore versioned strategy'))
        first,_=versioned_runs.submit(db,space,user,uuid4(),strategy['strategy_version_id'],'baseline')
        second,_=versioned_runs.submit(db,space,user,uuid4(),strategy['strategy_version_id'],'baseline')
    for identifier in (first,second): worker.execute.run(identifier,1)
    with source.begin() as db:
        backtest_comparisons.create(db,space,user,uuid4(),backtest_comparisons.Comparison(runs=[dict(kind='backtest',run_id=first),dict(kind='backtest',run_id=second)]))
    import datasets,trainings,model_configs,research_budgets,joint_screens,real_bars
    # Joint screening admits only real-instrument (PIT) predictions; model calls go to the check's test double.
    with source.begin() as db:
        pit_id,sessions=real_bars.pit_dataset(db,space,['CN:SZ:000001','CN:SH:600519','CN:SH:600036'])
        dataset,_=datasets.create(db,space,user,datasets.Dataset(name='Restore joint source',kind='pit_real',config=dict(pit_dataset_id=pit_id,prefer_adjust='hfq')))
        training,_=trainings.submit(db,space,user,uuid4(),trainings.Training(dataset_id=dataset['id'],segments=dict(train=[3,sessions-50],valid=[sessions-49,sessions-26],test=[sessions-25,sessions-2]),
                                                                           params=dict(num_boost_round=10,early_stopping_rounds=3,min_data_in_leaf=2,num_leaves=4)))
    worker.execute.run(training,1)
    with source.begin() as db:
        trained=db.scalar(text('SELECT payload FROM task_results WHERE task_id=:id'),dict(id=training))
        mapping,_=joint_screens.create_mapping(db,space,user,joint_screens.Mapping(name='Restore mapping'))
        model,_=model_configs.create(db,space,user,model_configs.ModelConfig(name='Restore model'))
        research_budgets.configure(db,space,research_budgets.Policy(monthly_limit='1',concurrency=1,expected_version=0))
        body=joint_screens.Input(prediction_id=trained['prediction_id'],as_of=trained['as_of'],mapping_version_id=mapping['id'],model_config_version_id=model['id'],candidate_limit=2)
        quote=joint_screens.precheck(db,space,user,body)
        parent,_=joint_screens.submit(db,space,user,uuid4(),quote['precheck_token'],body)
        children=db.scalars(text('SELECT task_id FROM joint_children WHERE parent_id=:id ORDER BY position'),dict(id=parent)).all()
    for child in children: worker.execute.run(str(child),1)
    worker.execute.run(parent,1)
    with source.begin() as db:
        report=joint_screens.read(db,space,user,parent)['result']
        assert report['counts']['evaluated']==2
        joint_screens.draft(db,space,user,parent,uuid4(),joint_screens.Draft(instruments=report['joint_order']))
        assert research_budgets.usage(db,space)['active']==0
    import paper
    with source.begin() as db:
        rule,_=paper.create_rule(db,space,user,paper.Rule(name='Restore paper rules'))
        account,_=paper.create_account(db,space,user,uuid4(),paper.Account(name='Restore virtual account',rule_id=rule['id']))
        paper.submit_order(db,space,user,account['id'],uuid4(),paper.Order(instrument='SYNTH_0',side='buy',quantity=100,limit_price='20'))
        step,_=paper.submit_step(db,space,user,account['id'],uuid4(),paper.Step(expected_session=0))
    worker.execute.run(step,1)
    with source.connect() as db: assert paper.read(db,space,user,account['id'])['positions'][0]['quantity']==100
    import portfolios
    with source.begin() as db:
        current=paper.read(db,space,user,account['id'])
        portfolio,_=portfolios.create(db,space,user,uuid4(),portfolios.Portfolio(name='Restore allocation',account_id=account['id']))
        target,_=portfolios.create_target(db,space,user,portfolio['id'],uuid4(),portfolios.Target(weights={'SYNTH_0':'0.1','SYNTH_1':'0.1'}))
        plan,_=portfolios.create_plan(db,space,user,portfolio['id'],uuid4(),portfolios.Proposal(target_version_id=target['id'],expected_session=current['session'],expected_ledger_sha256=current['ledger_sha256']))
        receipt,_=portfolios.confirm(db,space,user,plan['id'],uuid4(),portfolios.Confirmation(plan_sha256=plan['sha256']))
        assert len(receipt['orders'])==2
    import news_alerts
    with source.begin() as db: imported,_=news_alerts.submit_import(db,space,user,uuid4(),news_alerts.Import(fixture_version='synthetic-news-v2'))
    worker.execute.run(imported,1)
    with source.begin() as db:
        current=paper.read(db,space,user,account['id'])
        rule,_=news_alerts.create_rule(db,space,user,uuid4(),news_alerts.NewRule(name='Restore alert',account_id=account['id'],kind='price_close',instrument='SYNTH_0',threshold='1'))
        evaluation,_=news_alerts.submit_evaluation(db,space,user,uuid4(),news_alerts.Evaluation(account_id=account['id'],rule_version_ids=[rule['versions'][0]['id']],expected_session=current['session'],expected_ledger_sha256=current['ledger_sha256']))
    worker.execute.run(evaluation,1)
    with source.connect() as db:
        entry=db.scalar(text('SELECT id FROM alerts WHERE evaluation_task_id=:id'),dict(id=evaluation))
        delivery=news_alerts.read_alert(db,space,user,entry)['delivery']['task_id']
    worker.execute.run(delivery,1)
    with source.connect() as db:
        assert db.scalar(text("SELECT status FROM tasks WHERE id=:id"),dict(id=task)) == 'succeeded'
    print('Recovery synthetic snapshot prepared')
    raise SystemExit(0)
validation_started = time.perf_counter()
restored = create_engine(source.url.set(database="qa_restore"))
row_count = 0
with source.connect() as a, restored.connect() as b:
    names = a.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")).all()
    assert names == b.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")).all()
    for name in names:
        assert name.isidentifier()
        statement = text(f'SELECT to_jsonb(t)::text FROM "{name}" t ORDER BY 1')
        source_rows = a.scalars(statement).all()
        assert source_rows == b.scalars(statement).all(), "Restored table differs"
        row_count += len(source_rows)
root = Path(os.environ.get("QUANTAI_RESTORE_ARTIFACT_ROOT", os.environ["QUANTAI_ARTIFACT_ROOT"])).resolve()
assert root.is_dir() and (root.name.startswith("m1-check-") or (root.name == "artifacts" and root.parent.name.startswith("m1-check-")))
with TemporaryDirectory(prefix="restore-check-", dir=root.parent) as temp:
    copy = Path(temp) / "artifacts"
    shutil.copytree(root, copy)
    files = sorted(p.relative_to(root) for p in root.rglob("*") if p.is_file())
    assert files, "No artifact recovery evidence"
    for path in files:
        assert sha256((root/path).read_bytes()).digest() == sha256((copy/path).read_bytes()).digest()
    # Exercise the application against the restored database and copied files.
    os.environ['QUANTAI_DATABASE_URL'] = restored.url.render_as_string(hide_password=False)
    os.environ['QUANTAI_ARTIFACT_ROOT'] = str(copy)
    from fastapi.testclient import TestClient
    from app import app
    with restored.connect() as db:
        login = db.scalar(text("SELECT login FROM users WHERE login LIKE 'restore-%' LIMIT 1"))
    client = TestClient(app, base_url='https://testserver', client=('restore-check',50000))
    client.headers.update({'Origin':os.environ['QUANTAI_ORIGIN'], 'X-CSRF-Token':client.get('/api/v1/auth/csrf').json()['data']['csrf']})
    assert client.post('/api/v1/auth/login',json=dict(login=login,password=os.environ['QUANTAI_TEST_PASSWORD'])).status_code == 200
    versions = client.get('/api/v1/snapshots').json()['data']['items']
    assert len(versions) == 1 and versions[0]['current']
    assert client.get('/api/v1/artifacts/'+versions[0]['artifact_id']+'/download').content[:4] == b'PAR1'
    bars = client.get('/api/v1/instruments/'+versions[0]['instrument_id']+'/bars')
    assert bars.status_code == 200 and len(bars.json()['data']['items']) == 3
    comparison=client.get('/api/v1/backtest-comparisons').json()['data']['items'][0]
    report=client.get('/api/v1/backtest-comparisons/'+comparison['id'])
    assert report.status_code==200 and report.json()['data']['comparability']['comparable'] is True
    assert client.get('/api/v1/backtest-comparisons/'+comparison['id']+'/export').json()==report.json()['data']
    version=report.json()['data']['members'][0]['strategy_version_id']
    assert client.get('/api/v1/strategy-versions/'+version).status_code==200
    joint=client.get('/api/v1/joint-screens').json()['data']['items'][0]
    report=client.get('/api/v1/joint-screens/'+joint['task_id'])
    assert report.status_code==200 and report.json()['data']['result']['counts']['evaluated']==2
    assert client.get('/api/v1/joint-screens/'+joint['task_id']+'/export').json()==report.json()['data']
    draft=client.get('/api/v1/joint-drafts').json()['data']['items'][0]
    payload=client.get('/api/v1/joint-drafts/'+draft['id'])
    assert payload.status_code==200 and payload.json()['data']['executable'] is False
    assert payload.json()['data']['parent_task_id']==joint['task_id']
    paper_account=client.get('/api/v1/paper-accounts').json()['data']['items'][0]
    account=client.get('/api/v1/paper-accounts/'+paper_account['id'])
    assert account.status_code==200 and account.json()['data']['session']==1
    assert account.json()['data']['positions'][0]['quantity']==100
    ledger=client.get('/api/v1/paper-accounts/'+paper_account['id']+'/ledger')
    assert ledger.status_code==200 and len(ledger.json()['data']['items'])==6
    exported=client.get('/api/v1/paper-accounts/'+paper_account['id']+'/export')
    assert exported.status_code==200 and len(exported.json()['fills'])==1
    assert exported.json()['ledger_sha256']==account.json()['data']['ledger_sha256']
    portfolio=client.get('/api/v1/portfolios').json()['data']['items'][0]
    target=client.get('/api/v1/portfolios/'+portfolio['id']+'/targets').json()['data']['items'][0]
    assert client.get('/api/v1/portfolio-targets/'+target['id']).status_code==200
    proposal=client.get('/api/v1/portfolios/'+portfolio['id']+'/plans').json()['data']['items'][0]
    proposal=client.get('/api/v1/rebalance-plans/'+proposal['id'])
    assert proposal.status_code==200 and proposal.json()['data']['status']=='confirmed'
    assert len(proposal.json()['data']['confirmation']['orders'])==2
    assert client.get('/api/v1/rebalance-plans/'+proposal.json()['data']['id']+'/export').json()==proposal.json()['data']
    news=client.get('/api/v1/news',params={'as_of':'2024-01-02T15:00:00+08:00'})
    assert news.status_code==200 and len(news.json()['data']['items'])==2
    article=news.json()['data']['items'][0]
    assert client.get('/api/v1/news/'+article['id']+'/export',params={'as_of':'2024-01-02T15:00:00+08:00'}).json()==article
    alert=client.get('/api/v1/alerts').json()['data']['items'][0]['alert']
    assert alert['delivery']['status']=='succeeded'
    inbox=client.get('/api/v1/notifications').json()['data']['items'][0]['notification']
    assert inbox['payload']['alert_id']==alert['id'] and inbox['read_at'] is None
    assert client.get('/api/v1/notifications/'+inbox['id']).status_code==200
print("Isolated database, artifact copy and restored application reads verified")
if os.environ.get('QUANTAI_RESTORE_STARTED_AT'):
    from recovery_report import build
    manifest = json.loads((root.parent/'backup-manifest.json').read_text(encoding='utf-8'))
    report = build(manifest, restore_started_at=os.environ['QUANTAI_RESTORE_STARTED_AT'],
                   restore_seconds=float(os.environ['QUANTAI_RESTORE_SECONDS']),
                   validation_seconds=time.perf_counter()-validation_started,
                   table_count=len(names), row_count=row_count, artifact_count=len(files),
                   artifact_bytes=sum((root/path).stat().st_size for path in files))
    # Keep this outside the verified backup bundle so its inventory stays valid.
    destination = root.parent.with_name(root.parent.name+'-recovery.json')
    with destination.open('x', encoding='utf-8') as output:
        json.dump(report, output, sort_keys=True)
    print(json.dumps(report, sort_keys=True))

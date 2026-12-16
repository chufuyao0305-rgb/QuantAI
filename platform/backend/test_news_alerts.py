from decimal import Decimal as D
from uuid import uuid4
import pytest
from sqlalchemy import text
from test_identity import client,sign_in,engine
from test_paper import post,setup as paper_setup,read as account_read,advance,order
from test_tasks import isolated_dispatch,consumer,wait_for,expire
import news_alerts as n
import worker,tasks


def imported(c,version='synthetic-news-v1',key=None):
    response=post(c,'news-imports',dict(fixture_version=version),key)
    assert response.status_code in (200,202),response.text
    identifier=response.json()['data']['task_id'];worker.execute.run(identifier,1)
    result=c.get('/api/v1/tasks/'+identifier).json()['data']
    assert result['status']=='succeeded',result
    return identifier,result['result']


def rule(c,a,**fields):
    body=dict(name='Synthetic close rule',account_id=a['id'],kind='price_close',instrument='SYNTH_0',threshold='1')
    body.update(fields)
    response=post(c,'alert-rules',body)
    assert response.status_code==201,response.text
    return response.json()['data']


def evaluate(c,a,rules,execute=True,key=None):
    current=account_read(c,a)
    body=dict(account_id=a['id'],rule_version_ids=[r['versions'][0]['id'] for r in rules],expected_session=current['session'],expected_ledger_sha256=current['ledger_sha256'])
    response=post(c,'alert-evaluations',body,key)
    assert response.status_code in (200,202),response.text
    identifier=response.json()['data']['task_id']
    if execute: worker.execute.run(identifier,1)
    detail=c.get('/api/v1/alert-evaluations/'+identifier)
    assert detail.status_code==200,detail.text
    return identifier,detail.json()['data']


def alerts(c): return c.get('/api/v1/alerts').json()['data']['items']
def notifications(c): return c.get('/api/v1/notifications').json()['data']['items']


def test_news_dedup_provenance_cutoff_retention_labels_and_revision(client):
    sign_in(client);first,result=imported(client)
    assert result['added_items']==3 and result['added_sources']==4
    early=client.get('/api/v1/news',params={'as_of':'2024-01-02T15:00:00+08:00'}).json()['data']['items']
    assert len(early)==2
    alpha=next(i for i in early if i['annotation']['label']=='positive')
    beta=next(i for i in early if i['annotation']['label']=='negative')
    assert len(alpha['sources'])==1 and alpha['sources'][0]['source_id']=='publisher-a'
    assert beta['content']['body'] is None and beta['content']['rights']=='summary_link_only'
    assert alpha['annotation']['matched_terms']==['approved','expansion'] and alpha['annotation']['external_calls']==0
    late=client.get('/api/v1/news/'+alpha['id'],params={'as_of':'2024-01-03T15:00:00+08:00'}).json()['data']
    assert len(late['sources'])==2
    assert late['sources'][0]['published_at']!=late['sources'][0]['available_at']!=late['sources'][0]['retrieved_at']
    assert client.get('/api/v1/news/'+alpha['id']+'/export',params={'as_of':'2024-01-02T15:00:00+08:00'}).json()==alpha
    assert imported(client)[1]['added_items']==0
    updated=imported(client,'synthetic-news-v2')[1]
    assert updated['added_items']==1 and updated['added_sources']==1
    visible=client.get('/api/v1/news',params={'as_of':'2024-01-03T15:00:00+08:00'}).json()['data']['items']
    mixed=next(i for i in visible if i['annotation']['label']=='mixed')
    assert mixed['id']!=alpha['id'] and mixed['sources'][0]['canonical_uri']==alpha['sources'][0]['canonical_uri']
    assert client.get('/api/v1/news/'+mixed['id'],params={'as_of':'2024-01-02T15:00:00+08:00'}).status_code==404
    assert client.get('/api/v1/news?as_of=2024-01-02T15:00:00').status_code==422
    assert post(client,'news-imports',dict(url='https://example.com')).status_code==422


def test_news_import_keys_pagination_and_cancel(client):
    sign_in(client);key=str(uuid4());identifier,_=imported(client,key=key)
    assert post(client,'news-imports',dict(fixture_version='synthetic-news-v1'),key).json()['data']['task_id']==identifier
    assert post(client,'news-imports',dict(fixture_version='synthetic-news-v2'),key).status_code==409
    first=client.get('/api/v1/news?limit=2').json()['data'];second=client.get('/api/v1/news?limit=2&before='+first['next_cursor']).json()['data']
    assert len(first['items'])==2 and len(second['items'])==1
    pending=post(client,'news-imports',dict(fixture_version='synthetic-news-v2')).json()['data']['task_id']
    post(client,'tasks/'+pending+'/cancel',dict(reason='user_request'));worker.execute.run(pending,1)
    assert len(client.get('/api/v1/news').json()['data']['items'])==3


def test_public_news_import_keeps_summary_link_and_availability(client,monkeypatch):
    import public_news
    calls=[]
    def fetch(source,code,limit):
        calls.append((source,code,limit))
        if source=='cls': raise public_news.Rejected('NEWS_NETWORK_FAILED')
        return [dict(source_id='cninfo',external_id='1',title='关于股份回购获批的公告',summary=None,url='https://www.cninfo.com.cn/a',
                     published_at='2024-01-02T00:00:00+08:00',instruments=['CN:SH:600519']),
                dict(source_id='cninfo',external_id='2',title='风险提示公告',summary='减持',url='https://www.cninfo.com.cn/b',
                     published_at='2024-01-03T00:00:00+08:00',instruments=['CN:SH:600519'])]
    monkeypatch.setattr(public_news,'fetch',fetch)
    sign_in(client)
    assert post(client,'news-imports',dict(source='cninfo')).status_code==422
    assert post(client,'news-imports',dict(source='cls',code='600519.SH')).status_code==422
    response=post(client,'news-imports',dict(source='cninfo',code='600519.SH',limit=5))
    identifier=response.json()['data']['task_id'];worker.execute.run(identifier,1)
    result=client.get('/api/v1/tasks/'+identifier).json()['data']
    assert result['status']=='succeeded',result
    assert result['result']['kind']=='public_news_import' and result['result']['added_items']==2 and result['result']['external_calls']==1
    assert calls==[('cninfo','600519.SH',5)]
    early=client.get('/api/v1/news',params={'as_of':'2024-01-02T23:59:59+08:00','instrument':'CN:SH:600519'}).json()['data']
    assert early['synthetic'] is False and len(early['items'])==1
    item=early['items'][0]
    assert item['content']['body'] is None and item['content']['rights']=='summary_link_only'
    assert item['annotation']['algorithm']==n.CN_ALGORITHM and item['annotation']['label']=='positive'
    assert item['sources'][0]['canonical_uri']=='https://www.cninfo.com.cn/a' and 'personal_only' in item['sources'][0]['restrictions']
    assert len(client.get('/api/v1/news',params={'as_of':'2024-01-04T00:00:00+08:00'}).json()['data']['items'])==2
    assert client.get('/api/v1/news',params={'instrument':'CN:XX:600519'}).status_code==422
    again=post(client,'news-imports',dict(source='cninfo',code='600519.SH',limit=5)).json()['data']['task_id']
    worker.execute.run(again,1)
    assert client.get('/api/v1/tasks/'+again).json()['data']['result']['added_items']==0
    failed=post(client,'news-imports',dict(source='cls')).json()['data']['task_id'];worker.execute.run(failed,1)
    task=client.get('/api/v1/tasks/'+failed).json()['data']
    assert task['status']=='failed' and task['error_code']=='NEWS_NETWORK_FAILED'


def test_numeric_rule_observations_and_independent_delivery(client):
    _,a=paper_setup(client)
    r1=rule(client,a);r2=rule(client,a,name='Cash',kind='cash_available',instrument=None,threshold='100000')
    r3=rule(client,a,name='Weight',kind='position_weight',threshold='0',comparator='lte')
    identifier,e=evaluate(client,a,[r1,r2,r3])
    assert e['status']=='succeeded' and len(e['result']['outcomes'])==3
    values={o['observation']['kind']:D(o['observation']['value']) for o in e['result']['outcomes']}
    assert values==dict(price_close=D(str(a['bars'][0]['close'])),cash_available=D('100000'),position_weight=D('0'))
    assert len(alerts(client))==3 and not notifications(client)
    for entry in alerts(client): worker.execute.run(entry['alert']['delivery']['task_id'],1)
    inbox=notifications(client);assert len(inbox)==3
    first=inbox[0]['notification'];assert first['read_at'] is None
    read=post(client,'notifications/'+first['id']+'/read',{}).json()['data']
    assert read['read_at'] and post(client,'notifications/'+first['id']+'/read',{}).json()['data']['read_at']==read['read_at']
    alert_id=first['payload']['alert_id']
    assert client.get('/api/v1/alerts/'+alert_id).json()['data']['acknowledged_at'] is None
    ack=post(client,'alerts/'+alert_id+'/acknowledge',{}).json()['data']
    assert post(client,'alerts/'+alert_id+'/acknowledge',{}).json()['data']['acknowledged_at']==ack['acknowledged_at']
    assert len(client.get('/api/v1/notifications?unread=true').json()['data']['items'])==2
    assert client.get('/api/v1/alert-evaluations/'+identifier+'/export').json()==client.get('/api/v1/alert-evaluations/'+identifier).json()['data']
    assert account_read(client,a)['total_orders']==0


def test_repeated_observation_dedup_versions_and_muting_at_publish(client):
    _,a=paper_setup(client);r=rule(client,a)
    first,e=evaluate(client,a,[r]);assert e['result']['outcomes'][0]['decision']=='triggered'
    assert evaluate(client,a,[r])[1]['result']['outcomes'][0]['decision']=='duplicate'
    pending,_=evaluate(client,a,[r],False)
    control=client.put('/api/v1/alert-rules/'+r['id']+'/control',json=dict(enabled=True,mute_minutes=60,expected_revision=1))
    assert control.status_code==200
    worker.execute.run(pending,1)
    assert client.get('/api/v1/alert-evaluations/'+pending).json()['data']['result']['outcomes'][0]['decision']=='muted'
    assert client.put('/api/v1/alert-rules/'+r['id']+'/control',json=dict(enabled=True,mute_minutes=0,expected_revision=1)).status_code==409
    client.put('/api/v1/alert-rules/'+r['id']+'/control',json=dict(enabled=False,mute_minutes=0,expected_revision=2))
    assert evaluate(client,a,[r])[1]['result']['outcomes'][0]['decision']=='disabled'
    v=post(client,'alert-rules/'+r['id']+'/versions',dict(parent_version_id=r['versions'][0]['id'],kind='price_close',instrument='SYNTH_0',threshold='2')).json()['data']
    assert v['ordinal']==2 and client.get('/api/v1/alert-evaluations/'+first).json()['data']['result']==e['result']
    assert len(alerts(client))==1


def test_news_count_is_canonical_and_historical_not_syndication(client):
    _,a=paper_setup(client);imported(client,'synthetic-news-v2')
    r=rule(client,a,kind='news_label',label='positive',lookback_days=3,threshold='1')
    identifier,e=evaluate(client,a,[r]);ob=e['result']['outcomes'][0]['observation']
    assert ob['value']=='1' and len(ob['source']['items'])==1
    imported(client)
    assert evaluate(client,a,[r])[1]['result']['outcomes'][0]['decision']=='duplicate'
    assert client.get('/api/v1/alert-evaluations/'+identifier).json()['data']['result']==e['result']
    advance(client,a)
    assert evaluate(client,a,[r])[1]['result']['outcomes'][0]['observation']['value']=='1'


def test_failed_inbox_retries_only_delivery_and_preserves_success(client,monkeypatch):
    _,a=paper_setup(client);r=rule(client,a);identifier,e=evaluate(client,a,[r]);entry=alerts(client)[0]['alert'];delivery=entry['delivery']
    actual=n.write_inbox
    def fail(*args): actual(*args);raise ValueError('NOTIFICATION_INJECTED_FAILURE')
    with monkeypatch.context() as patch:
        patch.setattr(n,'write_inbox',fail);worker.execute.run(delivery['task_id'],1)
    assert not notifications(client)
    assert client.get('/api/v1/tasks/'+identifier).json()['data']['status']=='succeeded'
    assert client.get('/api/v1/alerts/'+entry['id']).json()['data']['delivery']['can_retry'] is True
    key=str(uuid4());request=dict(expected_generation=1)
    retry=post(client,'notification-deliveries/'+delivery['id']+'/retry',request,key)
    assert retry.status_code==202,retry.text
    task=retry.json()['data']['task_id']
    assert post(client,'notification-deliveries/'+delivery['id']+'/retry',request,key).json()['data']['task_id']==task
    assert post(client,'notification-deliveries/'+delivery['id']+'/retry',request).status_code==409
    worker.execute.run(task,1);worker.execute.run(task,1);worker.execute.run(delivery['task_id'],1)
    assert len(notifications(client))==1 and len(alerts(client))==1
    assert account_read(client,a)['total_orders']==0


def test_delivery_generation_limit_and_cancel_eval(client,monkeypatch):
    _,a=paper_setup(client);r=rule(client,a)
    identifier,_=evaluate(client,a,[r],False)
    post(client,'tasks/'+identifier+'/cancel',dict(reason='user_request'));worker.execute.run(identifier,1)
    assert not alerts(client)
    evaluate(client,a,[r]);alert=alerts(client)[0]['alert'];delivery=alert['delivery']
    with monkeypatch.context() as patch:
        patch.setattr(n,'write_inbox',lambda *_:(_ for _ in ()).throw(ValueError('NOTIFICATION_FAIL')))
        for generation in (1,2,3):
            worker.execute.run(delivery['task_id'],1)
            current=client.get('/api/v1/alerts/'+alert['id']).json()['data']['delivery']
            if generation<3:
                delivery['task_id']=post(client,'notification-deliveries/'+delivery['id']+'/retry',dict(expected_generation=generation)).json()['data']['task_id']
            else: assert current['can_retry'] is False
    assert post(client,'notification-deliveries/'+delivery['id']+'/retry',dict(expected_generation=3)).status_code==422


def test_cancel_lease_and_stale_source_cannot_publish_alerts(client):
    _,a=paper_setup(client);r=rule(client,a);identifier,_=evaluate(client,a,[r],False)
    with engine.begin() as db: token=tasks.claim(db,identifier,1,'lost');expire(db,identifier);tasks.recover(db)
    with engine.begin() as db: assert not tasks.finish(db,identifier,1,token,publish=lambda:n.evaluate(db,identifier))
    assert not alerts(client)
    worker.execute.run(identifier,2);assert len(alerts(client))==1
    pending,_=evaluate(client,a,[r],False)
    order(client,a,limit_price='1')
    worker.execute.run(pending,1)
    assert client.get('/api/v1/tasks/'+pending).json()['data']['error_code']=='ALERT_STATE_STALE'
    assert len(alerts(client))==1


def test_price_dedup_ignores_unrelated_cash_reservation(client):
    _,a=paper_setup(client);r=rule(client,a);evaluate(client,a,[r])
    order(client,a,limit_price='1')
    assert evaluate(client,a,[r])[1]['result']['outcomes'][0]['decision']=='duplicate'
    assert len(alerts(client))==1


@pytest.mark.parametrize('part',['news','source','version','alert','inbox','result_empty','result_null','result_missing'])
def test_integrity_checks_refuse_tampering(client,part):
    _,a=paper_setup(client);imported(client)
    r=rule(client,a,kind='news_label',label='positive',lookback_days=3,threshold='1')
    identifier,_=evaluate(client,a,[r]);entry=alerts(client)[0]['alert'];worker.execute.run(entry['delivery']['task_id'],1)
    inbox=notifications(client)[0]['id']
    with engine.begin() as db:
        if part=='news': db.execute(text("UPDATE news_items SET content=content-'title' WHERE workspace_id=:s"),dict(s=a.get('workspace_id') or db.scalar(text('SELECT workspace_id FROM paper_accounts WHERE id=:id'),dict(id=a['id']))))
        if part=='source': db.execute(text("UPDATE news_sources SET payload=payload-'available_at' WHERE item_id IN (SELECT id FROM news_items WHERE owner_id=(SELECT owner_id FROM paper_accounts WHERE id=:id))"),dict(id=a['id']))
        if part=='version': db.execute(text("UPDATE alert_rule_versions SET config=config-'threshold' WHERE rule_id=:id"),dict(id=r['id']))
        if part=='alert': db.execute(text("UPDATE alerts SET payload=payload-'observation' WHERE id=:id"),dict(id=entry['id']))
        if part=='inbox': db.execute(text("UPDATE notifications SET payload=payload-'value' WHERE id=:id"),dict(id=inbox))
        if part=='result_empty': db.execute(text("UPDATE task_results SET payload='{}'::jsonb WHERE task_id=:id"),dict(id=identifier))
        if part=='result_null': db.execute(text("UPDATE task_results SET payload='null'::jsonb WHERE task_id=:id"),dict(id=identifier))
        if part=='result_missing': db.execute(text('DELETE FROM task_results WHERE task_id=:id'),dict(id=identifier))
    assert client.get('/api/v1/notifications/'+inbox).status_code==409
    if part!='inbox': assert client.get('/api/v1/alerts/'+entry['id']).status_code==409


def test_private_permissions_and_mixed_account_rejection(client):
    space,a=paper_setup(client);r=rule(client,a);evaluate(client,a,[r]);entry=alerts(client)[0]['alert']
    with engine.begin() as db: db.execute(text("UPDATE memberships SET role='viewer' WHERE workspace_id=:id"),dict(id=space))
    assert client.get('/api/v1/news').status_code==403
    assert client.get('/api/v1/alerts/'+entry['id']).status_code==403
    sign_in(client)
    assert client.get('/api/v1/alerts/'+entry['id']).status_code==404
    assert client.get('/api/v1/alert-rules/'+r['id']).status_code==404
    user=client.get('/api/v1/auth/me').json()['data']['user']['id']
    with engine.begin() as db: db.execute(text("INSERT INTO memberships(workspace_id,user_id,role) VALUES (:s,:u,'researcher')"),dict(s=space,u=user))
    client.post('/api/v1/auth/workspace',json=dict(workspace_id=space))
    assert client.get('/api/v1/alerts/'+entry['id']).status_code==404


def test_real_broker_news_eval_delivery_and_duplicate_messages(client,isolated_dispatch):
    _,a=paper_setup(client);r=rule(client,a)
    identifier,_=evaluate(client,a,[r],False)
    def offline(*_): raise ConnectionError('offline')
    assert not worker.dispatch(offline)
    with engine.begin() as db: db.execute(text('UPDATE outbox SET due_at=now() WHERE task_id=:id'),dict(id=identifier))
    process=consumer()
    try:
        assert worker.dispatch();wait_for(identifier,'succeeded')
        delivery=alerts(client)[0]['alert']['delivery']['task_id']
        assert worker.dispatch();wait_for(delivery,'succeeded')
    finally: process.terminate();process.wait(timeout=15)
    worker.execute.run(identifier,1);worker.execute.run(delivery,1)
    assert len(notifications(client))==1


def test_populated_migration_preserves_history(client):
    import subprocess,sys
    sign_in(client);imported(client)
    result=subprocess.run([sys.executable,'-m','alembic','downgrade','030_portfolio_rebalance'],capture_output=True,text=True,timeout=30)
    assert result.returncode!=0 and 'preserve history' in result.stderr
    assert len(client.get('/api/v1/news').json()['data']['items'])==3


def test_parallel_evaluations_emit_one_alert_and_one_delivery(client):
    from concurrent.futures import ThreadPoolExecutor
    _,a=paper_setup(client);r=rule(client,a)
    ids=[evaluate(client,a,[r],False)[0] for _ in range(2)]
    with ThreadPoolExecutor(2) as pool: list(pool.map(lambda task:worker.execute.run(task,1),ids))
    assert len(alerts(client))==1
    decisions=[client.get('/api/v1/alert-evaluations/'+i).json()['data']['result']['outcomes'][0]['decision'] for i in ids]
    assert sorted(decisions)==['duplicate','triggered']
    with engine.connect() as db:
        assert db.scalar(text('SELECT count(*) FROM notification_deliveries WHERE alert_id=:id'),dict(id=alerts(client)[0]['id']))==1


def test_delivery_late_lease_rolls_back_inbox_without_upstream_change(client,monkeypatch):
    _,a=paper_setup(client);r=rule(client,a);upstream,_=evaluate(client,a,[r]);entry=alerts(client)[0]['alert'];task=entry['delivery']['task_id']
    actual=n.deliver
    def late(db,identifier):
        result=actual(db,identifier);expire(db,identifier);return result
    with monkeypatch.context() as patch:
        patch.setattr(n,'deliver',late);worker.execute.run(task,1)
    assert not notifications(client) and client.get('/api/v1/tasks/'+upstream).json()['data']['status']=='succeeded'
    retry=post(client,'notification-deliveries/'+entry['delivery']['id']+'/retry',dict(expected_generation=1)).json()['data']['task_id']
    worker.execute.run(retry,1);assert len(notifications(client))==1


def test_actual_delivery_worker_crash_recovers_single_inbox_record(client,isolated_dispatch):
    import time
    _,a=paper_setup(client);r=rule(client,a);upstream,_=evaluate(client,a,[r]);entry=alerts(client)[0]['alert'];delivery=entry['delivery']
    with engine.begin() as db: db.execute(text("UPDATE outbox SET due_at=now()+interval '1 hour' WHERE task_id=:id"),dict(id=upstream))
    gate=engine.connect();gate.execute(text('SELECT pg_advisory_lock(992043)'));gate.commit()
    with engine.begin() as db:
        db.execute(text('CREATE FUNCTION inbox_test_gate() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN PERFORM pg_advisory_xact_lock(992043); RETURN NEW; END $$'))
        db.execute(text("CREATE TRIGGER inbox_test_crash BEFORE INSERT ON notifications FOR EACH ROW WHEN (NEW.delivery_id='"+delivery['id']+"'::uuid) EXECUTE FUNCTION inbox_test_gate()"))
    process=consumer()
    try:
        assert worker.dispatch();wait_for(delivery['task_id'],'running')
        for _ in range(240):
            with engine.connect() as db: blocked=db.scalar(text("SELECT EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' AND objid=992043 AND NOT granted)"))
            if blocked: break
            time.sleep(.125)
        assert blocked
    finally:
        process.kill();process.wait(timeout=15)
        gate.execute(text('SELECT pg_advisory_unlock(992043)'));gate.commit();gate.close()
        with engine.begin() as db:
            db.execute(text('DROP TRIGGER inbox_test_crash ON notifications'));db.execute(text('DROP FUNCTION inbox_test_gate()'))
    assert not notifications(client)
    with engine.begin() as db: expire(db,delivery['task_id']);tasks.recover(db)
    worker.execute.run(delivery['task_id'],2);worker.execute.run(delivery['task_id'],2)
    assert len(notifications(client))==1 and len(alerts(client))==1


def test_rule_version_keys_validation_and_evaluation_binding(client):
    _,a=paper_setup(client);r=rule(client,a);path='alert-rules/'+r['id']+'/versions';key=str(uuid4())
    body=dict(parent_version_id=r['versions'][0]['id'],kind='cash_available',threshold='1')
    response=post(client,path,body,key);assert response.status_code==201
    assert post(client,path,body,key).json()['data']==response.json()['data']
    assert post(client,path,dict(body,threshold='2'),key).status_code==409
    assert post(client,path,body).status_code==409
    for invalid in (dict(kind='position_weight',instrument='SYNTH_0',threshold='2'),dict(kind='news_label',instrument='SYNTH_0',threshold='1.5',label='positive',lookback_days=3),dict(kind='price_close',instrument='SYNTH_0',threshold='1',channel='email')):
        assert post(client,'alert-rules',dict(name='Invalid',account_id=a['id'],**invalid)).status_code==422
    key=str(uuid4());task,_=evaluate(client,a,[r],False,key)
    assert evaluate(client,a,[r],False,key)[0]==task
    wrong=dict(account_id=a['id'],rule_version_ids=[response.json()['data']['id']],expected_session=0,expected_ledger_sha256=a['ledger_sha256'])
    assert post(client,'alert-evaluations',wrong,key).status_code==409
    assert post(client,'alert-evaluations',dict(wrong,prices={})).status_code==422


def test_nontrigger_and_cash_weight_independent_math(client):
    _,a=paper_setup(client);order(client,a);current,_=advance(client,a)
    r=rule(client,a,kind='position_weight',threshold='1',comparator='gte')
    _,evaluation=evaluate(client,a,[r]);o=evaluation['result']['outcomes'][0]['observation']
    assert D(o['value'])==D(current['positions'][0]['market_value'])/D(current['equity'])
    assert o['matched'] is False and not alerts(client)


def test_notification_pagination_unread_and_same_workspace_owner_isolation(client):
    space,a=paper_setup(client);imported(client)
    rules=[rule(client,a,name='Paging '+str(i),instrument='SYNTH_'+str(i)) for i in range(3)]
    first_eval=None
    for day in range(7):
        identifier,result=evaluate(client,a,rules)
        first_eval=first_eval or identifier
        for outcome in result['result']['outcomes']:
            entry=client.get('/api/v1/alerts/'+outcome['alert_id']).json()['data']
            worker.execute.run(entry['delivery']['task_id'],1)
        if day<6: advance(client,a)
    first=client.get('/api/v1/notifications?limit=20').json()['data']
    second=client.get('/api/v1/notifications?limit=20&before='+first['next_cursor']).json()['data']
    assert len(first['items'])==20 and len(second['items'])==1
    assert {i['id'] for i in first['items']}.isdisjoint(i['id'] for i in second['items'])
    notice=second['items'][0]['notification'];post(client,'notifications/'+notice['id']+'/read',{})
    delivery=client.get('/api/v1/alerts/'+notice['payload']['alert_id']).json()['data']['delivery']['id']
    assert len(client.get('/api/v1/notifications?unread=true').json()['data']['items'])==20
    news_id=client.get('/api/v1/news').json()['data']['items'][0]['id']
    sign_in(client)
    user=client.get('/api/v1/auth/me').json()['data']['user']['id']
    with engine.begin() as db: db.execute(text("INSERT INTO memberships(workspace_id,user_id,role) VALUES (:s,:u,'researcher')"),dict(s=space,u=user))
    client.post('/api/v1/auth/workspace',json=dict(workspace_id=space))
    for path in ('notifications/'+notice['id'],'alerts/'+notice['payload']['alert_id'],'alert-evaluations/'+first_eval,'news/'+news_id):
        assert client.get('/api/v1/'+path).status_code==404
    assert client.get('/api/v1/notifications').json()['data']['items']==[]
    invisible=post(client,'notification-deliveries/'+delivery+'/retry',dict(expected_generation=1))
    missing=post(client,'notification-deliveries/'+str(uuid4())+'/retry',dict(expected_generation=1))
    assert invisible.status_code==missing.status_code==404 and invisible.json()['error']['code']==missing.json()['error']['code']
    own=post(client,'paper-accounts',dict(name='Other member account',rule_id=a['rule']['id'])).json()['data']
    body=dict(account_id=own['id'],expected_session=0,expected_ledger_sha256=own['ledger_sha256'])
    invisible=post(client,'alert-evaluations',dict(body,rule_version_ids=[rules[0]['versions'][0]['id']]))
    missing=post(client,'alert-evaluations',dict(body,rule_version_ids=[str(uuid4())]))
    assert invisible.status_code==missing.status_code==404 and invisible.json()['error']['code']==missing.json()['error']['code']

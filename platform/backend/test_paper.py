"""Synthetic paper accounting acceptance; no live prices or broker."""
from decimal import Decimal as D
from uuid import uuid4
import pytest
from sqlalchemy import text
from test_identity import client,sign_in,engine
from test_tasks import isolated_dispatch,consumer,wait_for,expire
import paper,tasks,worker


def post(c,path,body,key=None):
    return c.post('/api/v1/'+path,json=body,headers={'Idempotency-Key':key or str(uuid4())})


def setup(c,cash='100000'):
    space,_=sign_in(c)
    rule=post(c,'paper-rules',dict(name='Synthetic rules')).json()['data']
    response=post(c,'paper-accounts',dict(name='Virtual test',rule_id=rule['id'],initial_cash=cash))
    assert response.status_code==201,response.text
    return space,response.json()['data']


def read(c,a):
    response=c.get('/api/v1/paper-accounts/'+a['id'])
    assert response.status_code==200,response.text
    return response.json()['data']


def order(c,a,**overrides):
    body=dict(instrument='SYNTH_0',side='buy',quantity=100,limit_price='20',tif='GTC');body.update(overrides)
    return post(c,'paper-accounts/'+a['id']+'/orders',body)


def advance(c,a):
    current=read(c,a)
    response=post(c,'paper-accounts/'+a['id']+'/steps',dict(expected_session=current['session']))
    assert response.status_code==202,response.text
    identifier=response.json()['data']['task_id'];worker.execute.run(identifier,1)
    detail=c.get('/api/v1/tasks/'+identifier).json()['data']
    assert detail['status']=='succeeded',detail
    return read(c,a),detail


def test_real_transaction_cash_fee_t1_fifo_and_export(client):
    _,a=setup(client)
    assert a['cash']=='100000.000000' and a['session']==0 and all(b['date']==a['as_of'] for b in a['bars'])
    response=order(client,a);assert response.status_code==201,response.text
    admitted=response.json()['data']['account']
    assert D(admitted['reserved_cash'])==D('2005') and D(admitted['available_cash'])==D('97995')
    assert admitted['orders'][0]['filled']==0
    current,task=advance(client,a);f=task['result']['fills'][0]
    assert f['session']==1 and f['date']>a['as_of'] and f['quantity']==100
    price=D(f['price']);fee=max(D('5'),price*100*D('.0003'))
    assert D(f['fee'])==fee and D(current['cash'])==D('100000')-price*100-fee
    assert current['positions'][0]['quantity']==100 and current['positions'][0]['sellable']==0
    assert order(client,a,side='sell',limit_price='1').status_code==422
    current,_=advance(client,a)
    assert current['positions'][0]['sellable']==100
    assert order(client,a,side='sell',limit_price='1').status_code==201
    assert order(client,a,side='sell',limit_price='1').status_code==422
    current,sale=advance(client,a)
    sf=sale['result']['fills'][0]
    assert D(current['cash'])==D('100000')-price*100-fee+D(sf['price'])*100-D(sf['fee'])
    assert current['positions'][0]['quantity']==0
    export=client.get('/api/v1/paper-accounts/'+a['id']+'/export')
    assert export.status_code==200 and export.headers['cache-control']=='no-store'
    assert len(export.json()['fills'])==2
    assert all(b['date']<=current['as_of'] for b in export.json()['visible_history'])
    for fill in export.json()['fills']:
        payload=fill['payload']
        bar=next(b for b in export.json()['visible_history'] if b['instrument_id']==payload['instrument'] and b['date']==payload['date'])
        assert paper.digest(bar)==payload['bar_sha256']
    assert sum(D(e['payload']['cash_delta']) for e in export.json()['ledger'])==D(current['cash'])


def test_partial_shared_volume_cancel_and_day_expiry(client):
    _,a=setup(client)
    first=order(client,a,quantity=1000).json()['data']['order_id']
    second=order(client,a,quantity=1000,tif='DAY').json()['data']['order_id']
    current,result=advance(client,a)
    fills=result['result']['fills'];qty=sum(f['quantity'] for f in fills)
    bar=next(b for b in current['bars'] if b['instrument_id']=='SYNTH_0')
    assert qty==int(D(bar['volume'])*D('.1')//100)*100 and 0<qty<1000
    assert fills[0]['order_id']==first
    by_id={o['id']:o for o in current['orders']}
    assert by_id[first]['status']=='partial' and by_id[second]['status']=='expired'
    url='paper-accounts/'+a['id']+'/orders/'+first+'/cancel'
    assert post(client,url,{}).status_code==200
    assert post(client,url,{}).status_code==200
    current=read(client,a)
    assert current['reserved_cash']=='0.000000' and current['positions'][0]['quantity']==qty
    assert post(client,'paper-accounts/'+a['id']+'/orders/'+second+'/cancel',{}).status_code==409


def test_limits_idempotency_and_cash_conservation(client):
    _,a=setup(client,cash='1000');base='paper-accounts/'+a['id']
    assert order(client,a).status_code==422
    request=dict(instrument='SYNTH_0',side='buy',quantity=100,limit_price='1',tif='DAY');key=str(uuid4())
    first=post(client,base+'/orders',request,key)
    assert first.status_code==201
    assert post(client,base+'/orders',request,key).json()['data']['order_id']==first.json()['data']['order_id']
    assert post(client,base+'/orders',dict(request,quantity=200),key).status_code==409
    for bad in (dict(quantity=101),dict(quantity=True),dict(limit_price='NaN'),dict(side='short'),dict(price='1')):
        assert post(client,base+'/orders',dict(request,**bad)).status_code==422
    current,_=advance(client,a)
    assert current['orders'][0]['status']=='expired' and current['cash']=='1000.000000' and current['reserved_cash']=='0.000000'


def test_step_binding_cancel_and_no_future_input(client):
    _,a=setup(client);base='paper-accounts/'+a['id'];key=str(uuid4())
    step=post(client,base+'/steps',dict(expected_session=0),key).json()['data']['task_id']
    assert post(client,base+'/steps',dict(expected_session=0),key).status_code==200
    assert post(client,base+'/steps',dict(expected_session=1),key).status_code==409
    assert post(client,base+'/steps',dict(expected_session=0)).status_code==409
    assert order(client,a).status_code==409
    assert post(client,'tasks/'+step+'/cancel',dict(reason='user_request')).status_code==200
    worker.execute.run(step,1)
    assert read(client,a)['session']==0
    assert post(client,base+'/steps',dict(expected_session=1)).status_code==409
    for extra in (dict(price=1),dict(as_of='2099-01-01'),dict(bars=[])):
        assert post(client,base+'/steps',dict(expected_session=0,**extra)).status_code==422


def test_synthetic_halt_and_direction_flags(client):
    _,a=setup(client)
    advance(client,a) # session 1
    order(client,a,instrument='SYNTH_1',tif='DAY')
    current,result=advance(client,a)
    assert not result['result']['fills'] and current['orders'][0]['status']=='expired'
    assert next(b for b in current['bars'] if b['instrument_id']=='SYNTH_1')['suspended']
    order(client,a,instrument='SYNTH_2',tif='DAY')
    current,result=advance(client,a)
    assert not result['result']['fills'] and next(b for b in current['bars'] if b['instrument_id']=='SYNTH_2')['buy_blocked']


def test_mid_publish_failure_rolls_back_every_account_effect(client,monkeypatch):
    _,a=setup(client);order(client,a);before=read(client,a)
    identifier=post(client,'paper-accounts/'+a['id']+'/steps',dict(expected_session=0)).json()['data']['task_id']
    actual=paper.ledger
    def fail(db,account,kind,*args,**kw):
        actual(db,account,kind,*args,**kw)
        if kind=='session_close': raise ValueError('PAPER_INJECTED_FAILURE')
    with monkeypatch.context() as patch:
        patch.setattr(paper,'ledger',fail);worker.execute.run(identifier,1)
    after=read(client,a)
    for key in ('session','cash','reserved_cash','ledger_sha256','positions','orders'): assert after[key]==before[key]
    assert client.get('/api/v1/tasks/'+identifier).json()['data']['status']=='failed'
    advance(client,a)


def test_expired_fencing_and_duplicate_execution(client):
    _,a=setup(client);order(client,a)
    identifier=post(client,'paper-accounts/'+a['id']+'/steps',dict(expected_session=0)).json()['data']['task_id']
    with engine.begin() as db: token=tasks.claim(db,identifier,1,'lost');expire(db,identifier);tasks.recover(db)
    with engine.begin() as db: assert not tasks.finish(db,identifier,1,token,publish=lambda:paper.execute_step(db,identifier))
    assert read(client,a)['session']==0
    worker.execute.run(identifier,2);worker.execute.run(identifier,2)
    assert read(client,a)['session']==1
    with engine.connect() as db: assert db.scalar(text('SELECT count(*) FROM paper_fills WHERE account_id=:id'),dict(id=a['id']))==1


@pytest.mark.parametrize('part',['source','rule','lot','cash','order','fill'])
def test_integrity_refuses_reads_export_and_writes(client,part):
    _,a=setup(client);order(client,a);advance(client,a)
    with engine.begin() as db:
        if part=='source': db.execute(text("UPDATE paper_accounts SET snapshot=snapshot-'bars' WHERE id=:id"),dict(id=a['id']))
        if part=='rule': db.execute(text("UPDATE paper_rules SET config=config-'fee_rate' WHERE id=:id"),dict(id=a['rule']['id']))
        if part=='lot': db.execute(text('UPDATE paper_lots SET remaining=0 WHERE account_id=:id'),dict(id=a['id']))
        if part=='cash': db.execute(text('UPDATE paper_accounts SET cash=cash+1 WHERE id=:id'),dict(id=a['id']))
        if part=='order': db.execute(text("UPDATE paper_orders SET limit_price=1 WHERE account_id=:id"),dict(id=a['id']))
        if part=='fill': db.execute(text("UPDATE paper_fills SET payload=payload-'fee' WHERE account_id=:id"),dict(id=a['id']))
    base='/api/v1/paper-accounts/'+a['id']
    assert client.get(base).status_code==409
    assert client.get(base+'/export').status_code==409
    assert order(client,a).status_code==409
    assert client.get('/api/v1/paper-accounts').json()['data']['items'][0]['integrity_valid'] is False


def test_ledger_append_only_and_pagination(client):
    _,a=setup(client)
    for _ in range(3):
        identifier=order(client,a,limit_price='1').json()['data']['order_id']
        post(client,'paper-accounts/'+a['id']+'/orders/'+identifier+'/cancel',{})
    base='/api/v1/paper-accounts/'+a['id']+'/ledger'
    first=client.get(base+'?limit=3').json()['data'];second=client.get(base+'?limit=3&before='+str(first['next_cursor'])).json()['data']
    assert len(first['items'])==len(second['items'])==3
    assert min(e['payload']['seq'] for e in first['items'])>max(e['payload']['seq'] for e in second['items'])
    with pytest.raises(Exception):
        with engine.begin() as db: db.execute(text('UPDATE paper_ledger SET sha256=sha256 WHERE account_id=:id'),dict(id=a['id']))


def test_private_account_and_rule_permissions(client):
    space,a=setup(client)
    with engine.begin() as db: db.execute(text("UPDATE memberships SET role='researcher' WHERE workspace_id=:id"),dict(id=space))
    assert post(client,'paper-rules',dict(name='Denied')).status_code==403
    assert order(client,a).status_code==201
    with engine.begin() as db: db.execute(text("UPDATE memberships SET role='viewer' WHERE workspace_id=:id"),dict(id=space))
    assert client.get('/api/v1/paper-accounts/'+a['id']).status_code==403
    sign_in(client)
    assert client.get('/api/v1/paper-accounts/'+a['id']).status_code==404
    user=client.get('/api/v1/auth/me').json()['data']['user']['id']
    with engine.begin() as db: db.execute(text("INSERT INTO memberships(workspace_id,user_id,role) VALUES (:s,:u,'researcher')"),dict(s=space,u=user))
    client.post('/api/v1/auth/workspace',json=dict(workspace_id=space))
    assert client.get('/api/v1/paper-accounts/'+a['id']).status_code==404


def test_real_outbox_replay_and_duplicate_delivery(client,isolated_dispatch):
    _,a=setup(client);order(client,a)
    identifier=post(client,'paper-accounts/'+a['id']+'/steps',dict(expected_session=0)).json()['data']['task_id']
    def offline(*_): raise ConnectionError('offline')
    assert not worker.dispatch(offline)
    with engine.begin() as db: db.execute(text('UPDATE outbox SET due_at=now() WHERE task_id=:id'),dict(id=identifier))
    process=consumer()
    try: assert worker.dispatch();wait_for(identifier,'succeeded')
    finally: process.terminate();process.wait(timeout=15)
    worker.execute.run(identifier,1)
    assert read(client,a)['session']==1


def test_populated_downgrade_refuses_history_loss(client):
    import subprocess,sys
    _,a=setup(client)
    result=subprocess.run([sys.executable,'-m','alembic','downgrade','028_joint_screens'],capture_output=True,text=True,timeout=30)
    assert result.returncode!=0 and 'preserve history' in result.stderr
    assert read(client,a)['session']==0


def test_concurrent_account_lock_prevents_double_cash_reservation(client):
    from concurrent.futures import ThreadPoolExecutor
    space,a=setup(client,cash='1000');user=client.get('/api/v1/auth/me').json()['data']['user']['id']
    def reserve(_):
        try:
            with engine.begin() as db:
                paper.submit_order(db,space,user,a['id'],uuid4(),paper.Order(instrument='SYNTH_0',side='buy',quantity=100,limit_price='5'))
            return 'accepted'
        except ValueError as error: return str(error)
    with ThreadPoolExecutor(2) as pool: results=list(pool.map(reserve,range(2)))
    assert sorted(results)==['PAPER_INSUFFICIENT_CASH','accepted']
    current=read(client,a)
    assert current['reserved_cash']=='505.000000' and current['available_cash']=='495.000000'


def test_late_publish_lease_expiry_rolls_back_fills(client,monkeypatch):
    _,a=setup(client);order(client,a);before=read(client,a)
    identifier=post(client,'paper-accounts/'+a['id']+'/steps',dict(expected_session=0)).json()['data']['task_id']
    actual=paper.execute_step
    def late(db,task):
        result=actual(db,task)
        expire(db,task)
        return result
    with monkeypatch.context() as patch:
        patch.setattr(paper,'execute_step',late);worker.execute.run(identifier,1)
    current=read(client,a)
    assert current['session']==0 and current['ledger_sha256']==before['ledger_sha256']
    with engine.connect() as db: assert db.scalar(text('SELECT count(*) FROM paper_fills WHERE account_id=:id'),dict(id=a['id']))==0


def test_actual_worker_crash_mid_matching_recovers_without_half_commit(client,isolated_dispatch):
    import time
    _,a=setup(client);order(client,a);before=read(client,a)
    identifier=post(client,'paper-accounts/'+a['id']+'/steps',dict(expected_session=0)).json()['data']['task_id']
    gate=engine.connect();gate.execute(text('SELECT pg_advisory_lock(992041)'));gate.commit()
    with engine.begin() as db:
        db.execute(text("CREATE FUNCTION paper_test_crash_gate() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN PERFORM pg_advisory_xact_lock(992041); RETURN NEW; END $$"))
        db.execute(text("CREATE TRIGGER paper_test_crash BEFORE INSERT ON paper_ledger FOR EACH ROW WHEN (NEW.account_id='"+a['id']+"'::uuid AND NEW.payload->>'kind'='session_close') EXECUTE FUNCTION paper_test_crash_gate()"))
    process=consumer()
    try:
        assert worker.dispatch();wait_for(identifier,'running')
        for _ in range(240):
            with engine.connect() as db: blocked=db.scalar(text("SELECT EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' AND objid=992041 AND NOT granted)"))
            if blocked: break
            time.sleep(.125)
        assert blocked,'Worker did not reach transaction gate'
    finally:
        process.kill();process.wait(timeout=15)
        gate.execute(text('SELECT pg_advisory_unlock(992041)'));gate.commit();gate.close()
        with engine.begin() as db:
            db.execute(text('DROP TRIGGER paper_test_crash ON paper_ledger'));db.execute(text('DROP FUNCTION paper_test_crash_gate()'))
    assert read(client,a)['ledger_sha256']==before['ledger_sha256']
    with engine.begin() as db: expire(db,identifier);tasks.recover(db)
    worker.execute.run(identifier,2)
    assert read(client,a)['session']==1
    with engine.connect() as db: assert db.scalar(text('SELECT count(*) FROM paper_fills WHERE account_id=:id'),dict(id=a['id']))==1


def test_end_of_sample_expires_gtc_and_no_further_order(client):
    _,a=setup(client)
    order(client,a,limit_price='1')
    for _ in range(47): advance(client,a)
    current=read(client,a)
    assert current['session']==47 and current['orders'][0]['status']=='expired'
    assert current['reserved_cash']=='0.000000' and current['cash']==a['cash']
    assert order(client,a).status_code==422
    assert post(client,'paper-accounts/'+a['id']+'/steps',dict(expected_session=47)).status_code==422


def test_sell_direction_block_and_opening_price_improvement(client):
    _,a=setup(client)
    assert order(client,a,instrument='SYNTH_3',limit_price='30').status_code==201
    current,result=advance(client,a)
    f=result['result']['fills'][0]
    assert D(f['price'])==D(str(next(b for b in current['bars'] if b['instrument_id']=='SYNTH_3')['open'])) and D(f['price'])<30
    advance(client,a);advance(client,a)
    assert order(client,a,instrument='SYNTH_3',side='sell',limit_price='1',tif='DAY').status_code==201
    current,result=advance(client,a)
    assert not result['result']['fills'] and current['orders'][0]['status']=='expired'
    assert current['positions'][3]['quantity']==100 and current['positions'][3]['reserved']==0


def test_immutable_rule_versions_and_conservative_fractional_fee_rounding(client):
    _,a=setup(client)
    created=post(client,'paper-rules',dict(name='Fractional fee v2',fee_rate='0.000001',minimum_fee='0'))
    assert created.status_code==201
    second=post(client,'paper-accounts',dict(name='Fractional virtual account',rule_id=created.json()['data']['id'])).json()['data']
    assert read(client,a)['rule']==a['rule']
    response=order(client,second,quantity=1000,limit_price='20.0001')
    assert response.status_code==201
    assert response.json()['data']['account']['reserved_cash']=='20000.120010'
    current,result=advance(client,second)
    assert result['result']['fills'] and D(current['available_cash'])>=0


def test_order_history_is_bounded_and_account_keys_are_bound(client):
    _,a=setup(client)
    for _ in range(4):
        identifier=order(client,a,limit_price='1').json()['data']['order_id']
        post(client,'paper-accounts/'+a['id']+'/orders/'+identifier+'/cancel',{})
    path='/api/v1/paper-accounts/'+a['id']+'/orders'
    assert client.get(path+'?before=999999999999999999999999999').status_code==422
    assert client.get('/api/v1/paper-accounts/'+a['id']+'/ledger?before=999999999999999999999').status_code==422
    first=client.get(path+'?limit=2').json()['data']
    second=client.get(path+'?limit=2&before='+str(first['next_cursor'])).json()['data']
    assert len(first['items'])==len(second['items'])==2
    assert {o['id'] for o in first['items']}.isdisjoint(o['id'] for o in second['items'])
    body=dict(name='Idempotent virtual account',rule_id=a['rule']['id']);key=str(uuid4())
    first=post(client,'paper-accounts',body,key)
    assert first.status_code==201
    assert post(client,'paper-accounts',body,key).json()['data']['id']==first.json()['data']['id']
    assert post(client,'paper-accounts',dict(body,name='Different'),key).status_code==409


def test_fifo_lot_replay_detects_swapped_balances_with_same_total(client):
    _,a=setup(client)
    order(client,a);advance(client,a)
    order(client,a);current,_=advance(client,a)
    assert current['positions'][0]['quantity']==200 and current['positions'][0]['sellable']==100
    order(client,a,side='sell',limit_price='1');advance(client,a)
    with engine.begin() as db:
        lots=db.execute(text('SELECT * FROM paper_lots WHERE account_id=:id ORDER BY acquired_session,id'),dict(id=a['id'])).all()
        assert [lot.remaining for lot in lots]==[0,100]
        db.execute(text('UPDATE paper_lots SET remaining=100-remaining WHERE account_id=:id'),dict(id=a['id']))
    assert client.get('/api/v1/paper-accounts/'+a['id']).status_code==409


def test_pit_real_ashare_paper_account_limit_up_stamp_duty_and_portfolio_rebalance(client):
    from datetime import date
    import pit_data

    space, _ = sign_in(client)
    assert client.get('/api/v1/pit-lake/status').status_code == 200
    rule_id = post(client, 'paper-rules', dict(name='CN A-Share Rule', fee_rate='0.0003', minimum_fee='5', participation='0.2')).json()['data']['id']

    # Build and store a real-symbol PIT dataset with 2 A-share stocks:
    # - CN:SZ:000001: normal trading on 01-02..01-03, one-tick +10% limit-up at open on 01-04 (blocks buy), normal on 01-05
    # - CN:SH:600519: Sina hfq factor = 2.0 on 01-02..01-05 (verifies causal hfq pricing)
    bars = [
        dict(instrument='CN:SZ:000001', date='2024-01-02', open=10.0, high=10.2, low=9.8, close=10.0, volume_shares=50000, amount_cny=500000.0, available_at='2024-01-02T15:00:00+08:00'),
        dict(instrument='CN:SZ:000001', date='2024-01-03', open=10.0, high=10.3, low=9.9, close=10.0, volume_shares=50000, amount_cny=500000.0, available_at='2024-01-03T15:00:00+08:00'),
        dict(instrument='CN:SZ:000001', date='2024-01-04', open=11.0, high=11.0, low=11.0, close=11.0, volume_shares=50000, amount_cny=550000.0, available_at='2024-01-04T15:00:00+08:00'),
        dict(instrument='CN:SZ:000001', date='2024-01-05', open=10.8, high=11.1, low=10.7, close=11.0, volume_shares=50000, amount_cny=540000.0, available_at='2024-01-05T15:00:00+08:00'),
        dict(instrument='CN:SH:600519', date='2024-01-02', open=50.0, high=51.0, low=49.5, close=50.0, volume_shares=20000, amount_cny=1000000.0, available_at='2024-01-02T15:00:00+08:00'),
        dict(instrument='CN:SH:600519', date='2024-01-03', open=50.0, high=51.5, low=49.8, close=51.0, volume_shares=20000, amount_cny=1010000.0, available_at='2024-01-03T15:00:00+08:00'),
        dict(instrument='CN:SH:600519', date='2024-01-04', open=51.0, high=52.0, low=50.5, close=51.5, volume_shares=20000, amount_cny=1025000.0, available_at='2024-01-04T15:00:00+08:00'),
        dict(instrument='CN:SH:600519', date='2024-01-05', open=51.5, high=52.5, low=51.0, close=52.0, volume_shares=20000, amount_cny=1035000.0, available_at='2024-01-05T15:00:00+08:00'),
    ]
    factors = {
        'CN:SZ:000001': dict(hfq=[dict(date='2024-01-02', factor=1.0)], qfq=[]),
        'CN:SH:600519': dict(hfq=[dict(date='2024-01-02', factor=2.0)], qfq=[]),
    }
    prepared = pit_data.build(
        bars, [],
        [dict(instrument_id='CN:SZ:000001', listing_date=date(1991, 4, 3)),
         dict(instrument_id='CN:SH:600519', listing_date=date(2001, 8, 27))],
        date(2024, 1, 2), date(2024, 1, 5), factors, requests_used=2,
    )
    with engine.begin() as db:
        pit_id = pit_data.store(db, space, prepared)

    # Create PIT paper account
    res = post(client, 'paper-accounts', dict(name='Real A-Share Paper', rule_id=rule_id, initial_cash='200000', pit_dataset_id=pit_id))
    assert res.status_code == 201
    acct = res.json()['data']
    assert acct['synthetic'] is False and acct['pit_dataset_id'] == pit_id and acct['price_basis'] == 'raw'
    assert {p['instrument'] for p in acct['positions']} == {'CN:SH:600519', 'CN:SZ:000001'}
    # Synthetic symbol must be rejected on a PIT account
    assert order(client, acct, instrument='SYNTH_0', limit_price='10').status_code == 422

    # Portfolio rebalance on real A-share symbols
    p = post(client, 'portfolios', dict(name='Real A-Share Portfolio', account_id=acct['id'])).json()['data']
    assert post(client, f'portfolios/{p["id"]}/targets', dict(weights={'SYNTH_0': '0.2'})).status_code == 422
    t_res = post(client, f'portfolios/{p["id"]}/targets', dict(weights={'CN:SZ:000001': '0.1', 'CN:SH:600519': '0.2'}))
    assert t_res.status_code == 201
    target = t_res.json()['data']
    plan_res = post(client, f'portfolios/{p["id"]}/plans', dict(
        target_version_id=target['id'], expected_session=0, expected_ledger_sha256=acct['ledger_sha256'],
    ))
    assert plan_res.status_code == 201
    plan_data = plan_res.json()['data']
    assert plan_data['report']['synthetic'] is False and plan_data['can_confirm'] is True
    assert {o['instrument'] for o in plan_data['report']['orders']} == {'CN:SH:600519', 'CN:SZ:000001'}
    assert post(client, f'rebalance-plans/{plan_data["id"]}/confirm', dict(plan_sha256=plan_data['sha256'])).status_code == 201

    # Session 0 -> 1 (2024-01-03): both buys fill
    current, step1 = advance(client, acct)
    assert len(step1['result']['fills']) == 2
    assert step1['result']['synthetic'] is False
    # T+1 check: shares bought on session 1 are NOT sellable on session 1
    pos_001 = next(x for x in current['positions'] if x['instrument'] == 'CN:SZ:000001')
    assert pos_001['quantity'] == 2000 and pos_001['sellable'] == 0
    assert order(client, acct, instrument='CN:SZ:000001', side='sell', quantity=100, limit_price='9').status_code == 422

    # Submit buy on CN:SZ:000001 for session 2 (2024-01-04, +10% limit-up at open -> MUST be blocked!)
    assert order(client, acct, instrument='CN:SZ:000001', side='buy', quantity=100, limit_price='12', tif='DAY').status_code == 422
    assert order(client, acct, instrument='CN:SZ:000001', side='buy', quantity=100, limit_price='11', tif='DAY').status_code == 201
    current, step2 = advance(client, acct)
    bar_001 = next(b for b in current['bars'] if b['instrument_id'] == 'CN:SZ:000001')
    assert bar_001['buy_blocked'] is True and not step2['result']['fills']

    # Session 2 -> 3 (2024-01-05): T+1 now satisfied -> sell CN:SH:600519
    # Raw session-3 open is 51.5; sell-side 5 bps slippage stays above the 50 limit.
    assert order(client, acct, instrument='CN:SH:600519', side='sell', quantity=400, limit_price='50', tif='DAY').status_code == 201
    current, step3 = advance(client, acct)
    sell_fill = step3['result']['fills'][0]
    assert sell_fill['instrument'] == 'CN:SH:600519' and sell_fill['side'] == 'sell'
    assert D(sell_fill['price']) == D('51.474250')
    expected_notional = D(sell_fill['price']) * sell_fill['quantity']
    expected_fee = (max(D('5'), expected_notional * D('0.0003')) + expected_notional * D('0.0005')).quantize(D('.000001'))
    assert D(sell_fill['fee']) == expected_fee
    # Full cryptographic audit passes on read
    assert read(client, acct)['can_advance'] is False


def test_pit_paper_account_advances_past_48_sessions_to_end_of_data(client):
    from datetime import date, timedelta
    import pit_data

    space, _ = sign_in(client)
    rule = post(client, 'paper-rules', dict(name='Long PIT Rule')).json()['data']
    days, day = [], date(2024, 3, 4)
    while len(days) < 50:
        if day.weekday() < 5: days.append(day)
        day += timedelta(days=1)
    bars = [dict(instrument='CN:SH:600036', date=d.isoformat(), open=30.0, high=30.5, low=29.5, close=30.0, volume_shares=100000,
                 amount_cny=3000000.0, available_at=d.isoformat() + 'T15:00:00+08:00') for d in days]
    prepared = pit_data.build(bars, [], [dict(instrument_id='CN:SH:600036', listing_date=date(2002, 4, 9))], days[0], days[-1],
                              {'CN:SH:600036': dict(hfq=[dict(date=days[0].isoformat(), factor=1.0)], qfq=[])}, requests_used=1)
    with engine.begin() as db:
        pit_id = pit_data.store(db, space, prepared)
    acct = post(client, 'paper-accounts', dict(name='Long PIT Paper', rule_id=rule['id'], initial_cash='100000', pit_dataset_id=pit_id)).json()['data']
    for _ in range(49):
        current, _ = advance(client, acct)
    assert current['session'] == 49 and current['as_of'] == days[-1].isoformat() and current['can_advance'] is False
    response = post(client, 'paper-accounts/' + acct['id'] + '/steps', dict(expected_session=49))
    assert response.status_code == 422 and response.json()['error']['code'] == 'PAPER_END_OF_DATA'


def test_pit_paper_executes_raw_prices_and_applies_split_corporate_action(client):
    """New PIT books fill at unadjusted prices; a later 2-for-1 split doubles lots and keeps value continuous."""
    from datetime import date
    import pit_data

    space, _ = sign_in(client)
    rule = post(client, 'paper-rules', dict(name='CN Raw Rule', fee_rate='0.0003', minimum_fee='5', participation='0.25')).json()['data']

    bars = [
        dict(instrument='CN:SH:600036', date='2024-01-02', open=40.0, high=40.5, low=39.5, close=40.0, volume_shares=50000, amount_cny=2000000.0, available_at='2024-01-02T15:00:00+08:00'),
        dict(instrument='CN:SH:600036', date='2024-01-03', open=40.8, high=41.0, low=40.2, close=40.8, volume_shares=50000, amount_cny=2040000.0, available_at='2024-01-03T15:00:00+08:00'),
        dict(instrument='CN:SH:600036', date='2024-01-04', open=20.4, high=20.6, low=20.2, close=20.4, volume_shares=100000, amount_cny=2040000.0, available_at='2024-01-04T15:00:00+08:00'),
    ]
    factors = {
        'CN:SH:600036': dict(hfq=[dict(date='2024-01-04', factor=20.0), dict(date='2024-01-02', factor=10.0)], qfq=[]),
    }
    prepared = pit_data.build(
        bars, [], [dict(instrument_id='CN:SH:600036', listing_date=date(2002, 4, 9))],
        date(2024, 1, 2), date(2024, 1, 4), factors, requests_used=1,
    )
    with engine.begin() as db:
        pit_id = pit_data.store(db, space, prepared)

    res = post(client, 'paper-accounts', dict(name='Raw CA Paper', rule_id=rule['id'], initial_cash='20000', pit_dataset_id=pit_id))
    assert res.status_code == 201
    acct = res.json()['data']
    assert acct['price_basis'] == 'raw' and acct['mode'] == 'replay'
    bar0 = acct['bars'][0]
    assert bar0['close'] == 40.0
    assert order(client, acct, instrument='CN:SH:600036', side='buy', quantity=400, limit_price='42', tif='DAY').status_code == 201
    current, step1 = advance(client, acct)
    assert len(step1['result']['fills']) == 1
    fill_px = D(step1['result']['fills'][0]['price'])
    assert fill_px > D('40.8') and fill_px <= D('41.0')
    pos = next(p for p in current['positions'] if p['instrument'] == 'CN:SH:600036')
    assert pos['quantity'] == 400
    current, step2 = advance(client, acct)
    pos = next(p for p in current['positions'] if p['instrument'] == 'CN:SH:600036')
    assert pos['quantity'] == 800 and D(pos['market_value']) == D('16320.000000')
    assert client.get('/api/v1/paper-accounts/' + acct['id']).status_code == 200


def test_forward_account_starts_at_last_session_and_rejects_replay_signals(client):
    from datetime import date
    import pit_data

    space, _ = sign_in(client)
    rule = post(client, 'paper-rules', dict(name='Forward Rule', fee_rate='0.0003', minimum_fee='5')).json()['data']
    bars = [
        dict(instrument='CN:SZ:000001', date='2024-01-02', open=10.0, high=10.2, low=9.8, close=10.0, volume_shares=50000, amount_cny=500000.0, available_at='2024-01-02T15:00:00+08:00'),
        dict(instrument='CN:SZ:000001', date='2024-01-03', open=10.1, high=10.3, low=9.9, close=10.2, volume_shares=50000, amount_cny=510000.0, available_at='2024-01-03T15:00:00+08:00'),
        dict(instrument='CN:SZ:000001', date='2024-01-04', open=10.2, high=10.4, low=10.0, close=10.3, volume_shares=50000, amount_cny=515000.0, available_at='2024-01-04T15:00:00+08:00'),
    ]
    prepared = pit_data.build(
        bars, [], [dict(instrument_id='CN:SZ:000001', listing_date=date(1991, 4, 3))],
        date(2024, 1, 2), date(2024, 1, 4),
        {'CN:SZ:000001': dict(hfq=[dict(date='2024-01-02', factor=1.0)], qfq=[])}, requests_used=1,
    )
    with engine.begin() as db:
        pit_id = pit_data.store(db, space, prepared)
    replay = post(client, 'paper-accounts', dict(name='Replay PIT', rule_id=rule['id'], pit_dataset_id=pit_id, max_sessions=2)).json()['data']
    assert replay['session'] == 0 and replay['mode'] == 'replay'
    fwd = post(client, 'paper-accounts', dict(name='Forward PIT', rule_id=rule['id'], pit_dataset_id=pit_id, mode='forward', max_sessions=2)).json()['data']
    assert fwd['session'] == 1 and fwd['as_of'] == '2024-01-04' and fwd['mode'] == 'forward' and fwd['price_basis'] == 'raw'
    synced = client.post('/api/v1/paper-accounts/' + fwd['id'] + '/sync')
    assert synced.status_code == 200, synced.text
    perf = client.get('/api/v1/paper-accounts/' + fwd['id'] + '/performance')
    assert perf.status_code == 200 and 'drawdown' in perf.json()['data']['risk']
    with engine.begin() as db:
        user = client.get('/api/v1/auth/me').json()['data']['user']['id']
        acct = paper.read(db, space, user, replay['id'])
        try:
            paper.assert_live_signal_account(acct, acct['as_of'])
            raise AssertionError('replay book must be rejected')
        except ValueError as error:
            assert str(error) == 'PAPER_MODE_NOT_FORWARD'

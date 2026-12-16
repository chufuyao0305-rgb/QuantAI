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
    assert D(admitted['reserved_cash'])==D('2002') and D(admitted['available_cash'])==D('97998')
    assert admitted['orders'][0]['filled']==0
    current,task=advance(client,a);f=task['result']['fills'][0]
    assert f['session']==1 and f['date']>a['as_of'] and f['quantity']==100
    price=D(f['price']);fee=max(D('1'),price*100*D('.001'))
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
    assert current['reserved_cash']=='501.000000' and current['available_cash']=='499.000000'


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

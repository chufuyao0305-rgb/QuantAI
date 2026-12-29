from decimal import Decimal as D
from uuid import uuid4
import pytest
from sqlalchemy import text
from test_identity import client,sign_in,engine
from test_paper import post,advance,order,read as account_read
import paper,portfolios,worker
from test_joint_screens import real_training  # noqa: F401  (module-scoped pytest fixture)


def setup(c,minimum='1',cash='100000'):
    space,_=sign_in(c)
    rule=post(c,'paper-rules',dict(name='Portfolio rules',fee_rate='0.001',minimum_fee=minimum,participation='0.5')).json()['data']
    a=post(c,'paper-accounts',dict(name='Portfolio virtual account',rule_id=rule['id'],initial_cash=cash)).json()['data']
    p=post(c,'portfolios',dict(name='Research allocation',account_id=a['id']))
    assert p.status_code==201,p.text
    return space,a,p.json()['data']


def version(c,p,**kwargs):
    body=dict(weights={'SYNTH_0':'0.1','SYNTH_1':'0.1'});body.update(kwargs)
    response=post(c,'portfolios/'+p['id']+'/targets',body)
    assert response.status_code==201,response.text
    return response.json()['data']


def plan(c,p,a,v,key=None):
    a=account_read(c,a)
    response=post(c,'portfolios/'+p['id']+'/plans',dict(target_version_id=v['id'],expected_session=a['session'],expected_ledger_sha256=a['ledger_sha256']),key)
    assert response.status_code in (200,201),response.text
    return response.json()['data']


def confirm(c,r,key=None): return post(c,'rebalance-plans/'+r['id']+'/confirm',dict(plan_sha256=r['sha256']),key)


def test_plan_independent_math_no_side_effect_and_confirm_once(client):
    _,a,p=setup(client);v=version(client,p);before=account_read(client,a)
    r=plan(client,p,a,v);report=r['report']
    assert r['status']=='ready' and report['cash_weight']=='0.8'
    reserve=D(0);turnover=D(0)
    prices={b['instrument_id']:D(str(b['close'])) for b in before['bars']}
    for item in report['orders']:
        price=prices[item['instrument']];qty=int((D(before['equity'])*D('.1')/price)//100)*100
        assert item['quantity']==qty and D(item['limit_price'])==price
        reserve+=price*qty+D(qty//100)*max(D('1'),price*100*D('.001'))
        turnover+=price*qty
    assert D(report['buy_reserve'])==reserve and D(report['turnover_notional'])==turnover
    assert account_read(client,a)['ledger_sha256']==before['ledger_sha256']
    url='/api/v1/rebalance-plans/'+r['id']
    assert client.get(url+'/export').json()==client.get(url).json()['data']
    key=str(uuid4());response=confirm(client,r,key)
    assert response.status_code==201,response.text
    receipt=response.json()['data']
    assert confirm(client,r,key).json()['data']==receipt
    assert confirm(client,r).json()['data']==receipt
    after=account_read(client,a)
    assert after['session']==0 and after['cash']==before['cash'] and len(after['orders'])==2
    assert D(after['reserved_cash'])==reserve
    current,result=advance(client,a)
    assert result['result']['fills'] and current['session']==1
    assert confirm(client,r,key).json()['data']==receipt
    assert client.get(url).json()['data']['status']=='confirmed'
    v2=version(client,p,parent_version_id=v['id'],weights={'SYNTH_2':'0.2'})
    assert v2['ordinal']==2 and client.get(url).json()['data']['report']==report


def test_target_validation_parent_and_creation_keys(client):
    _,a,p=setup(client);key=str(uuid4());path='portfolios/'+p['id']+'/targets';body=dict(weights={'SYNTH_0':'0.5'})
    first=post(client,path,body,key);assert first.status_code==201
    assert post(client,path,body,key).json()['data']==first.json()['data']
    assert post(client,path,dict(weights={'SYNTH_1':'0.5'}),key).status_code==409
    assert post(client,path,body).status_code==409
    for bad in ({'SYNTH_0':'1.1'},{'SYNTH_0':'NaN'},{'SYNTH_0':'-0.1'},{'SYNTH_4':'0.2'},{'SYNTH_0':'.6','SYNTH_1':'.6'}):
        assert post(client,path,dict(weights=bad)).status_code==422
    assert post(client,path,dict(weights={'SYNTH_0':'.7'},parent_version_id=first.json()['data']['id'])).status_code==422
    create=dict(name='Idempotent portfolio',account_id=a['id']);key=str(uuid4())
    response=post(client,'portfolios',create,key)
    assert post(client,'portfolios',create,key).json()['data']['id']==response.json()['data']['id']
    assert post(client,'portfolios',dict(create,name='Changed'),key).status_code==409


def test_stale_state_open_orders_and_pending_step(client):
    _,a,p=setup(client);v=version(client,p);r=plan(client,p,a,v)
    o=order(client,a,limit_price='1').json()['data']['order_id']
    assert post(client,'portfolios/'+p['id']+'/plans',dict(target_version_id=v['id'],expected_session=0,expected_ledger_sha256=r['report']['account']['ledger_sha256'])).status_code==409
    post(client,'paper-accounts/'+a['id']+'/orders/'+o+'/cancel',{})
    assert confirm(client,r).status_code==409
    assert client.get('/api/v1/rebalance-plans/'+r['id']).json()['data']['status']=='stale'
    fresh=plan(client,p,a,v)
    step=post(client,'paper-accounts/'+a['id']+'/steps',dict(expected_session=0)).json()['data']['task_id']
    assert confirm(client,fresh).status_code==409
    post(client,'tasks/'+step+'/cancel',dict(reason='user_request'))
    assert confirm(client,fresh).status_code==201 # Cancelled advance did not change the book.


def test_cash_turnover_quantity_and_t1_constraints(client):
    _,a,p=setup(client,minimum='100')
    v=version(client,p,weights={'SYNTH_0':'1'},max_weight='1')
    r=plan(client,p,a,v)
    assert 'PORTFOLIO_CASH_SHORTFALL' in r['report']['violations'] and confirm(client,r).status_code==409
    v2=version(client,p,parent_version_id=v['id'],weights={'SYNTH_0':'.5'},max_turnover='.01')
    assert 'PORTFOLIO_TURNOVER_LIMIT' in plan(client,p,a,v2)['report']['violations']
    order(client,a);advance(client,a)
    v3=version(client,p,parent_version_id=v2['id'],weights={})
    locked=plan(client,p,a,v3)
    assert 'PORTFOLIO_T1_BLOCKED' in locked['report']['violations']
    advance(client,a)
    unlocked=plan(client,p,a,v3)
    assert unlocked['can_confirm'] and unlocked['report']['orders'][0]['side']=='sell'


def test_no_changes_and_plan_keys_are_bound(client):
    _,a,p=setup(client);v=version(client,p,weights={});key=str(uuid4())
    r=plan(client,p,a,v,key)
    assert r['status']=='no_changes' and not r['can_confirm'] and confirm(client,r).status_code==409
    assert plan(client,p,a,v,key)['id']==r['id']
    v2=version(client,p,parent_version_id=v['id'])
    before=account_read(client,a)
    response=post(client,'portfolios/'+p['id']+'/plans',dict(target_version_id=v2['id'],expected_session=0,expected_ledger_sha256=before['ledger_sha256']),key)
    assert response.status_code==409


def test_atomic_failure_on_second_order_releases_entire_batch(client,monkeypatch):
    _,a,p=setup(client);r=plan(client,p,a,version(client,p));before=account_read(client,a)
    actual=paper.submit_order;calls=0
    def fail(*args,**kwargs):
        nonlocal calls
        result=actual(*args,**kwargs);calls+=1
        if calls==2: raise ValueError('PORTFOLIO_INJECTED_FAILURE')
        return result
    with monkeypatch.context() as patch:
        patch.setattr(paper,'submit_order',fail);assert confirm(client,r).status_code==409
    after=account_read(client,a)
    assert after['ledger_sha256']==before['ledger_sha256'] and not after['orders']
    assert client.get('/api/v1/rebalance-plans/'+r['id']).json()['data']['confirmation'] is None
    assert confirm(client,r).status_code==201


def test_parallel_confirm_and_competing_stale_proposal(client):
    from concurrent.futures import ThreadPoolExecutor
    space,a,p=setup(client);v=version(client,p);r=plan(client,p,a,v);other=plan(client,p,a,v)
    user=client.get('/api/v1/auth/me').json()['data']['user']['id']
    def submit(_):
        with engine.begin() as db:
            return portfolios.confirm(db,space,user,r['id'],uuid4(),portfolios.Confirmation(plan_sha256=r['sha256']))[1]
    with ThreadPoolExecutor(2) as pool: assert sorted(pool.map(submit,range(2)))==[False,True]
    assert len(account_read(client,a)['orders'])==2
    assert confirm(client,other).status_code==409


def test_process_connection_loss_mid_batch_rolls_back(client,tmp_path):
    import subprocess,sys,os,time
    from pathlib import Path
    space,a,p=setup(client);r=plan(client,p,a,version(client,p));before=account_read(client,a)
    user=client.get('/api/v1/auth/me').json()['data']['user']['id'];flag=tmp_path/'started'
    script=tmp_path/'interrupted.py'
    script.write_text("""import os,sys
from pathlib import Path
from sqlalchemy import create_engine
import paper,portfolios
from uuid import UUID
actual=paper.submit_order
def pause(*args,**kwargs):
 result=actual(*args,**kwargs)
 Path(sys.argv[7]).write_text('transaction-open')
 sys.stdin.read(1)
 return result
paper.submit_order=pause
engine=create_engine(os.environ['QUANTAI_DATABASE_URL'])
with engine.begin() as db:
 portfolios.confirm(db,sys.argv[1],sys.argv[2],sys.argv[3],UUID(sys.argv[4]),portfolios.Confirmation(plan_sha256=sys.argv[5]))
""",encoding='utf-8')
    env=dict(os.environ,PYTHONPATH=str(Path(__file__).parent))
    process=subprocess.Popen([sys.executable,str(script),space,user,r['id'],str(uuid4()),r['sha256'],'unused',str(flag)],stdin=subprocess.PIPE,env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    try:
        for _ in range(300):
            if flag.exists() or process.poll() is not None: break
            time.sleep(.05)
        assert flag.exists(),'Child did not reach the uncommitted order'
    finally: process.kill();process.wait(timeout=15)
    assert account_read(client,a)['ledger_sha256']==before['ledger_sha256']
    assert confirm(client,r).status_code==201


@pytest.mark.parametrize('part',['target','plan','receipt','order'])
def test_dependency_integrity_and_export_refuse_tampering(client,part):
    _,a,p=setup(client);v=version(client,p);r=plan(client,p,a,v)
    if part in ('receipt','order'): assert confirm(client,r).status_code==201
    with engine.begin() as db:
        if part=='target': db.execute(text("UPDATE portfolio_targets SET config=config-'weights' WHERE id=:id"),dict(id=v['id']))
        if part=='plan': db.execute(text("UPDATE rebalance_plans SET report=report-'orders' WHERE id=:id"),dict(id=r['id']))
        if part=='receipt': db.execute(text("UPDATE rebalance_confirmations SET payload=payload-'orders' WHERE plan_id=:id"),dict(id=r['id']))
        if part=='order': db.execute(text("UPDATE paper_orders SET limit_price=1 WHERE account_id=:id"),dict(id=a['id']))
    url='/api/v1/rebalance-plans/'+r['id']
    assert client.get(url).status_code==409 and client.get(url+'/export').status_code==409 and confirm(client,r).status_code==409
    assert client.get('/api/v1/portfolios/'+p['id']+'/plans').json()['data']['items'][0]['integrity_valid'] is False


def test_private_permissions_and_cross_portfolio_target(client):
    space,a,p=setup(client);v=version(client,p);r=plan(client,p,a,v)
    p2=post(client,'portfolios',dict(name='Second',account_id=a['id'])).json()['data']
    before=account_read(client,a)
    assert post(client,'portfolios/'+p2['id']+'/plans',dict(target_version_id=v['id'],expected_session=0,expected_ledger_sha256=before['ledger_sha256'])).status_code==404
    with engine.begin() as db: db.execute(text("UPDATE memberships SET role='researcher' WHERE workspace_id=:id"),dict(id=space))
    assert client.get('/api/v1/rebalance-plans/'+r['id']).status_code==200
    with engine.begin() as db: db.execute(text("UPDATE memberships SET role='viewer' WHERE workspace_id=:id"),dict(id=space))
    assert confirm(client,r).status_code==403
    sign_in(client)
    assert client.get('/api/v1/rebalance-plans/'+r['id']).status_code==404
    assert client.get('/api/v1/portfolio-targets/'+v['id']).status_code==404
    user=client.get('/api/v1/auth/me').json()['data']['user']['id']
    with engine.begin() as db: db.execute(text("INSERT INTO memberships(workspace_id,user_id,role) VALUES (:s,:u,'researcher')"),dict(s=space,u=user))
    client.post('/api/v1/auth/workspace',json=dict(workspace_id=space))
    assert client.get('/api/v1/portfolios/'+p['id']).status_code==404


def test_plan_pagination_and_confirm_key_conflict(client):
    _,a,p=setup(client);v=version(client,p)
    runs=[plan(client,p,a,v) for _ in range(5)]
    path='/api/v1/portfolios/'+p['id']+'/plans'
    first=client.get(path+'?limit=3').json()['data'];second=client.get(path+'?limit=3&before='+first['next_cursor']).json()['data']
    assert len(first['items'])==3 and len(second['items'])==2
    assert {v['id'] for v in first['items']}.isdisjoint(v['id'] for v in second['items'])
    key=str(uuid4());assert confirm(client,runs[0],key).status_code==201
    assert confirm(client,runs[1],key).json()['error']['code']=='IDEMPOTENCY_CONFLICT'
    replay=str(uuid4());assert confirm(client,runs[0],replay).status_code==200
    assert confirm(client,runs[2],replay).json()['error']['code']=='IDEMPOTENCY_CONFLICT'
    assert post(client,'rebalance-plans/'+runs[0]['id']+'/confirm',dict(plan_sha256='0'*64)).status_code==409


def test_actual_research_draft_mapping_cutoff_and_source_integrity(client,monkeypatch,real_training):
    from datetime import date,timedelta
    import real_bars
    from test_joint_screens import setup as joint_setup,submit as joint_submit,complete as joint_complete
    space,_,_,joint_body=joint_setup(client,monkeypatch,real_training)
    admission,_=joint_submit(client,joint_body)
    report=joint_complete(client,admission['task_id'])['result']
    assert report['synthetic'] is False
    draft=post(client,'joint-screens/'+admission['task_id']+'/drafts',dict(instruments=report['joint_order'])).json()['data']
    unsupported=draft['instruments'][-1]
    # Paper accounts replay at most 47 sessions, so the account window starts a few weeks before the draft cutoff.
    with engine.begin() as db:
        pit_id,_=real_bars.pit_dataset(db,space,[s for s in real_bars.load()['instruments'] if s!=unsupported],
                                       start=date.fromisoformat(draft['as_of'])-timedelta(days=30))
    rule=post(client,'paper-rules',dict(name='Portfolio rules',fee_rate='0.001',minimum_fee='1')).json()['data']
    a=post(client,'paper-accounts',dict(name='Portfolio PIT account',rule_id=rule['id'],initial_cash='2000000',pit_dataset_id=pit_id)).json()['data']
    p=post(client,'portfolios',dict(name='Research allocation',account_id=a['id'])).json()['data']
    body=dict(weights={s:'.1' for s in draft['instruments'] if s!=unsupported},source_draft_id=draft['id'],excluded_instruments=[unsupported])
    path='portfolios/'+p['id']+'/targets'
    assert post(client,path,body).status_code==422
    assert post(client,path,dict(body,acknowledge_cross_dataset=True,excluded_instruments=[])).status_code==422
    v=version(client,p,**dict(body,acknowledge_cross_dataset=True))
    early=plan(client,p,a,v)
    assert 'PORTFOLIO_SOURCE_IN_FUTURE' in early['report']['violations'] and confirm(client,early).status_code==409
    while account_read(client,a)['as_of']<draft['as_of']: advance(client,a)
    ready=plan(client,p,a,v)
    assert ready['can_confirm'] and ready['report']['source']['cross_dataset'] is True,ready['status']
    assert confirm(client,ready).status_code==201
    assert client.get('/api/v1/joint-drafts/'+draft['id']).json()['data']['executable'] is False
    with engine.begin() as db: db.execute(text("UPDATE joint_drafts SET payload=payload-'mapping' WHERE id=:id"),dict(id=draft['id']))
    assert client.get('/api/v1/rebalance-plans/'+ready['id']).status_code==409


def test_populated_downgrade_preserves_portfolio_history(client):
    import subprocess,sys
    _,a,p=setup(client)
    result=subprocess.run([sys.executable,'-m','alembic','downgrade','029_paper_accounts'],capture_output=True,text=True,timeout=30)
    assert result.returncode!=0 and 'preserve history' in result.stderr
    assert client.get('/api/v1/portfolios/'+p['id']).status_code==200


def test_quantity_and_sample_end_constraints(client):
    _,a,p=setup(client,cash='10000000');v=version(client,p,weights={'SYNTH_0':'.6'})
    r=plan(client,p,a,v)
    assert 'PORTFOLIO_ORDER_QUANTITY_LIMIT' in r['report']['violations'] and confirm(client,r).status_code==409
    for _ in range(47): advance(client,a)
    final=plan(client,p,a,v)
    assert 'PAPER_END_OF_DATA' in final['report']['violations']


def test_stale_expected_state_rejects_proposal_and_target_source_fields(client):
    _,a,p=setup(client);v=version(client,p)
    wrong=post(client,'portfolios/'+p['id']+'/plans',dict(target_version_id=v['id'],expected_session=0,expected_ledger_sha256='0'*64))
    assert wrong.status_code==409
    for extra in (dict(prices={}),dict(as_of='2099-01-01')):
        assert post(client,'portfolios/'+p['id']+'/plans',dict(target_version_id=v['id'],expected_session=0,expected_ledger_sha256=a['ledger_sha256'],**extra)).status_code==422
    assert post(client,'portfolios/'+p['id']+'/targets',dict(parent_version_id=v['id'],weights={},acknowledge_cross_dataset=True)).status_code==422


def _bar(account,symbol):
    return next(b for b in account['bars'] if b['instrument_id']==symbol)


def _capacity(account,symbol):
    bar=_bar(account,symbol)
    return int(D(bar['volume'])*D(account['rule']['config']['participation'])//100)*100


def _weight_for_qty(account,symbol,qty):
    price=D(str(_bar(account,symbol)['close']))
    weight=(D(qty)*price/D(account['equity'])).quantize(D('0.000001'))
    while int((D(account['equity'])*weight/price/100).to_integral_value(rounding='ROUND_FLOOR'))*100<qty and weight<1:
        weight+=D('0.000001')
    return format(weight,'f')


def test_risk_uses_account_as_of_and_holdings_after_fill(client):
    _,a,p=setup(client)
    v=version(client,p,weights={'SYNTH_0':'0.5'})
    fresh=client.get('/api/v1/portfolios/'+p['id']+'/risk').json()['data']
    assert fresh['as_of']==a['as_of'] and fresh['sessions']==1 and fresh['weight_source']=='target'
    assert fresh['price_basis']=='synthetic'
    assert fresh['window_end']==a['as_of']
    r=plan(client,p,a,v)
    assert r['can_confirm'] and confirm(client,r).status_code==201
    filled,_=advance(client,a)
    held=client.get('/api/v1/portfolios/'+p['id']+'/risk').json()['data']
    assert held['as_of']==filled['as_of'] and held['sessions']==2
    assert held['weight_source']=='holdings'
    assert held['holding_weights']['SYNTH_0']>0
    assert held['book']['cash_weight']<1
    listed=client.get('/api/v1/portfolios').json()['data']['items']
    row=next(item for item in listed if item['id']==p['id'])
    assert row['as_of']==filled['as_of'] and row['holdings_count']>=1


def test_capacity_limit_blocks_oversized_rebalance(client):
    _,a,p=setup(client)
    a=account_read(client,a)
    qty=_capacity(a,'SYNTH_0')+100
    v=version(client,p,weights={'SYNTH_0':_weight_for_qty(a,'SYNTH_0',qty)},max_weight='1')
    r=plan(client,p,a,v)
    assert 'PORTFOLIO_CAPACITY_LIMIT' in r['report']['violations']
    assert confirm(client,r).status_code==409


def test_rebalance_cash_ignores_unfilled_sale_proceeds(client):
    _,a,p=setup(client,cash='100000')
    a=account_read(client,a)
    qty=_capacity(a,'SYNTH_0')
    first=version(client,p,weights={'SYNTH_0':_weight_for_qty(a,'SYNTH_0',qty)},max_weight='1')
    filled_plan=plan(client,p,a,first)
    assert filled_plan['can_confirm']
    assert confirm(client,filled_plan).status_code==201
    after,_=advance(client,a)
    second=version(client,p,parent_version_id=first['id'],weights={'SYNTH_1':'0.9'},max_weight='1')
    rotated=plan(client,p,after,second)
    assert rotated['report']['orders']
    assert any(o['side']=='sell' for o in rotated['report']['orders'])
    assert any(o['side']=='buy' for o in rotated['report']['orders'])
    assert D(rotated['report']['available_cash'])<D(rotated['report']['buy_reserve'])
    assert 'PORTFOLIO_CASH_SHORTFALL' in rotated['report']['violations']
    assert D(rotated['report']['sell_proceeds_pending'])>0
    assert confirm(client,rotated).status_code==409
    assert rotated['report']['algorithm']==portfolios.ALGORITHM_V2


def test_legacy_frozen_plan_remains_readable(client):
    from strategy_versions import digest,encoded
    _,a,p=setup(client);v=version(client,p);r=plan(client,p,a,v)
    with engine.begin() as db:
        inputs=db.scalar(text('SELECT inputs FROM rebalance_plans WHERE id=:id'),dict(id=r['id']))
        legacy=portfolios.build(inputs,legacy=True)
        db.execute(text('UPDATE rebalance_plans SET report=CAST(:r AS jsonb), sha256=:h WHERE id=:id'),
                   dict(r=encoded(legacy),h=digest(legacy),id=r['id']))
    loaded=client.get('/api/v1/rebalance-plans/'+r['id'])
    assert loaded.status_code==200,loaded.text
    assert loaded.json()['data']['report']==legacy
    listed=client.get('/api/v1/portfolios/'+p['id']+'/plans').json()['data']['items']
    assert listed[0]['integrity_valid'] is True and listed[0]['status']!='invalid'

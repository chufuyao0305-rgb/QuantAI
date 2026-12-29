"""Versioned synthetic targets, frozen proposals and explicit atomic paper batches."""
from decimal import Decimal as D,ROUND_FLOOR
from uuid import UUID,uuid4,uuid5
from typing import Literal
from pydantic import BaseModel,Field,field_validator
from sqlalchemy import text
from strategy_versions import digest,encoded
import paper,joint_screens

SYMBOLS=tuple('SYNTH_'+str(i) for i in range(4))
ALGORITHM='close-weight-lot-floor-cash-reserve-v1'
ALGORITHM_V2='close-weight-lot-floor-cash-reserve-v2'


class Portfolio(BaseModel,extra='forbid'):
    name:str=Field(min_length=1,max_length=80)
    account_id:UUID
    _name=field_validator('name')(paper.Rule.clean.__func__)


class Target(BaseModel,extra='forbid'):
    parent_version_id:UUID|None=None
    weights:dict[str,D]
    max_weight:D=Field(default=D('.6'),gt=0,le=1,decimal_places=6,allow_inf_nan=False)
    max_turnover:D=Field(default=D('1'),gt=0,le=2,decimal_places=6,allow_inf_nan=False)
    source_draft_id:UUID|None=None
    excluded_instruments:list[str]=Field(default_factory=list,max_length=5)
    acknowledge_cross_dataset:bool=Field(default=False,strict=True)

    @field_validator('weights')
    @classmethod
    def valid_weights(cls,value):
        if any(not paper.INSTRUMENT_PATTERN.fullmatch(k) for k in value): raise ValueError('unsupported symbol')
        if any(not v.is_finite() or v<=0 or v>1 or v.as_tuple().exponent < -6 for v in value.values()): raise ValueError('weight')
        if sum(value.values(),D(0))>1: raise ValueError('weight sum')
        return dict(sorted(value.items()))


class Proposal(BaseModel,extra='forbid'):
    target_version_id:UUID
    expected_session:int=Field(ge=0,le=5000,strict=True)
    expected_ledger_sha256:str=Field(pattern='^[0-9a-f]{64}$')


class Confirmation(BaseModel,extra='forbid'):
    plan_sha256:str=Field(pattern='^[0-9a-f]{64}$')


def lock_workspace(db,space): db.execute(text('SELECT id FROM workspaces WHERE id=:s FOR UPDATE'),dict(s=space))


def get(db,space,user,identifier,lock=False):
    row=db.execute(text('SELECT * FROM portfolios WHERE id=:id AND workspace_id=:s AND owner_id=:u'+(' FOR UPDATE' if lock else ' FOR SHARE')),dict(id=identifier,s=space,u=user)).first()
    if not row: raise ValueError('PORTFOLIO_MISSING')
    if digest(dict(name=row.name,account_id=str(row.account_id)))!=row.input_hash: raise ValueError('PORTFOLIO_INTEGRITY')
    return row


def create(db,space,user,key,body):
    lock_workspace(db,space)
    fingerprint=digest(body.model_dump(mode='json'))
    old=db.execute(text('SELECT id,input_hash FROM portfolios WHERE workspace_id=:s AND owner_id=:u AND idempotency_key=:k'),dict(s=space,u=user,k=key)).first()
    if old:
        if old.input_hash!=fingerprint: raise ValueError('IDEMPOTENCY_CONFLICT')
        return describe(db,space,user,old.id),False
    paper.read(db,space,user,body.account_id)
    if db.scalar(text('SELECT count(*) FROM portfolios WHERE workspace_id=:s AND owner_id=:u'),dict(s=space,u=user))>=20: raise ValueError('PORTFOLIO_LIMIT')
    identifier=db.scalar(text('INSERT INTO portfolios(workspace_id,owner_id,name,account_id,idempotency_key,input_hash) VALUES (:s,:u,:name,:a,:k,:h) RETURNING id'),dict(s=space,u=user,name=body.name,a=body.account_id,k=key,h=fingerprint))
    return describe(db,space,user,identifier),True


def describe(db,space,user,identifier):
    p=get(db,space,user,identifier)
    account=paper.read(db,space,user,p.account_id)
    latest=db.scalar(text('SELECT id FROM portfolio_targets WHERE portfolio_id=:p ORDER BY ordinal DESC LIMIT 1'),dict(p=p.id))
    return dict(id=str(p.id),name=p.name,account_id=str(p.account_id),account_name=account['name'],latest_target_id=str(latest) if latest else None,
                as_of=account['as_of'],session=account['session'],equity=account['equity'],cash=account['cash'],
                available_cash=account['available_cash'],price_basis=account.get('price_basis'),mode=account.get('mode'),
                holdings=account.get('holdings') or [],synthetic=bool(account.get('synthetic',True)))


def draft_source(db,space,user,body,account_symbols=None):
    if not body.source_draft_id:
        if body.excluded_instruments or body.acknowledge_cross_dataset: raise ValueError('PORTFOLIO_SOURCE_SELECTION_INVALID')
        return None
    draft=joint_screens.read_draft(db,space,user,body.source_draft_id)
    supported=set(account_symbols) if account_symbols is not None else set(SYMBOLS)
    included=set(body.weights);omitted=set(draft['instruments'])-included
    if (not included or not included.issubset(draft['instruments']) or len(set(body.excluded_instruments))!=len(body.excluded_instruments)
        or set(body.excluded_instruments)!=omitted): raise ValueError('PORTFOLIO_SOURCE_SELECTION_INVALID')
    if not body.acknowledge_cross_dataset: raise ValueError('PORTFOLIO_CROSS_DATASET_ACK_REQUIRED')
    is_real_cn=all(str(s).startswith('CN:') for s in draft['instruments'])
    src_kind=draft.get('source_kind','prediction')
    # NOTE: 真实 A 股草稿不再绑定 synthetic_symbol_identity_v1；合成预测草稿保留原策略名以确保历史哈希不变
    policy='canonical_cn_symbol_v1' if is_real_cn and src_kind in ('lake_research','screen_cross_section') else 'synthetic_symbol_identity_v1'
    out=dict(draft_id=str(body.source_draft_id),draft_sha256=digest(draft),parent_task_id=draft['parent_task_id'],
             report_sha256=draft['report_sha256'],prediction_id=draft.get('prediction_id'),as_of=draft['as_of'],
             mapping_sha256=draft['mapping']['sha256'],mapping_policy=policy,cross_dataset=True,
             included=[dict(source=s,target=s) for s in draft['instruments'] if s in included],
             excluded=[dict(instrument=s,reason='UNSUPPORTED_PAPER_SYMBOL' if s not in supported else 'USER_EXCLUDED') for s in draft['instruments'] if s in omitted])
    if src_kind in ('lake_research','screen_cross_section'):
        out['source_kind']=src_kind
    if draft.get('lake_research_task_id'):
        out['lake_research_task_id']=draft['lake_research_task_id']
    if draft.get('screen_task_id'):
        out['screen_task_id']=draft['screen_task_id']
    return out


def create_target(db,space,user,identifier,key,body):
    lock_workspace(db,space);p=get(db,space,user,identifier,True)
    fingerprint=digest(body.model_dump(mode='json'))
    old=db.execute(text('SELECT id,input_hash FROM portfolio_targets WHERE portfolio_id=:p AND idempotency_key=:k'),dict(p=p.id,k=key)).first()
    if old:
        if old.input_hash!=fingerprint: raise ValueError('IDEMPOTENCY_CONFLICT')
        return target(db,space,user,old.id),False
    account=paper.read(db,space,user,p.account_id)
    account_symbols={pos['instrument'] for pos in account['positions']}
    if set(body.weights)-account_symbols: raise ValueError('PORTFOLIO_UNSUPPORTED_INSTRUMENT')
    latest=db.execute(text('SELECT id,ordinal FROM portfolio_targets WHERE portfolio_id=:p ORDER BY ordinal DESC LIMIT 1'),dict(p=p.id)).first()
    if (str(latest.id) if latest else None)!=(str(body.parent_version_id) if body.parent_version_id else None): raise ValueError('PORTFOLIO_PARENT_CONFLICT')
    if latest and latest.ordinal>=50: raise ValueError('PORTFOLIO_VERSION_LIMIT')
    if any(v>body.max_weight for v in body.weights.values()): raise ValueError('PORTFOLIO_WEIGHT_LIMIT')
    parent=target(db,space,user,latest.id) if latest else None
    source=draft_source(db,space,user,body,account_symbols)
    config=dict(body.model_dump(mode='json'),algorithm=ALGORITHM,cash_weight=str(1-sum(body.weights.values(),D(0))),source=source,
                parent_sha256=parent['sha256'] if parent else None,limitations=account['limitations']+['CROSS_DATASET_SIGNALS_REQUIRE_CUTOFF'])
    identifier=db.scalar(text('INSERT INTO portfolio_targets(portfolio_id,ordinal,parent_id,config,sha256,idempotency_key,input_hash) VALUES (:p,:n,:parent,CAST(:c AS jsonb),:h,:k,:input) RETURNING id'),dict(p=p.id,n=latest.ordinal+1 if latest else 1,parent=body.parent_version_id,c=encoded(config),h=digest(config),k=key,input=fingerprint))
    return target(db,space,user,identifier),True


def target(db,space,user,identifier):
    row=db.execute(text('SELECT * FROM portfolio_targets WHERE id=:id'),dict(id=identifier)).first()
    if not row: raise ValueError('PORTFOLIO_TARGET_MISSING')
    p=get(db,space,user,row.portfolio_id)
    if digest(row.config)!=row.sha256: raise ValueError('PORTFOLIO_TARGET_INTEGRITY')
    body=Target(**{k:row.config[k] for k in Target.model_fields})
    account=paper.read(db,space,user,p.account_id)
    account_symbols={pos['instrument'] for pos in account['positions']}
    if digest(body.model_dump(mode='json'))!=row.input_hash or draft_source(db,space,user,body,account_symbols)!=row.config['source']: raise ValueError('PORTFOLIO_SOURCE_INTEGRITY')
    if row.parent_id:
        parent=db.execute(text('SELECT portfolio_id,ordinal,config,sha256 FROM portfolio_targets WHERE id=:id'),dict(id=row.parent_id)).first()
        if not parent or parent.portfolio_id!=p.id or parent.ordinal!=row.ordinal-1 or digest(parent.config)!=parent.sha256 or parent.sha256!=row.config['parent_sha256'] or str(row.parent_id)!=row.config['parent_version_id']:
            raise ValueError('PORTFOLIO_TARGET_INTEGRITY')
    elif row.ordinal!=1 or row.config['parent_version_id'] or row.config['parent_sha256']: raise ValueError('PORTFOLIO_TARGET_INTEGRITY')
    return dict(id=str(row.id),portfolio_id=str(p.id),ordinal=row.ordinal,parent_id=str(row.parent_id) if row.parent_id else None,config=row.config,sha256=row.sha256)


def state(a):
    return dict(account_id=a['id'],session=a['session'],ledger_sha256=a['ledger_sha256'],snapshot_sha256=a['snapshot_sha256'],rule_sha256=a['rule']['sha256'])


def build(inputs,legacy=False):
    a=inputs['account'];v=inputs['target'];cfg=v['config'];equity=D(a['equity']);weights=cfg['weights']
    marks={b['instrument_id']:D(str(b['close'])) for b in a['bars']};positions={p['instrument']:p for p in a['positions']}
    symbols=sorted(marks.keys())
    orders=[];rows=[];violations=[];buy_reserve=D(0);turnover=D(0)
    for symbol in symbols:
        weight=D(weights.get(symbol,'0'));position=positions[symbol]
        quantity=int((equity*weight/marks[symbol]/100).to_integral_value(rounding=ROUND_FLOOR))*100
        delta=quantity-position['quantity'];reserve=D(0)
        if delta:
            side='buy' if delta>0 else 'sell';count=abs(delta)
            if count>100000: violations.append('PORTFOLIO_ORDER_QUANTITY_LIMIT')
            if side=='sell' and count>position['sellable']: violations.append('PORTFOLIO_T1_BLOCKED')
            reserve=paper.reserve_for(count,marks[symbol],a['rule']['config']) if side=='buy' else D(0)
            buy_reserve+=reserve;turnover+=count*marks[symbol]
            orders.append(dict(instrument=symbol,side=side,quantity=count,limit_price=format(marks[symbol],'.4f'),tif='DAY'))
        bar=next(b for b in a['bars'] if b['instrument_id']==symbol)
        capacity=int(D(bar['volume'])*D(a['rule']['config']['participation'])//100)*100
        if not legacy and delta and abs(delta)>capacity: violations.append('PORTFOLIO_CAPACITY_LIMIT')
        rows.append(dict(instrument=symbol,weight=str(weight),price=paper.amount(marks[symbol]),held=position['quantity'],sellable=position['sellable'],target_quantity=quantity,delta=delta,
                         buy_reserve=paper.amount(reserve),known_session_capacity=capacity))
    ratio=turnover/equity if equity else D(0)
    if ratio>D(cfg['max_turnover']): violations.append('PORTFOLIO_TURNOVER_LIMIT')
    sell_credit=sum((D(marks[o['instrument']])*o['quantity'] for o in orders if o['side']=='sell'), D(0))
    if buy_reserve>D(a['available_cash']): violations.append('PORTFOLIO_CASH_SHORTFALL')
    if a['total_orders']+len(orders)>200: violations.append('PORTFOLIO_ORDER_COUNT_LIMIT')
    if not a['can_advance']: violations.append('PAPER_END_OF_DATA')
    if cfg['source'] and cfg['source']['as_of']>a['as_of']: violations.append('PORTFOLIO_SOURCE_IN_FUTURE')
    is_synth=bool(a.get('synthetic',True))
    report=dict(kind='rebalance_proposal',algorithm=ALGORITHM if legacy else ALGORITHM_V2,portfolio_id=v['portfolio_id'],target_version_id=v['id'],target_sha256=v['sha256'],
                account=state(a),as_of=a['as_of'],equity=a['equity'],cash=a['cash'],available_cash=a['available_cash'],cash_weight=cfg['cash_weight'],
                rows=rows,orders=orders,buy_reserve=paper.amount(buy_reserve),cash_after_reservation=paper.amount(D(a['available_cash'])-buy_reserve),
                turnover_notional=paper.amount(turnover),turnover_ratio=paper.amount(ratio),violations=sorted(set(violations)),
                executable=bool(orders) and not violations,source=cfg['source'],synthetic=is_synth,virtual_money=True,
                limitations=cfg['limitations']+['CURRENT_CLOSE_LIMIT_NOT_GUARANTEED_FILL','SELL_PROCEEDS_NOT_AVAILABLE_BEFORE_FILL'])
    if not legacy: report['sell_proceeds_pending']=paper.amount(sell_credit)
    return report


def create_plan(db,space,user,identifier,key,body):
    lock_workspace(db,space);p=get(db,space,user,identifier,True)
    fingerprint=digest(body.model_dump(mode='json'))
    old=db.execute(text('SELECT id,request_hash FROM rebalance_plans WHERE portfolio_id=:p AND idempotency_key=:k'),dict(p=p.id,k=key)).first()
    if old:
        if old.request_hash!=fingerprint: raise ValueError('IDEMPOTENCY_CONFLICT')
        return read_plan(db,space,user,old.id),False
    v=target(db,space,user,body.target_version_id)
    if v['portfolio_id']!=str(p.id): raise ValueError('PORTFOLIO_TARGET_MISSING')
    paper.get(db,space,user,p.account_id,True);a=paper.read(db,space,user,p.account_id)
    if a['pending_task_id']: raise ValueError('PAPER_STEP_PENDING')
    if any(o.status in paper.OPEN for o in paper.orders(db,p.account_id)): raise ValueError('PORTFOLIO_OPEN_ORDERS')
    if a['session']!=body.expected_session or a['ledger_sha256']!=body.expected_ledger_sha256: raise ValueError('PORTFOLIO_STATE_STALE')
    inputs=dict(account=a,target=v);report=build(inputs)
    identifier=db.scalar(text('INSERT INTO rebalance_plans(portfolio_id,target_id,inputs,input_sha256,report,sha256,idempotency_key,request_hash) VALUES (:p,:v,CAST(:i AS jsonb),:ih,CAST(:r AS jsonb),:rh,:k,:h) RETURNING id'),dict(p=p.id,v=body.target_version_id,i=encoded(inputs),ih=digest(inputs),r=encoded(report),rh=digest(report),k=key,h=fingerprint))
    return read_plan(db,space,user,identifier),True


def load_plan(db,space,user,identifier,lock=False):
    row=db.execute(text('SELECT * FROM rebalance_plans WHERE id=:id'+(' FOR UPDATE' if lock else ' FOR SHARE')),dict(id=identifier)).first()
    if not row: raise ValueError('PORTFOLIO_PLAN_MISSING')
    p=get(db,space,user,row.portfolio_id)
    legacy='sell_proceeds_pending' not in row.report
    if digest(row.inputs)!=row.input_sha256 or digest(row.report)!=row.sha256 or build(row.inputs,legacy=legacy)!=row.report: raise ValueError('PORTFOLIO_PLAN_INTEGRITY')
    v=target(db,space,user,row.target_id)
    if v!=row.inputs['target'] or row.inputs['account']['id']!=str(p.account_id): raise ValueError('PORTFOLIO_PLAN_INTEGRITY')
    return row,p


def confirmation(db,space,user,row,p):
    c=db.execute(text('SELECT * FROM rebalance_confirmations WHERE plan_id=:id'),dict(id=row.id)).first()
    if not c: return None
    if digest(c.payload)!=c.sha256 or c.payload['plan_sha256']!=row.sha256 or c.payload['account_id']!=str(p.account_id): raise ValueError('PORTFOLIO_CONFIRMATION_INTEGRITY')
    if len(c.payload['orders'])!=len(row.report['orders']): raise ValueError('PORTFOLIO_CONFIRMATION_INTEGRITY')
    for expected,item in zip(row.report['orders'],c.payload['orders']):
        o=db.execute(text('SELECT * FROM paper_orders WHERE account_id=:a AND id=:id'),dict(a=p.account_id,id=item['order_id'])).first()
        if not o or o.request!=expected or str(o.client_order_id)!=str(uuid5(row.id,expected['instrument'])) or o.input_hash!=digest(expected): raise ValueError('PORTFOLIO_CONFIRMATION_INTEGRITY')
    return c.payload


def read_plan(db,space,user,identifier):
    row,p=load_plan(db,space,user,identifier)
    a=paper.read(db,space,user,p.account_id);c=confirmation(db,space,user,row,p)
    stale=state(a)!=row.report['account'] or bool(a['pending_task_id']) or any(o.status in paper.OPEN for o in paper.orders(db,p.account_id))
    status='confirmed' if c else 'stale' if stale else 'blocked' if row.report['violations'] else 'ready' if row.report['orders'] else 'no_changes'
    return dict(id=str(row.id),portfolio_id=str(p.id),target=row.inputs['target'],report=row.report,sha256=row.sha256,
                status=status,can_confirm=status=='ready',confirmation=c)


def confirm(db,space,user,identifier,key,body):
    lock_workspace(db,space);row,p=load_plan(db,space,user,identifier,True)
    if body.plan_sha256!=row.sha256: raise ValueError('PORTFOLIO_PLAN_HASH_CONFLICT')
    old_key=db.scalar(text('SELECT plan_id FROM rebalance_confirmation_keys WHERE workspace_id=:s AND owner_id=:u AND idempotency_key=:k'),dict(s=space,u=user,k=key))
    if old_key and old_key!=row.id: raise ValueError('IDEMPOTENCY_CONFLICT')
    paper.get(db,space,user,p.account_id,True)
    old=confirmation(db,space,user,row,p)
    if old:
        paper.read(db,space,user,p.account_id)
        db.execute(text('INSERT INTO rebalance_confirmation_keys VALUES (:s,:u,:k,:p) ON CONFLICT DO NOTHING'),dict(s=space,u=user,k=key,p=row.id))
        return old,False
    current=read_plan(db,space,user,identifier)
    if current['status']=='stale': raise ValueError('PORTFOLIO_STATE_STALE')
    if not current['can_confirm']: raise ValueError('PORTFOLIO_PLAN_BLOCKED')
    submitted=[]
    # Caller owns a savepoint / transaction. Every order and the receipt commit together.
    for request in row.report['orders']:
        order,_=paper.submit_order(db,space,user,p.account_id,uuid5(row.id,request['instrument']),paper.Order(**request))
        submitted.append(dict(order_id=order,instrument=request['instrument']))
    account=paper.read(db,space,user,p.account_id)
    payload=dict(plan_id=str(row.id),plan_sha256=row.sha256,target_version_id=str(row.target_id),target_sha256=row.report['target_sha256'],
                 account_id=str(p.account_id),before=row.report['account'],after=state(account),orders=submitted,
                 synthetic=bool(account.get('synthetic',True)),virtual_money=True)
    db.execute(text('INSERT INTO rebalance_confirmations(plan_id,workspace_id,owner_id,idempotency_key,payload,sha256) VALUES (:p,:s,:u,:k,CAST(:r AS jsonb),:h)'),dict(p=row.id,s=space,u=user,k=key,r=encoded(payload),h=digest(payload)))
    db.execute(text('INSERT INTO rebalance_confirmation_keys VALUES (:s,:u,:k,:p)'),dict(s=space,u=user,k=key,p=row.id))
    return payload,True

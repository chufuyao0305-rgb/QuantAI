"""Local paper execution supporting both synthetic fixtures and PIT A-share datasets.

Decimal money, FIFO T+1 lots, board-specific limit blocking, historical stamp duty,
account serialization, cryptographic ledger audit, no live broker.
"""
from decimal import Decimal,ROUND_HALF_UP,ROUND_CEILING
import re
from typing import Literal
from uuid import UUID,uuid4
from collections import defaultdict
from pydantic import BaseModel,Field,field_validator
from sqlalchemy import text
from strategy_versions import digest,encoded
from synthetic_universe import ohlcv
import cn_market_rules
import pit_backtest
import tasks

D=Decimal
OPEN=('open','partial')
VERSION='synthetic-limit-next-session-v1'
LIMITATIONS=['SYNTHETIC_ONLY','VIRTUAL_MONEY','NOT_EXCHANGE_CALENDAR','DAILY_TOUCH_ASSUMPTION',
             'NO_REAL_BROKER','NO_CORPORATE_ACTIONS_TAX_SLIPPAGE','NOT_STRICT','NO_LIVE_MODEL']
REAL_PIT_LIMITATIONS=['VIRTUAL_MONEY','POINT_IN_TIME_REPLAY','NO_REAL_BROKER',
                      'DAILY_TOUCH_ASSUMPTION','NOT_INVESTMENT_ADVICE']
INSTRUMENT_PATTERN=re.compile(r'^(SYNTH_[0-3]|CN:(SH|SZ|BJ):\d{6})$')


def money(value): return D(str(value)).quantize(D('.000001'),rounding=ROUND_HALF_UP)
def amount(value): return format(money(value),'f')
def is_pit(snapshot): return not bool(snapshot.get('synthetic',True))
def last_session(snapshot): return len(snapshot['dates'])-1
def snapshot_symbols(snapshot): return sorted({b['instrument_id'] for b in snapshot['bars']})


def fill_fee(side,price,qty,day,config,snapshot):
    commission=money(max(D(config['minimum_fee']),D(config['fee_rate'])*price*qty))
    if is_pit(snapshot) and side=='sell':
        stamp=money(price*qty*D(str(cn_market_rules.stamp_duty_rate(day))))
        return money(commission+stamp)
    return commission


def _build_pit_snapshot(db,space,pit_dataset_id,max_sessions=None):
    try:
        dataset=pit_backtest.load(db,space,str(pit_dataset_id))
    except ValueError as error:
        code=str(error)
        if code=='PIT_DATASET_MISSING': raise ValueError('PAPER_PIT_DATASET_MISSING')
        raise ValueError('PAPER_PIT_DATASET_INVALID')
    adj_bars,price_basis=pit_backtest.prepare_bars(dataset)
    if not adj_bars: raise ValueError('PAPER_PIT_DATASET_INVALID')
    st_flags={}
    for v in (dataset.get('valuations') or []):
        st_flags[(v['instrument'],str(v['date'])[:10])]=bool(v.get('is_st'))
    all_dates=sorted({str(b['date'])[:10] for b in adj_bars})
    if max_sessions is not None:
        all_dates=all_dates[-max_sessions:]
    if len(all_dates)<2: raise ValueError('PAPER_PIT_DATASET_INVALID')
    date_set=set(all_dates)
    by_inst=defaultdict(dict)
    for b in adj_bars:
        day=str(b['date'])[:10]
        if day in date_set and float(b.get('close',0))>0:
            by_inst[b.get('instrument_id') or b['instrument']][day]=b
    symbols=sorted(by_inst.keys())
    if not symbols: raise ValueError('PAPER_PIT_DATASET_INVALID')
    bars=[]
    for sym in symbols:
        inst_map=by_inst[sym]
        first_day=min(inst_map.keys())
        first_bar=inst_map[first_day]
        # Causal window rebase for hfq: divide by the first session's hfq factor so session 0 trades
        # at nominal CNY (100-share lot affordability matches real A-share cash) while subsequent
        # in-window corporate actions remain smooth and lookahead-free.
        rebase_div=1.0
        if price_basis=='hfq':
            raw_f=float(first_bar.get('adj_factor') or 0.0)
            if raw_f>0:
                rebase_div=raw_f
            else:
                fc=float(first_bar['close']); frc=float(first_bar.get('raw_close',fc))
                if fc>0 and frc>0:
                    rebase_div=fc/frc
        prev_close=float(first_bar['close'])/rebase_div
        prev_raw_close=float(first_bar.get('raw_close',first_bar['close']))
        seen_first=False
        for day in all_dates:
            raw_bar=inst_map.get(day)
            if raw_bar is not None:
                c=round(float(raw_bar['close'])/rebase_div,4)
                o=round(float(raw_bar['open'])/rebase_div,4)
                h=round(float(raw_bar['high'])/rebase_div,4)
                l=round(float(raw_bar['low'])/rebase_div,4)
                raw_open=float(raw_bar.get('raw_open',o))
                raw_close=float(raw_bar.get('raw_close',c))
                vol=max(100,int(raw_bar.get('volume') or raw_bar.get('volume_shares') or 0))
                if seen_first:
                    ratio=cn_market_rules.price_limit_ratio(sym,day,is_st=st_flags.get((sym,day),False))
                    buy_blk=cn_market_rules.limit_block_reason('buy',raw_open,prev_raw_close,ratio) is not None
                    sell_blk=cn_market_rules.limit_block_reason('sell',raw_open,prev_raw_close,ratio) is not None
                else:
                    buy_blk=False;sell_blk=False;seen_first=True
                bars.append(dict(instrument_id=sym,date=day,open=o,high=h,low=l,close=c,volume=vol,
                                 suspended=False,buy_blocked=buy_blk,sell_blocked=sell_blk))
                prev_close=c;prev_raw_close=raw_close
            else:
                p=round(prev_close,4)
                bars.append(dict(instrument_id=sym,date=day,open=p,high=p,low=p,close=p,volume=0,
                                 suspended=True,buy_blocked=True,sell_blocked=True))
    return dict(version='paper-pit-cn-v1',synthetic=False,pit_dataset_id=str(pit_dataset_id),
                price_basis=price_basis,hfq_base='first_session_nominal' if price_basis=='hfq' else None,
                dates=all_dates,bars=bars,limitations=REAL_PIT_LIMITATIONS)


class Rule(BaseModel,extra='forbid'):
    name:str=Field(min_length=1,max_length=80)
    fee_rate:Decimal=Field(default=D('.001'),ge=0,le=D('.01'),decimal_places=6,allow_inf_nan=False)
    minimum_fee:Decimal=Field(default=D('1'),ge=0,le=100,decimal_places=6,allow_inf_nan=False)
    participation:Decimal=Field(default=D('.1'),ge=D('.01'),le=D('.5'),decimal_places=3,allow_inf_nan=False)

    @field_validator('name')
    @classmethod
    def clean(cls,v):
        if not v.strip() or any(ord(c)<32 for c in v): raise ValueError('name')
        return v.strip()


class Account(BaseModel,extra='forbid'):
    name:str=Field(min_length=1,max_length=80)
    rule_id:UUID
    initial_cash:Decimal=Field(default=D('100000'),ge=1000,le=10000000,decimal_places=6,allow_inf_nan=False)
    seed:int=Field(default=0,ge=0,le=100000,strict=True)
    pit_dataset_id:UUID|None=None
    max_sessions:int|None=Field(default=None,ge=2,le=500,strict=True)
    _name=field_validator('name')(Rule.clean.__func__)


class Order(BaseModel,extra='forbid'):
    instrument:str=Field(min_length=1,max_length=32)
    side:Literal['buy','sell']
    quantity:int=Field(ge=100,le=100000,strict=True,multiple_of=100)
    limit_price:Decimal=Field(gt=0,le=10000,decimal_places=4,allow_inf_nan=False)
    tif:Literal['DAY','GTC']='GTC'

    @field_validator('instrument')
    @classmethod
    def valid_instrument(cls,v):
        if not INSTRUMENT_PATTERN.fullmatch(v): raise ValueError('unsupported instrument')
        return v


class Step(BaseModel,extra='forbid'):
    expected_session:int=Field(ge=0,le=5000,strict=True)


def create_rule(db,space,user,body):
    config=dict(body.model_dump(mode='json'),version=VERSION,lot_size=100,sell_delay=1,currency='CNY',limitations=LIMITATIONS)
    fingerprint=digest(config)
    identifier=db.scalar(text('INSERT INTO paper_rules(workspace_id,created_by,config,sha256) VALUES (:s,:u,CAST(:c AS jsonb),:h) ON CONFLICT(workspace_id,sha256) DO NOTHING RETURNING id'),dict(s=space,u=user,c=encoded(config),h=fingerprint))
    created=identifier is not None
    if not identifier: identifier=db.scalar(text('SELECT id FROM paper_rules WHERE workspace_id=:s AND sha256=:h'),dict(s=space,h=fingerprint))
    return rule(db,space,identifier),created


def rule(db,space,identifier):
    row=db.execute(text('SELECT * FROM paper_rules WHERE id=:id AND workspace_id=:s'),dict(id=identifier,s=space)).first()
    if not row: raise ValueError('PAPER_RULE_MISSING')
    if digest(row.config)!=row.sha256: raise ValueError('PAPER_RULE_INTEGRITY')
    return dict(id=str(row.id),sha256=row.sha256,config=row.config)


def get(db,space,user,identifier,lock=False):
    row=db.execute(text('SELECT * FROM paper_accounts WHERE id=:id AND workspace_id=:s AND owner_id=:u'+(' FOR UPDATE' if lock else '')),dict(id=identifier,s=space,u=user)).first()
    if not row: raise ValueError('PAPER_ACCOUNT_MISSING')
    return row


def source(db,a):
    selected=rule(db,a.workspace_id,a.rule_id)
    if selected['sha256']!=a.rule_sha256 or digest(a.snapshot)!=a.snapshot_sha256: raise ValueError('PAPER_SOURCE_INTEGRITY')
    return selected['config']


def ledger(db,a,kind,session,*,cash=0,reserve=0,qty=0,sell_reserve=0,instrument=None,order_id=None,fill_id=None):
    previous=db.execute(text('SELECT seq,sha256 FROM paper_ledger WHERE account_id=:id ORDER BY seq DESC LIMIT 1'),dict(id=a.id)).first()
    seq=previous.seq+1 if previous else 1
    payload=dict(seq=seq,kind=kind,session=session,cash_delta=amount(cash),reserve_delta=amount(reserve),
                 quantity_delta=qty,sell_reserve_delta=sell_reserve,instrument=instrument,
                 order_id=str(order_id) if order_id else None,fill_id=str(fill_id) if fill_id else None,
                 previous_sha256=previous.sha256 if previous else None,
                 snapshot_sha256=a.snapshot_sha256,rule_sha256=a.rule_sha256)
    db.execute(text('INSERT INTO paper_ledger VALUES (:id,:seq,CAST(:p AS jsonb),:h)'),dict(id=a.id,seq=seq,p=encoded(payload),h=digest(payload)))


def create_account(db,space,user,key,body):
    db.execute(text('SELECT id FROM workspaces WHERE id=:s FOR UPDATE'),dict(s=space))
    fingerprint=digest(body.model_dump(mode='json'))
    old=db.execute(text('SELECT id,input_hash FROM paper_accounts WHERE workspace_id=:s AND owner_id=:u AND idempotency_key=:k'),dict(s=space,u=user,k=key)).first()
    if old:
        if old.input_hash!=fingerprint: raise ValueError('IDEMPOTENCY_CONFLICT')
        return read(db,space,user,old.id),False
    if db.scalar(text('SELECT count(*) FROM paper_accounts WHERE workspace_id=:s AND owner_id=:u'),dict(s=space,u=user))>=20: raise ValueError('PAPER_ACCOUNT_LIMIT')
    selected=rule(db,space,body.rule_id)
    if body.pit_dataset_id is not None:
        snapshot=_build_pit_snapshot(db,space,body.pit_dataset_id,body.max_sessions)
    else:
        bars=ohlcv(body.seed);dates=sorted({b['date'] for b in bars})
        for b in bars:
            index=dates.index(b['date'])
            b.update(suspended=b['instrument_id']=='SYNTH_1' and index==2,
                     buy_blocked=b['instrument_id']=='SYNTH_2' and index==3,
                     sell_blocked=b['instrument_id']=='SYNTH_3' and index==4)
        snapshot=dict(version='paper-synthetic-v1',seed=body.seed,dates=dates,bars=bars,limitations=LIMITATIONS)
    identifier=db.scalar(text('INSERT INTO paper_accounts(workspace_id,owner_id,name,rule_id,rule_sha256,snapshot,snapshot_sha256,initial_cash,cash,idempotency_key,input_hash) VALUES (:s,:u,:name,:rule,:rh,CAST(:snap AS jsonb),:sh,:cash,:cash,:key,:h) RETURNING id'),dict(s=space,u=user,name=body.name,rule=body.rule_id,rh=selected['sha256'],snap=encoded(snapshot),sh=digest(snapshot),cash=body.initial_cash,key=key,h=fingerprint))
    a=get(db,space,user,identifier)
    ledger(db,a,'deposit',0,cash=body.initial_cash)
    return read(db,space,user,identifier),True


def orders(db,identifier):
    return db.execute(text('SELECT * FROM paper_orders WHERE account_id=:id ORDER BY sequence'),dict(id=identifier)).all()


def reserve_for(qty,price,config):
    # Per-lot fee bound covers every possible lot-sized partial execution.
    fee_per_lot=max(D(config['minimum_fee']),D(100)*price*D(config['fee_rate'])).quantize(D('.000001'),rounding=ROUND_CEILING)
    return money(D(qty)*price+D(qty//100)*fee_per_lot)


def audit_book(db,a):
    config=source(db,a)
    entries=db.execute(text('SELECT * FROM paper_ledger WHERE account_id=:id ORDER BY seq'),dict(id=a.id)).all()
    cash=reserve=D(0);quantities=defaultdict(int);sell_reserved=defaultdict(int);last_kind={};previous=None;closed=0
    reserve_by_order=defaultdict(Decimal);sell_by_order=defaultdict(int);accepted={}
    for i,e in enumerate(entries,1):
        p=e.payload
        if (e.seq!=i or digest(p)!=e.sha256 or p['previous_sha256']!=previous
            or p['snapshot_sha256']!=a.snapshot_sha256 or p['rule_sha256']!=a.rule_sha256
            or p['session']>a.session): raise ValueError('PAPER_LEDGER_INTEGRITY')
        if i==1 and (p['kind']!='deposit' or D(p['cash_delta'])!=a.initial_cash): raise ValueError('PAPER_LEDGER_INTEGRITY')
        if p['kind']=='session_close':
            if p['session']!=closed+1: raise ValueError('PAPER_LEDGER_INTEGRITY')
            closed=p['session']
        cash+=D(p['cash_delta']);reserve+=D(p['reserve_delta'])
        quantities[p['instrument']]+=p['quantity_delta'];sell_reserved[p['instrument']]+=p['sell_reserve_delta']
        if p['order_id']:
            last_kind[p['order_id']]=p['kind'];reserve_by_order[p['order_id']]+=D(p['reserve_delta']);sell_by_order[p['order_id']]+=p['sell_reserve_delta']
            if p['kind']=='order_accepted':
                if p['order_id'] in accepted: raise ValueError('PAPER_ORDER_INTEGRITY')
                accepted[p['order_id']]=p['session']
        previous=e.sha256
    if not entries or closed!=a.session or cash!=a.cash or reserve<0 or reserve>cash: raise ValueError('PAPER_LEDGER_INTEGRITY')
    current=orders(db,a.id);order_by_id={str(o.id):o for o in current};used=defaultdict(int)
    fills=db.execute(text('SELECT * FROM paper_fills WHERE account_id=:id'),dict(id=a.id)).all()
    fill_qty=defaultdict(int);buy_qty=defaultdict(int);sell_qty=defaultdict(int)
    by_id={str(e.payload['fill_id']):e.payload for e in entries if e.payload['kind']=='fill'}
    for f in fills:
        p=f.payload;entry=by_id.get(str(f.id))
        if digest(p)!=f.sha256 or not entry or p['session']>a.session: raise ValueError('PAPER_FILL_INTEGRITY')
        o=order_by_id.get(str(f.order_id))
        bar=next((b for b in a.snapshot['bars'] if b['instrument_id']==p['instrument'] and b['date']==p['date']),None)
        if (not o or not bar or p['id']!=str(f.id) or p['order_id']!=str(o.id) or p['session']!=f.session
            or p['side']!=o.side or p['instrument']!=o.instrument or p['session']<=o.submitted_session
            or p['date']!=a.snapshot['dates'][p['session']] or p['quantity']<=0 or p['quantity']%100
            or p['bar_sha256']!=digest(bar) or execution_price(o,bar)!=D(p['price'])
            or entry['order_id']!=str(o.id) or entry['session']!=p['session'] or entry['instrument']!=p['instrument']):
            raise ValueError('PAPER_FILL_INTEGRITY')
        used[(p['session'],p['instrument'])]+=p['quantity']
        if used[(p['session'],p['instrument'])]>int(D(bar['volume'])*D(config['participation'])//100)*100: raise ValueError('PAPER_FILL_INTEGRITY')
        sign=1 if p['side']=='buy' else -1
        expected_cash=money(-sign*D(p['price'])*p['quantity']-D(p['fee']))
        expected_fee=fill_fee(p['side'],D(p['price']),p['quantity'],p['date'],config,a.snapshot)
        if (D(entry['cash_delta'])!=expected_cash or entry['quantity_delta']!=sign*p['quantity'] or D(p['fee'])!=expected_fee
            or p['snapshot_sha256']!=a.snapshot_sha256 or p['rule_sha256']!=a.rule_sha256): raise ValueError('PAPER_FILL_INTEGRITY')
        fill_qty[str(f.order_id)]+=p['quantity']
        (buy_qty if sign==1 else sell_qty)[p['instrument']]+=p['quantity']
    if len(by_id)!=len(fills): raise ValueError('PAPER_FILL_INTEGRITY')
    actual_reserve=D(0);actual_sell=defaultdict(int)
    for o in current:
        if digest(o.request)!=o.input_hash or o.request!=dict(instrument=o.instrument,side=o.side,quantity=o.quantity,limit_price=o.request['limit_price'],tif=o.tif) or D(o.request['limit_price'])!=o.limit_price:
            raise ValueError('PAPER_ORDER_INTEGRITY')
        if o.filled!=fill_qty[str(o.id)] or not 0<=o.filled<=o.quantity: raise ValueError('PAPER_ORDER_INTEGRITY')
        last=last_kind.get(str(o.id))
        expected='cancelled' if last=='order_cancelled' else 'expired' if last=='order_expired' else 'filled' if o.filled==o.quantity else 'partial' if o.filled else 'open'
        if last is None or o.status!=expected or accepted.get(str(o.id))!=o.submitted_session or not 0<=o.submitted_session<=a.session: raise ValueError('PAPER_ORDER_INTEGRITY')
        expected_reserve=reserve_for(o.quantity-o.filled,o.limit_price,config) if o.side=='buy' and o.status in OPEN else D(0)
        if expected_reserve!=o.reserved_cash or reserve_by_order[str(o.id)]!=o.reserved_cash: raise ValueError('PAPER_ORDER_INTEGRITY')
        if sell_by_order[str(o.id)]!=(o.quantity-o.filled if o.side=='sell' and o.status in OPEN else 0): raise ValueError('PAPER_ORDER_INTEGRITY')
        actual_reserve+=o.reserved_cash
        if o.side=='sell' and o.status in OPEN: actual_sell[o.instrument]+=o.quantity-o.filled
    lots=db.execute(text('SELECT * FROM paper_lots WHERE account_id=:id ORDER BY acquired_session,id'),dict(id=a.id)).all()
    held=defaultdict(int);eligible=defaultdict(int);lot_buys=defaultdict(int)
    fill_by_id={str(f.id):f.payload for f in fills}
    for lot in lots:
        p=fill_by_id.get(str(lot.fill_id))
        if not p or p['side']!='buy' or p['quantity']!=lot.quantity or p['instrument']!=lot.instrument or p['session']!=lot.acquired_session or lot.sellable_session!=lot.acquired_session+1 or not 0<=lot.remaining<=lot.quantity:
            raise ValueError('PAPER_LOT_INTEGRITY')
        held[lot.instrument]+=lot.remaining;lot_buys[lot.instrument]+=lot.quantity
        if lot.sellable_session<=a.session: eligible[lot.instrument]+=lot.remaining
    # Independently replay eligible FIFO lots. Aggregate position equality alone
    # cannot detect a swapped old/new lot balance or a historical T+1 violation.
    expected_remaining={str(lot.id):lot.quantity for lot in lots}
    for fill in sorted(fills,key=lambda f:(f.session,order_by_id[str(f.order_id)].sequence)):
        p=fill.payload
        if p['side']!='sell': continue
        needed=p['quantity']
        for lot in lots:
            if lot.instrument!=p['instrument'] or lot.sellable_session>p['session']: continue
            take=min(needed,expected_remaining[str(lot.id)])
            expected_remaining[str(lot.id)]-=take;needed-=take
            if not needed: break
        if needed: raise ValueError('PAPER_LOT_INTEGRITY')
    if any(lot.remaining!=expected_remaining[str(lot.id)] for lot in lots): raise ValueError('PAPER_LOT_INTEGRITY')
    symbols=sorted({b['instrument_id'] for b in a.snapshot['bars']})
    for symbol in symbols:
        if (held[symbol]!=buy_qty[symbol]-sell_qty[symbol] or held[symbol]!=quantities[symbol] or lot_buys[symbol]!=buy_qty[symbol]
            or actual_sell[symbol]!=sell_reserved[symbol] or actual_sell[symbol]>eligible[symbol]): raise ValueError('PAPER_LOT_INTEGRITY')
    if actual_reserve!=reserve: raise ValueError('PAPER_LEDGER_INTEGRITY')
    return dict(config=config,reserved=reserve,held=held,eligible=eligible,sell_reserved=actual_sell,orders=current,lots=lots,head=previous)


def pending(db,identifier):
    return db.scalar(text("SELECT s.task_id FROM paper_steps s JOIN tasks t ON t.id=s.task_id WHERE s.account_id=:id AND t.status IN ('queued','running','cancel_requested') LIMIT 1"),dict(id=identifier))


def submit_order(db,space,user,identifier,key,body):
    a=get(db,space,user,identifier,True);book=audit_book(db,a)
    fingerprint=digest(body.model_dump(mode='json'))
    old=db.execute(text('SELECT id,input_hash FROM paper_orders WHERE account_id=:id AND client_order_id=:key'),dict(id=a.id,key=key)).first()
    if old:
        if old.input_hash!=fingerprint: raise ValueError('IDEMPOTENCY_CONFLICT')
        return str(old.id),False
    if pending(db,a.id): raise ValueError('PAPER_STEP_PENDING')
    if a.session>=last_session(a.snapshot): raise ValueError('PAPER_END_OF_DATA')
    if body.instrument not in set(snapshot_symbols(a.snapshot)): raise ValueError('PAPER_UNSUPPORTED_INSTRUMENT')
    if len(book['orders'])>=200 or sum(o.status in OPEN for o in book['orders'])>=50: raise ValueError('PAPER_ORDER_LIMIT')
    reserve=reserve_for(body.quantity,body.limit_price,book['config']) if body.side=='buy' else D(0)
    if reserve>a.cash-book['reserved']: raise ValueError('PAPER_INSUFFICIENT_CASH')
    if body.side=='sell' and body.quantity>book['eligible'][body.instrument]-book['sell_reserved'][body.instrument]: raise ValueError('PAPER_INSUFFICIENT_SELLABLE')
    order=db.scalar(text("INSERT INTO paper_orders(account_id,client_order_id,input_hash,request,instrument,side,quantity,limit_price,tif,submitted_session,status,reserved_cash) VALUES (:id,:key,:hash,CAST(:request AS jsonb),:symbol,:side,:qty,:price,:tif,:session,'open',:reserve) RETURNING id"),dict(id=a.id,key=key,hash=fingerprint,request=encoded(body.model_dump(mode='json')),symbol=body.instrument,side=body.side,qty=body.quantity,price=body.limit_price,tif=body.tif,session=a.session,reserve=reserve))
    ledger(db,a,'order_accepted',a.session,reserve=reserve,sell_reserve=body.quantity if body.side=='sell' else 0,instrument=body.instrument,order_id=order)
    audit_book(db,a)
    return str(order),True


def close_order(db,a,o,kind):
    db.execute(text('UPDATE paper_orders SET status=:status,reserved_cash=0 WHERE id=:id'),dict(id=o.id,status='cancelled' if kind=='order_cancelled' else 'expired'))
    ledger(db,a,kind,a.session,reserve=-o.reserved_cash,sell_reserve=-(o.quantity-o.filled) if o.side=='sell' else 0,instrument=o.instrument,order_id=o.id)


def cancel_order(db,space,user,identifier,order):
    a=get(db,space,user,identifier,True);audit_book(db,a)
    o=db.execute(text('SELECT * FROM paper_orders WHERE account_id=:a AND id=:id'),dict(a=a.id,id=order)).first()
    if not o: raise ValueError('PAPER_ORDER_MISSING')
    if o.status=='cancelled': return False
    if o.status not in OPEN: raise ValueError('PAPER_ORDER_TERMINAL')
    if pending(db,a.id): raise ValueError('PAPER_STEP_PENDING')
    close_order(db,a,o,'order_cancelled');audit_book(db,a)
    return True


def submit_step(db,space,user,identifier,key,body):
    a=get(db,space,user,identifier,True);audit_book(db,a)
    fingerprint=digest(dict(account=str(a.id),expected_session=body.expected_session))
    old=db.execute(text("SELECT id,input_hash FROM tasks WHERE workspace_id=:s AND owner_id=:u AND operation='paper_step' AND idempotency_key=:k"),dict(s=space,u=user,k=key)).first()
    if old:
        if old.input_hash!=fingerprint: raise ValueError('IDEMPOTENCY_CONFLICT')
        return str(old.id),False
    if pending(db,a.id): raise ValueError('PAPER_STEP_PENDING')
    if a.session!=body.expected_session: raise ValueError('PAPER_SESSION_CONFLICT')
    if a.session>=last_session(a.snapshot): raise ValueError('PAPER_END_OF_DATA')
    identifier=db.scalar(text("INSERT INTO tasks(workspace_id,owner_id,operation,idempotency_key,input_hash) VALUES (:s,:u,'paper_step',:key,:h) RETURNING id"),dict(s=space,u=user,key=key,h=fingerprint))
    db.execute(text('INSERT INTO paper_steps VALUES (:task,:account,:session,:hash)'),dict(task=identifier,account=a.id,session=a.session,hash=fingerprint))
    tasks.enqueue(db,identifier,1)
    return str(identifier),True


def execution_price(o,bar):
    if bar['suspended'] or bar['buy_blocked' if o.side=='buy' else 'sell_blocked']: return None
    opening=D(str(bar['open']))
    if o.side=='buy': return opening if opening<=o.limit_price else o.limit_price if D(str(bar['low']))<=o.limit_price else None
    return opening if opening>=o.limit_price else o.limit_price if D(str(bar['high']))>=o.limit_price else None


def execute_step(db,task):
    step=db.execute(text('SELECT s.*,t.workspace_id,t.owner_id,t.input_hash AS task_hash FROM paper_steps s JOIN tasks t ON t.id=s.task_id WHERE s.task_id=:id'),dict(id=task)).one()
    a=get(db,step.workspace_id,step.owner_id,step.account_id,True);book=audit_book(db,a)
    if step.input_hash!=step.task_hash or digest(dict(account=str(a.id),expected_session=step.expected_session))!=step.input_hash or a.session!=step.expected_session:
        raise ValueError('PAPER_SESSION_CONFLICT')
    index=a.session+1;day=a.snapshot['dates'][index];config=book['config']
    bars={b['instrument_id']:b for b in a.snapshot['bars'] if b['date']==day}
    capacity={s:int(D(b['volume'])*D(config['participation'])//100)*100 for s,b in bars.items()}
    cash=a.cash;filled=[]
    for o in book['orders']:
        if o.status not in OPEN: continue
        price=execution_price(o,bars[o.instrument]);qty=min(o.quantity-o.filled,capacity[o.instrument]) if price is not None else 0
        if qty:
            fee=fill_fee(o.side,price,qty,day,config,a.snapshot)
            delta=money(-qty*price-fee if o.side=='buy' else qty*price-fee)
            remaining=o.quantity-o.filled-qty
            new_reserve=reserve_for(remaining,o.limit_price,config) if o.side=='buy' else D(0)
            fill=str(uuid4())
            payload=dict(id=fill,order_id=str(o.id),session=index,date=day,instrument=o.instrument,side=o.side,quantity=qty,price=amount(price),fee=amount(fee),
                         snapshot_sha256=a.snapshot_sha256,rule_sha256=a.rule_sha256,bar_sha256=digest(bars[o.instrument]))
            db.execute(text('INSERT INTO paper_fills VALUES (:id,:a,:order,:session,CAST(:p AS jsonb),:hash)'),dict(id=fill,a=a.id,order=o.id,session=index,p=encoded(payload),hash=digest(payload)))
            if o.side=='buy':
                db.execute(text('INSERT INTO paper_lots VALUES (:id,:a,:fill,:symbol,:session,:sellable,:qty,:qty)'),dict(id=uuid4(),a=a.id,fill=fill,symbol=o.instrument,session=index,sellable=index+1,qty=qty))
            else:
                needed=qty
                for lot in db.execute(text('SELECT * FROM paper_lots WHERE account_id=:a AND instrument=:s AND sellable_session<=:n AND remaining>0 ORDER BY acquired_session,id FOR UPDATE'),dict(a=a.id,s=o.instrument,n=index)):
                    take=min(needed,lot.remaining)
                    db.execute(text('UPDATE paper_lots SET remaining=remaining-:take WHERE id=:id'),dict(take=take,id=lot.id))
                    needed-=take
                    if not needed: break
                if needed: raise ValueError('PAPER_INSUFFICIENT_SELLABLE')
            db.execute(text('UPDATE paper_orders SET filled=filled+:q,reserved_cash=:r,status=:status WHERE id=:id'),dict(id=o.id,q=qty,r=new_reserve,status='filled' if remaining==0 else 'partial'))
            ledger(db,a,'fill',index,cash=delta,reserve=new_reserve-o.reserved_cash,qty=qty if o.side=='buy' else -qty,
                   sell_reserve=-qty if o.side=='sell' else 0,instrument=o.instrument,order_id=o.id,fill_id=fill)
            capacity[o.instrument]-=qty;cash+=delta;filled.append(payload)
        if o.tif=='DAY' or index==last_session(a.snapshot):
            current=db.execute(text('SELECT * FROM paper_orders WHERE id=:id'),dict(id=o.id)).one()
            if current.status in OPEN:
                # DAY release belongs to the matching session, before its close.
                db.execute(text("UPDATE paper_orders SET status='expired',reserved_cash=0 WHERE id=:id"),dict(id=o.id))
                ledger(db,a,'order_expired',index,reserve=-current.reserved_cash,sell_reserve=-(current.quantity-current.filled) if current.side=='sell' else 0,instrument=o.instrument,order_id=o.id)
    db.execute(text('UPDATE paper_accounts SET cash=:cash,session=:n WHERE id=:id'),dict(id=a.id,cash=cash,n=index))
    ledger(db,a,'session_close',index)
    current=get(db,a.workspace_id,a.owner_id,a.id)
    check=audit_book(db,current)
    return dict(kind='paper_session',synthetic=not is_pit(a.snapshot),virtual_money=True,account_id=str(a.id),session=index,as_of=day,fills=filled,
                cash=amount(cash),reserved_cash=amount(check['reserved']),ledger_sha256=check['head'],snapshot_sha256=a.snapshot_sha256,rule_sha256=a.rule_sha256,
                limitations=a.snapshot.get('limitations',LIMITATIONS))


def read(db,space,user,identifier):
    # Shared read lock gives one consistent ledger/order/session snapshot under READ COMMITTED.
    a=db.execute(text('SELECT * FROM paper_accounts WHERE id=:id AND workspace_id=:s AND owner_id=:u FOR SHARE'),dict(id=identifier,s=space,u=user)).first()
    if not a: raise ValueError('PAPER_ACCOUNT_MISSING')
    book=audit_book(db,a);day=a.snapshot['dates'][a.session]
    visible=[b for b in a.snapshot['bars'] if b['date']==day]
    marks={b['instrument_id']:D(str(b['close'])) for b in visible}
    positions=[dict(instrument=s,quantity=book['held'][s],sellable=book['eligible'][s]-book['sell_reserved'][s],reserved=book['sell_reserved'][s],
                    market_value=amount(book['held'][s]*marks[s])) for s in sorted(marks)]
    serialized=[dict(id=str(o.id),client_order_id=str(o.client_order_id),sequence=o.sequence,instrument=o.instrument,side=o.side,quantity=o.quantity,filled=o.filled,
                     limit_price=amount(o.limit_price),tif=o.tif,status=o.status,reserved_cash=amount(o.reserved_cash),submitted_session=o.submitted_session) for o in book['orders'][-50:]][::-1]
    out=dict(id=str(a.id),name=a.name,synthetic=not is_pit(a.snapshot),virtual_money=True,currency='CNY',session=a.session,as_of=day,initial_cash=amount(a.initial_cash),cash=amount(a.cash),
                reserved_cash=amount(book['reserved']),available_cash=amount(a.cash-book['reserved']),equity=amount(a.cash+sum(book['held'][s]*marks[s] for s in marks)),
                positions=positions,orders=serialized,total_orders=len(book['orders']),bars=visible,rule=rule(db,space,a.rule_id),snapshot_sha256=a.snapshot_sha256,
                ledger_sha256=book['head'],pending_task_id=str(pending(db,a.id)) if pending(db,a.id) else None,can_advance=a.session<last_session(a.snapshot),
                limitations=a.snapshot.get('limitations',LIMITATIONS))
    if is_pit(a.snapshot):
        out['pit_dataset_id']=a.snapshot.get('pit_dataset_id')
        out['price_basis']=a.snapshot.get('price_basis')
    return out


def history(db,space,user,identifier,before=None,limit=50):
    read(db,space,user,identifier)
    rows=db.execute(text('SELECT seq,payload,sha256 FROM paper_ledger WHERE account_id=:id AND (CAST(:before AS integer) IS NULL OR seq<:before) ORDER BY seq DESC LIMIT :limit'),dict(id=identifier,before=before,limit=limit)).all()
    return dict(items=[dict(payload=r.payload,sha256=r.sha256) for r in rows],next_cursor=rows[-1].seq if len(rows)==limit else None)


def risk_metrics(db,space,user,identifier):
    """Deterministically replay the immutable paper_ledger to compute account drawdown & daily loss."""
    a=db.execute(text('SELECT * FROM paper_accounts WHERE id=:id AND workspace_id=:s AND owner_id=:u FOR SHARE'),dict(id=identifier,s=space,u=user)).first()
    if not a: raise ValueError('PAPER_ACCOUNT_MISSING')
    entries=db.execute(text('SELECT payload FROM paper_ledger WHERE account_id=:id ORDER BY seq'),dict(id=a.id)).all()
    dates=a.snapshot['dates']
    marks_by_date=defaultdict(dict)
    for b in a.snapshot['bars']:
        marks_by_date[b['date']][b['instrument_id']]=D(str(b['close']))

    cash=D(0);held=defaultdict(int)
    session_equities={0:D(a.initial_cash)}
    for row in entries:
        p=row.payload
        cash+=D(p['cash_delta'])
        if p.get('instrument'):
            held[p['instrument']]+=int(p['quantity_delta'])
        if p['kind']=='session_close':
            s=int(p['session'])
            day_marks=marks_by_date.get(dates[s],{})
            session_equities[s]=cash+sum(qty*day_marks.get(inst,D(0)) for inst,qty in held.items() if qty)

    cur_s=int(a.session)
    cur_marks=marks_by_date.get(dates[cur_s],{})
    cur_equity=cash+sum(qty*cur_marks.get(inst,D(0)) for inst,qty in held.items() if qty)
    session_equities[cur_s]=cur_equity

    ordered=[session_equities[s] for s in sorted(session_equities) if s<=cur_s]
    peak_session=0;peak_equity=D(a.initial_cash)
    for s in sorted(session_equities):
        if s<=cur_s and session_equities[s]>peak_equity:
            peak_equity=session_equities[s];peak_session=s
    prev_equity=session_equities.get(cur_s-1,D(a.initial_cash)) if cur_s>0 else D(a.initial_cash)

    drawdown=max(D(0),(peak_equity-cur_equity)/peak_equity) if peak_equity>0 else D(0)
    daily_loss=max(D(0),(prev_equity-cur_equity)/prev_equity) if prev_equity>0 else D(0)
    return dict(
        session=cur_s,
        equity=amount(cur_equity),
        peak_equity=amount(peak_equity),
        peak_session=peak_session,
        prev_equity=amount(prev_equity),
        drawdown=amount(drawdown),
        daily_loss=amount(daily_loss),
        sessions_observed=len(ordered),
    )

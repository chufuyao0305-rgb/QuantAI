"""paper routes (split out of app.py)."""
from fastapi import APIRouter
from api_core import *  # noqa: F401,F403

router = APIRouter()


@router.get('/api/v1/paper-rules')
def paper_rules(req:Request):
    def query(db,s,u):
        return dict(items=[paper.rule(db,s,i) for i in db.scalars(text('SELECT id FROM paper_rules WHERE workspace_id=:s ORDER BY created_at DESC,id LIMIT 50'),dict(s=s))]),200
    return paper_response(req,query)

@router.post('/api/v1/paper-rules')
def paper_create_rule(req:Request,body:paper.Rule):
    def save(db,s,u):
        result,created=paper.create_rule(db,s,u,body)
        return result,201 if created else 200
    return paper_response(req,save,write=True,rules=True)

@router.post('/api/v1/paper-accounts')
def paper_create_account(req:Request,body:paper.Account,idempotency_key:UUID=Header()):
    def save(db,s,u):
        result,created=paper.create_account(db,s,u,idempotency_key,body)
        return result,201 if created else 200
    return paper_response(req,save,write=True)

@router.get('/api/v1/paper-accounts')
def paper_accounts(req:Request,before:UUID|None=None,limit:int=Query(20,ge=1,le=50)):
    def query(db,s,u):
        items=[]
        for row in db.execute(text('SELECT id,name FROM paper_accounts WHERE workspace_id=:s AND owner_id=:u AND (CAST(:before AS uuid) IS NULL OR id<:before) ORDER BY id DESC LIMIT :limit'),dict(s=s,u=u,before=before,limit=limit)):
            try: paper.read(db,s,u,row.id);valid=True
            except ValueError: valid=False
            items.append(dict(id=str(row.id),name=row.name,integrity_valid=valid))
        return dict(items=items,next_cursor=items[-1]['id'] if len(items)==limit else None),200
    return paper_response(req,query)

@router.get('/api/v1/paper-accounts/{account_id}')
def paper_account(req:Request,account_id:UUID):
    return paper_response(req,lambda db,s,u:(paper.read(db,s,u,account_id),200))

@router.get('/api/v1/paper-accounts/{account_id}/ledger')
def paper_ledger(req:Request,account_id:UUID,before:int|None=Query(None,ge=1,le=2147483647),limit:int=Query(50,ge=1,le=100)):
    return paper_response(req,lambda db,s,u:(paper.history(db,s,u,account_id,before,limit),200))

@router.get('/api/v1/paper-accounts/{account_id}/export')
def paper_export(req:Request,account_id:UUID):
    def query(db,s,u):
        report=paper.read(db,s,u,account_id)
        entries=db.execute(text('SELECT payload,sha256 FROM paper_ledger WHERE account_id=:id ORDER BY seq'),dict(id=account_id))
        report['ledger']=[dict(payload=r.payload,sha256=r.sha256) for r in entries]
        report['fills']=[dict(payload=r.payload,sha256=r.sha256) for r in db.execute(text('SELECT payload,sha256 FROM paper_fills WHERE account_id=:id ORDER BY session,id'),dict(id=account_id))]
        report['all_orders']=[dict(id=str(o.id),client_order_id=str(o.client_order_id),sequence=o.sequence,input_hash=o.input_hash,request=o.request,status=o.status,filled=o.filled,
                                  submitted_session=o.submitted_session,reserved_cash=paper.amount(o.reserved_cash)) for o in paper.orders(db,account_id)]
        account=paper.get(db,s,u,account_id)
        report['visible_history']=[b for b in account.snapshot['bars'] if b['date']<=report['as_of']]
        return report,200
    return paper_response(req,query,download=True)

@router.post('/api/v1/paper-accounts/{account_id}/orders')
def paper_order(req:Request,account_id:UUID,body:paper.Order,idempotency_key:UUID=Header()):
    def save(db,s,u):
        identifier,created=paper.submit_order(db,s,u,account_id,idempotency_key,body)
        return dict(order_id=identifier,account=paper.read(db,s,u,account_id)),201 if created else 200
    return paper_response(req,save,write=True)

@router.get('/api/v1/paper-accounts/{account_id}/orders')
def paper_order_history(req:Request,account_id:UUID,before:int|None=Query(None,ge=1,le=9223372036854775807),limit:int=Query(50,ge=1,le=100)):
    def query(db,s,u):
        paper.read(db,s,u,account_id)
        rows=db.execute(text('SELECT * FROM paper_orders WHERE account_id=:a AND (CAST(:before AS bigint) IS NULL OR sequence<:before) ORDER BY sequence DESC LIMIT :limit'),dict(a=account_id,before=before,limit=limit)).all()
        items=[dict(id=str(o.id),sequence=o.sequence,instrument=o.instrument,side=o.side,quantity=o.quantity,filled=o.filled,
                    limit_price=paper.amount(o.limit_price),tif=o.tif,status=o.status,reserved_cash=paper.amount(o.reserved_cash)) for o in rows]
        return dict(items=items,next_cursor=rows[-1].sequence if len(rows)==limit else None),200
    return paper_response(req,query)

@router.post('/api/v1/paper-accounts/{account_id}/orders/{order_id}/cancel')
def paper_cancel(req:Request,account_id:UUID,order_id:UUID,body:PaperCancel):
    def save(db,s,u):
        paper.cancel_order(db,s,u,account_id,order_id)
        return paper.read(db,s,u,account_id),200
    return paper_response(req,save,write=True)

@router.post('/api/v1/paper-accounts/{account_id}/steps')
def paper_step(req:Request,account_id:UUID,body:paper.Step,idempotency_key:UUID=Header()):
    def save(db,s,u):
        task,created=paper.submit_step(db,s,u,account_id,idempotency_key,body)
        return dict(task_id=task),202 if created else 200
    return paper_response(req,save,write=True)

@router.post('/api/v1/paper-accounts/{account_id}/sync')
def paper_sync(req:Request,account_id:UUID):
    return paper_response(req,lambda db,s,u:(paper.sync_forward(db,s,u,account_id),200),write=True)

@router.get('/api/v1/paper-accounts/{account_id}/performance')
def paper_performance(req:Request,account_id:UUID):
    return paper_response(req,lambda db,s,u:(paper.performance(db,s,u,account_id),200))

@router.get('/api/v1/paper-accounts/{account_id}/risk')
def paper_risk(req:Request,account_id:UUID):
    return paper_response(req,lambda db,s,u:(paper.risk_metrics(db,s,u,account_id),200))

"""portfolio routes (split out of app.py)."""
from fastapi import APIRouter
from api_core import *  # noqa: F401,F403

router = APIRouter()


@router.post('/api/v1/portfolios')
def create_portfolio(req:Request,body:portfolios.Portfolio,idempotency_key:UUID=Header()):
    def save(db,s,u):
        result,created=portfolios.create(db,s,u,idempotency_key,body)
        return result,201 if created else 200
    return portfolio_response(req,save,write=True)

@router.get('/api/v1/portfolios')
def list_portfolios(req:Request):
    def query(db,s,u):
        items=[]
        for row in db.execute(text('SELECT id,name,account_id FROM portfolios WHERE workspace_id=:s AND owner_id=:u ORDER BY created_at DESC,id LIMIT 20'),dict(s=s,u=u)):
            extra={}
            try:
                info=portfolios.describe(db,s,u,row.id);valid=True
                extra=dict(account_name=info.get('account_name'),as_of=info.get('as_of'),equity=info.get('equity'),
                           cash=info.get('cash'),latest_target_id=info.get('latest_target_id'),
                           holdings_count=len(info.get('holdings') or []),price_basis=info.get('price_basis'))
            except (ValueError,OSError): valid=False
            items.append(dict(id=str(row.id),name=row.name,account_id=str(row.account_id),integrity_valid=valid,**extra))
        return dict(items=items),200
    return portfolio_response(req,query)

@router.get('/api/v1/portfolios/{portfolio_id}')
def read_portfolio(req:Request,portfolio_id:UUID):
    return portfolio_response(req,lambda db,s,u:(portfolios.describe(db,s,u,portfolio_id),200))

@router.post('/api/v1/portfolios/{portfolio_id}/targets')
def create_portfolio_target(req:Request,portfolio_id:UUID,body:portfolios.Target,idempotency_key:UUID=Header()):
    def save(db,s,u):
        result,created=portfolios.create_target(db,s,u,portfolio_id,idempotency_key,body)
        return result,201 if created else 200
    return portfolio_response(req,save,write=True)

@router.get('/api/v1/portfolios/{portfolio_id}/targets')
def list_portfolio_targets(req:Request,portfolio_id:UUID):
    def query(db,s,u):
        portfolios.get(db,s,u,portfolio_id)
        items=[]
        for row in db.execute(text('SELECT id,ordinal FROM portfolio_targets WHERE portfolio_id=:id ORDER BY ordinal DESC LIMIT 50'),dict(id=portfolio_id)):
            try: v=portfolios.target(db,s,u,row.id);valid=True
            except (ValueError,OSError): v=None;valid=False
            items.append(dict(id=str(row.id),ordinal=row.ordinal,integrity_valid=valid,version=v))
        return dict(items=items),200
    return portfolio_response(req,query)

@router.get('/api/v1/portfolio-targets/{target_id}')
def read_portfolio_target(req:Request,target_id:UUID):
    return portfolio_response(req,lambda db,s,u:(portfolios.target(db,s,u,target_id),200))

@router.post('/api/v1/portfolios/{portfolio_id}/plans')
def create_rebalance_plan(req:Request,portfolio_id:UUID,body:portfolios.Proposal,idempotency_key:UUID=Header()):
    def save(db,s,u):
        result,created=portfolios.create_plan(db,s,u,portfolio_id,idempotency_key,body)
        return result,201 if created else 200
    return portfolio_response(req,save,write=True)

@router.get('/api/v1/portfolios/{portfolio_id}/risk')
def read_portfolio_risk(req: Request, portfolio_id: UUID):
    import portfolio_risk
    return portfolio_response(req, lambda db, s, u: (portfolio_risk.analyze_portfolio(db, s, u, portfolio_id), 200))

@router.get('/api/v1/portfolios/{portfolio_id}/optimize')
def read_portfolio_optimization(req: Request, portfolio_id: UUID,
                                method: Literal['risk_parity', 'min_variance'] = 'risk_parity',
                                max_weight: float = Query(0.5, gt=0, le=1)):
    import portfolio_risk
    return portfolio_response(req, lambda db, s, u: (
        portfolio_risk.optimize_portfolio(db, s, u, portfolio_id, method, max_weight), 200))

@router.get('/api/v1/portfolios/{portfolio_id}/attribution')
def read_portfolio_attribution(req: Request, portfolio_id: UUID,
                               benchmark: Literal['000300', '000905', '000016', '000852'] = '000300',
                               fetch: bool = False):
    import portfolio_risk
    return portfolio_response(req, lambda db, s, u: (
        portfolio_risk.attribute_portfolio(db, s, u, portfolio_id, benchmark_code=benchmark, allow_fetch=fetch), 200))

@router.get('/api/v1/portfolios/{portfolio_id}/plans')
def list_rebalance_plans(req:Request,portfolio_id:UUID,before:UUID|None=None,limit:int=Query(20,ge=1,le=50)):
    def query(db,s,u):
        portfolios.get(db,s,u,portfolio_id);items=[]
        rows=db.execute(text('SELECT id FROM rebalance_plans WHERE portfolio_id=:p AND (CAST(:before AS uuid) IS NULL OR id<:before) ORDER BY id DESC LIMIT :limit'),dict(p=portfolio_id,before=before,limit=limit))
        for row in rows:
            try: v=portfolios.read_plan(db,s,u,row.id);valid=True
            except (ValueError,OSError): v=None;valid=False
            items.append(dict(id=str(row.id),status=v['status'] if v else 'invalid',integrity_valid=valid))
        return dict(items=items,next_cursor=items[-1]['id'] if len(items)==limit else None),200
    return portfolio_response(req,query)

@router.get('/api/v1/rebalance-plans/{plan_id}')
def read_rebalance_plan(req:Request,plan_id:UUID):
    return portfolio_response(req,lambda db,s,u:(portfolios.read_plan(db,s,u,plan_id),200))

@router.get('/api/v1/rebalance-plans/{plan_id}/export')
def export_rebalance_plan(req:Request,plan_id:UUID):
    return portfolio_response(req,lambda db,s,u:(portfolios.read_plan(db,s,u,plan_id),200),download=True)

@router.post('/api/v1/rebalance-plans/{plan_id}/confirm')
def confirm_rebalance_plan(req:Request,plan_id:UUID,body:portfolios.Confirmation,idempotency_key:UUID=Header()):
    def save(db,s,u):
        result,created=portfolios.confirm(db,s,u,plan_id,idempotency_key,body)
        return result,201 if created else 200
    return portfolio_response(req,save,write=True)

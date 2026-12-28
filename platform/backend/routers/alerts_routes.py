"""alerts routes (split out of app.py)."""
from fastapi import APIRouter
from api_core import *  # noqa: F401,F403
from api_core import _webhook_response  # private helper: star import does not export underscore names

router = APIRouter()


@router.post('/api/v1/news-imports')
def import_synthetic_news(req:Request,body:news_alerts.Import,idempotency_key:UUID=Header()):
    def save(db,s,u):
        task,created=news_alerts.submit_import(db,s,u,idempotency_key,body)
        return dict(task_id=task),202 if created else 200
    return m4c_response(req,save,True,True)

NEWS_INSTRUMENT=r'^(SYNTH_[0-3]|CN:(SH|SZ|BJ):\d{6})$'
NEWS_EVENT_TYPES=Literal['risk_regulatory','earnings','ma_restructure','buyback','dividend','stake_change','contract_order','macro_policy','governance','general']


@router.get('/api/v1/news')
def list_news(req:Request,as_of:datetime|None=None,instrument:str|None=Query(None,pattern=NEWS_INSTRUMENT),
              label:Literal['positive','negative','mixed','neutral','unassessed']|None=None,before:UUID|None=None,limit:int=Query(20,ge=1,le=50),
              source:Literal['cls','wallstreetcn','cninfo','eastmoney','publisher-a','publisher-b']|None=None,
              event_type:NEWS_EVENT_TYPES|None=None,impact:Literal['high','medium','low']|None=None,
              q:str|None=Query(None,min_length=1,max_length=40),since:datetime|None=None,public_only:bool=False):
    import news_entity_linker,news_insights
    def load(db,s,u):
        data=news_alerts.news(db,s,u,as_of,instrument,label,before,limit,source=source,event_type=event_type,impact=impact,query=q,since=since,public_only=public_only)
        ids=[entry['id'] for entry in data['items']]
        names=news_entity_linker.instrument_names([i for entry in data['items'] for i in entry['content']['instruments']],db=db,workspace_id=s)
        return dict(data,names=names,reviews=news_insights.reviews_for(db,s,u,ids)),200
    return m4c_response(req,load,news=True)

@router.get('/api/v1/news/topics')
def list_news_topics(req: Request, as_of: datetime | None = None, days: int | None = Query(None, ge=1, le=365)):
    return m4c_response(req, lambda db, s, u: (news_alerts.topics(db, s, u, as_of, days), 200), news=True)

@router.get('/api/v1/news/insights')
def news_insights_series(req: Request, as_of: datetime | None = None, instrument: str | None = Query(None, pattern=NEWS_INSTRUMENT),
                         days: int = Query(30, ge=1, le=180)):
    import news_insights
    return m4c_response(req, lambda db, s, u: (news_insights.insights(db, s, u, as_of, instrument, days), 200), news=True)

@router.get('/api/v1/news/event-study')
def news_event_study(req: Request, instrument: str = Query(..., pattern=r'^CN:(SH|SZ|BJ):\d{6}$'), as_of: datetime | None = None,
                     days: int = Query(180, ge=7, le=365)):
    import news_insights
    return m4c_response(req, lambda db, s, u: (news_insights.event_study(db, s, u, instrument, as_of, days), 200), news=True)

@router.get('/api/v1/news/collection')
def news_collection_status(req: Request):
    import news_insights
    return m4c_response(req, lambda db, s, u: (news_insights.collection_status(db, s, u), 200), news=True)

@router.post('/api/v1/news/extract-events')
def extract_news_events(req: Request, body: dict):
    import news_events
    def analyze(db, space, user):
        raw_items = body.get('items') if isinstance(body, dict) else None
        if isinstance(raw_items, list):
            return news_events.extract_events_batch(raw_items[:50]), 200
        as_of_raw = body.get('as_of') if isinstance(body, dict) else None
        as_of_dt = datetime.fromisoformat(as_of_raw) if isinstance(as_of_raw, str) and as_of_raw else None
        instrument = body.get('instrument') if isinstance(body, dict) else None
        limit = min(50, max(1, int(body.get('limit', 30)))) if isinstance(body, dict) else 30
        fetched = news_alerts.news(db, space, user, as_of_dt, instrument, None, None, limit)
        return news_events.extract_events_batch(fetched.get('items', [])), 200
    return m4c_response(req, analyze, news=True)

@router.get('/api/v1/news/{item_id}')
def read_news(req:Request,item_id:UUID,as_of:datetime|None=None):
    return m4c_response(req,lambda db,s,u:(news_alerts.item(db,s,u,item_id,as_of),200),news=True)

@router.post('/api/v1/news/{item_id}/ai-review')
def review_news(req: Request, item_id: UUID):
    import news_insights
    def save(db, s, u):
        review, created = news_insights.ai_review(db, s, u, item_id)
        return review, 201 if created else 200
    return m4c_response(req, save, True, True)

@router.get('/api/v1/news/{item_id}/export')
def export_news(req:Request,item_id:UUID,as_of:datetime|None=None):
    return m4c_response(req,lambda db,s,u:(news_alerts.item(db,s,u,item_id,as_of),200),news=True,download=True)

@router.post('/api/v1/alert-rules')
def create_alert_rule(req:Request,body:news_alerts.NewRule,idempotency_key:UUID=Header()):
    def save(db,s,u):
        result,created=news_alerts.create_rule(db,s,u,idempotency_key,body)
        return result,201 if created else 200
    return m4c_response(req,save,True)

@router.get('/api/v1/alert-rules')
def list_alert_rules(req:Request):
    def query(db,s,u):
        items=[]
        for row in db.execute(text('SELECT id,name FROM alert_rules WHERE workspace_id=:s AND owner_id=:u ORDER BY created_at DESC,id LIMIT 20'),dict(s=s,u=u)):
            try: value=news_alerts.describe_rule(db,s,u,row.id);valid=True
            except (ValueError,OSError): value=None;valid=False
            items.append(dict(id=str(row.id),name=row.name,rule=value,integrity_valid=valid))
        return dict(items=items),200
    return m4c_response(req,query)

@router.get('/api/v1/alert-rules/{rule_id}')
def read_alert_rule(req:Request,rule_id:UUID):
    return m4c_response(req,lambda db,s,u:(news_alerts.describe_rule(db,s,u,rule_id),200))

@router.post('/api/v1/alert-rules/{rule_id}/versions')
def create_alert_version(req:Request,rule_id:UUID,body:news_alerts.Version,idempotency_key:UUID=Header()):
    def save(db,s,u):
        result,created=news_alerts.create_version(db,s,u,rule_id,idempotency_key,body)
        return result,201 if created else 200
    return m4c_response(req,save,True)

@router.put('/api/v1/alert-rules/{rule_id}/control')
def control_alert_rule(req:Request,rule_id:UUID,body:news_alerts.Control):
    return m4c_response(req,lambda db,s,u:(news_alerts.control(db,s,u,rule_id,body),200),True)

@router.post('/api/v1/alert-evaluations')
def create_alert_evaluation(req:Request,body:news_alerts.Evaluation,idempotency_key:UUID=Header()):
    def save(db,s,u):
        task,created=news_alerts.submit_evaluation(db,s,u,idempotency_key,body)
        return dict(task_id=task),202 if created else 200
    return m4c_response(req,save,True)

@router.get('/api/v1/alert-evaluations')
def list_alert_evaluations(req:Request,before:UUID|None=None,limit:int=Query(20,ge=1,le=50)):
    def query(db,s,u):
        items=[]
        for row in db.execute(text('SELECT t.id,t.status FROM tasks t JOIN alert_evaluations e ON e.task_id=t.id WHERE t.workspace_id=:s AND t.owner_id=:u AND (CAST(:b AS uuid) IS NULL OR t.id<:b) ORDER BY t.id DESC LIMIT :limit'),dict(s=s,u=u,b=before,limit=limit)):
            try: news_alerts.read_evaluation(db,s,u,row.id);valid=True
            except (ValueError,OSError): valid=False
            items.append(dict(task_id=str(row.id),status=row.status,integrity_valid=valid))
        return dict(items=items,next_cursor=items[-1]['task_id'] if len(items)==limit else None),200
    return m4c_response(req,query)

@router.get('/api/v1/alert-evaluations/{task_id}')
def read_alert_evaluation(req:Request,task_id:UUID):
    return m4c_response(req,lambda db,s,u:(news_alerts.read_evaluation(db,s,u,task_id),200))

@router.get('/api/v1/alert-evaluations/{task_id}/export')
def export_alert_evaluation(req:Request,task_id:UUID):
    return m4c_response(req,lambda db,s,u:(news_alerts.read_evaluation(db,s,u,task_id),200),download=True)

@router.get('/api/v1/alerts')
def list_alerts(req:Request,before:UUID|None=None,limit:int=Query(20,ge=1,le=50),unacknowledged:bool=False):
    def query(db,s,u):
        items=[]
        for row in db.execute(text('SELECT id FROM alerts WHERE workspace_id=:s AND owner_id=:u AND (NOT :unread OR acknowledged_at IS NULL) AND (CAST(:b AS uuid) IS NULL OR id<:b) ORDER BY id DESC LIMIT :limit'),dict(s=s,u=u,unread=unacknowledged,b=before,limit=limit)):
            try: value=news_alerts.read_alert(db,s,u,row.id);valid=True
            except (ValueError,OSError): value=None;valid=False
            items.append(dict(id=str(row.id),alert=value,integrity_valid=valid))
        return dict(items=items,next_cursor=items[-1]['id'] if len(items)==limit else None),200
    return m4c_response(req,query)

@router.get('/api/v1/alerts/{alert_id}')
def read_alert(req:Request,alert_id:UUID):
    return m4c_response(req,lambda db,s,u:(news_alerts.read_alert(db,s,u,alert_id),200))

@router.post('/api/v1/alerts/{alert_id}/acknowledge')
def acknowledge_alert(req:Request,alert_id:UUID,body:M4CEmpty):
    return m4c_response(req,lambda db,s,u:(news_alerts.acknowledge(db,s,u,alert_id),200),True)

@router.post('/api/v1/notification-deliveries/{delivery_id}/retry')
def retry_notification(req:Request,delivery_id:UUID,body:news_alerts.Retry,idempotency_key:UUID=Header()):
    def save(db,s,u):
        task,created=news_alerts.retry_delivery(db,s,u,delivery_id,idempotency_key,body)
        return dict(task_id=task),202 if created else 200
    return m4c_response(req,save,True)

@router.get('/api/v1/notifications')
def list_notifications(req:Request,before:UUID|None=None,limit:int=Query(20,ge=1,le=50),unread:bool=False):
    def query(db,s,u):
        items=[]
        for row in db.execute(text('SELECT id FROM notifications WHERE workspace_id=:s AND owner_id=:u AND (NOT :unread OR read_at IS NULL) AND (CAST(:b AS uuid) IS NULL OR id<:b) ORDER BY id DESC LIMIT :limit'),dict(s=s,u=u,unread=unread,b=before,limit=limit)):
            try: value=news_alerts.read_notification(db,s,u,row.id);valid=True
            except (ValueError,OSError): value=None;valid=False
            items.append(dict(id=str(row.id),notification=value,integrity_valid=valid))
        return dict(items=items,next_cursor=items[-1]['id'] if len(items)==limit else None),200
    return m4c_response(req,query)

@router.get('/api/v1/notifications/{notification_id}')
def read_notification(req:Request,notification_id:UUID):
    return m4c_response(req,lambda db,s,u:(news_alerts.read_notification(db,s,u,notification_id),200))

@router.post('/api/v1/notifications/{notification_id}/read')
def mark_notification_read(req:Request,notification_id:UUID,body:M4CEmpty):
    return m4c_response(req,lambda db,s,u:(news_alerts.read_notification(db,s,u,notification_id,True),200),True)

@router.get('/api/v1/alert-webhooks')
def list_alert_webhooks(req: Request):
    import alert_webhooks
    return _webhook_response(req, lambda db, s, u: (dict(items=alert_webhooks.list_webhooks(db, s)), 200))

@router.post('/api/v1/alert-webhooks')
def create_alert_webhook(req: Request, body: dict):
    import alert_webhooks
    try:
        parsed = alert_webhooks.CreateWebhook(**body)
    except Exception:
        return reply(req, status=422, code='WEBHOOK_INVALID_PAYLOAD')
    return _webhook_response(req, lambda db, s, u: (alert_webhooks.create_webhook(db, s, u, parsed), 201), write=True)

@router.patch('/api/v1/alert-webhooks/{webhook_id}')
@router.put('/api/v1/alert-webhooks/{webhook_id}')
def toggle_alert_webhook(req: Request, webhook_id: UUID, body: dict):
    import alert_webhooks
    try:
        parsed = alert_webhooks.ToggleWebhook(**body)
    except Exception:
        return reply(req, status=422, code='WEBHOOK_INVALID_PAYLOAD')
    return _webhook_response(req, lambda db, s, u: (alert_webhooks.toggle_webhook(db, s, webhook_id, parsed), 200), write=True)

@router.delete('/api/v1/alert-webhooks/{webhook_id}')
def delete_alert_webhook(req: Request, webhook_id: UUID):
    import alert_webhooks
    def do_del(db, s, u):
        alert_webhooks.delete_webhook(db, s, webhook_id)
        return dict(deleted=True, id=str(webhook_id)), 200
    return _webhook_response(req, do_del, write=True)

@router.post('/api/v1/alert-webhooks/{webhook_id}/test')
def test_alert_webhook(req: Request, webhook_id: UUID):
    import alert_webhooks
    return _webhook_response(req, lambda db, s, u: (alert_webhooks.send_test(db, s, webhook_id), 200), write=True)


@router.get('/api/v1/signals/daily')
def list_daily_signals(req: Request, limit: int = Query(20, ge=1, le=100)):
    import daily_signals
    def lookup(db, space, user):
        return reply(req, dict(items=daily_signals.list_digests(db, space, limit=limit)))
    return authenticated(req, 'daily_signals_list', task_handler=lookup, permission='strategies.read')


@router.post('/api/v1/signals/daily/run')
def run_daily_signals(req: Request, body: dict | None = None):
    import daily_signals
    try:
        parsed = daily_signals.DailySignalRunRequest(**(body or {}))
    except Exception:
        return reply(req, status=422, code='INVALID_SIGNAL_REQUEST')
    def execute(db, space, user):
        try:
            res = daily_signals.run_pipeline(
                db, space, user,
                strategy_ids=parsed.strategy_ids,
                top_n=parsed.top_n,
                universe_size=parsed.universe_size,
                as_of=parsed.as_of,
                run_deployments=parsed.run_deployments,
                push_webhook=parsed.push_webhook,
                include_ai_brief=parsed.include_ai_brief,
            )
        except ValueError as err:
            return reply(req, status=409, code=str(err))
        audit(db, req, 'daily_signals_run', user, space)
        return reply(req, res, 200)
    return authenticated(req, 'daily_signals_run', task_handler=execute, permission='strategies.manage')


@router.post('/api/v1/signals/daily/{digest_id}/execute-paper')
def execute_daily_rebalance_on_paper(req: Request, digest_id: UUID, body: dict | None = None):
    import daily_signals
    try:
        parsed = daily_signals.ExecuteRebalancePaperRequest(**(body or {}))
    except Exception:
        return reply(req, status=422, code='INVALID_PAPER_EXECUTE_REQUEST')
    def execute(db, space, user):
        try:
            res = daily_signals.execute_rebalance_on_paper(
                db, space, user,
                digest_id=digest_id,
                account_id=parsed.account_id,
                advance_session=parsed.advance_session,
                price_slippage_pct=parsed.price_slippage_pct,
            )
        except ValueError as err:
            code = str(err)
            status = 404 if code in ('DIGEST_NOT_FOUND', 'PAPER_ACCOUNT_MISSING') else 409
            return reply(req, status=status, code=code)
        audit(db, req, 'daily_signals_execute_paper', user, space)
        return reply(req, res, 200)
    return authenticated(req, 'daily_signals_execute_paper', task_handler=execute, permission='paper.manage')


@router.post('/api/v1/signals/intraday/scan')
def scan_intraday_signals(req: Request, body: dict | None = None):
    import intraday_monitor
    try:
        parsed = intraday_monitor.IntradayScanRequest(**(body or {}))
    except Exception:
        return reply(req, status=422, code='INVALID_INTRADAY_REQUEST')
    def execute(db, space, user):
        res = intraday_monitor.run_scan(
            db, space, user,
            drop_pct=parsed.drop_pct,
            surge_pct=parsed.surge_pct,
            stop_loss_prices=parsed.stop_loss_prices,
            take_profit_prices=parsed.take_profit_prices,
            auto_cost_stop_loss_pct=parsed.auto_cost_stop_loss_pct,
            trailing_stop_pct=parsed.trailing_stop_pct,
            trailing_lookback_days=parsed.trailing_lookback_days,
            max_codes=parsed.max_codes,
            push_webhook=parsed.push_webhook,
            force=parsed.force,
        )
        audit(db, req, 'intraday_monitor_scan', user, space)
        return reply(req, res, 200)
    return authenticated(req, 'intraday_monitor_scan', task_handler=execute, permission='strategies.manage')


@router.get('/api/v1/signals/intraday/logs')
def list_intraday_logs(req: Request, limit: int = Query(50, ge=1, le=200)):
    import intraday_monitor
    def lookup(db, space, user):
        return reply(req, dict(items=intraday_monitor.list_intraday_logs(db, space, limit=limit)))
    return authenticated(req, 'intraday_monitor_logs', task_handler=lookup, permission='strategies.read')


@router.get('/api/v1/signals/intraday/holdings')
def list_intraday_holdings(req: Request):
    import intraday_monitor
    def lookup(db, space, user):
        basis = intraday_monitor.resolve_paper_cost_basis(db, space, user)
        return reply(req, dict(items=list(basis.values())))
    return authenticated(req, 'intraday_monitor_holdings', task_handler=lookup, permission='strategies.read')


@router.get('/api/v1/reports/weekly-review/preview')
def preview_weekly_review(
    req: Request,
    lookback_sessions: int = Query(5, ge=1, le=30),
    benchmark_code: str = Query('000300', pattern=r'^(000300|000905|000016|000852)$'),
    include_ai_summary: bool = Query(False),
):
    import weekly_review
    def lookup(db, space, user):
        return reply(req, weekly_review.generate_weekly_review(
            db, space, user,
            lookback_sessions=lookback_sessions,
            benchmark_code=benchmark_code,
            push_webhook=False,
            include_ai_summary=include_ai_summary,
        ))
    return authenticated(req, 'weekly_review_preview', task_handler=lookup, permission='strategies.read')


@router.post('/api/v1/reports/weekly-review/run')
def run_weekly_review(req: Request, body: dict | None = None):
    import weekly_review
    try:
        parsed = weekly_review.WeeklyReviewRequest(**(body or {}))
    except Exception:
        return reply(req, status=422, code='INVALID_WEEKLY_REVIEW_REQUEST')
    def execute(db, space, user):
        res = weekly_review.generate_weekly_review(
            db, space, user,
            lookback_sessions=parsed.lookback_sessions,
            benchmark_code=parsed.benchmark_code,
            push_webhook=parsed.push_webhook,
            include_ai_summary=parsed.include_ai_summary,
        )
        audit(db, req, 'weekly_review_run', user, space)
        return reply(req, res, 200)
    return authenticated(req, 'weekly_review_run', task_handler=execute, permission='strategies.manage')

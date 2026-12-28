"""Workspace usage ledger and bounded credential checks; never return provider bodies."""
from decimal import Decimal
import os
import httpx
from sqlalchemy import text
import live_model_budget as live_budget
import model_catalog
import model_replay


def connectivity(provider):
    from live_model_budget import require_enabled
    try:
        require_enabled()
    except ValueError as error:
        code = 'DEEPSEEK_ENDPOINT_INVALID' if str(error) == 'DEEPSEEK_ENDPOINT_INVALID' else 'DEEPSEEK_DISABLED'
        return dict(ok=False, code=code, inference_tested=False)
    try:
        # Fixed origin, no redirects, no retries, no inference or token charges.
        with httpx.Client(timeout=8, follow_redirects=False, trust_env=False) as client:
            response = client.get(model_catalog.base_url() + '/models',
                                  headers={'Authorization': 'Bearer ' + os.environ['DEEPSEEK_API_KEY']})
        code = ('PROVIDER_READY' if response.status_code == 200 else
                'PROVIDER_AUTH_FAILED' if response.status_code in (401, 403) else 'PROVIDER_UNAVAILABLE')
        return dict(ok=code == 'PROVIDER_READY', code=code, inference_tested=False)
    except httpx.HTTPError:
        return dict(ok=False, code='PROVIDER_UNAVAILABLE', inference_tested=False)


def usage(db, space, model=None, member=None, task=None, offset=0):
    params = dict(space=space, model=model, member=member, task=task, offset=offset)
    rows = db.execute(text("""
      SELECT t.id task_id,t.owner_id,t.status task_status,t.created_at,
        a.inputs->>'model_config_version_id' model_id, a.inputs->>'mode' run_mode,
        CASE WHEN a.inputs->>'mode' IN ('deepseek_live','replay') THEN coalesce(a.inputs->>'provider_model','deepseek-flash')
             ELSE 'contract-fixture-v1' END model,
        b.status,b.amount reserved,b.actual,l.amount live_amount,l.input_tokens,l.output_tokens,l.settlement
      FROM tasks t JOIN analysis_runs a ON a.task_id=t.id
      JOIN budget_reservations b ON b.id=a.reservation_id
      LEFT JOIN live_model_calls l ON l.task_id=t.id
      WHERE t.workspace_id=:space
        AND (CAST(:model AS text) IS NULL OR a.inputs->>'model_config_version_id'=:model)
        AND (CAST(:member AS uuid) IS NULL OR t.owner_id=CAST(:member AS uuid))
        AND (CAST(:task AS uuid) IS NULL OR t.id=CAST(:task AS uuid))
      ORDER BY t.created_at DESC,t.id LIMIT 51 OFFSET :offset
    """), params).all()
    items = []
    for r in rows[:50]:
        live = r.live_amount is not None
        pending = r.live_amount if live and r.settlement is None else r.reserved if not live and r.status == 'pending' else 0
        actual = r.live_amount if live and r.settlement is not None else r.actual if not live and r.status == 'settled' else 0
        items.append(dict(task_id=str(r.task_id), member_id=str(r.owner_id), model_id=r.model_id,
                          model=r.model, mode=r.run_mode, status=r.task_status, created_at=r.created_at.isoformat(),
                          pending=str(pending), actual=str(actual or 0), input_tokens=r.input_tokens,
                          output_tokens=r.output_tokens, settlement=r.settlement))
    return dict(items=items, next_offset=offset+50 if len(rows)>50 else None, live_cap=live_cap(db))


def live_cap(db):
    # Global cap is shared across workspaces; expose totals only, never other tasks.
    cap = db.execute(text(f"""SELECT
       coalesce(sum(amount) FILTER (WHERE settlement IS NOT NULL),0) actual,
       coalesce(sum(amount) FILTER (WHERE settlement IS NULL),0) pending
       FROM live_model_calls WHERE created_at >= {live_budget.MONTH_START}""")).one()
    return dict(limit=str(live_budget.LIMIT), actual=str(cap.actual), pending=str(cap.pending),
                remaining=str(max(Decimal(0), live_budget.LIMIT - cap.actual - cap.pending)),
                period=live_budget.BUDGET_TIMEZONE, scope='all_workspaces')


STALE_MINUTES = 30


def summary(db, space):
    """Current-month live spend of one workspace by source and day; unsettled holds past STALE_MINUTES are flagged."""
    params = dict(space=space, stale=STALE_MINUTES)
    month = f"workspace_id=:space AND created_at >= {live_budget.MONTH_START}"
    sources = db.execute(text(f"""SELECT source, count(*) calls,
        count(*) FILTER (WHERE settlement IS NULL) pending_calls,
        count(*) FILTER (WHERE settlement='peak_hold') peak_hold_calls,
        coalesce(sum(amount) FILTER (WHERE settlement IS NOT NULL),0) actual,
        coalesce(sum(amount) FILTER (WHERE settlement IS NULL),0) pending,
        coalesce(sum(input_tokens),0) input_tokens, coalesce(sum(output_tokens),0) output_tokens
        FROM live_model_calls WHERE {month}
        GROUP BY source ORDER BY sum(amount) DESC, source"""), params).all()
    days = db.execute(text(f"""SELECT (created_at AT TIME ZONE 'Asia/Shanghai')::date AS day, count(*) calls,
        coalesce(sum(amount),0) amount
        FROM live_model_calls WHERE {month} GROUP BY 1 ORDER BY 1"""), params).all()
    stale = db.execute(text("""SELECT count(*) n, coalesce(sum(amount),0) amount, min(created_at) oldest
        FROM live_model_calls WHERE workspace_id=:space AND settlement IS NULL
        AND created_at < now() - make_interval(mins => :stale)"""), params).one()
    recordings = db.execute(text(f"""SELECT kind, count(*) n FROM model_call_recordings
        WHERE {month} AND transport=:transport GROUP BY kind ORDER BY kind"""),
        dict(params, transport=model_replay.transport())).all()
    replays = db.execute(text(f"""SELECT count(*) n FROM analysis_runs a JOIN tasks t ON t.id=a.task_id
        WHERE t.workspace_id=:space AND t.created_at >= {live_budget.MONTH_START}
        AND a.inputs->>'mode'='replay'"""), params).scalar()
    total_actual = sum((r.actual for r in sources), Decimal(0))
    total_pending = sum((r.pending for r in sources), Decimal(0))
    return dict(
        currency='CNY', period='calendar_month_asia_shanghai', timezone=live_budget.BUDGET_TIMEZONE,
        price_version=live_budget.PRICE_VERSION,
        totals=dict(calls=sum(r.calls for r in sources), actual=str(total_actual), pending=str(total_pending),
                    input_tokens=sum(int(r.input_tokens) for r in sources),
                    output_tokens=sum(int(r.output_tokens) for r in sources)),
        by_source=[dict(source=r.source, calls=r.calls, pending_calls=r.pending_calls,
                        peak_hold_calls=r.peak_hold_calls, actual=str(r.actual), pending=str(r.pending),
                        input_tokens=int(r.input_tokens), output_tokens=int(r.output_tokens)) for r in sources],
        daily=[dict(day=r.day.isoformat(), calls=r.calls, amount=str(r.amount)) for r in days],
        stale_pending=dict(count=stale.n, amount=str(stale.amount), threshold_minutes=STALE_MINUTES,
                           oldest_at=stale.oldest.isoformat() if stale.oldest else None),
        live_cap=live_cap(db),
        external_calls_enabled=live_calls_enabled(),
        replay=dict(recordings={r.kind: r.n for r in recordings}, analysis_replays=int(replays or 0)),
        endpoint_overridden=model_catalog.endpoint_overridden(),
    )


def live_calls_enabled():
    return {
        'analysis': os.environ.get('QUANTAI_TRADINGAGENTS_LIVE_ENABLED') == '1' and bool(os.environ.get('DEEPSEEK_API_KEY')),
        'assistant': os.environ.get('QUANTAI_LIVE_MODELS_ENABLED') == '1' and bool(os.environ.get('DEEPSEEK_API_KEY')),
    }

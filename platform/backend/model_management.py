"""Workspace usage ledger and bounded credential checks; never return provider bodies."""
import os
import httpx
from sqlalchemy import text


def connectivity(provider):
    if provider == 'offline-fixture':
        return dict(ok=True, code='OFFLINE_READY', inference_tested=False)
    from live_model_budget import require_enabled
    try:
        require_enabled()
    except ValueError:
        return dict(ok=False, code='DEEPSEEK_DISABLED', inference_tested=False)
    try:
        # Fixed origin, no redirects, no retries, no inference or token charges.
        with httpx.Client(timeout=8, follow_redirects=False, trust_env=False) as client:
            response = client.get('https://api.deepseek.com/models',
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
        a.inputs->>'model_config_version_id' model_id,
        CASE WHEN a.inputs->>'mode'='deepseek_live' THEN 'deepseek-flash'
             ELSE 'contract-fixture-v1' END model,
        b.status,b.amount reserved,b.actual,l.amount live_amount,l.input_tokens,l.output_tokens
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
        pending = r.live_amount if live and r.input_tokens is None else r.reserved if not live and r.status == 'pending' else 0
        actual = r.live_amount if live and r.input_tokens is not None else r.actual if not live and r.status == 'settled' else 0
        items.append(dict(task_id=str(r.task_id), member_id=str(r.owner_id), model_id=r.model_id,
                          model=r.model, status=r.task_status, created_at=r.created_at.isoformat(),
                          pending=str(pending), actual=str(actual or 0), input_tokens=r.input_tokens, output_tokens=r.output_tokens))
    # Global cap is shared across workspaces; expose totals only, never other tasks.
    cap = db.execute(text("""SELECT
       coalesce(sum(amount) FILTER (WHERE input_tokens IS NOT NULL),0) actual,
       coalesce(sum(amount) FILTER (WHERE input_tokens IS NULL),0) pending
       FROM live_model_calls WHERE created_at >=
       date_trunc('month',now() AT TIME ZONE 'Asia/Shanghai') AT TIME ZONE 'Asia/Shanghai'
    """)).one()
    from decimal import Decimal
    return dict(items=items, next_offset=offset+50 if len(rows)>50 else None,
                live_cap=dict(limit='20', actual=str(cap.actual), pending=str(cap.pending),
                              remaining=str(max(Decimal(0),Decimal(20)-cap.actual-cap.pending)),
                              period='Asia/Shanghai', scope='all_workspaces'))

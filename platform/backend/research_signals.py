"""Generate one deduplicated in-app reminder per tracked security from local evidence."""
import hashlib
import json
import logging
import threading
import time

from sqlalchemy import text

import research_comparison


def event(plan, evidence, today):
    baseline = evidence.get('baseline')
    due = plan.review_date
    values = dict(baseline=baseline, due=due.isoformat() if due and due <= today else None)
    for field in ('disclosure', 'latest'):
        day = evidence.get(field)
        values[field] = day if baseline and day and day > baseline else None
    if not (values['due'] or values['disclosure'] or values['latest']):
        return None
    values['key'] = hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
    return values


def scan_one(engine):
    # Lease one row, then read local files outside the write transaction.
    with engine.begin() as db:
        plan = db.execute(text("""WITH candidate AS (
            SELECT w.workspace_id,w.user_id,w.instrument_id FROM research_tracking w
            JOIN memberships m ON m.workspace_id=w.workspace_id AND m.user_id=w.user_id AND m.active
            JOIN users u ON u.id=w.user_id AND u.active
            JOIN role_permissions p ON p.role=m.role AND p.permission='analyses.submit'
            WHERE w.next_scan <= now() ORDER BY w.next_scan LIMIT 1 FOR UPDATE OF w SKIP LOCKED)
            UPDATE research_tracking w SET next_scan=clock_timestamp()+interval '30 minutes'
            FROM candidate c WHERE w.workspace_id=c.workspace_id AND w.user_id=c.user_id
            AND w.instrument_id=c.instrument_id RETURNING w.*""")).first()
    if not plan:
        return False
    with engine.connect() as db:
        evidence = research_comparison.review(db, plan.workspace_id, plan.user_id, plan.instrument_id)
    if evidence is None:
        return True
    signal = event(plan, evidence, research_comparison.now_cn().date())
    with engine.begin() as db:
        db.execute(text("""UPDATE research_tracking SET signal=CAST(:signal AS jsonb)
            WHERE workspace_id=:space AND user_id=:owner AND instrument_id=:instrument
              AND updated_at=:version AND next_scan=:lease"""),
            dict(space=plan.workspace_id, owner=plan.user_id, instrument=plan.instrument_id,
                 version=plan.updated_at, lease=plan.next_scan, signal=json.dumps(signal) if signal else None))
    return True


def start(engine):
    def loop():
        while True:
            try:
                busy = scan_one(engine)
            except Exception:
                logging.exception('Research reminder scan failed')
                busy = False
            time.sleep(0.5 if busy else 30)
    threading.Thread(target=loop, daemon=True, name='research-reminders').start()

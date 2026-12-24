"""B-07: bounded automatic rule-alert evaluations on the schedule."""
from uuid import uuid4

from sqlalchemy import text

import worker
from test_identity import client, sign_in, engine
from test_paper import post, setup as paper_setup
from test_news_alerts import rule, alerts
from task_schedules import dispatch_due

SCHEDULE = '/api/v1/task-schedules/by-kind/alert_evaluate'
SCHEDULES = '/api/v1/task-schedules'


def schedule(client, account_id, enabled=True):
    return client.put(SCHEDULE, json=dict(enabled=enabled, params=dict(account_id=account_id)))


def schedule_row(client):
    return next(row for row in client.get(SCHEDULES).json()['data']['items'] if row['kind'] == 'alert_evaluate')


def make_due(space):
    with engine.begin() as db:
        db.execute(text("""UPDATE login_summary_schedules SET next_run_at=now()-interval '1 minute'
            WHERE workspace_id=:space AND kind='alert_evaluate'"""), dict(space=space))


def dispatch():
    with engine.begin() as db:
        dispatch_due(db)


def evaluation_ids(space):
    with engine.connect() as db:
        return [str(i) for i in db.scalars(text("""SELECT t.id FROM tasks t JOIN alert_evaluations e ON e.task_id=t.id
            WHERE t.workspace_id=:space ORDER BY t.created_at"""), dict(space=space)).all()]


def evaluation_result(client, identifier):
    detail = client.get('/api/v1/alert-evaluations/' + identifier).json()['data']
    return detail['result']


def test_scheduled_evaluation_runs_once_per_tick_and_never_duplicates_alerts(client):
    space, a = paper_setup(client)
    rule(client, a)
    assert schedule(client, a['id']).status_code == 200
    make_due(space)
    dispatch()
    dispatch()  # the same stamp is dispatched once only
    first = evaluation_ids(space)
    assert len(first) == 1
    worker.execute.run(first[0], 1)
    assert [o['decision'] for o in evaluation_result(client, first[0])['outcomes']] == ['triggered']
    assert len(alerts(client)) == 1
    row = schedule_row(client)
    assert row['last_outcome'] == 'submitted:1' and row['last_run_at'] and row['next_run_at']

    # A later tick observes the same condition: recorded as duplicate, no second alert.
    make_due(space)
    dispatch()
    second = [i for i in evaluation_ids(space) if i != first[0]]
    assert len(second) == 1
    worker.execute.run(second[0], 1)
    assert [o['decision'] for o in evaluation_result(client, second[0])['outcomes']] == ['duplicate']
    assert len(alerts(client)) == 1


def test_tick_without_active_rules_is_skipped_with_reason(client):
    space, a = paper_setup(client)
    assert schedule(client, a['id']).status_code == 200
    make_due(space)
    dispatch()
    assert evaluation_ids(space) == []
    assert schedule_row(client)['last_outcome'] == 'skipped:NO_ACTIVE_RULES'
    assert schedule_row(client)['last_run_at'] is None


def test_disabled_rules_are_left_out_of_scheduled_evaluations(client):
    space, a = paper_setup(client)
    r = rule(client, a)
    assert client.put('/api/v1/alert-rules/' + r['id'] + '/control',
                      json=dict(enabled=False, mute_minutes=0, expected_revision=1)).status_code == 200
    assert schedule(client, a['id']).status_code == 200
    make_due(space)
    dispatch()
    assert evaluation_ids(space) == []
    assert schedule_row(client)['last_outcome'] == 'skipped:NO_ACTIVE_RULES'


def test_pending_paper_step_defers_the_tick_without_evaluating(client):
    space, a = paper_setup(client)
    rule(client, a)
    # A paper step that is submitted but not yet executed leaves the account pending.
    current = client.get('/api/v1/paper-accounts/' + a['id']).json()['data']
    assert post(client, 'paper-accounts/' + a['id'] + '/steps',
                dict(expected_session=current['session'])).status_code == 202
    assert schedule(client, a['id']).status_code == 200
    make_due(space)
    dispatch()
    assert evaluation_ids(space) == []
    assert schedule_row(client)['last_outcome'] == 'skipped:PAPER_PENDING'


def test_rule_count_is_bounded_per_tick(client):
    space, a = paper_setup(client)
    for index in range(11):
        rule(client, a, name='Bounded rule %d' % index)
    assert schedule(client, a['id']).status_code == 200
    make_due(space)
    dispatch()
    ids = evaluation_ids(space)
    assert len(ids) == 1
    worker.execute.run(ids[0], 1)
    assert len(evaluation_result(client, ids[0])['outcomes']) == 10
    assert schedule_row(client)['last_outcome'] == 'submitted:10:RULE_LIMIT'


def test_schedule_save_requires_owned_accounts_and_valid_params(client):
    space, a = paper_setup(client)
    # Empty params = all accounts with enabled rules (default); no account is required.
    assert client.put(SCHEDULE, json=dict(enabled=True, params={})).status_code == 200
    assert schedule_row(client)['params'] == dict(account_ids=[])
    assert client.put(SCHEDULE, json=dict(enabled=False, params={})).status_code == 200
    assert client.put(SCHEDULE, json=dict(enabled=True, params=dict(account_id='not-a-uuid'))).status_code == 422
    assert client.put(SCHEDULE, json=dict(enabled=True, params=dict(account_ids=['not-a-uuid']))).status_code == 422
    assert client.put(SCHEDULE, json=dict(enabled=True, params=dict(account_id=a['id'], extra=1))).status_code == 422
    assert client.put(SCHEDULE, json=dict(enabled=True, params=dict(account_ids=[a['id']] * 21))).status_code == 422
    missing = client.put(SCHEDULE, json=dict(enabled=True, params=dict(account_ids=[str(uuid4())])))
    assert missing.status_code == 422 and missing.json()['error']['code'] == 'PAPER_ACCOUNT_MISSING'
    assert schedule(client, a['id']).status_code == 200
    assert schedule_row(client)['params'] == dict(account_ids=[a['id']])


def second_account(client, a):
    from test_paper import post as paper_post
    rule_row = paper_post(client, 'paper-rules', dict(name='Second synthetic rules')).json()['data']
    response = paper_post(client, 'paper-accounts', dict(name='Second virtual', rule_id=rule_row['id'], initial_cash='100000'))
    assert response.status_code == 201, response.text
    return response.json()['data']


def evaluated_account(client, identifier):
    return client.get('/api/v1/alert-evaluations/' + identifier).json()['data']['account']['id']


def test_default_schedule_evaluates_every_account_with_enabled_rules(client):
    space, a = paper_setup(client)
    b = second_account(client, a)
    rule(client, a)
    rule(client, b, name='Second account rule')
    # Default (no account list): both accounts are evaluated, each with its own evaluation task.
    assert client.put(SCHEDULE, json=dict(enabled=True, params={})).status_code == 200
    make_due(space)
    dispatch()
    ids = evaluation_ids(space)
    assert len(ids) == 2
    for identifier in ids:
        worker.execute.run(identifier, 1)
    accounts = sorted(evaluated_account(client, identifier) for identifier in ids)
    assert accounts == sorted([a['id'], b['id']])
    assert schedule_row(client)['last_outcome'] == 'submitted:2:accounts:2'
    assert len(alerts(client)) == 2


def test_explicit_account_list_limits_the_evaluation(client):
    space, a = paper_setup(client)
    b = second_account(client, a)
    rule(client, a)
    rule(client, b, name='Second account rule')
    assert client.put(SCHEDULE, json=dict(enabled=True, params=dict(account_ids=[b['id']]))).status_code == 200
    make_due(space)
    dispatch()
    ids = evaluation_ids(space)
    assert len(ids) == 1
    worker.execute.run(ids[0], 1)
    assert evaluated_account(client, ids[0]) == b['id']


def test_legacy_single_account_row_still_dispatches(client):
    space, a = paper_setup(client)
    rule(client, a)
    assert schedule(client, a['id']).status_code == 200
    # Rows saved before this change stored {"account_id": ...}; they must keep dispatching.
    with engine.begin() as db:
        db.execute(text("""UPDATE login_summary_schedules
            SET params = jsonb_build_object('account_id', CAST(:acc AS text))
            WHERE workspace_id=:space AND kind='alert_evaluate'"""), dict(acc=a['id'], space=space))
    make_due(space)
    dispatch()
    ids = evaluation_ids(space)
    assert len(ids) == 1
    worker.execute.run(ids[0], 1)
    assert evaluated_account(client, ids[0]) == a['id']


def test_researcher_permitted_schedule_dispatches_and_viewer_is_blocked(client):
    space, a = paper_setup(client)
    rule(client, a)
    assert schedule(client, a['id']).status_code == 200
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='researcher' WHERE workspace_id=:space"), dict(space=space))
    make_due(space)
    dispatch()
    assert len(evaluation_ids(space)) == 1
    # Demoting to viewer revokes alerts.manage and stops further dispatches.
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='viewer' WHERE workspace_id=:space"), dict(space=space))
    make_due(space)
    dispatch()
    assert len(evaluation_ids(space)) == 1


def test_nonblocking_external_schedule_runs_outside_db_transaction(client, monkeypatch):
    import task_schedules

    space, _ = paper_setup(client)
    res = client.put(
        '/api/v1/task-schedules/by-kind/benchmark_sync',
        json=dict(enabled=True, utc_minute=630, iso_weekday=1, params=dict(index_codes=['000300', '000905'])),
    )
    assert res.status_code == 200
    with engine.begin() as db:
        db.execute(text("""UPDATE login_summary_schedules SET next_run_at=now()-interval '1 minute'
            WHERE workspace_id=:space AND kind='benchmark_sync'"""), dict(space=space))

    observed = {}

    def fake_external(kind, params):
        # Must already be committed with next_run_at in the future and no row lock held.
        with engine.connect() as probe:
            row = probe.execute(text("""
                SELECT last_outcome, next_run_at > now() AS advanced
                FROM login_summary_schedules
                WHERE workspace_id=:space AND kind='benchmark_sync'
            """), dict(space=space)).mappings().one()
            observed.update(dict(row))
        return True, '000300:300/300,000905:500/500'

    monkeypatch.setattr(task_schedules, '_run_external_sync', fake_external)
    task_schedules.dispatch_due_nonblocking(engine)

    assert observed == dict(last_outcome='running', advanced=True)
    row = next(r for r in client.get(SCHEDULES).json()['data']['items'] if r['kind'] == 'benchmark_sync')
    assert row['last_outcome'] == '000300:300/300,000905:500/500' and row['last_run_at'] is not None

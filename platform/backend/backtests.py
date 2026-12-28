"""Rule-based baseline backtest on deterministic synthetic OHLCV. No live data."""
from hashlib import sha256
import json

from sqlalchemy import text
import synthetic_universe


def submit(db, space, user, key, strategy_id, engine="baseline", pit_dataset_id=None, lake_config=None):
    if engine not in ("baseline", "qlib", "pit", "pit_lake"):
        raise ValueError("INVALID_ENGINE")
    row = db.execute(text("""SELECT id,kind,params,provenance FROM strategies WHERE workspace_id=:space AND id=:id"""),
                     dict(space=space, id=strategy_id)).first()
    if row is None:
        raise ValueError('STRATEGY_MISSING')
    if pit_dataset_id is not None and engine != 'pit':
        raise ValueError('PIT_DATASET_NOT_ALLOWED')
    if row.kind in ('valuation_value', 'dsl_rules'):
        if engine not in ('pit', 'pit_lake'):
            raise ValueError('PIT_ENGINE_REQUIRED')
    elif row.kind != 'close_momentum':
        raise ValueError('STRATEGY_VERSION_REQUIRED')
    norm_lake = None
    if engine == 'pit':
        if pit_dataset_id is None:
            raise ValueError('PIT_DATASET_REQUIRED')
        if db.execute(text('SELECT 1 FROM pit_datasets WHERE workspace_id=:space AND id=:id'),
                      dict(space=space, id=pit_dataset_id)).first() is None:
            raise ValueError('PIT_DATASET_MISSING')
    elif engine == 'pit_lake':
        import pit_lake_reference
        ref = pit_lake_reference.load_manifest()
        if not ref:
            raise ValueError('LAKE_REFERENCE_MISSING')
        raw_cfg = lake_config if isinstance(lake_config, dict) else {}
        s_date = str(raw_cfg.get('start_date') or ref['first_session'])[:10]
        e_date = str(raw_cfg.get('end_date') or ref['last_session'])[:10]
        if s_date > e_date:
            raise ValueError('INVALID_DATE_RANGE')
        if s_date < ref['first_session'] or e_date > ref['last_session']:
            raise ValueError('LAKE_EXPORT_OUT_OF_COVERAGE')
        syms = [str(s).strip() for s in (raw_cfg.get('symbols') or []) if str(s).strip()]
        usize = max(1, min(200, int(raw_cfg.get('universe_size') or 30)))
        norm_lake = dict(start_date=s_date, end_date=e_date, universe_size=usize)
        if syms:
            norm_lake['symbols'] = syms
    existing = db.execute(text("""SELECT t.id,b.strategy_id,b.config FROM tasks t JOIN backtests b ON b.task_id=t.id
        WHERE t.workspace_id=:space AND t.owner_id=:user AND t.operation='backtest'
          AND t.idempotency_key=:key"""), dict(space=space,user=user,key=key)).first()
    if existing:
        expected_dataset = str(pit_dataset_id) if pit_dataset_id is not None else None
        if (str(existing.strategy_id) != str(strategy_id) or existing.config.get('engine','baseline') != engine
                or existing.config.get('pit_dataset_id') != expected_dataset
                or existing.config.get('lake_config') != norm_lake):
            raise ValueError('IDEMPOTENCY_CONFLICT')
        return str(existing.id), False
    if row.provenance:
        _, manifest, bars = source_rows(db, space, row.provenance)
        if len(bars) < row.params['window'] + 2:
            raise ValueError('BACKTEST_EVIDENCE_TOO_SHORT')
        if engine == 'qlib' and len(bars) < row.params['window'] + 3:
            raise ValueError('QLIB_EVIDENCE_COVERAGE_UNAVAILABLE')
    lake_part = json.dumps(norm_lake, sort_keys=True) if norm_lake else ''
    fingerprint = sha256(f"backtest:v2:{engine}:{strategy_id}:{pit_dataset_id or ''}:{lake_part}".encode()).hexdigest()
    config = dict(schema_version=2, engine=engine)
    if pit_dataset_id:
        config['pit_dataset_id'] = str(pit_dataset_id)
    if norm_lake:
        config['lake_config'] = norm_lake
    task = db.scalar(text("""INSERT INTO tasks(workspace_id,owner_id,operation,days,input_hash,idempotency_key)
        VALUES (:space,:user,'backtest',NULL,:fingerprint,:key) RETURNING id"""),
        dict(space=space, user=user, key=key, fingerprint=fingerprint))
    db.execute(text('INSERT INTO backtests VALUES (:task,:strategy,CAST(:config AS jsonb))'),
               dict(task=task, strategy=strategy_id, config=json.dumps(config)))
    import tasks as tasks_mod
    tasks_mod.enqueue(db, task, 1)
    return str(task), True


def _run_backtest(strategy, rows, *, precise=False):
    window = strategy['params'].get('window', 1)
    by_instrument = {}
    for row in rows:
        by_instrument.setdefault(row['instrument_id'], []).append(dict(row))
    for series in by_instrument.values():
        series.sort(key=lambda r: r['date'])
    orders = []
    equity = []
    cash = 100000.0
    ordered_symbols = sorted(by_instrument)
    holdings = {symbol: 0 for symbol in ordered_symbols}
    last_close = {}
    by_day = {symbol: {r['date']: (idx, r) for idx, r in enumerate(by_instrument[symbol])} for symbol in ordered_symbols}
    days = sorted({r['date'] for r in rows})
    for day in days:
        # Close any position that reached its one-session holding period at this session's open.
        for symbol in ordered_symbols:
            entry = by_day[symbol].get(day)
            if entry is None:
                continue
            _, row = entry
            if row.get('_sell_shares') is None:
                continue
            shares = row['_sell_shares']
            fee = round(row['open'] * shares * 0.0015, 6)
            cash += row['open'] * shares - fee
            holdings[row['instrument_id']] -= shares
            orders.append(dict(side='sell', instrument_id=row['instrument_id'], date=day,
                               price=row['open'], shares=shares, fee=fee, signal_available_at=None))
        # Evaluate signals observed at the previous session close, enter at this session's open.
        for symbol in ordered_symbols:
            series = by_instrument[symbol]
            entry = by_day[symbol].get(day)
            if entry is None:
                continue
            index, buy_row = entry
            if index <= window:
                continue
            signal_day = series[index - 1]
            momentum = signal_day['close'] / series[index - 1 - window]['close'] - 1
            if momentum <= 0:
                continue
            shares = int(cash * 0.95 / buy_row['open'])
            if shares <= 0:
                continue
            buy_fee = round(buy_row['open'] * shares * 0.0005, 6)
            cash -= buy_row['open'] * shares + buy_fee
            holdings[symbol] += shares
            orders.append(dict(side='buy', instrument_id=symbol, date=day,
                               price=buy_row['open'], shares=shares, fee=buy_fee,
                               signal_available_at=signal_day['date']+'T15:00:00+08:00',
                               executed_at=day+'T09:30:00+08:00'))
            # Schedule the sell at the following session's open.
            if index + 1 < len(series):
                series[index + 1]['_sell_shares'] = shares
        for symbol in ordered_symbols:
            entry = by_day[symbol].get(day)
            if entry is not None:
                last_close[symbol] = entry[1]['close']
        market_value = sum(holdings[symbol] * last_close[symbol]
                           for symbol in ordered_symbols if holdings[symbol] and symbol in last_close)
        equity.append(dict(date=day, cash=round(cash, 4),
                           market_value=round(market_value, 4),
                           equity=round(cash + market_value, 4)))
        if precise: equity[-1]=dict(date=day,cash=cash,market_value=market_value,equity=cash+market_value,quantities=dict(holdings))
    return orders, equity, cash


def result(db, task):
    row = db.execute(text("""SELECT b.strategy_id,s.kind,s.params,s.provenance,t.workspace_id FROM backtests b JOIN tasks t ON t.id=b.task_id
        JOIN strategies s ON s.id=b.strategy_id WHERE b.task_id=:id"""), dict(id=task)).one()
    strategy = dict(id=str(row.strategy_id), kind=row.kind, params=row.params, provenance=row.provenance)
    evidence = None
    synthetic = True
    if row.provenance:
        source, manifest, ohlcv = source_rows(db,row.workspace_id,row.provenance)
        evidence = dict(dataset_version_id=str(source.id),dataset_sha256=source.sha256,
                        as_of=manifest['end_date'],price_basis='raw',volume_unit='shares')
        synthetic = source.source_id == 'fixture'
    else:
        ohlcv = synthetic_universe.ohlcv()
    orders, equity, final_cash = _run_backtest(strategy, ohlcv)
    import backtest_engine_unified
    payload = dict(kind='rule_baseline_backtest', schema_version=1, synthetic=synthetic,
                strategy=strategy, external_calls=0, input_evidence=evidence, mode='exploratory',
                execution=dict(account=100000,open_cost=0.0005,close_cost=0.0015,
                               min_cost=0,trade_unit=1,tax_model=None,slippage_model=None,
                               signal='previous close momentum; next session open',price_basis='raw'),
                metrics=dict(orders=len(orders), sessions=len(equity),
                             final_cash=round(final_cash, 4),
                             final_equity=equity[-1]['equity'],
                             return_rate=round((equity[-1]['equity'] - 100000.0) / 100000.0, 6)),
                orders=orders, equity=equity,
                risks=['SYNTHETIC_ONLY' if synthetic else 'SINGLE_INSTRUMENT_SNAPSHOT', 'RULE_BASELINE_NOT_INVESTMENT'],
                uncertainties=['HISTORICAL_AVAILABILITY_UNVERIFIED'])
    return backtest_engine_unified.enrich_backtest_result(payload, engine_name='baseline', initial_cash=100000.0)


def source_rows(db, space, provenance):
    """Verify the exact report evidence, without resolving the current snapshot head."""
    import io
    import os
    import pyarrow.parquet as pq
    import snapshots
    authorized = str(space) == os.environ.get('QUANTAI_ZHITU_WORKSPACE')
    row = db.execute(text(snapshots.QUERY + " AND s.id=:id AND (s.source_id='fixture' OR :authorized)"),
                     dict(space=space,id=provenance['dataset_version_id'],authorized=authorized)).first()
    if row is None or str(row.instrument_id) != provenance['instrument_id']:
        raise ValueError('BACKTEST_EVIDENCE_MISSING')
    manifest, data = snapshots.verified(row)
    if row.sha256 != provenance['dataset_sha256'] or manifest['end_date'] != provenance['as_of']:
        raise ValueError('BACKTEST_EVIDENCE_CHANGED')
    rows = [dict(instrument_id=str(row.instrument_id),date=bar['date'].date().isoformat(),
                 open=bar['raw_open'],high=bar['raw_high'],low=bar['raw_low'],
                 close=bar['raw_close'],volume=bar['volume_shares'])
            for bar in pq.read_table(io.BytesIO(data)).to_pylist()]
    return row, manifest, sorted(rows,key=lambda bar:bar['date'])

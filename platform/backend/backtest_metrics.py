"""Versioned metrics computed from unrounded session equity and actual fills."""
import math
import statistics

SCHEMA = dict(version=1, annual_sessions=252, risk_free_annual=0,
              returns='simple_including_first_session', std='sample_ddof_1',
              drawdown='positive_loss_including_initial_cash', turnover='gross_filled_notional_over_previous_equity')


def value(number=None, reason=None, unit='ratio'):
    if number is not None and not math.isfinite(number):
        number, reason = None, 'NON_FINITE_RESULT'
    return dict(value=number, reason=reason, unit=unit)


def compute(equity, orders, initial_cash, benchmark='synthetic_zero_return_series', currency='CNY'):
    result = {name:value(reason='MISSING_EQUITY') for name in
              ('total_return','annual_return','max_drawdown','volatility','sharpe','turnover_mean','turnover_total','total_fees','relative_return')}
    if not equity or initial_cash is None or not math.isfinite(initial_cash) or initial_cash<=0:
        return dict(schema=SCHEMA, observations=0, values=result, curve=[])
    dates=[r['date'][:10] for r in equity]
    if len(set(dates))!=len(dates) or dates!=sorted(dates):
        raise ValueError('EQUITY_CALENDAR_INVALID')
    returns, turns, curve=[],[],[]
    previous=peak=float(initial_cash)
    for row in equity:
        current=float(row['equity'])
        if not math.isfinite(current): raise ValueError('EQUITY_NON_FINITE')
        peak=max(peak,current)
        drawdown=1-current/peak
        curve.append(dict(date=row['date'],equity=current,drawdown=drawdown))
        if previous<=0:
            return dict(schema=SCHEMA,observations=len(equity),values={k:value(reason='NON_POSITIVE_EQUITY') for k in result},curve=curve)
        returns.append(current/previous-1)
        turns.append(sum(abs(o['shares']*o['price']) for o in orders if o['date'][:10]==row['date'][:10])/previous)
        previous=current
    total=previous/initial_cash-1
    result['total_return']=value(total)
    try: annual=(previous/initial_cash)**(252/len(equity))-1 if previous>0 else None
    except OverflowError: annual=None
    result['annual_return']=value(annual, 'NON_POSITIVE_EQUITY' if previous<=0 else ('NON_FINITE_RESULT' if annual is None else None))
    result['max_drawdown']=value(max(r['drawdown'] for r in curve))
    std=statistics.stdev(returns) if len(returns)>=2 else None
    result['volatility']=value(std*math.sqrt(252) if std is not None else None,'INSUFFICIENT_OBSERVATIONS' if std is None else None)
    result['sharpe']=value(statistics.mean(returns)/std*math.sqrt(252) if std is not None and std>0 else None,
                           'INSUFFICIENT_OBSERVATIONS' if std is None else ('ZERO_VOLATILITY' if std==0 else None),unit='multiple')
    result['turnover_mean']=value(statistics.mean(turns))
    result['turnover_total']=value(sum(turns))
    result['total_fees']=value(sum(o['fee'] for o in orders),unit=currency)
    result['relative_return']=value(total if benchmark=='synthetic_zero_return_series' else None,
                                    None if benchmark=='synthetic_zero_return_series' else 'BENCHMARK_UNAVAILABLE')
    # The initial point has a distinct label, not a fabricated trading date.
    return dict(schema=SCHEMA,observations=len(equity),values=result,
                initial_point=dict(label='initial',equity=initial_cash,drawdown=0),curve=curve)

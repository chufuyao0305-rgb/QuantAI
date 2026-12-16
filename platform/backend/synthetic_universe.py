"""Deterministic synthetic OHLCV universe shared by rule screening and baseline backtest.

Four invented instruments over 48 weekday sessions; explicitly not an exchange
calendar and never market evidence.
"""
import random
from datetime import date, timedelta


def ohlcv(seed=0):
    rng = random.Random(seed)
    days = []
    current = date(2024, 1, 2)
    while len(days) < 48:
        if current.weekday() < 5:
            days.append(current)
        current += timedelta(days=1)
    rows = []
    for index in range(4):
        symbol = f'SYNTH_{index}'
        previous = round(10.0 + rng.uniform(0, 5), 4)
        for day in days:
            opening = previous
            closing = round(max(0.5, opening * (1 + rng.uniform(-0.03, 0.03))), 4)
            high = round(max(opening, closing) + rng.uniform(0, 0.2), 4)
            low = round(min(opening, closing) - rng.uniform(0, 0.2), 4)
            volume = rng.randint(1000, 10000)
            rows.append(dict(instrument_id=symbol, date=day.isoformat(), open=opening,
                             high=high, low=low, close=closing, volume=volume))
            previous = closing
    return rows


def latest_session(rows):
    """Return the most recent session's rows, keyed by instrument_id."""
    latest = max(row['date'] for row in rows)
    return [row for row in rows if row['date'] == latest]


def momentum(series, window=1):
    """close[t] / close[t-window] - 1 for a date-sorted series; None when unavailable."""
    if len(series) <= window:
        return None
    return series[-1]['close'] / series[-1 - window]['close'] - 1

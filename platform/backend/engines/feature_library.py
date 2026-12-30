"""QuantAI formal factor library: basic_4, Alpha158-style factor sets, and safe AST expression evaluator.

All features are strictly causal (using only information available at or before session `t`),
zero `eval`/`exec`, and deterministic across Linux/Windows.
"""
from __future__ import annotations

import ast
import operator
import numpy as np
import pandas as pd

EPS = 1e-12

BASIC_4_FEATURES = {
    'return_1': 'close[t] / close[t-1] - 1',
    'return_3': 'close[t] / close[t-3] - 1',
    'intraday': 'close[t] / open[t] - 1',
    'range': '(high[t] - low[t]) / open[t]',
}

LABEL = 'close[t+1] / open[t+1] - 1'

ALLOWED_FIELDS = frozenset({'open', 'high', 'low', 'close', 'volume'})
ALLOWED_FUNCS = frozenset({'Ref', 'Mean', 'Std', 'Max', 'Min', 'Delta', 'Abs', 'Log', 'Rank'})
_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: lambda a, b: a / (b.where(b.abs() > EPS, np.nan) if isinstance(b, pd.Series) else (b if abs(b) > EPS else np.nan)),
}
_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def _eval_ast(node: ast.AST, ordered: pd.DataFrame) -> pd.Series | float:
    if isinstance(node, ast.Expression):
        return _eval_ast(node.body, ordered)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id not in ALLOWED_FIELDS:
            raise ValueError(f'UNSUPPORTED_FIELD:{node.id}')
        return ordered[node.id]
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _UNARY_OPS[type(node.op)](_eval_ast(node.operand, ordered))
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        left = _eval_ast(node.left, ordered)
        right = _eval_ast(node.right, ordered)
        return _BIN_OPS[type(node.op)](left, right)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        fname = node.func.id
        if fname not in ALLOWED_FUNCS or node.keywords:
            raise ValueError(f'UNSUPPORTED_FUNC:{fname}')
        args = [_eval_ast(a, ordered) for a in node.args]
        if fname == 'Abs':
            if len(args) != 1:
                raise ValueError('INVALID_ARGS:Abs')
            return np.abs(args[0])
        if fname == 'Log':
            if len(args) != 1:
                raise ValueError('INVALID_ARGS:Log')
            val = args[0]
            if isinstance(val, pd.Series):
                return np.log(val.where(val > EPS, np.nan))
            return float(np.log(val)) if val > EPS else float('nan')
        if fname == 'Rank':
            if len(args) != 1 or not isinstance(args[0], pd.Series):
                raise ValueError('INVALID_ARGS:Rank')
            return args[0].groupby(level='datetime').rank(pct=True)
        # Window/lag operators require (Series, positive int) — strictly causal (no negative lags!)
        if len(args) != 2 or not isinstance(args[0], pd.Series) or not isinstance(args[1], (int, float)):
            raise ValueError(f'INVALID_ARGS:{fname}')
        w = int(args[1])
        if w < 1 or w > 120 or float(w) != float(args[1]):
            raise ValueError(f'INVALID_WINDOW:{fname}:{args[1]}')
        g = args[0].groupby(level='instrument', sort=False)
        if fname == 'Ref':
            return g.shift(w)
        if fname == 'Delta':
            return args[0] - g.shift(w)
        if fname == 'Mean':
            return g.transform(lambda s: s.rolling(w, min_periods=w).mean())
        if fname == 'Std':
            return g.transform(lambda s: s.rolling(w, min_periods=w).std())
        if fname == 'Max':
            return g.transform(lambda s: s.rolling(w, min_periods=w).max())
        if fname == 'Min':
            return g.transform(lambda s: s.rolling(w, min_periods=w).min())
    raise ValueError('UNSUPPORTED_EXPRESSION_NODE')


def eval_custom_expression(ordered: pd.DataFrame, expr: str) -> pd.Series:
    """Safely evaluate a causal factor expression on a (datetime, instrument) MultiIndex DataFrame."""
    if not isinstance(expr, str) or not expr.strip() or len(expr) > 256:
        raise ValueError('INVALID_EXPRESSION')
    try:
        tree = ast.parse(expr.strip(), mode='eval')
    except SyntaxError as exc:
        raise ValueError('SYNTAX_ERROR') from exc
    out = _eval_ast(tree, ordered)
    if not isinstance(out, pd.Series):
        return pd.Series(float(out), index=ordered.index, dtype='float64')
    return out.astype('float64')


def _alpha158_features(ordered: pd.DataFrame, windows: tuple[int, ...]) -> pd.DataFrame:
    """Compute Qlib Alpha158-style KBAR + rolling price/volume features strictly causally."""
    g = ordered.groupby(level='instrument', sort=False)
    o, h, l, c, v = ordered['open'], ordered['high'], ordered['low'], ordered['close'], ordered['volume']
    hl = (h - l) + EPS
    cols: dict[str, pd.Series] = {
        # KBAR (9)
        'KMID': (c - o) / (o + EPS),
        'KLEN': (h - l) / (o + EPS),
        'KMID2': (c - o) / hl,
        'KUP': (h - np.maximum(o, c)) / (o + EPS),
        'KUP2': (h - np.maximum(o, c)) / hl,
        'KLOW': (np.minimum(o, c) - l) / (o + EPS),
        'KLOW2': (np.minimum(o, c) - l) / hl,
        'KSFT': (2 * c - h - l) / (o + EPS),
        'KSFT2': (2 * c - h - l) / hl,
        # PRICE normalized to close (3)
        'OPEN0': o / (c + EPS),
        'HIGH0': h / (c + EPS),
        'LOW0': l / (c + EPS),
    }

    ret1 = g['close'].pct_change(fill_method=None)
    up = (ret1 > 0).astype('float64')
    down = (ret1 < 0).astype('float64')
    gain = ret1.clip(lower=0.0)
    loss = (-ret1).clip(lower=0.0)
    abs_ret = ret1.abs() + EPS
    log_vol = np.log(v + 1.0)
    vol_chg = v - g['volume'].shift(1)
    v_gain = vol_chg.clip(lower=0.0)
    v_loss = (-vol_chg).clip(lower=0.0)
    v_abs = vol_chg.abs() + EPS

    for w in windows:
        c_ref = g['close'].shift(w)
        c_ma = g['close'].transform(lambda s, w=w: s.rolling(w, min_periods=w).mean())
        c_std = g['close'].transform(lambda s, w=w: s.rolling(w, min_periods=w).std())
        h_max = g['high'].transform(lambda s, w=w: s.rolling(w, min_periods=w).max())
        l_min = g['low'].transform(lambda s, w=w: s.rolling(w, min_periods=w).min())
        v_ma = g['volume'].transform(lambda s, w=w: s.rolling(w, min_periods=w).mean())
        v_std = g['volume'].transform(lambda s, w=w: s.rolling(w, min_periods=w).std())

        cols[f'ROC{w}'] = c_ref / (c + EPS) - 1.0
        cols[f'MA{w}'] = c_ma / (c + EPS) - 1.0
        cols[f'STD{w}'] = c_std / (c + EPS)
        cols[f'MAX{w}'] = h_max / (c + EPS) - 1.0
        cols[f'MIN{w}'] = l_min / (c + EPS) - 1.0
        cols[f'RSV{w}'] = (c - l_min) / (h_max - l_min + EPS)
        cols[f'QTLU{w}'] = g['close'].transform(lambda s, w=w: s.rolling(w, min_periods=w).quantile(0.8)) / (c + EPS) - 1.0
        cols[f'QTLD{w}'] = g['close'].transform(lambda s, w=w: s.rolling(w, min_periods=w).quantile(0.2)) / (c + EPS) - 1.0
        cols[f'CNTP{w}'] = up.groupby(level='instrument', sort=False).transform(lambda s, w=w: s.rolling(w, min_periods=w).mean())
        cols[f'CNTN{w}'] = down.groupby(level='instrument', sort=False).transform(lambda s, w=w: s.rolling(w, min_periods=w).mean())
        cols[f'CNTD{w}'] = cols[f'CNTP{w}'] - cols[f'CNTN{w}']
        cols[f'SUMP{w}'] = gain.groupby(level='instrument', sort=False).transform(lambda s, w=w: s.rolling(w, min_periods=w).sum()) / (
            abs_ret.groupby(level='instrument', sort=False).transform(lambda s, w=w: s.rolling(w, min_periods=w).sum())
        )
        cols[f'SUMN{w}'] = loss.groupby(level='instrument', sort=False).transform(lambda s, w=w: s.rolling(w, min_periods=w).sum()) / (
            abs_ret.groupby(level='instrument', sort=False).transform(lambda s, w=w: s.rolling(w, min_periods=w).sum())
        )
        cols[f'SUMD{w}'] = cols[f'SUMP{w}'] - cols[f'SUMN{w}']
        cols[f'VMA{w}'] = v_ma / (v + EPS) - 1.0
        cols[f'VSTD{w}'] = v_std / (v + EPS)
        cols[f'VSUMP{w}'] = v_gain.groupby(level='instrument', sort=False).transform(lambda s, w=w: s.rolling(w, min_periods=w).sum()) / (
            v_abs.groupby(level='instrument', sort=False).transform(lambda s, w=w: s.rolling(w, min_periods=w).sum())
        )
        cols[f'VSUMN{w}'] = v_loss.groupby(level='instrument', sort=False).transform(lambda s, w=w: s.rolling(w, min_periods=w).sum()) / (
            v_abs.groupby(level='instrument', sort=False).transform(lambda s, w=w: s.rolling(w, min_periods=w).sum())
        )
        cols[f'VSUMD{w}'] = cols[f'VSUMP{w}'] - cols[f'VSUMN{w}']
        cols[f'CORR{w}'] = ordered.groupby(level='instrument', sort=False).apply(
            lambda df, w=w: df['close'].rolling(w, min_periods=w).corr(np.log(df['volume'] + 1.0))
        ).droplevel(0).reindex(ordered.index)

    return pd.DataFrame(cols, index=ordered.index).replace([np.inf, -np.inf], np.nan)


def build_feature_matrix(
    bars: pd.DataFrame,
    sessions: pd.DatetimeIndex,
    *,
    feature_set: str = 'basic_4',
    custom_expressions: dict[str, str] | None = None,
    fit_sessions: int | None = None,
) -> tuple[pd.DataFrame, pd.Series, pd.DatetimeIndex, int]:
    """Build `(features, targets, label_dates, warmup_sessions)` for `basic_4`, `alpha36`, or `alpha158`."""
    ordered = bars.reorder_levels(['datetime', 'instrument']).sort_index().astype('float64')
    grouped = ordered.groupby(level='instrument', sort=False)

    if feature_set == 'basic_4':
        features = pd.DataFrame({
            'return_1': grouped.close.pct_change(fill_method=None),
            'return_3': grouped.close.pct_change(periods=3, fill_method=None),
            'intraday': ordered.close / ordered.open - 1.0,
            'range': (ordered.high - ordered.low) / ordered.open,
        }, index=ordered.index)
        warmup = 3
    elif feature_set == 'alpha36':
        features = _alpha158_features(ordered, windows=(5, 10))
        warmup = 10
    elif feature_set == 'alpha158':
        avail = fit_sessions or len(sessions)
        windows = tuple(w for w in (5, 10, 20, 30, 60) if w <= max(avail // 3, 5)) or (5,)
        features = _alpha158_features(ordered, windows=windows)
        warmup = max(windows)
    else:
        raise ValueError(f'UNSUPPORTED_FEATURE_SET:{feature_set}')

    if custom_expressions:
        for name, expr in custom_expressions.items():
            if not name or len(name) > 40 or not name.replace('_', '').isalnum():
                raise ValueError(f'INVALID_FACTOR_NAME:{name}')
            features[f'custom_{name}'] = eval_custom_expression(ordered, expr)

    # Fill isolated NaNs (e.g. zero-variance rolling corr) with cross-sectional median -> 0.0
    if feature_set != 'basic_4':
        features = features.groupby(level='datetime').transform(lambda x: x.fillna(x.median())).fillna(0.0)

    targets = grouped.close.shift(-1) / grouped.open.shift(-1) - 1.0
    next_session = pd.Series(sessions[1:], index=sessions[:-1])
    label_dates = features.index.get_level_values('datetime').map(next_session)
    return features, targets, label_dates, warmup


def split_rows(features, label_dates, sessions, segments, warmup: int = 3):
    """Require ordered disjoint windows, and purge any label crossing its window."""
    used = {}
    purged = {}
    prior_end = None
    day = features.index.get_level_values('datetime')
    min_session = sessions[min(warmup, len(sessions) - 1)]
    for name in ('train', 'valid', 'test'):
        start, end = segments[name]
        if start not in sessions or end not in sessions or start > end or (prior_end is not None and start <= prior_end):
            raise ValueError('INVALID_OR_OVERLAPPING_SEGMENTS')
        prior_end = end
        in_window = (day >= start) & (day <= end)
        crossing = in_window & (label_dates.isna() | (label_dates > end))
        mask = in_window & ~crossing & (day >= min_session)
        if not mask.any() or not np.isfinite(features.loc[mask].to_numpy()).all():
            raise ValueError('FEATURE_COVERAGE_INVALID')
        used[name] = features.index[mask]
        purged[name] = int(crossing.sum())
    return used, purged

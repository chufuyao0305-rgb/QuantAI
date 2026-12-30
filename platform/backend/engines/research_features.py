import hashlib
import numpy as np
import pandas as pd

import feature_library as fl


def composite_column(ordered, config):
    if 'frozen' in config:
        from train_local import from_qlib_symbol
        return pd.Series([config['frozen'].get(d.strftime('%Y-%m-%d'), {}).get(from_qlib_symbol(s), np.nan)
                          for d, s in ordered.index], index=ordered.index)
    formulas = {
        'intraday':'close / open - 1', 'range':'(high - low) / open',
        'volume_ratio_5':'volume / Mean(volume, 5)',
        'volatility_5':'Std(close / Ref(close, 1) - 1, 5)',
        **{f'return_{w}':f'close / Ref(close, {w}) - 1' for w in (1,3,5,20)}
    }
    weights = config['weights']
    raw = pd.DataFrame({k:fl.eval_custom_expression(ordered, formulas[k]) for k in weights}).dropna()
    groups = raw.groupby(level='datetime')
    std = groups.transform('std')
    normalized = (raw - groups.transform('mean')) / std.where(std > 1e-12)
    values = normalized.mul(pd.Series(weights)).sum(axis=1, skipna=False) / sum(abs(w) for w in weights.values())
    return values.reindex(ordered.index)


def build(bars, cal, config):
    features, targets, label_dates, warmup = fl.build_feature_matrix(
        bars, cal, feature_set=config.get('feature_set','basic_4'),
        custom_expressions=config.get('custom_expressions'), fit_sessions=config.get('fit_sessions'))
    ordered = bars.reorder_levels(['datetime','instrument']).sort_index().astype('float64')
    composite = config.get('composite')
    if composite:
        features['research_composite'] = composite_column(ordered, composite)
        warmup = max(warmup, composite['warmup'])
    mining = config.get('mining')
    if mining:
        winner = mining['winner']
        features['mined_' + winner] = fl.eval_custom_expression(ordered, mining['expression'])
        warmup = max(warmup, mining['warmup'])
    return features, targets, label_dates, warmup


def version(features, config):
    from qlib_pipeline import encoded
    feature_set = config.get('feature_set','basic_4')
    custom = config.get('custom_expressions') or {}
    extra = {k:config[k] for k in ('composite','mining') if config.get(k)}
    if feature_set == 'basic_4' and not custom and not extra:
        data = list(fl.BASIC_4_FEATURES.items())
    else:
        data = dict(feature_set=feature_set, features=list(features.columns), custom_expressions=custom, **extra)
    return hashlib.sha256(encoded(data)).hexdigest()


def mine(bars, cal, targets, config, metrics):
    # Feature selection is frozen after the first training segment. Its last label is purged.
    start, end = config['segments'][0]['train']
    warmup = max(c['window'] for c in config['candidates'].values())
    ordered = bars.reorder_levels(['datetime','instrument']).sort_index().astype('float64')
    days = ordered.index.get_level_values('datetime')
    ordered = ordered[days < cal[end]]
    train = ordered.index.get_level_values('datetime') >= cal[max(start, warmup)]
    trials = []
    for name, candidate in sorted(config['candidates'].items()):
        values = fl.eval_custom_expression(ordered, candidate['expression'])[train]
        stat = metrics(values, targets.loc[values.index])
        trials.append(dict(name=name, **stat, expression=candidate['expression']))
    eligible = [r for r in trials if r['days'] >= 3 and r['rank_ic_mean'] is not None]
    if not eligible:
        raise ValueError('NO_ELIGIBLE_FACTOR')
    best = max(eligible, key=lambda r: abs(r['rank_ic_mean']))
    return dict(winner=best['name'], expression=best['expression'], warmup=warmup,
                train_start=str(cal[max(start,warmup)].date()), last_label=str(cal[end].date()), trials=trials)

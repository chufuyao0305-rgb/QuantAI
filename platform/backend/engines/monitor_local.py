import json
import sys

import numpy as np
import pandas as pd

import qlib_pipeline as pipeline
import research_features
import train_local


def predict(model, family, x):
    if family == 'lightgbm':
        from lightgbm import Booster
        return Booster(model_str=model).predict(x, num_threads=1)
    params = json.loads(model)
    if params['model_type'] != family:
        raise ValueError('MODEL_MISMATCH')
    if family == 'ridge':
        return x @ np.array(params['coef']) + params['intercept']
    if family != 'mlp':
        raise ValueError('UNKNOWN_FAMILY')
    for i, (weights, bias) in enumerate(zip(params['coefs'], params['intercepts'])):
        x = x @ np.array(weights) + np.array(bias)
        if i < len(params['coefs']) - 1:
            x = np.maximum(0, x)
    return x.ravel()


def observe(data):
    cfg = data['config']
    frame = pd.DataFrame(data['bars'])
    frame['instrument_id'] = frame.instrument_id.map(train_local.to_qlib_symbol)
    frame = pipeline.validate_frame(frame, 'shares', allow_cn=True)
    cal = pd.DatetimeIndex(sorted(frame.date.unique()))
    bars = frame.set_index(['instrument_id','date'])[pipeline.FIELDS].astype('float32')
    bars.index.names = ['instrument','datetime']
    features, target, _, _ = research_features.build(bars, cal, cfg)
    prep = data['preprocessing']
    if list(features.columns) != prep['features'] or research_features.version(features,cfg) != cfg['feature_version']:
        raise ValueError('FEATURE_MISMATCH')
    old = pd.DataFrame(cfg['predictions'])
    old['datetime'] = pd.to_datetime(old.datetime)
    old['instrument'] = old.instrument.map(train_local.to_qlib_symbol)
    baseline = old.set_index(['datetime','instrument']).score
    extension = features.index.get_level_values('datetime') > pd.Timestamp(data['cutoff'])
    new_index = features.index[extension]
    index = baseline.index.append(new_index)
    x = (features.loc[index].to_numpy() - np.array(prep['mean'])) / np.array(prep['scale'])
    if not np.isfinite(x).all():
        raise ValueError('FEATURE_GAP')
    values = predict(data['model'], cfg['model_type'], x)
    if not np.isfinite(values).all() or not np.allclose(values[:len(baseline)], baseline.values, atol=1e-8, rtol=1e-6):
        raise ValueError('BASELINE_MISMATCH')
    new = pd.Series(values[len(baseline):], index=new_index)
    stats = train_local._oos_ic_metrics(new, target)
    sigma = float(baseline.std(ddof=0))
    shift = float((new.mean()-baseline.mean()) / sigma) if sigma > 1e-12 else None
    prior = cfg['baseline_metrics']
    enough = stats['days'] >= 5 and prior.get('days',0) >= 5
    alert = enough and ((prior.get('rank_ic_mean') or 0)>0 >= (stats['rank_ic_mean'] or 0)
                        or (shift is not None and abs(shift)>=1))
    return dict(start=new_index[0][0].date().isoformat(), end=cal[-1].date().isoformat(),
                sessions=len(cal)-cfg['fit_sessions'], scores=len(new), metrics=stats,
                baseline=prior, shift=shift, status='review' if alert else 'observed' if enough else 'insufficient')


if __name__ == '__main__':
    print(json.dumps(observe(json.load(sys.stdin)), allow_nan=False))

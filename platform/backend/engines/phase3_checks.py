"""Run in the isolated Qlib environment. No providers or database required."""
from pathlib import Path
from tempfile import TemporaryDirectory

import sys
sys.path.append(str(Path(__file__).resolve().parents[1]))
import real_bars
import numpy as np
import pandas as pd

import monitor_local
import research_features as research
import train_local as train


def recorded_frame():
    data = pd.DataFrame(real_bars.training_rows(60))
    data.date = pd.to_datetime(data.date)
    data.instrument_id = data.instrument_id.map(train.to_qlib_symbol)
    return data


def check():
    frame = recorded_frame()
    bars = frame.set_index(['instrument_id','date']).astype('float32')
    bars.index.names = ['instrument','datetime']
    calendar = pd.DatetimeIndex(sorted(frame.date.unique()))
    config = dict(segments=[dict(train=[3,29],valid=[30,41],test=[42,58])], candidates={
        'reversal_5':dict(window=5, expression='Mean(close,5)/close-1'),
        'pressure_3':dict(window=3, expression='Mean((close/open-1)*Rank(volume),3)')})
    x, y, labels, warmup = research.build(bars,calendar,config)
    segments = {k:(calendar[a],calendar[b]) for k,(a,b) in config['segments'][0].items()}
    selected,_ = train.fl.split_rows(x,labels,calendar,segments,warmup)
    original = research.mine(bars, calendar, y, config, train._oos_ic_metrics)
    prefix = bars.loc[bars.index.get_level_values('datetime') < calendar[30]]
    known = y.loc[y.index.get_level_values('datetime') < calendar[29]]
    assert original == research.mine(prefix,calendar[:30],known,config,train._oos_ic_metrics)
    params = dict(learning_rate=.01, num_leaves=7,seed=42)
    with TemporaryDirectory() as tmp:
        path = Path(tmp)
        a = train.tune(x,y,selected,path/'base',params,'ridge')
        seen = selected['train'].append(selected['valid'])
        assert a == train.tune(x.loc[seen],y.loc[seen],selected,path/'prefix',params,'ridge')
        scores, *_ = train.fit_predict(x,y,selected,path,params,'mlp')
        import json
        prep = json.loads((path/'preprocessing.json').read_text())
        inputs = (x.loc[selected['test']].to_numpy()-prep['mean'])/prep['scale']
        replay = monitor_local.predict((path/'model.txt').read_text(),'mlp',inputs)
        np.testing.assert_allclose(replay,scores.to_numpy(),atol=1e-8)
    print('PASS: training-only mining, validation-only tuning and frozen MLP replay')


if __name__ == '__main__':
    check()

"""Actual Qlib-environment leakage/preprocessing regression checks, no services."""
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
import sys
sys.path.append(str(Path(__file__).resolve().parents[1]))
import real_bars
import numpy as np
import pandas as pd
import train_local as adapter


def recorded_frame():
    data = pd.DataFrame(real_bars.training_rows(60))
    data.date = pd.to_datetime(data.date)
    data.instrument_id = data.instrument_id.map(adapter.to_qlib_symbol)
    return data


class TrainingGuards(unittest.TestCase):
    def setUp(self):
        frame=recorded_frame()
        self.cal=pd.DatetimeIndex(sorted(frame.date.unique()))
        bars=frame.set_index(['instrument_id','date']);bars.index.names=['instrument','datetime']
        self.features,self.targets,self.labels,_=adapter.fl.build_feature_matrix(bars,self.cal)
        self.segments={name:(self.cal[a],self.cal[b]) for name,(a,b) in dict(train=[3,29],valid=[30,39],test=[40,58]).items()}
        self.selected,_=adapter.fl.split_rows(self.features,self.labels,self.cal,self.segments)

    def test_cross_boundary_label_injection_is_rejected_before_fit(self):
        injected=dict(self.selected)
        injected['train']=self.features.index[(self.features.index.get_level_values('datetime')>=self.cal[3]) &
                                               (self.features.index.get_level_values('datetime')<=self.cal[29])]
        with tempfile.TemporaryDirectory() as tmp, patch.object(adapter.fl,'split_rows',return_value=(injected,{})),patch.object(adapter,'fit_predict') as fit:
            with self.assertRaisesRegex(ValueError,'LABEL_BOUNDARY_LEAKAGE'):
                adapter._run_window(self.features,self.targets,self.labels,None,self.cal,'snapshot','factors',{},Path(tmp),
                                    dict(train=[3,29],valid=[30,39],test=[40,58]),0)
            fit.assert_not_called()

    def test_false_label_availability_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'LABEL_AVAILABILITY_MISMATCH'):
            adapter.validate_selected(self.features,self.features.index.get_level_values('datetime'),self.cal,self.segments,self.selected)

    def test_scaler_fit_uses_only_training_rows(self):
        import json
        from sklearn.preprocessing import StandardScaler
        params=dict(num_boost_round=10,early_stopping_rounds=3,num_leaves=7,min_data_in_leaf=5,num_threads=1,seed=123)
        # Record actual fit input while still executing sklearn and Qlib/LightGBM.
        actual_fit=StandardScaler.fit
        fitted=[]
        def fit(scaler,values,*args,**kwargs):
            fitted.append(values.copy())
            return actual_fit(scaler,values,*args,**kwargs)
        with tempfile.TemporaryDirectory() as tmp,patch.object(StandardScaler,'fit',fit):
            adapter.pipeline.load_snapshot(Path(tmp),'m3a-leakage-guard',recorded_frame(),allow_cn=True)
            adapter.fit_predict(self.features,self.targets,self.selected,Path(tmp),params)
            preprocessing=json.loads((Path(tmp)/'preprocessing.json').read_text())
        pd.testing.assert_frame_equal(fitted[0],self.features.loc[self.selected['train']])
        np.testing.assert_allclose(preprocessing['mean'],self.features.loc[self.selected['train']].mean(),rtol=1e-8,atol=1e-8)
        self.assertEqual(preprocessing['fit_rows'],len(self.selected['train']))


if __name__=='__main__': unittest.main()

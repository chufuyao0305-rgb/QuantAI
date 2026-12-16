"""Actual Qlib-environment leakage/preprocessing regression checks, no services."""
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd
import train_local as adapter


class TrainingGuards(unittest.TestCase):
    def setUp(self):
        frame=adapter.make_fixture(5,60,42)
        self.cal=pd.DatetimeIndex(sorted(frame.date.unique()))
        bars=frame.set_index(['instrument_id','date']);bars.index.names=['instrument','datetime']
        self.features,self.targets,self.labels=adapter.m0.build_inputs(bars,self.cal)
        self.segments={name:(self.cal[a],self.cal[b]) for name,(a,b) in dict(train=[3,29],valid=[30,39],test=[40,58]).items()}
        self.selected,_=adapter.m0.split_rows(self.features,self.labels,self.cal,self.segments)

    def test_cross_boundary_label_injection_is_rejected_before_fit(self):
        injected=dict(self.selected)
        injected['train']=self.features.index[(self.features.index.get_level_values('datetime')>=self.cal[3]) &
                                               (self.features.index.get_level_values('datetime')<=self.cal[29])]
        with tempfile.TemporaryDirectory() as tmp, patch.object(adapter.m0,'split_rows',return_value=(injected,{})),patch.object(adapter,'fit_predict') as fit:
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
        params=dict(adapter.m0.MODEL,seed=123)
        changed=self.features.copy()
        # Shift one feature far outside training support. Keep the other features
        # informative so this scaler test does not force a constant-score model.
        changed.loc[self.selected['valid'],'range']+=1000
        changed.loc[self.selected['test'],'range']-=1000
        # Record actual fit input while still executing sklearn and Qlib/LightGBM.
        actual_fit=StandardScaler.fit
        fitted=[]
        def fit(scaler,values,*args,**kwargs):
            fitted.append(values.copy())
            return actual_fit(scaler,values,*args,**kwargs)
        with tempfile.TemporaryDirectory() as tmp,patch.object(StandardScaler,'fit',fit):
            adapter.pipeline.load_snapshot(Path(tmp),'m3a-leakage-guard',adapter.make_fixture(5,60,42))
            adapter.fit_predict(changed,self.targets,self.selected,Path(tmp),params)
            preprocessing=json.loads((Path(tmp)/'preprocessing.json').read_text())
        pd.testing.assert_frame_equal(fitted[0],self.features.loc[self.selected['train']])
        np.testing.assert_allclose(preprocessing['mean'],self.features.loc[self.selected['train']].mean(),rtol=1e-8,atol=1e-8)
        self.assertEqual(preprocessing['fit_rows'],len(self.selected['train']))


if __name__=='__main__': unittest.main()

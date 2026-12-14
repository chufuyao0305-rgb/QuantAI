"""Regression tests for chronological splits and score lineage."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import pandas as pd

from verify_qlib_model_backtest import build_inputs, replay_scores, split_rows
from verify_qlib_pipeline import make_fixture


class ChronologyTests(TestCase):
    def setUp(self):
        fixture = make_fixture()
        self.sessions = pd.DatetimeIndex(fixture.date.unique())
        self.bars = fixture.set_index(['instrument_id', 'date']).rename_axis(['instrument', 'datetime'])
        self.features, self.targets, self.label_dates = build_inputs(self.bars, self.sessions)
        dates = self.sessions
        self.segments = {'train': (dates[0], dates[23]), 'valid': (dates[24], dates[33]),
                         'test': (dates[34], dates[-2])}

    def test_future_price_change_cannot_change_same_day_features(self):
        cutoff = self.sessions[23]
        altered = self.bars.copy()
        altered.loc[altered.index.get_level_values('datetime') > cutoff, 'close'] *= 2
        features, targets, _ = build_inputs(altered, self.sessions)
        visible = features.index.get_level_values('datetime') <= cutoff
        pd.testing.assert_frame_equal(features.loc[visible], self.features.loc[visible])
        self.assertFalse(targets.xs(cutoff).equals(self.targets.xs(cutoff)))
        selected, _ = split_rows(features, self.label_dates, self.sessions, self.segments)
        pd.testing.assert_series_equal(targets.loc[selected['train']], self.targets.loc[selected['train']])

    def test_cross_window_targets_purged_in_every_split(self):
        selected, purged = split_rows(self.features, self.label_dates, self.sessions, self.segments)
        for name, (_, end) in self.segments.items():
            with self.subTest(segment=name):
                self.assertEqual(purged[name], 4)
                self.assertLess(selected[name].get_level_values('datetime').max(), end)
                self.assertLessEqual(self.label_dates[self.features.index.get_indexer(selected[name])].max(), end)
        self.assertEqual(selected['train'].get_level_values('datetime').min(), self.sessions[3])

    def test_overlapping_windows_rejected(self):
        self.segments['valid'] = (self.sessions[23], self.sessions[33])
        with self.assertRaisesRegex(ValueError, 'INVALID_OR_OVERLAPPING_SEGMENTS'):
            split_rows(self.features, self.label_dates, self.sessions, self.segments)

    def test_feature_gap_after_warmup_rejected(self):
        self.features.loc[(self.sessions[5], 'SYNTH_0'), 'return_3'] = float('nan')
        with self.assertRaisesRegex(ValueError, 'FEATURE_COVERAGE_INVALID'):
            split_rows(self.features, self.label_dates, self.sessions, self.segments)

    def test_wrong_prediction_lineage_or_late_availability_rejected_before_execution(self):
        day = self.sessions[34]
        idx = self.features.loc[day:day].index
        rows = pd.DataFrame({'score': 0.5, 'snapshot_version': 'snapshot', 'feature_version': 'features',
                             'model_sha256': 'model',
                             'available_at': (day + pd.Timedelta(days=1, hours=10)).tz_localize('Asia/Shanghai')}, index=idx)
        with TemporaryDirectory() as directory, patch('verify_qlib_pipeline.run_backtest') as engine:
            file = Path(directory) / 'predictions.parquet'
            rows.to_parquet(file)
            for version, expected_error in (('other', 'LINEAGE_MISMATCH'), ('snapshot', 'AVAILABILITY_INVALID')):
                with self.subTest(version=version), self.assertRaisesRegex(ValueError, expected_error):
                    replay_scores(file, self.bars, self.sessions, expected_version=version,
                                  expected_features='features', expected_model='model', expected_index=idx)
            engine.assert_not_called()

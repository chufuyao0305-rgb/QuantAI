"""Offline contract tests; dump failures use test doubles, not engine evidence."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

from verify_qlib_pipeline import (
    CONFIG, encoded, file_hashes, make_fixture, publish_snapshot, require_mode,
    sha256, validate_frame, verify_snapshot,
)
import hashlib


class ValidationTests(unittest.TestCase):
    def test_fixture_is_deterministic_and_sorts(self):
        expected = make_fixture()
        actual = validate_frame(expected.sample(frac=1, random_state=42), 'shares')
        pd.testing.assert_frame_equal(actual, expected)
        pd.testing.assert_frame_equal(make_fixture(), expected)

    def test_unknown_volume_unit_rejected(self):
        with self.assertRaisesRegex(ValueError, 'VOLUME_UNIT_UNKNOWN'):
            validate_frame(make_fixture(), 'lots')

    def test_empty_or_missing_column_rejected(self):
        for frame in (make_fixture().iloc[:0], make_fixture().drop(columns='factor')):
            with self.subTest(columns=list(frame.columns)), self.assertRaisesRegex(ValueError, 'SCHEMA_INVALID'):
                validate_frame(frame, 'shares')

    def test_duplicate_rejected_instead_of_silently_deduplicated(self):
        frame = make_fixture()
        with self.assertRaisesRegex(ValueError, 'DUPLICATE_BAR'):
            validate_frame(pd.concat([frame, frame.iloc[:1]]), 'shares')

    def test_numeric_failures(self):
        for value, error in [(np.nan, 'NON_FINITE'), (np.inf, 'NON_FINITE'), (-1.0, 'PRICE_INVALID')]:
            frame = make_fixture()
            frame.loc[0, 'open'] = value
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, error):
                validate_frame(frame, 'shares')
        frame = make_fixture().astype({'open': str})
        with self.assertRaisesRegex(ValueError, 'NUMERIC_INVALID'):
            validate_frame(frame, 'shares')

    def test_invalid_ohlc_volume_and_factor(self):
        for field, value, error in [('high', 1.0, 'OHLC_INVALID'), ('low', 99.0, 'OHLC_INVALID'),
                                    ('volume', -1, 'VOLUME_INVALID'), ('volume', 1.5, 'VOLUME_INVALID'),
                                    ('factor', 0.5, 'CORPORATE_ACTION_UNSUPPORTED')]:
            frame = make_fixture().astype({'volume': float})
            frame.loc[0, field] = value
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, error):
                validate_frame(frame, 'shares')

    def test_paths_or_real_symbols_rejected(self):
        for symbol in ('../escape', '000001.SZ', 'synth_0', None):
            frame = make_fixture()
            frame.loc[0, 'instrument_id'] = symbol
            with self.subTest(symbol=symbol), self.assertRaisesRegex(ValueError, 'SYNTHETIC_ID_REQUIRED'):
                validate_frame(frame, 'shares')

    def test_invalid_dates(self):
        for date in (pd.NaT, pd.Timestamp('2024-01-02 12:00')):
            frame = make_fixture()
            frame.loc[0, 'date'] = date
            with self.subTest(date=date), self.assertRaisesRegex(ValueError, 'DATE_INVALID'):
                validate_frame(frame, 'shares')
        frame = make_fixture()
        frame['date'] = frame.date.dt.tz_localize('Asia/Shanghai')
        with self.assertRaisesRegex(ValueError, 'DATE_INVALID'):
            validate_frame(frame, 'shares')

    def test_missing_session_requires_explicit_contract(self):
        with self.assertRaisesRegex(ValueError, 'CALENDAR_COVERAGE_INVALID'):
            validate_frame(make_fixture().iloc[1:], 'shares')

    def test_strict_always_refused(self):
        require_mode('exploratory')
        with self.assertRaisesRegex(ValueError, 'STRICT_UNAVAILABLE'):
            require_mode('strict')


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.snapshot = self.root / 'valid'
        self.snapshot.mkdir()
        (self.snapshot / 'bars.parquet').write_bytes(b'test double, not parquet')
        identity = {'input_sha256': 'test-double', 'dump_script_sha256': 'test-double',
                    'config': CONFIG, 'pyqlib': 'test-double'}
        self.manifest = {**identity, 'version': hashlib.sha256(encoded(identity)).hexdigest(),
                         'files': file_hashes(self.snapshot)}
        (self.snapshot / 'manifest.json').write_bytes(encoded(self.manifest))

    def test_valid_manifest_and_identity_tamper(self):
        self.assertEqual(verify_snapshot(self.snapshot), self.manifest)
        self.manifest['config'] = {**CONFIG, 'mode': 'strict'}
        (self.snapshot / 'manifest.json').write_bytes(encoded(self.manifest))
        with self.assertRaisesRegex(ValueError, 'SNAPSHOT_IDENTITY_FAILED'):
            verify_snapshot(self.snapshot)

    def test_modified_missing_or_extra_artifacts_rejected(self):
        artifact = self.snapshot / 'bars.parquet'
        for change in ('modify', 'remove', 'extra'):
            artifact.write_bytes(b'test double, not parquet')
            extra = self.snapshot / 'extra.bin'
            if extra.exists():
                extra.unlink()
            if change == 'modify':
                artifact.write_bytes(b'tampered')
            elif change == 'remove':
                artifact.unlink()
            else:
                extra.write_bytes(b'extra')
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'SNAPSHOT_INTEGRITY_FAILED'):
                verify_snapshot(self.snapshot)

    def test_failed_or_incomplete_dump_never_published(self):
        script = self.root / 'dump.py'
        script.write_text('# test double', encoding='utf-8')
        original = sha256(self.snapshot / 'manifest.json')
        for code, error in ((1, 'QLIB_DUMP_FAILED'), (0, 'QLIB_DUMP_INCOMPLETE')):
            with patch('verify_qlib_pipeline.subprocess.run', return_value=subprocess.CompletedProcess([], code, '', 'test failure')):
                with self.assertRaisesRegex(RuntimeError, error):
                    publish_snapshot(make_fixture(), self.root / 'output', script)
            self.assertEqual(list((self.root / 'output' / 'snapshots').iterdir()), [])
            self.assertEqual(sha256(self.snapshot / 'manifest.json'), original)


if __name__ == '__main__':
    unittest.main()

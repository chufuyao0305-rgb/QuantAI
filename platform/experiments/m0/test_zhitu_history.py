"""Offline regression tests with invented responses and a test-only token."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from verify_zhitu_history import align_sample, normalize, read_capture, QLIB_FIELDS
from zhitu_history_capture import capture, ROUTES
from zhitu_probe import HISTORY_WINDOW, ProbeError, request_json


def response():
    return [{'t': day, 'o': 10.0, 'h': 11.0, 'l': 9.0, 'c': 10.2,
             'pc': 10.0, 'sf': 0.0, 'a': 105000.0, 'v': 100.0}
            for day in ('2025-06-11', '2025-06-12', '2025-06-13')]


class HistoryTests(unittest.TestCase):
    def test_bases_remain_separate_and_vendor_float_flags_are_supported(self):
        raw = response()
        adjusted = [{**bar, **{k: bar[k] * 90 for k in ('o', 'h', 'l', 'c', 'pc')}} for bar in raw]
        frame = align_sample(normalize(raw), normalize(adjusted))
        self.assertEqual(frame.volume_shares.tolist(), [10000] * 3)
        self.assertEqual(frame.raw_close.iloc[0], raw[0]['c'])
        self.assertEqual(frame.br_close.iloc[0], adjusted[0]['c'])
        self.assertNotIn('factor', QLIB_FIELDS)
        self.assertNotIn('open', QLIB_FIELDS)

    def test_alignment_rejects_dates_and_inconsistent_amount(self):
        raw = normalize(response())
        with self.assertRaisesRegex(ProbeError, 'SESSION_COVERAGE_MISMATCH'):
            align_sample(raw, normalize(response()[:-1]))
        adjusted = response()
        adjusted[0]['a'] *= 2
        with self.assertRaisesRegex(ProbeError, 'VOLUME_OR_AMOUNT_MISMATCH'):
            align_sample(raw, normalize(adjusted))

    def test_volume_units_are_inferred_only_when_prices_support_them(self):
        raw = response()
        for bar in raw:
            bar['v'] *= 100
        self.assertEqual(align_sample(normalize(raw), normalize(raw)).volume_shares.tolist(), [10000] * 3)
        raw[0]['v'] *= 2
        with self.assertRaisesRegex(ProbeError, 'VOLUME_UNIT_UNVERIFIED'):
            align_sample(normalize(raw), normalize(raw))

    def test_rejects_duplicate_out_of_window_and_invalid_bars(self):
        raw = response()
        with self.assertRaisesRegex(ProbeError, 'DUPLICATE_SESSION'):
            normalize(raw + [raw[0]])
        for field, value, error in (('t', '2025-06-01', 'OUTSIDE_WINDOW'), ('sf', True, 'SUSPENSION'),
                                    ('sf', 1, 'SUSPENSION'), ('v', 0, 'NUMBER_INVALID'),
                                    ('c', float('nan'), 'NUMBER_INVALID'), ('o', 12, 'OHLC_INVALID')):
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ProbeError, error):
                normalize([{**raw[0], field: value}, *raw[1:]])

    def test_capture_verifies_hashes_and_uses_two_routes(self):
        payload = response()
        raw = json.dumps(payload).encode()
        with tempfile.TemporaryDirectory() as directory, \
                patch('zhitu_history_capture.load_token', return_value='test-token'), \
                patch('zhitu_history_capture.request_json', return_value=(payload, raw)) as fetch:
            result = capture(Path(directory))
            self.assertEqual([call.args[0] for call in fetch.call_args_list], list(ROUTES.values()))
            path = Path(directory) / result['capture_id']
            metadata, _ = read_capture(path)
            self.assertEqual(metadata['responses']['n']['sha256'], sha256(raw).hexdigest())
            (path / 'n.json').write_bytes(b'[]')
            with self.assertRaisesRegex(ProbeError, 'CAPTURE_INTEGRITY_FAILED'):
                read_capture(path)

    def test_network_helper_sends_fixed_bounds_and_rejects_other_history_routes(self):
        with patch('zhitu_probe.build_opener') as opener:
            response_mock = opener.return_value.open.return_value.__enter__.return_value
            response_mock.read.return_value = b'[]'
            for route in ROUTES.values():
                request_json(route, 'test-token')
                url = opener.return_value.open.call_args.args[0].full_url
                self.assertEqual(parse_qs(urlsplit(url).query),
                                 {k: [v] for k, v in {'token': 'test-token', **HISTORY_WINDOW}.items()})
            with self.assertRaisesRegex(ProbeError, 'ENDPOINT_NOT_ALLOWED'):
                request_json('/hs/history/000001.SZ/d/f', 'test-token')
            self.assertEqual(opener.return_value.open.call_count, 2)


if __name__ == '__main__':
    unittest.main()

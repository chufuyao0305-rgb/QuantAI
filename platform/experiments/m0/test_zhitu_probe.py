"""Offline provider boundary tests: no credentials or network required."""
import unittest
import json
from pathlib import Path
import tempfile
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError
from zhitu_probe import instruments, normalize_quote, NoRedirect, ProbeError, request_json, run


class ZhituProbeTests(unittest.TestCase):
    def setUp(self):
        self.instrument = instruments([{'dm': '000001.SZ', 'mc': 'Example', 'jys': 'SZ'}])[0]
        self.quote = {'p': 10, 'o': 9.8, 'h': 10.2, 'l': 9.5, 'yc': 9.7,
                      'v': 25, 'cje': 25000, 't': '2026-12-11 15:00:00'}

    def test_documented_and_actual_codes_and_market_identity(self):
        rows = instruments([{'dm': '000001', 'mc': 'A', 'jys': 'sz'},
                            {'dm': '000001.SH', 'mc': 'B', 'jys': 'SH'}])
        self.assertEqual(rows[0]['provider_code'], self.instrument['provider_code'])
        self.assertNotEqual(rows[0]['instrument_id'], rows[1]['instrument_id'])

    def test_invalid_list_duplicate_and_exchange_mismatch(self):
        for value in ([], {}, [None], [{'dm': '000001.SZ', 'mc': 'A', 'jys': 'SH'}],
                      [{'dm': '000001', 'mc': 'A', 'jys': 'sz'}] * 2):
            with self.subTest(value=value), self.assertRaises(ProbeError):
                instruments(value)

    def test_volume_timestamp_and_provenance(self):
        result = normalize_quote(self.quote, self.instrument)
        self.assertEqual(result['volume_shares'], 2500)
        self.assertEqual(result['as_of'], '2026-12-11T15:00:00+08:00')
        self.assertFalse(result['is_demo'])
        self.assertEqual(normalize_quote([self.quote], self.instrument), result)

    def test_reject_invalid_quotes(self):
        for changes in ({'v': None}, {'p': float('nan')}, {'p': True}, {'p': -1},
                        {'p': 11}, {'t': 'bad'}, {'cje': 'unknown'}):
            with self.subTest(changes=changes), self.assertRaises(ProbeError):
                normalize_quote({**self.quote, **changes}, self.instrument)
        with self.assertRaises(ProbeError):
            normalize_quote([self.quote] * 2, self.instrument)

    def test_no_redirects_or_bulk_endpoints(self):
        with self.assertRaisesRegex(ProbeError, 'REDIRECT_BLOCKED'):
            NoRedirect().redirect_request(None, None, 302, '', {}, 'https://other.example')
        with self.assertRaisesRegex(ProbeError, 'ENDPOINT_NOT_ALLOWED'):
            request_json('/hs/custom/realall', 'test-token')

    @patch('zhitu_probe.build_opener')
    def test_http_and_network_errors_do_not_leak_url(self, opener):
        for error, code in ((HTTPError('https://example/?token=secret', 429, 'secret', {}, None), 'HTTP_429'),
                            (URLError('secret'), 'NETWORK_UNAVAILABLE')):
            opener.return_value.open.side_effect = error
            with self.assertRaisesRegex(ProbeError, '^' + code + '$'):
                request_json('/hs/list/all', 'secret')

    @patch('zhitu_probe.build_opener')
    def test_reject_credential_echo_invalid_json_and_error_envelope(self, opener):
        for body, code in ((b'{"token":"secret"}', 'CREDENTIAL_ECHO_REJECTED'),
                           (b'not json', 'INVALID_JSON'), (b'{"code":402}', 'PROVIDER_402'),
                           (b'{"error":"404: missing"}', 'PROVIDER_404')):
            response = MagicMock()
            response.read.return_value = body
            opener.return_value.open.return_value.__enter__.return_value = response
            with self.assertRaisesRegex(ProbeError, '^' + code + '$'):
                request_json('/hs/list/all', 'secret')

    @patch('zhitu_probe.load_token', return_value='test-secret')
    @patch('zhitu_probe.request_json')
    def test_bounded_probe_route_and_credential_free_artifacts(self, request, token):
        listing = [{'dm': '000001.SZ', 'mc': 'Example', 'jys': 'SZ'}]
        request.side_effect = [(listing, json.dumps(listing).encode()),
                               (self.quote, json.dumps(self.quote).encode())]
        with tempfile.TemporaryDirectory() as folder, patch('zhitu_probe.PLATFORM', Path(folder)):
            result = run()
            self.assertEqual(result['request_count'], 2)
            self.assertFalse(result['strict_backtest_ready'])
            self.assertEqual([call.args[0] for call in request.call_args_list],
                             ['/hs/list/all', '/hs/real/ssjy/000001'])
            for artifact in Path(folder).rglob('*.json'):
                self.assertNotIn('test-secret', artifact.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()

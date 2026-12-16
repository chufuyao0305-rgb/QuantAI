"""Accounting and chronology checks without database or external data."""
from copy import deepcopy
import unittest

from backtests import _run_backtest


class BaselineAccountingTests(unittest.TestCase):
    def test_no_signal_before_full_prior_window(self):
        rows = [dict(instrument_id='SYNTH', date=str(i), open=price, close=price)
                for i, price in enumerate([10, 11, 12, 1])]
        orders, _, _ = _run_backtest({'params': {'window': 1}}, rows)
        self.assertTrue(orders)
        self.assertEqual(orders[0]['date'], '2')

    def test_equity_reconciles_open_positions_and_replay(self):
        rows = [dict(instrument_id='SYNTH', date=str(i), open=price, close=price + 1)
                for i, price in enumerate([10, 11, 12, 13])]
        original = deepcopy(rows)
        result = _run_backtest({'params': {'window': 1}}, rows)
        orders, curve, cash = result
        shares = 0
        ledger_cash = 100000.0
        for point in curve:
            for order in orders:
                if order['date'] == point['date']:
                    direction = 1 if order['side'] == 'buy' else -1
                    shares += direction * order['shares']
                    ledger_cash -= direction * order['shares'] * order['price'] + order['fee']
            close = next(r['close'] for r in rows if r['date'] == point['date'])
            self.assertAlmostEqual(point['equity'], ledger_cash + shares * close, places=4)
        self.assertGreater(curve[-1]['equity'], cash)
        self.assertEqual(rows, original)
        self.assertEqual(result, _run_backtest({'params': {'window': 1}}, rows))


if __name__ == '__main__':
    unittest.main()

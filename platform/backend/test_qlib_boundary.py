"""Offline subprocess boundary checks; no database or providers."""
import unittest
from unittest.mock import patch
from engines.qlib_process import run


class QlibBoundaryTests(unittest.TestCase):
    def test_invalid_input_never_spawns(self):
        with patch('engines.qlib_process.subprocess.Popen') as spawn:
            for window in (0, 31, True):
                with self.assertRaises(ValueError):
                    run(lambda: True, window)
            spawn.assert_not_called()

    def test_expired_lease_never_spawns(self):
        with patch('engines.qlib_process.subprocess.Popen') as spawn:
            with self.assertRaisesRegex(ValueError, 'QLIB_STOPPED'):
                run(lambda: False, 1)
            spawn.assert_not_called()

    def test_running_cancellation_kills_process(self):
        with patch('engines.qlib_process.subprocess.Popen') as spawn:
            spawn.return_value.poll.return_value = None
            checks = iter([True, False])
            with self.assertRaisesRegex(ValueError, 'QLIB_STOPPED'):
                run(lambda: next(checks), 1)
            spawn.return_value.kill.assert_called_once()
            spawn.return_value.wait.assert_called_once()

    def test_running_timeout_kills_process(self):
        with patch('engines.qlib_process.subprocess.Popen') as spawn, patch('engines.qlib_process.time.monotonic', side_effect=[0, 2]):
            spawn.return_value.poll.return_value = None
            with self.assertRaisesRegex(ValueError, 'QLIB_TIMEOUT'):
                run(lambda: True, 1, timeout_seconds=1)
            spawn.return_value.kill.assert_called_once()


if __name__ == '__main__':
    unittest.main()

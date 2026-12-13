import threading
import time
import unittest
from unittest.mock import Mock

from ui_monitor import CachedSnapshotPoller


class CachedPollerTests(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.collect = Mock(return_value={'ocr': True})
        self.poller = CachedSnapshotPoller(self.collect, interval=30, clock=lambda: self.now)
        self.addCleanup(self.poller.close)

    def wait_result(self):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            result = self.poller.take()
            if not self.poller.poller.pending:
                return result
            time.sleep(.005)
        self.fail('Worker did not finish')

    def test_ttl_prevents_repeated_probes(self):
        self.assertTrue(self.poller.request())
        self.assertEqual(self.wait_result()['data'], {'ocr': True})
        self.now += 29
        self.assertFalse(self.poller.request())
        self.collect.assert_called_once_with()
        self.now += 1
        self.assertTrue(self.poller.request())
        self.wait_result()
        self.assertEqual(self.collect.call_count, 2)

    def test_invalidation_bypasses_ttl(self):
        self.poller.request()
        self.wait_result()
        self.poller.invalidate()
        self.assertTrue(self.poller.request())
        self.wait_result()
        self.assertEqual(self.collect.call_count, 2)

    def test_invalidated_inflight_result_is_discarded(self):
        entered, release = threading.Event(), threading.Event()

        def slow():
            entered.set()
            release.wait(2)
            return {'ocr': False}

        self.collect.side_effect = slow
        self.assertTrue(self.poller.request())
        try:
            self.assertTrue(entered.wait(1))
            self.poller.invalidate()
            self.assertFalse(self.poller.request())
        finally:
            release.set()
        self.assertIsNone(self.wait_result())
        self.collect.side_effect = None
        self.assertTrue(self.poller.request())
        self.assertEqual(self.wait_result()['data'], {'ocr': True})

    def test_error_is_reported_and_retried_after_ttl(self):
        self.collect.side_effect = OSError('disk')
        self.poller.request()
        result = self.wait_result()
        self.assertIn('OSError', result['error'])
        self.assertFalse(self.poller.request())
        self.collect.side_effect = None
        self.now += 30
        self.assertTrue(self.poller.request())
        self.assertEqual(self.wait_result()['data'], {'ocr': True})

    def test_closed_poller_does_not_restart(self):
        self.poller.close()
        self.poller.invalidate()
        self.assertFalse(self.poller.request())


if __name__ == '__main__':
    unittest.main()

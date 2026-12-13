import sys
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ui_monitor import MonitorChannel, collect_runtime_snapshot, collect_service_snapshot


class MonitorChannelTests(unittest.TestCase):
    def take(self, channel):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            result = channel.take()
            if not channel.poller.pending:
                return result
            time.sleep(.005)
        self.fail('monitor worker did not finish')

    def test_blocked_service_does_not_delay_gpu_or_ram(self):
        entered, release = threading.Event(), threading.Event()
        def slow():
            entered.set()
            release.wait(2)
            return 'service'
        service = MonitorChannel(slow)
        gpu = MonitorChannel(lambda: 'gpu')
        ram = MonitorChannel(lambda: 'ram')
        for channel in (service, gpu, ram):
            self.addCleanup(channel.close)
        self.addCleanup(release.set)
        self.assertTrue(service.request())
        self.assertTrue(entered.wait(1))
        self.assertTrue(gpu.request())
        self.assertTrue(ram.request())
        self.assertEqual(self.take(gpu)['data'], 'gpu')
        self.assertEqual(self.take(ram)['data'], 'ram')
        self.assertTrue(service.poller.pending)
        self.assertFalse(service.request())
        release.set()
        self.assertEqual(self.take(service)['data'], 'service')

    def test_cadence_and_invalidation(self):
        now = [100]
        channel = MonitorChannel(lambda: 'data', interval=5, clock=lambda: now[0])
        self.addCleanup(channel.close)
        self.assertTrue(channel.request())
        self.take(channel)
        now[0] += 4
        self.assertFalse(channel.request())
        now[0] += 1
        self.assertTrue(channel.request())
        self.take(channel)
        channel.invalidate()
        self.assertTrue(channel.request())
        self.take(channel)

    def test_invalidated_pending_result_is_not_applied(self):
        release = threading.Event()
        def collect(value):
            release.wait(2)
            return value
        now = [0]
        channel = MonitorChannel(collect, clock=lambda: now[0])
        self.addCleanup(channel.close)
        self.addCleanup(release.set)
        self.assertTrue(channel.request('old'))
        now[0] = 10
        self.assertTrue(channel.slow())
        channel.invalidate()
        self.assertFalse(channel.request('new'))
        release.set()
        self.assertIsNone(self.take(channel))
        self.assertFalse(channel.slow())
        self.assertTrue(channel.request('new'))
        self.assertEqual(self.take(channel)['data'], 'new')

    def test_error_and_close(self):
        channel = MonitorChannel(Mock(side_effect=OSError('failed')))
        self.assertTrue(channel.request())
        self.assertIn('OSError', self.take(channel)['error'])
        channel.close()
        self.assertFalse(channel.request())


class CollectionTests(unittest.TestCase):
    def test_runtime_collector_reads_only_models_and_selected_telemetry(self):
        state = dict(backend_kind='strata-cli', managed=True, alive=True)
        multi = SimpleNamespace(all_states=Mock(return_value={'a': state, 'b': state}),
                                strata_telemetry=Mock(return_value={'ram_mib': 10}))
        with patch.dict(sys.modules, {'multi': multi}):
            result = collect_runtime_snapshot('a')
        self.assertEqual(result['telemetry'], {'a': {'ram_mib': 10}})
        self.assertEqual(result['errors'], {})
        multi.all_states.assert_called_once_with()
        multi.strata_telemetry.assert_called_once_with(state)
        self.assertNotIn('gpus', result)
        self.assertNotIn('builtins', result)

    def test_service_collector_returns_matching_profiles_and_states(self):
        profiles = [{'id': 'a', 'name': 'A'}]
        core = SimpleNamespace(get_status=Mock(return_value={}))
        custom = SimpleNamespace(list_profiles=Mock(return_value=profiles),
                                 inspect=Mock(return_value={'state': 'stopped'}))
        with patch.dict(sys.modules, {'core': core, 'custom_services': custom}):
            result = collect_service_snapshot(lambda sid, status: 'stopped')
        self.assertEqual(result['custom_profiles'], profiles)
        self.assertEqual(result['custom'], {'a': {'state': 'stopped'}})
        self.assertEqual(len(result['builtins']), 4)
        self.assertEqual(result['errors'], {})
        custom.list_profiles.assert_called_once_with()

    def test_failed_custom_probe_does_not_publish_partial_profiles(self):
        core = SimpleNamespace(get_status=Mock(return_value={}))
        custom = SimpleNamespace(list_profiles=Mock(return_value=[{'id': 'a'}]),
                                 inspect=Mock(side_effect=OSError('disk')))
        with patch.dict(sys.modules, {'core': core, 'custom_services': custom}):
            result = collect_service_snapshot(lambda sid, status: 'stopped')
        self.assertIn('custom', result['errors'])
        self.assertIn('builtins', result)
        self.assertNotIn('custom_profiles', result)
        self.assertNotIn('custom', result)


if __name__ == '__main__':
    unittest.main()

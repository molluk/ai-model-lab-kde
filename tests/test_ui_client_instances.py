import sys
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ui_monitor import collect_client_availability, instance_table_rows


class ClientAvailabilityTests(unittest.TestCase):
    def test_missing_client_does_not_hide_installed_client(self):
        probe = Mock(side_effect=['/bin/pi', FileNotFoundError('opencode')])
        with patch.dict(sys.modules, {'client_launcher': SimpleNamespace(
                CLIENTS=('pi', 'opencode'), find_executable=probe)}):
            result = collect_client_availability()
        self.assertEqual(result['pi'], {'installed': True, 'error': None})
        self.assertEqual(result['opencode'], {'installed': False, 'error': None})
        self.assertEqual(probe.call_count, 2)

    def test_probe_error_is_not_missing(self):
        probe = Mock(side_effect=[PermissionError('disk'), '/bin/opencode'])
        with patch.dict(sys.modules, {'client_launcher': SimpleNamespace(
                CLIENTS=('pi', 'opencode'), find_executable=probe)}):
            result = collect_client_availability()
        self.assertIsNone(result['pi']['installed'])
        self.assertIn('PermissionError', result['pi']['error'])
        self.assertTrue(result['opencode']['installed'])


class InstanceRowsTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 1, 1, 12, 1, 2)
        self.state = dict(managed=True, alive=True, state='running', pid=42,
                          started_at='2026-01-01T12:00:00')
        self.profiles = [{'id': 'a', 'gpu': 'GPU-A', 'port': 8090}]

    def test_only_managed_live_rows_are_included(self):
        rows = instance_table_rows({'a': self.state, 'b': dict(self.state, managed=False),
                                    'c': dict(self.state, alive=False)}, self.profiles, now=self.now)
        self.assertEqual(rows, [('a', 'GPU-A', '8090', 'running', '42', '00:01:02')])

    def test_uptime_changes_only_last_column(self):
        before = instance_table_rows({'a': self.state}, self.profiles, now=self.now)[0]
        after = instance_table_rows({'a': self.state}, self.profiles,
                                    now=self.now.replace(second=3))[0]
        self.assertEqual(before[:5], after[:5])
        self.assertEqual(after[-1], '00:01:03')

    def test_actual_values_override_profile(self):
        state = dict(self.state, gpu='GPU-B', port=9090)
        row = instance_table_rows({'a': state}, self.profiles, now=self.now)[0]
        self.assertEqual(row[1:3], ('GPU-B', '9090'))

    def test_invalid_timestamp_and_missing_fields(self):
        row = instance_table_rows({'z': dict(self.state, started_at='bad', pid=None)}, [],
                                  auto='авто', now=self.now)[0]
        self.assertEqual(row, ('z', 'авто', '8080', 'running', '—', '—'))

    def test_timezone_aware_timestamp(self):
        state = dict(self.state, started_at='2026-01-01T12:00:00+00:00')
        row = instance_table_rows({'a': state}, self.profiles,
                                  now=self.now.replace(tzinfo=timezone.utc))[0]
        self.assertEqual(row[-1], '00:01:02')


if __name__ == '__main__':
    unittest.main()

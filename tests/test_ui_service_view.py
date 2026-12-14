import unittest
from ui_service_view import runtime_summary, service_counts, service_display_state


class ServiceViewTests(unittest.TestCase):
    def test_unknown_not_empty(self):
        self.assertIsNone(runtime_summary(None))
        self.assertIsNone(runtime_summary({}, stale=True))
        self.assertEqual(runtime_summary({}), {'active': 0, 'ready': 0, 'starting': 0})

    def test_owned_alive_only(self):
        states = {
            'a': {'managed': True, 'alive': True, 'state': 'running'},
            'b': {'managed': True, 'alive': True, 'state': 'starting'},
            'c': {'managed': False, 'alive': True, 'state': 'running'},
            'd': {'managed': True, 'alive': False, 'state': 'running'},
            'e': {'managed': True, 'alive': True, 'state': 'error'},
        }
        self.assertEqual(runtime_summary(states), {'active': 3, 'ready': 1, 'starting': 1})

    def test_external_not_running(self):
        self.assertEqual(service_counts(['a', 'b', 'c'], {'a': 'running', 'b': 'external'}),
                         dict(running=1, stopped=0, external=1, busy=0, unknown=1))

    def test_stale_and_busy(self):
        self.assertEqual(service_counts(['a', 'b'], {'a': 'running', 'b': 'stopped'}, {'a'}, True),
                         dict(running=0, stopped=0, external=0, busy=1, unknown=1))

    def test_invalid_service_states(self):
        self.assertEqual(service_display_state('a', {'a': 'unexpected'}), 'unknown')
        self.assertEqual(service_display_state('a', {'a': 'running'}, stale=True), 'unknown')
        self.assertEqual(service_display_state('a', {}, busy={'a'}, stale=True), 'busy')

    def test_duplicate_ids(self):
        self.assertEqual(service_counts(['a', 'a'], {'a': 'stopped'})['stopped'], 1)


if __name__ == '__main__':
    unittest.main()

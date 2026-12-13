import unittest
from unittest.mock import Mock

from ui_monitor import checked_service_action, service_intent


class ServiceActionTests(unittest.TestCase):
    def setUp(self):
        self.start = Mock(return_value='started')
        self.stop = Mock(return_value='stopped')

    def check(self, displayed, actual, custom=False):
        return checked_service_action(displayed, Mock(return_value=actual),
                                      self.start, self.stop, custom=custom)

    def test_stopped_starts(self):
        self.assertEqual(self.check('stopped', 'stopped'), 'started')
        self.start.assert_called_once_with()
        self.stop.assert_not_called()

    def test_running_stops(self):
        self.assertEqual(self.check('running', 'running'), 'stopped')
        self.stop.assert_called_once_with()
        self.start.assert_not_called()

    def test_changed_or_external_never_inverts_action(self):
        for shown, actual in [('running', 'stopped'), ('stopped', 'running'),
                              ('running', 'external'), ('stopped', 'external'),
                              ('external', 'external'), (None, 'stopped')]:
            with self.subTest(shown=shown, actual=actual):
                with self.assertRaises(RuntimeError):
                    self.check(shown, actual)
        self.start.assert_not_called()
        self.stop.assert_not_called()

    def test_custom_pid_reuse_is_rejected(self):
        shown = dict(state='running', managed=True, pid=42, ticks=10)
        with self.assertRaises(RuntimeError):
            self.check(shown, dict(shown, ticks=11), True)
        self.stop.assert_not_called()

    def test_custom_starting_can_stop_but_unknown_cannot_start(self):
        shown = dict(state='starting', managed=True, pid=42)
        self.assertEqual(self.check(shown, shown, True), 'stopped')
        self.assertIsNone(service_intent({}, custom=True))
        self.assertIsNone(service_intent(dict(state='running', managed=False), custom=True))
        self.assertEqual(service_intent(dict(state='error', managed=False), custom=True), 'start')

    def test_probe_failure_never_dispatches(self):
        with self.assertRaises(OSError):
            checked_service_action('stopped', Mock(side_effect=OSError('probe')),
                                   self.start, self.stop)
        self.start.assert_not_called()
        self.stop.assert_not_called()


if __name__ == '__main__':
    unittest.main()

import unittest

from gui_diagnostics import GuiDiagnostics


class GuiDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.diag = GuiDiagnostics(clock=lambda: self.now, sample_limit=4, event_limit=2)

    def test_heartbeat_measures_excess_not_timer_interval(self):
        self.now = .25
        self.assertEqual(self.diag.pulse(), 0)
        self.now = .75
        self.assertEqual(self.diag.pulse(), 250)
        metric = self.diag.snapshot()['metrics']['gui.event_loop_delay']
        self.assertEqual(metric['slow_count'], 1)
        self.assertEqual(metric['max_ms'], 250)

    def test_late_timer_resynchronizes(self):
        self.now = 10
        self.diag.pulse()
        self.now = 10.25
        self.assertEqual(self.diag.pulse(), 0)

    def test_measure_preserves_result_and_records_exception(self):
        def work():
            self.now += .125
            return 'ok'
        self.assertEqual(self.diag.measure('gui.work', work), 'ok')
        def fail():
            self.now += .25
            raise ValueError('failure')
        with self.assertRaises(ValueError):
            self.diag.measure('gui.work', fail)
        metric = self.diag.snapshot()['metrics']['gui.work']
        self.assertEqual(metric['count'], 2)
        self.assertEqual(metric['max_ms'], 250)

    def test_bounded_history_preserves_lifetime_count_and_max(self):
        for seconds in [1, .1, .2, .3, .4]:
            self.diag.record('gui.work', seconds)
        result = self.diag.snapshot()
        metric = result['metrics']['gui.work']
        self.assertEqual(metric['recent_samples'], 4)
        self.assertEqual(metric['count'], 5)
        self.assertEqual(metric['max_ms'], 1000)
        self.assertEqual(metric['recent_p95_ms'], 400)
        self.assertEqual(len(result['recent_slow_events']), 2)

    def test_background_threshold_is_independent(self):
        self.diag.record('worker.monitor', 2, threshold=3)
        self.diag.record('worker.monitor', 4, threshold=3)
        self.assertEqual(self.diag.snapshot()['metrics']['worker.monitor']['slow_count'], 1)

    def test_reset_clears_history_and_heartbeat_baseline(self):
        self.now = 5
        self.diag.pulse()
        self.diag.reset()
        self.now = 5.25
        self.assertEqual(self.diag.pulse(), 0)
        self.assertEqual(self.diag.snapshot()['recent_slow_events'], [])
        self.assertEqual(self.diag.snapshot()['metrics']['gui.event_loop_delay']['count'], 1)


if __name__ == '__main__':
    unittest.main()

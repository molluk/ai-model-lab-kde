import unittest

from ui_monitor import monitor_intervals, ProcessUsageSampler


class ProcessUsageTests(unittest.TestCase):
    def setUp(self):
        self.now = 10.0
        self.cpu = 1.0
        self.status = 'Name:\tpython\nVmRSS:\t2048 kB\nVmHWM:\t4096 kB\nThreads:\t3\n'
        self.sampler = ProcessUsageSampler(clock=lambda: self.now, cpu_clock=lambda: self.cpu,
                                           read_status=lambda: self.status)

    def test_first_sample_does_not_invent_cpu_percent(self):
        self.assertEqual(self.sampler(), dict(cpu_percent_one_core=None, rss_mib=2.0,
                                             peak_rss_mib=4.0, threads=3))

    def test_cpu_percent_uses_elapsed_wall_time_and_can_exceed_100(self):
        self.sampler()
        self.now += 2
        self.cpu += 3
        self.assertEqual(self.sampler()['cpu_percent_one_core'], 150.0)

    def test_failed_read_keeps_last_valid_baseline(self):
        self.sampler()
        self.now += 1
        self.cpu += .5
        original = self.status
        self.status = 'Name:\tpython\n'
        with self.assertRaises(KeyError):
            self.sampler()
        self.status = original
        self.now += 1
        self.cpu += .5
        self.assertEqual(self.sampler()['cpu_percent_one_core'], 50.0)

    def test_clock_reset_returns_unknown_cpu(self):
        self.sampler()
        self.now -= 1
        self.assertIsNone(self.sampler()['cpu_percent_one_core'])

    def test_background_policy_reduces_polling_and_result_checks(self):
        self.assertEqual(monitor_intervals(False), (3000, 200))
        self.assertEqual(monitor_intervals(True), (15000, 1000))

    def test_real_linux_process_status(self):
        sample = ProcessUsageSampler()()
        self.assertGreater(sample['rss_mib'], 0)
        self.assertGreaterEqual(sample['peak_rss_mib'], sample['rss_mib'])
        self.assertGreaterEqual(sample['threads'], 1)


if __name__ == '__main__':
    unittest.main()

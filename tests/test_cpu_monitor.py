"""Linux CPU sampler regression tests using fake proc/sysfs."""
from pathlib import Path
import tempfile
import unittest

from ui_monitor import CpuSampler, cpu_counters, cpu_percent, cpuinfo_frequencies


class CpuMonitorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.proc = self.root / 'proc'
        self.sysfs = self.root / 'sys'
        self.proc.mkdir()
        self.sysfs.mkdir()
        self.now = 0
        self.sample = CpuSampler(proc=self.proc, sysfs=self.sysfs, clock=lambda: self.now)

    def write(self, root, path, value):
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(value)

    def test_guest_not_counted_twice(self):
        self.assertEqual(cpu_counters('cpu 10 2 3 40 5 1 2 1 8 1')['cpu'], (64, 45))
        self.assertEqual(cpu_percent((100, 60), (200, 80)), 80)
        self.assertIsNone(cpu_percent((100, 60), (90, 50)))

    def test_first_sample_and_per_thread_delta(self):
        self.write(self.proc, 'stat', 'cpu 20 0 0 180\ncpu0 10 0 0 90\ncpu1 10 0 0 90\n')
        self.assertIsNone(self.sample()['util'])
        self.now = 3
        self.write(self.proc, 'stat', 'cpu 120 0 0 280\ncpu0 90 0 0 110\ncpu1 30 0 0 170\n')
        data = self.sample()
        self.assertEqual(data['util'], 50)
        self.assertEqual([x['util'] for x in data['cores']], [80, 20])
        self.assertEqual(data['interval_s'], 3)

    def test_frequency_fallback_and_sensors(self):
        self.write(self.proc, 'stat', 'cpu 20 0 0 180\ncpu0 10 0 0 90\ncpu1 10 0 0 90\n')
        self.write(self.proc, 'cpuinfo', 'processor : 0\ncpu MHz : 2300\n\nprocessor : 1\ncpu MHz : 2100\n')
        self.write(self.sysfs, 'devices/system/cpu/cpu0/cpufreq/scaling_cur_freq', '3300000')
        for name, driver, value in [('hwmon0','coretemp','65000'), ('hwmon1','nvme','90000')]:
            self.write(self.sysfs, f'class/hwmon/{name}/name', driver)
            self.write(self.sysfs, f'class/hwmon/{name}/temp1_input', value)
        data = self.sample()
        self.assertEqual(data['frequency_avg_mhz'], 2700)
        self.assertEqual([x['frequency_source'] for x in data['cores']], ['cpufreq','proc_cpuinfo'])
        self.assertEqual(data['temperature_max_c'], 65)
        self.assertEqual(len(data['temperatures']), 1)

    def test_missing_data_not_zero(self):
        self.write(self.proc, 'stat', 'cpu 1 0 0 9\ncpu0 1 0 0 9\n')
        data = self.sample()
        self.assertIsNone(data['frequency_avg_mhz'])
        self.assertIsNone(data['temperature_max_c'])
        self.assertIsNone(data['cores'][0]['util'])
        self.write(self.proc, 'stat', '')
        with self.assertRaises(ValueError):
            self.sample()
        self.write(self.proc, 'stat', 'cpu 2 0 0 18\ncpu0 2 0 0 18\n')
        self.assertIsNone(self.sample()['util'])

    def test_malformed_input(self):
        self.assertEqual(cpu_counters('cpu0 1 broken 2 3\nfoo 1 2 3 4'), {})
        self.assertEqual(cpuinfo_frequencies('processor: 1\ncpu MHz: nan'), {})


if __name__ == '__main__':
    unittest.main()

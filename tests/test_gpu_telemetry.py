import unittest
from unittest import mock

import gpu_telemetry as gt


A = "GPU-aaaa"
B = "GPU-bbbb"
INVENTORY = "0, GPU-aaaa, 18000, 22000\n1, GPU-bbbb, 6000, 12000\n"


class GpuTelemetryTests(unittest.TestCase):
    def collect(self, compute, identities=None):
        tree = mock.Mock(side_effect=identities or [{42: (1, 100), 43: (42, 101)}] * 2)
        query = mock.Mock(side_effect=[INVENTORY, compute])
        return gt.collect(42, 100, query=query, tree=tree)

    def test_split_allocations_and_foreign_pid(self):
        rows = self.collect("GPU-aaaa, 42, 12000\nGPU-aaaa, 43, 1000\n"
                            "GPU-bbbb, 42, 4000\nGPU-bbbb, 900, 500\n")
        self.assertEqual(rows[A]["process_mib"], 13000)
        self.assertEqual(rows[B]["process_mib"], 4000)
        self.assertEqual(rows[B]["processes"], [{"pid": 42, "ticks": 100, "used_mib": 4000}])

    def test_unknown_owned_usage_is_not_zero(self):
        with self.assertRaises(ValueError):
            self.collect("GPU-aaaa, 42, N/A\n")

    def test_unknown_foreign_usage_is_ignored(self):
        rows = self.collect("GPU-aaaa, 42, 1000\nGPU-bbbb, 900, N/A\n")
        self.assertEqual(rows[A]["process_mib"], 1000)
        self.assertEqual(rows[B]["process_mib"], 0)

    def test_duplicate_compute_row_rejected(self):
        with self.assertRaises(ValueError):
            self.collect("GPU-aaaa, 42, 1000\nGPU-aaaa, 42, 1000\n")

    def test_pid_reuse_or_child_change_rejected(self):
        with self.assertRaisesRegex(ValueError, "tree changed"):
            self.collect("GPU-aaaa, 42, 1000\n",
                         [{42: (1, 100)}, {42: (1, 101)}])

    def test_native_engine_must_match_tree(self):
        with self.assertRaisesRegex(ValueError, "native engine"):
            gt.collect(42, 100, engine=(43, 999),
                       tree=lambda *_: {42: (1, 100), 43: (42, 101)})

    def test_summary_keeps_independent_peaks(self):
        first = self.collect("GPU-aaaa, 42, 1000\nGPU-bbbb, 43, 4000\n")
        second = self.collect("GPU-aaaa, 42, 2000\nGPU-bbbb, 43, 3000\n")
        sampler = gt.Sampler(collector=mock.Mock(side_effect=[first, second]))
        sampler.sample(42, 100, force=True)
        sampler.sample(42, 100, force=True)
        summary = sampler.summary()
        self.assertEqual(summary["status"], "observed")
        self.assertEqual(summary["observed_gpu_uuids"], [A, B])
        self.assertEqual(summary["devices"][A]["process_peak_mib"], 2000)
        self.assertEqual(summary["devices"][B]["process_peak_mib"], 4000)

    def test_missing_sample_and_throttle(self):
        first = self.collect("GPU-aaaa, 42, 1000\n")
        collector = mock.Mock(side_effect=[first, ValueError("unknown")])
        sampler = gt.Sampler(clock=lambda: 1, collector=collector)
        sampler.sample(42, 100)
        sampler.sample(42, 100)
        sampler.sample(42, 100, force=True)
        self.assertEqual(collector.call_count, 2)
        self.assertEqual(sampler.summary()["status"], "incomplete")
        self.assertEqual(sampler.summary()["valid_samples"], 1)

    def test_startup_tracks_independent_device_peaks(self):
        first = gt.parse_inventory("0, GPU-aaaa, 1000, 22000\n1, GPU-bbbb, 2000, 12000")
        loading = gt.parse_inventory("0, GPU-aaaa, 20000, 22000\n1, GPU-bbbb, 5000, 12000")
        ready = gt.parse_inventory("0, GPU-aaaa, 18000, 22000\n1, GPU-bbbb, 9000, 12000")
        sampler = gt.StartupSampler(clock=lambda: 1, inventory=mock.Mock(side_effect=[first, loading, ready]))
        sampler.sample('before_launch', force=True)
        sampler.sample('loading', force=True)
        sampler.sample('ready', force=True)
        result = sampler.summary()
        self.assertEqual(result['status'], 'observed')
        self.assertFalse(result['exact_peak_verified'])
        self.assertFalse(result['process_attribution'])
        self.assertEqual(result['devices'][A]['observed_peak_mib'], 20000)
        self.assertEqual(result['devices'][B]['observed_delta_mib'], 7000)

    def test_startup_missing_sample_or_failure_is_incomplete(self):
        first = gt.parse_inventory(INVENTORY)
        for phase, middle in (('ready', None), ('failed', first)):
            sampler = gt.StartupSampler(inventory=mock.Mock(side_effect=[first, middle, first]))
            for step in ('before_launch', 'loading', phase):
                sampler.sample(step, force=True)
            self.assertEqual(sampler.summary()['status'], 'incomplete')
        sampler = gt.StartupSampler(inventory=lambda: first)
        sampler.sample('before_launch', force=True)
        sampler.sample('ready', force=True)
        self.assertEqual(sampler.summary()['status'], 'incomplete')

    def test_startup_capacity_change_does_not_report_delta(self):
        first = gt.parse_inventory(INVENTORY)
        changed = {A: first[A]}
        sampler = gt.StartupSampler(inventory=mock.Mock(side_effect=[first, changed, changed]))
        for phase in ('before_launch', 'loading', 'ready'):
            sampler.sample(phase, force=True)
        result = sampler.summary()
        self.assertEqual(result['status'], 'incomplete')
        self.assertIsNone(result['devices'][A]['observed_delta_mib'])

    def test_startup_throttle_and_forced_end(self):
        first = gt.parse_inventory(INVENTORY)
        inventory = mock.Mock(return_value=first)
        clock = mock.Mock(side_effect=[0, 0, .5, 1.1, 1.2])
        sampler = gt.StartupSampler(clock=clock, inventory=inventory)
        sampler.sample('before_launch', force=True)
        sampler.sample('loading')
        sampler.sample('loading')
        sampler.sample('ready', force=True)
        self.assertEqual(inventory.call_count, 3)
        self.assertEqual(sampler.summary()['status'], 'observed')
        self.assertEqual(sampler.summary()['max_sample_gap_s'], 1.1)

    def test_inventory_change_invalidates_coverage(self):
        first = self.collect("GPU-aaaa, 42, 1000\n")
        second = {A: first[A]}
        sampler = gt.Sampler(collector=mock.Mock(side_effect=[first, second]))
        sampler.sample(42, 100, force=True)
        sampler.sample(42, 100, force=True)
        self.assertFalse(sampler.summary()["inventory_consistent"])
        self.assertEqual(sampler.summary()["status"], "incomplete")


if __name__ == "__main__":
    unittest.main()

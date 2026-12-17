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

    def test_workload_scopes_do_not_mix_peaks(self):
        low = self.collect("GPU-aaaa, 42, 1000\n")
        high = self.collect("GPU-aaaa, 42, 9000\n")
        middle = self.collect("GPU-aaaa, 42, 4000\n")
        sampler = gt.Sampler(collector=mock.Mock(side_effect=[high, low, middle, low, low, high]))
        sampler.sample(42, 100, force=True)
        for phase in ('before', 'poll', 'after'):
            sampler.sample(42, 100, stage='vision', phase=phase, force=True)
        for phase in ('before', 'after'):
            sampler.sample(42, 100, stage='long_context', phase=phase, force=True)
        result = sampler.workload_summary({'vision': {'status': 'PASS'}, 'long_context': {'status': 'FAIL'}})
        vision = result['stages']['vision']
        self.assertEqual(vision['status'], 'observed')
        self.assertEqual(vision['devices'][A]['process_peak_mib'], 4000)
        self.assertEqual(vision['devices'][A]['observed_process_increase_mib'], 3000)
        self.assertEqual(result['stages']['long_context']['status'], 'boundary_only')
        self.assertEqual(result['stages']['long_context']['suite_status'], 'FAIL')
        self.assertEqual(result['stages']['text_4096']['status'], 'not_sampled')
        self.assertFalse(result['per_tier_attribution'])
        self.assertFalse(result['exact_peak_verified'])

    def test_workload_missing_poll_is_incomplete(self):
        good = self.collect("GPU-aaaa, 42, 1000\n")
        sampler = gt.Sampler(collector=mock.Mock(side_effect=[good, ValueError("missing"), good]))
        for phase in ('before', 'poll', 'after'):
            sampler.sample(42, 100, stage='vision', phase=phase, force=True)
        row = sampler.workload_summary({})['stages']['vision']
        self.assertEqual(row['status'], 'incomplete')
        self.assertEqual(row['valid_samples'], 2)

    def test_workload_changed_gpu_inventory(self):
        good = self.collect("GPU-aaaa, 42, 1000\n")
        sampler = gt.Sampler(collector=mock.Mock(side_effect=[good, {A: good[A]}]))
        for phase in ('before', 'after'):
            sampler.sample(42, 100, stage='code_16384', phase=phase, force=True)
        row = sampler.workload_summary({})['stages']['code_16384']
        self.assertEqual(row['status'], 'incomplete')
        self.assertNotIn('observed_process_increase_mib', row['devices'][A])

    def test_workload_requires_boundaries_and_valid_labels(self):
        good = self.collect("GPU-aaaa, 42, 1000\n")
        sampler = gt.Sampler(collector=lambda *args, **kwargs: good)
        sampler.sample(42, 100, stage='vision', phase='poll', force=True)
        self.assertEqual(sampler.workload_summary({})['stages']['vision']['status'], 'incomplete')
        with self.assertRaises(ValueError):
            sampler.sample(42, 100, stage='vision', force=True)

    def test_workload_truncation_is_not_complete(self):
        good = self.collect("GPU-aaaa, 42, 1000\n")
        sampler = gt.Sampler(collector=lambda *args, **kwargs: good)
        with mock.patch.object(gt, 'MAX_SAMPLES', 2):
            for phase in ('before', 'poll', 'after'):
                sampler.sample(42, 100, stage='vision', phase=phase, force=True)
        result = sampler.workload_summary({})
        self.assertTrue(result['truncated'])
        self.assertEqual(result['stages']['vision']['status'], 'incomplete')

    def test_context_request_scopes_share_sampler_without_mixing(self):
        low = self.collect("GPU-aaaa, 42, 1000\n")
        mid = self.collect("GPU-aaaa, 42, 4000\n")
        high = self.collect("GPU-aaaa, 42, 9000\n")
        sampler = gt.Sampler(collector=mock.Mock(side_effect=[low, low, low, low, mid, low, high, low]))
        sampler.sample(42, 100, stage='long_context', phase='before', force=True)
        with sampler.context_request(42, 100, 'calibration'):
            pass
        with sampler.context_request(42, 100, '32768'):
            sampler.sample(42, 100, stage='long_context', phase='poll', force=True)
        with sampler.context_request(42, 100, '65536'):
            pass
        result = sampler.context_summary({'calibration': {'input_tokens': 5000}, 'tiers': [
            {'target_context': 32768, 'actual_input_tokens': 31000, 'status': 'PASS'},
            {'target_context': 65536, 'status': 'TIMEOUT'}]}, 98304)
        requests = result['requests']
        self.assertEqual(requests['calibration']['status'], 'boundary_only')
        self.assertEqual(requests['32768']['status'], 'observed')
        self.assertEqual(requests['32768']['devices'][A]['process_peak_mib'], 4000)
        self.assertEqual(requests['65536']['devices'][A]['process_peak_mib'], 9000)
        self.assertEqual(requests['65536']['suite_status'], 'TIMEOUT')
        self.assertEqual(requests['98304']['status'], 'not_sampled')
        self.assertNotIn('131072', requests)
        self.assertFalse(result['independent_cold_starts'])

    def test_context_scope_closes_on_exception(self):
        good = self.collect("GPU-aaaa, 42, 1000\n")
        sampler = gt.Sampler(collector=lambda *args, **kwargs: good)
        with self.assertRaises(TimeoutError):
            with sampler.context_request(42, 100, '32768'):
                raise TimeoutError()
        sampler.sample(42, 100, stage='long_context', phase='poll', force=True)
        self.assertNotIn('context_request', sampler.samples[-1])
        self.assertEqual(sampler.context_summary({}, 32768)['requests']['32768']['status'], 'boundary_only')

    def test_context_scope_rejects_overlap_and_reuse(self):
        good = self.collect("GPU-aaaa, 42, 1000\n")
        sampler = gt.Sampler(collector=lambda *args, **kwargs: good)
        with sampler.context_request(42, 100, '32768'):
            with self.assertRaises(ValueError):
                with sampler.context_request(42, 100, '65536'):
                    pass
        with self.assertRaises(ValueError):
            with sampler.context_request(42, 100, '32768'):
                pass

    def test_context_boundaries_do_not_count_as_stage_polls(self):
        good = self.collect("GPU-aaaa, 42, 1000\n")
        sampler = gt.Sampler(collector=lambda *args, **kwargs: good)
        sampler.sample(42, 100, stage='long_context', phase='before', force=True)
        with sampler.context_request(42, 100, '32768'):
            pass
        sampler.sample(42, 100, stage='long_context', phase='after', force=True)
        self.assertEqual(sampler.workload_summary({})['stages']['long_context']['status'], 'boundary_only')

    def test_context_missing_probe_is_incomplete(self):
        good = self.collect("GPU-aaaa, 42, 1000\n")
        sampler = gt.Sampler(collector=mock.Mock(side_effect=[good, ValueError('missing'), good]))
        with sampler.context_request(42, 100, '32768'):
            sampler.sample(42, 100, stage='long_context', phase='poll', force=True)
        row = sampler.context_summary({}, 32768)['requests']['32768']
        self.assertEqual(row['status'], 'incomplete')
        self.assertEqual(row['valid_samples'], 2)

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

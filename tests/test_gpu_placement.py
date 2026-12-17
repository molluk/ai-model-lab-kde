import copy
import unittest

from gpu_placement import assess_queue, check_vector

A, B = 'GPU-a', 'GPU-b'
BASE = {A: {'index': 0, 'total_mib': 22000, 'used_mib': 2000},
        B: {'index': 1, 'total_mib': 12000, 'used_mib': 1000}}


def trial():
    return {'status': 'completed', 'started_by_benchmark': True, 'shutdown_status': 'stopped',
            'gpu_inventory_start': copy.deepcopy(BASE), 'gpu_process_telemetry': {
                'schema_version': 1, 'scope': 'owned_compute_tree_after_readiness', 'status': 'observed',
                'inventory_consistent': True, 'truncated': False, 'samples': 3, 'valid_samples': 3,
                'observed_gpu_uuids': [A, B], 'devices': {
                    A: {'total_mib': 22000, 'samples': 3, 'device_peak_mib': 18000, 'process_peak_mib': 15000},
                    B: {'total_mib': 12000, 'samples': 3, 'device_peak_mib': 9000, 'process_peak_mib': 8500}}}}


class PlacementTests(unittest.TestCase):
    def assess(self, first=None, second=None, current=None, **quality):
        rank = {'policy': 'repeated_quality_pareto_v1', 'fronts': [['v']], 'reasons': [],
                'variants': {'v': dict(expected=2, quality_passes=2, quality_consistent=True) | quality}}
        return assess_queue([('v', first or trial(), {}), ('v', second or trial(), {})], rank,
                            current=BASE if current is None else current)['variants']['v']

    def test_asymmetric_fit_and_no_pooling(self):
        row = self.assess()
        self.assertEqual(row['status'], 'observed_demand_fits')
        self.assertEqual(row['devices'][B]['required_delta_mib'], 8500)
        now = copy.deepcopy(BASE)
        now[B]['used_mib'] = 3000
        self.assertEqual(self.assess(current=now)['status'], 'insufficient_vram')
        self.assertTrue(self.assess(current=now)['devices'][A]['fits'])

    def test_maximum_across_rounds(self):
        second = trial()
        second['gpu_process_telemetry']['devices'][A]['process_peak_mib'] = 17500
        self.assertEqual(self.assess(second=second)['devices'][A]['required_delta_mib'], 17500)

    def test_changed_placement(self):
        second = trial()
        second['gpu_process_telemetry']['observed_gpu_uuids'] = [A]
        second['gpu_process_telemetry']['devices'][B]['process_peak_mib'] = 0
        self.assertEqual(self.assess(second=second)['status'], 'insufficient_evidence')

    def test_unknown_coverage(self):
        first = trial()
        first['gpu_process_telemetry']['valid_samples'] = 2
        self.assertEqual(self.assess(first=first)['status'], 'insufficient_evidence')

    def test_missing_baseline(self):
        first = trial()
        first.pop('gpu_inventory_start')
        self.assertEqual(self.assess(first=first)['status'], 'insufficient_evidence')

    def test_quality_gate(self):
        self.assertEqual(self.assess(quality_passes=1)['status'], 'excluded_quality')

    def test_gpu_index_change_allowed_uuid_change_not_allowed(self):
        now = copy.deepcopy(BASE)
        now[A]['index'], now[B]['index'] = 1, 0
        self.assertEqual(self.assess(current=now)['status'], 'observed_demand_fits')
        now['GPU-c'] = now.pop(B)
        self.assertEqual(self.assess(current=now)['status'], 'insufficient_evidence')

    def test_capacity_and_lifecycle_change(self):
        now = copy.deepcopy(BASE)
        now[B]['total_mib'] = 16000
        self.assertEqual(self.assess(current=now)['status'], 'insufficient_evidence')
        first = trial()
        first['shutdown_status'] = 'unknown'
        self.assertEqual(self.assess(first=first)['status'], 'insufficient_evidence')

    def test_recheck_against_fresh_inventory(self):
        vector = self.assess()['devices']
        now = copy.deepcopy(BASE)
        now[B]['used_mib'] = 4000
        self.assertEqual(check_vector(vector, now)['status'], 'insufficient_vram')
        self.assertEqual(vector[B]['current_used_mib'], 1000)

    def test_explicit_placement_requires_observed_uuids(self):
        first = trial()
        first['profile'] = {'placement_gpus': 'GPU-0123456789abcdef,GPU-fedcba9876543210',
                            'placement_split_mode': 'layer', 'placement_tensor_split': '2,1'}
        first['explicit_gpu_placement'] = {'gpu_uuids': first['profile']['placement_gpus'].split(','),
                                           'split_mode': 'layer', 'tensor_split': ['2', '1']}
        self.assertEqual(self.assess(first=first)['status'], 'insufficient_evidence')

    def test_explicit_placement_matching_observation_and_default_ngl(self):
        a, b = 'GPU-0123456789abcdef', 'GPU-fedcba9876543210'
        row = trial()
        mapping = {A: a, B: b}
        inventory = {mapping[k]: v for k, v in row['gpu_inventory_start'].items()}
        row['gpu_inventory_start'] = inventory
        telemetry = row['gpu_process_telemetry']
        telemetry['devices'] = {mapping[k]: v for k, v in telemetry['devices'].items()}
        telemetry['observed_gpu_uuids'] = sorted([a, b])
        row['profile'] = {'placement_gpus': a + ',' + b, 'placement_split_mode': 'layer',
                          'placement_tensor_split': '2,1', 'ngl': None}
        row['explicit_gpu_placement'] = {'gpu_uuids': [a, b], 'split_mode': 'layer',
                                         'tensor_split': ['2', '1']}
        self.assertEqual(self.assess(row, copy.deepcopy(row), current=inventory)['status'],
                         'observed_demand_fits')
        row.pop('explicit_gpu_placement')
        self.assertEqual(self.assess(row, copy.deepcopy(row), current=inventory)['status'],
                         'insufficient_evidence')

    def test_invalid_vector(self):
        vector = self.assess()['devices']
        vector[B]['required_delta_mib'] = 1
        with self.assertRaises(ValueError):
            check_vector(vector, BASE)


if __name__ == '__main__':
    unittest.main()

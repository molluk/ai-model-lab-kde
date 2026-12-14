import unittest
from ui_overview import project


class OverviewTests(unittest.TestCase):
    def test_unknown_is_not_zero(self):
        result = project({})
        self.assertIsNone(result['running'])
        self.assertIsNone(result['ram'])
        self.assertEqual(result['gpus'], [])
        self.assertEqual(result['services'], {})

    def test_empty_runtime_is_known(self):
        self.assertEqual(project({'states': {}})['running'], [])

    def test_only_verified_running_models(self):
        result = project({'states': {
            'ready': {'state': 'running', 'managed': True, 'alive': True},
            'external': {'state': 'running', 'managed': False, 'alive': True},
            'loading': {'state': 'starting', 'managed': True, 'alive': True},
            'dead': {'state': 'running', 'managed': True, 'alive': False}}})
        self.assertEqual(result['running'], ['ready'])

    def test_devices_are_not_combined(self):
        result = project({'gpus': [{'index': 0, 'vram': 2048, 'vram_total': 22528},
                                   {'index': 1, 'vram': 1024, 'vram_total': 12288}]})
        self.assertEqual([g['memory'] for g in result['gpus']], [(2048, 22528), (1024, 12288)])

    def test_stale_channels_are_independent(self):
        snapshot = {'states': {}, 'gpus': [{'index': 0, 'vram': 0, 'vram_total': 1024}],
                    'ram': {'ram': 20, 'ram_total': 64}, 'builtins': {'comfy': 'running'}}
        result = project(snapshot, runtime_stale=True, resource_errors={'gpus'})
        self.assertIsNone(result['running'])
        self.assertEqual(result['gpus'], [])
        self.assertEqual(result['ram'], (20, 64))
        self.assertEqual(result['services'], {'comfy': 'running'})

    def test_stale_service_state_is_not_reused(self):
        snapshot = {'builtins': {'comfy': 'running'}}
        self.assertEqual(project(snapshot, service_stale=True)['services'], {})
        self.assertEqual(project(snapshot, service_errors={'builtins'})['services'], {})
        self.assertEqual(project(snapshot, service_errors={'custom'})['services'], {'comfy': 'running'})

    def test_invalid_metrics(self):
        result = project({'ram': {'ram': True, 'ram_total': 64},
                          'gpus': [{'index': 0, 'vram': 9999, 'vram_total': 1024,
                                    'gpu': float('nan'), 'temp': -3}]})
        self.assertIsNone(result['ram'])
        self.assertIsNone(result['gpus'][0]['memory'])
        self.assertIsNone(result['gpus'][0]['util'])
        self.assertIsNone(result['gpus'][0]['temp'])


if __name__ == '__main__':
    unittest.main()

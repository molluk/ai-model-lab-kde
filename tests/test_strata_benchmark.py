"""STRATA experiment and runner contracts; all live process operations mocked."""
import copy
from contextlib import nullcontext
import unittest
from unittest.mock import patch

import backend_manager as bm
import benchmark_experiments as ex
import benchmark_v2 as bench


class StrataBenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.profile = {'id': 'ultra-128k', 'context': 131072, 'parallel': 1,
                        'port': 8099, 'favorite': True, 'strata_api_model': 'ultra',
                        'strata_launch': copy.deepcopy(bm.STRATA_ULTRA)}
        self.backend = {'id': 'strata', 'kind': 'strata-cli'}
        bench.STOP.clear()
        bench.UNCONFIRMED_RUNTIME.clear()
        self.addCleanup(bench.STOP.clear)
        self.addCleanup(bench.UNCONFIRMED_RUNTIME.clear)

    def test_draft_roundtrip_preserves_native_profile(self):
        before = copy.deepcopy(self.profile)
        changes = {'strata_kv': 'int8', 'strata_mtp': 'on', 'context': 65536}
        candidate = ex.apply(self.profile, changes)
        self.assertEqual(candidate['strata_launch']['kv'], 'int8')
        self.assertEqual(ex.changes_between(self.profile, candidate), changes)
        self.assertEqual(self.profile, before)
        draft = ex.draft_from_candidate(self.profile, self.profile['id'],
                                        ex.fingerprint(self.profile), changes)
        self.assertEqual(ex.parse_fields(self.profile, draft['fields']), changes)
        self.assertNotIn('ngl', draft['fields'])
        self.assertEqual(candidate['port'], 8099)
        self.assertTrue(candidate['favorite'])
        record = {'kind': 'benchmark_v2', 'alias': self.profile['id'],
                  'summary': {'alias': self.profile['id'], 'profile': candidate,
                              'experiment': {'base': ex.fingerprint(self.profile), 'changes': changes}}}
        self.assertEqual(ex.draft_from_report(self.profile, record), draft)

    def test_reject_foreign_fields_and_invalid_native_values(self):
        for changes in ({'ngl': 99}, {'strata_kv': 'q8_0'}, {'strata_mtp': True},
                        {'strata_vram_reserve': -1}, {'port': 8080}, {'context': True}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                ex.apply(self.profile, changes)

    def test_busy_port_is_never_stopped_or_launched(self):
        with patch.object(bench.resource_scheduler, '_admission_lock', return_value=nullcontext()), \
             patch.object(bench.core, 'port_open', return_value=True), \
             patch.object(bench.multi, 'metadata', return_value={}), \
             patch.object(bench.multi, '_launch_strata_native') as launch, \
             patch.object(bench.multi, 'stop') as stop:
            with self.assertRaisesRegex(RuntimeError, 'free port'):
                bench.ensure_native_server(self.profile, self.backend, 180)
            launch.assert_not_called()
            stop.assert_not_called()

    def test_unique_runtime_and_exact_stop_identity(self):
        state = {'state': 'running', 'api_model': 'ultra', 'pid': 123, 'log': 'log'}
        identity = {'owner_id': 'owner', 'instance_id': 'instance'}
        before = copy.deepcopy(self.profile)
        with patch.object(bench.resource_scheduler, '_admission_lock', return_value=nullcontext()), \
             patch.object(bench.core, 'port_open', return_value=False), \
             patch.object(bench.multi, 'all_states', return_value={}), \
             patch.object(bench.multi, '_launch_strata_native') as launch, \
             patch.object(bench.multi, 'inspect', side_effect=[state, {'state': 'stopped'}]), \
             patch.object(bench.multi, 'stop_identity', return_value=identity), \
             patch.object(bench.multi, 'stop', return_value='stopped') as stop:
            server = bench.ensure_native_server(self.profile, self.backend, 180)
            alias = server['native_alias']
            self.assertTrue(alias.startswith('bench-strata-'))
            self.assertEqual(launch.call_args.args[1]['id'], alias)
            self.assertEqual(server['api_alias'], 'ultra')
            self.assertEqual(bench.shutdown_benchmark_server(server), 'stopped')
            stop.assert_called_once_with(alias, expected_identity=identity)
        self.assertEqual(self.profile, before)

    def test_unconfirmed_shutdown_blocks_following_runtime(self):
        server = {'owned': True, 'native_alias': 'bench-strata-test',
                  'native_identity': {'owner_id': 'owner'}, 'port': 8099}
        with patch.object(bench, 'stop_native_benchmark', side_effect=RuntimeError('lease changed')):
            self.assertIn('UNCONFIRMED_RUNTIME', bench.shutdown_benchmark_server(server))
        self.assertTrue(bench.UNCONFIRMED_RUNTIME.is_set())

    def test_unconfirmed_launch_reserves_runtime_without_blind_stop(self):
        with patch.object(bench.resource_scheduler, '_admission_lock', return_value=nullcontext()), \
             patch.object(bench.core, 'port_open', return_value=False), \
             patch.object(bench.multi, 'all_states', return_value={}), \
             patch.object(bench.multi, '_launch_strata_native', side_effect=RuntimeError('timeout')), \
             patch.object(bench.multi, 'metadata', return_value={'launch_unconfirmed': True}), \
             patch.object(bench.multi, 'inspect', return_value={'state': 'error'}), \
             patch.object(bench.multi, 'stop_identity', return_value=None), \
             patch.object(bench.multi, 'stop') as stop:
            with self.assertRaisesRegex(RuntimeError, 'Runtime Recovery'):
                bench.ensure_native_server(self.profile, self.backend, 180)
            stop.assert_not_called()
        self.assertTrue(bench.UNCONFIRMED_RUNTIME.is_set())


if __name__ == '__main__':
    unittest.main()

"""Plan-only STRATA AutoTune regression tests; no hardware or CLI needed."""
import copy
import unittest
from unittest.mock import patch

import auto_tune
import backend_manager


class StrataAutoTuneTests(unittest.TestCase):
    def setUp(self):
        self.profile = {
            'id': 'ultra-128k', 'context': 131072, 'port': 8099,
            'parallel': 1, 'favorite': True,
            'strata_launch': copy.deepcopy(backend_manager.STRATA_ULTRA),
        }
        self.backend = {'id': 'strata', 'kind': 'strata-cli'}

    def test_candidates_vary_one_setting_and_preserve_original(self):
        before = copy.deepcopy(self.profile)
        rows = dict(auto_tune.strata_candidates(self.profile, context=131072, reserve_mib=2048))
        self.assertEqual(self.profile, before)
        self.assertEqual(set(rows), {'baseline', 'kv-int8', 'mtp-on', 'half-context'})
        self.assertEqual(rows['baseline'], before)
        self.assertEqual(rows['kv-int8']['strata_launch']['kv'], 'int8')
        self.assertEqual(rows['mtp-on']['strata_launch']['mtp'], 'on')
        self.assertEqual(rows['half-context']['context'], 65536)
        for candidate in rows.values():
            self.assertEqual(candidate['port'], 8099)
            self.assertTrue(candidate['favorite'])

    def test_plan_results_keep_rejected_candidates_visible(self):
        before = copy.deepcopy(self.profile)
        with patch.object(backend_manager, 'strata_launch_args', return_value=['launch']) as args, \
             patch.object(backend_manager, 'strata_launch_preflight',
                          side_effect=[{'download': {'gb': 0}}, RuntimeError('not supported'),
                                       {'download': {'gb': 0}}, {'download': {'gb': 0}}]) as plan:
            result = auto_tune.recommend_strata(self.profile, self.backend, context=131072, reserve_mib=2048)
        self.assertEqual(args.call_count, 4)
        self.assertEqual(plan.call_count, 4)
        self.assertEqual(self.profile, before)
        self.assertEqual(result['status'], 'strata_plan')
        self.assertIsNone(result['changes'])
        self.assertEqual(result['candidates'][1]['status'], 'plan_rejected')
        self.assertEqual(result['candidates'][1]['error'], 'not supported')
        self.assertEqual(result['candidates'][0]['status'], 'plan_confirmed')
        for call in plan.call_args_list:
            self.assertTrue(call.args[2].startswith('launch-lab-'))

    def test_invalid_input_and_saved_runtime_rejected_before_cli(self):
        with patch.object(backend_manager, 'strata_launch_preflight') as plan:
            for ctx, reserve in ((262144, 2048), (131072, 0), (True, 2048)):
                with self.assertRaises(ValueError):
                    auto_tune.recommend_strata(self.profile, self.backend, context=ctx, reserve_mib=reserve)
            legacy = dict(self.profile)
            legacy.pop('strata_launch')
            with self.assertRaises(ValueError):
                auto_tune.recommend_strata(legacy, self.backend, context=131072, reserve_mib=2048)
            plan.assert_not_called()


if __name__ == '__main__':
    unittest.main()

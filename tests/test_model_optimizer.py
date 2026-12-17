import unittest
from unittest.mock import patch
import model_optimizer as optimizer
import benchmark_experiments as exp

class OptimizerTests(unittest.TestCase):
    def setUp(self):
        self.profile = {'id': 'test', 'context': 32768, 'batch': 1024, 'ubatch': 256}
        self.base = exp.fingerprint(self.profile)
        self.variants = [{'name': 'baseline', 'changes': {}},
                         {'name': 'batch', 'changes': {'batch': 512}}]
        self.p = patch.object(optimizer, '_profile', return_value=(self.profile, 'llama'))
        self.p.start()
        self.addCleanup(self.p.stop)

    def test_valid_plan(self):
        result = optimizer.plan('test', self.base, self.variants)
        self.assertEqual(result['status'], 'plan_only')
        self.assertEqual(result['trials'], 6)
        self.assertNotIn('--run-generated-code', result['argv'])
        self.assertNotIn('--allow-network-deps', result['argv'])
        self.assertEqual(self.profile['batch'], 1024)

    def test_stale_base(self):
        with self.assertRaises(ValueError):
            optimizer.plan('test', 'stale', self.variants)

    def test_requires_baseline(self):
        with self.assertRaises(ValueError):
            optimizer.plan('test', self.base, [{'name': 'a', 'changes': {'batch': 512}},
                                               {'name': 'b', 'changes': {'batch': 256}}])

    def test_rejects_unsupported_override(self):
        self.variants[1]['changes'] = {'extra_args': ['--host', '0.0.0.0']}
        with self.assertRaises(ValueError):
            optimizer.plan('test', self.base, self.variants)

    def test_rejects_one_round(self):
        with self.assertRaises(ValueError):
            optimizer.plan('test', self.base, self.variants, repeats=1)

    def test_rejects_path_traversal(self):
        with self.assertRaises(ValueError):
            optimizer.report('test', '../summary.json')

    def test_long_context_is_explicit(self):
        result = optimizer.plan('test', self.base, self.variants, long_context_max=131072)
        self.assertEqual(result['argv'][-2:], ['--long-context-max', '131072'])
        with self.assertRaises(ValueError):
            optimizer.plan('test', self.base, self.variants, long_context_max=12345)

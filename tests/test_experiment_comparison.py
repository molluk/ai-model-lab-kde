import copy
import unittest
from experiment_comparison import compare, SCORED


def record():
    return {'kind': 'benchmark_v2', 'alias': 'm', 'status': 'completed',
            'summary': {'status': 'completed', 'started_by_benchmark': True, 'shutdown_status': 'stopped',
                        'comparison_conditions': {'runner_sha256': 'r', 'arguments': {'budget': 600},
                                                  'host': 'h', 'base_fingerprint': 'b'},
                        'profile': {'path': 'm.gguf', 'context': 32768},
                        'backend': {'id': 'llama', 'server_bin': '/bin/llama', 'version': '1'},
                        'suites': {'kotlin_di': {'status': 'PASS', 'compiled': True, 'runtime_passed': True, 'runtime_status': 'PASS'},
                                   **{k: {'status': 'PASS', 'passed': 4, 'total': 4} for k in SCORED}}}}


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.a = record()
        self.b = copy.deepcopy(self.a)

    def test_equal_and_context_variant(self):
        self.b['summary']['profile']['context'] = 65536
        self.assertEqual(compare(self.a, self.b)['verdict'], 'equal_quality')

    def test_better_quality(self):
        self.a['summary']['suites']['logs'].update(status='FAIL', passed=2)
        self.assertEqual(compare(self.a, self.b)['verdict'], 'b_quality')

    def test_tradeoff(self):
        self.a['summary']['suites']['logs'].update(status='FAIL', passed=2)
        self.b['summary']['suites']['code_16384'].update(status='FAIL', passed=2)
        self.assertEqual(compare(self.a, self.b)['verdict'], 'tradeoff')

    def test_skipped_is_not_failure_score(self):
        self.a['summary']['suites']['kotlin_di']['status'] = 'STAND_FAILURE'
        self.assertEqual(compare(self.a, self.b)['verdict'], 'not_comparable')

    def test_legacy_missing_conditions(self):
        del self.a['summary']['comparison_conditions']
        self.assertIn('missing_conditions', compare(self.a, self.b)['reasons'])

    def test_changed_budget(self):
        self.b['summary']['comparison_conditions']['arguments']['budget'] = 300
        self.assertIn('different_conditions', compare(self.a, self.b)['reasons'])

    def test_reused_server(self):
        self.b['summary']['started_by_benchmark'] = False
        self.assertIn('reused_runtime', compare(self.a, self.b)['reasons'])

    def test_missing_runtime_pass(self):
        del self.b['summary']['suites']['kotlin_di']['runtime_passed']
        self.assertIn('incomplete_quality', compare(self.a, self.b)['reasons'])

    def test_different_weight_path(self):
        self.b['summary']['profile']['path'] = 'other.gguf'
        self.assertIn('different_profile', compare(self.a, self.b)['reasons'])

    def test_runtime_timeout_not_quality_failure(self):
        self.b['summary']['suites']['kotlin_di'].update(status='RUNTIME_FAILED', runtime_passed=False,
                                                        runtime_status='TIMEOUT')
        self.assertIn('incomplete_quality', compare(self.a, self.b)['reasons'])

    def test_runtime_failure(self):
        self.b['summary']['suites']['kotlin_di'].update(status='RUNTIME_FAILED', runtime_passed=False,
                                                        runtime_status='FAIL')
        self.assertEqual(compare(self.a, self.b)['verdict'], 'a_quality')

    def test_shutdown_timeout(self):
        self.b['summary']['shutdown_status'] = 'killed_after_timeout'
        self.assertIn('incomplete_run', compare(self.a, self.b)['reasons'])

    def test_missing_suite(self):
        del self.b['summary']['suites']['code_16384']
        self.assertEqual(compare(self.a, self.b)['verdict'], 'not_comparable')


if __name__ == '__main__':
    unittest.main()

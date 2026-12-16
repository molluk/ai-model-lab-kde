import copy
import unittest
from experiment_comparison import compare, rank_queue, rank_repeated, repeated_metrics, select_configuration, SCORED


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

    def test_long_context_requires_same_measured_fixture(self):
        case = {'target_context': 32768, 'target_input_tokens': 30720,
                'minimum_input_tokens': 27648, 'actual_input_tokens': 29800,
                'status': 'PASS', 'passed': 7, 'total': 7, 'prompt_sha256': 'fixture'}
        for rec in (self.a, self.b):
            rec['summary']['suites']['long_context'] = {'status': 'PASS', 'tiers': [dict(case)]}
        self.assertEqual(compare(self.a, self.b)['verdict'], 'equal_quality')
        self.b['summary']['suites']['long_context']['tiers'][0]['prompt_sha256'] = 'other'
        self.assertIn('incomplete_long_context', compare(self.a, self.b)['reasons'])

    def test_long_context_under_target_is_not_quality_failure(self):
        case = {'target_context': 32768, 'target_input_tokens': 30720,
                'minimum_input_tokens': 27648, 'actual_input_tokens': 29800,
                'status': 'PASS', 'passed': 7, 'total': 7, 'prompt_sha256': 'fixture'}
        self.a['summary']['suites']['long_context'] = {'status': 'PASS', 'tiers': [case]}
        self.b['summary']['suites']['long_context'] = {'status': 'partial', 'tiers': [
            dict(case, status='UNDER_TARGET', actual_input_tokens=1000)]}
        self.assertEqual(compare(self.a, self.b)['verdict'], 'not_comparable')

    def test_missing_suite(self):
        del self.b['summary']['suites']['code_16384']
        self.assertEqual(compare(self.a, self.b)['verdict'], 'not_comparable')


class NativeComparisonTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b = record(), record()
        for r in (self.a, self.b):
            summary = r['summary']
            summary['api_alias'] = 'ultra'
            summary['backend'] = {'id': 'strata-cli', 'kind': 'strata-cli',
                                  'server_bin': '/bin/strata',
                                  'version': '0.1.77-linux-x86_64-cuda-cuda13',
                                  'engine_verified': True,
                                  'engine_identity': {'sha256': 'a' * 64,
                                                      'path': '/engine/0.1.77/strata-q4-lite',
                                                      'release': '0.1.77-linux-x86_64-cuda-cuda13'},
                                  'strata_launch': {'family': 'qwen4-35b-a3b', 'model': 'ultra',
                                                    'data_dir': '/models', 'kv': 'fp16', 'mtp': 'off'}}

    def test_verified_native_variants_comparable(self):
        self.b['summary']['backend']['strata_launch'].update(kv='int8', mtp='on')
        self.assertEqual(compare(self.a, self.b)['verdict'], 'equal_quality')

    def test_same_release_different_executable_not_comparable(self):
        self.b['summary']['backend']['engine_identity']['sha256'] = 'b' * 64
        self.assertIn('different_backend', compare(self.a, self.b)['reasons'])

    def test_unverified_runtime_rejected(self):
        self.b['summary']['backend']['engine_verified'] = False
        self.assertIn('missing_backend', compare(self.a, self.b)['reasons'])

    def test_different_quantization_not_comparable(self):
        self.b['summary']['backend']['strata_launch']['model'] = 'compact'
        self.assertIn('different_profile', compare(self.a, self.b)['reasons'])

    def test_api_model_change_not_comparable(self):
        self.b['summary']['api_alias'] = 'other'
        self.assertIn('different_model', compare(self.a, self.b)['reasons'])


class QueueRankingTests(unittest.TestCase):
    def items(self, *records):
        return [(str(i), dict(r['summary'], alias=r['alias']))
                for i, r in enumerate(records)]

    def test_quality_dominates_even_if_slower(self):
        a, b = record(), record()
        a['summary']['suites']['logs'].update(status='FAIL', passed=2)
        a['summary']['suites']['speed'] = {'generation_tps': 100}
        b['summary']['suites']['speed'] = {'generation_tps': 1}
        ranking = rank_queue(self.items(a, b), completed=True)
        self.assertEqual(ranking['fronts'], [['1'], ['0']])
        self.assertEqual(ranking['candidate'], '1')
        self.assertEqual(ranking['status'], 'candidate_for_retest')

    def test_tradeoff_and_equal_quality_stay_tied(self):
        a, b = record(), record()
        self.assertEqual(rank_queue(self.items(a, b), completed=True)['fronts'], [['0', '1']])
        a['summary']['suites']['logs'].update(status='FAIL', passed=2)
        b['summary']['suites']['code_16384'].update(status='FAIL', passed=2)
        ranking = rank_queue(self.items(a, b), completed=True)
        self.assertEqual(ranking['status'], 'tied_or_tradeoff')
        self.assertIsNone(ranking['candidate'])

    def test_partial_queue_and_unknown_backend_never_rank(self):
        a, b = record(), record()
        self.assertEqual(rank_queue(self.items(a, b), completed=False)['fronts'], [])
        for r in (a, b):
            r['summary']['backend']['version'] = 'STRATA CLI (see runtime log)'
        ranking = rank_queue(self.items(a, b), completed=True)
        self.assertIn('missing_backend', ranking['reasons'])
        self.assertEqual(ranking['fronts'], [])
        self.assertIsNone(ranking['candidate'])

    def test_unique_leader_with_failures_is_not_candidate(self):
        a, b = record(), record()
        a['summary']['suites']['logs'].update(status='FAIL', passed=1)
        b['summary']['suites']['logs'].update(status='FAIL', passed=2)
        ranking = rank_queue(self.items(a, b), completed=True)
        self.assertEqual(ranking['fronts'], [['1'], ['0']])
        self.assertEqual(ranking['status'], 'quality_leader_with_failures')
        self.assertIsNone(ranking['candidate'])

    def test_multiple_quality_fronts(self):
        a, b, c = record(), record(), record()
        a['summary']['suites']['logs'].update(status='FAIL', passed=1)
        b['summary']['suites']['logs'].update(status='FAIL', passed=2)
        ranking = rank_queue(self.items(a, b, c), completed=True)
        self.assertEqual(ranking['fronts'], [['2'], ['1'], ['0']])
        self.assertEqual(ranking['candidate'], '2')

    def test_one_incomparable_pair_blocks_whole_queue(self):
        a, b, c = record(), record(), record()
        c['summary']['comparison_conditions']['host'] = 'other'
        ranking = rank_queue(self.items(a, b, c), completed=True)
        self.assertIn('different_conditions', ranking['reasons'])
        self.assertEqual(ranking['fronts'], [])


class RepeatedRankingTests(unittest.TestCase):
    def trial(self, name, passed=4, speed=30):
        summary = dict(record()['summary'], alias='m')
        summary['suites']['logs'].update(status='PASS' if passed == 4 else 'FAIL', passed=passed)
        return name, summary, {'generation_tps': speed}

    def rank(self, items, completed=True):
        return rank_repeated(items, completed=completed, repeats=2, names=['A', 'B'])

    def test_all_cross_pairs_required(self):
        rows = [self.trial('A'), self.trial('B', 2), self.trial('B', 3), self.trial('A')]
        result = self.rank(rows)
        self.assertEqual(result['candidate'], 'A')
        self.assertEqual(result['status'], 'stable_quality_candidate')
        self.assertEqual(result['pairs'][0]['verdict_counts'], {'a_quality': 4})

    def test_one_lucky_run_cannot_dominate(self):
        rows = [self.trial('A'), self.trial('A', 1), self.trial('B', 2), self.trial('B', 2)]
        result = self.rank(rows)
        self.assertEqual(result['fronts'], [['A', 'B']])
        self.assertIsNone(result['candidate'])
        self.assertFalse(result['variants']['A']['quality_consistent'])

    def test_missing_round_blocks_ranking(self):
        result = self.rank([self.trial('A'), self.trial('B'), self.trial('A')])
        self.assertIn('incomplete_repetitions', result['reasons'])
        self.assertIsNone(result['candidate'])

    def test_changed_host_inside_rounds_blocks_ranking(self):
        rows = [self.trial('A'), self.trial('B', 2), self.trial('A'), self.trial('B', 2)]
        rows[2][1]['comparison_conditions']['host'] = 'other'
        self.assertIn('different_conditions', self.rank(rows)['reasons'])

    def test_equal_quality_speed_does_not_select_winner(self):
        result = self.rank([self.trial('A', speed=100), self.trial('A', speed=110),
                            self.trial('B', speed=1), self.trial('B', speed=2)])
        self.assertEqual(result['fronts'], [['A', 'B']])
        self.assertIsNone(result['candidate'])

    def test_metrics_exclude_invalid_values(self):
        metrics = repeated_metrics([{'generation_tps': 20}, {'generation_tps': 30},
            {'generation_tps': 40}, {'generation_tps': float('nan')},
            {'generation_tps': True}, {'generation_tps': -1}, {}])
        self.assertEqual(metrics['generation_tps'],
                         {'n': 3, 'expected': 7, 'median': 30, 'min': 20, 'max': 40, 'stdev': 10})
        self.assertIsNone(metrics['vram_peak_mib']['median'])

    def test_incomplete_samples_not_in_statistics(self):
        rows = [self.trial('A'), self.trial('A', speed=999), self.trial('B'), self.trial('B')]
        rows[1][1]['status'] = 'error'
        result = self.rank(rows)
        data = result['variants']['A']
        self.assertEqual((data['runs'], data['attempted']), (1, 2))
        self.assertEqual(data['metrics']['generation_tps']['median'], 30)
        self.assertEqual(data['metrics']['generation_tps']['expected'], 2)
        self.assertIn('incomplete_repetitions', result['reasons'])

    def test_profile_drift_inside_variant_is_rejected(self):
        rows = [self.trial('A'), self.trial('A'), self.trial('B'), self.trial('B')]
        rows[1][1]['profile']['context'] = 65536
        self.assertIn('variant_changed_between_rounds', self.rank(rows)['reasons'])

    def test_duplicate_round_is_rejected(self):
        rows = [self.trial('A'), self.trial('A'), self.trial('B'), self.trial('B')]
        for _, summary, _ in rows:
            summary['queue_round'] = 1
        self.assertIn('invalid_round_identity', self.rank(rows)['reasons'])

    def test_cancelled_queue_no_recommendation(self):
        rows = [self.trial('A'), self.trial('A'), self.trial('B', 2), self.trial('B', 2)]
        self.assertIsNone(self.rank(rows, completed=False)['candidate'])


class ConfigurationSelectionTests(unittest.TestCase):
    gpu = {'uuid': 'GPU-fixture', 'used_mib': 1000, 'total_mib': 22000}

    def trial(self, name, rate=20, peak=17000, passed=True):
        summary = dict(record()['summary'], alias='m')
        summary['comparison_conditions']['arguments']['speed_repeats'] = 1
        summary['suites']['speed'] = {'status': 'completed', 'runs': [
            {'status': 'OK', 'finish_reason': 'length', 'input_tokens': 100,
             'output_tokens': 120, 'elapsed_s': 120 / rate}]}
        if not passed:
            summary['suites']['logs'].update(status='FAIL', passed=2)
        summary['gpu_resource_start'] = dict(self.gpu)
        summary['hardware'] = {'samples': 3,
            'vram_mib': {'max': peak, 'n': 3},
            'vram_total_mib': {'min': 22000, 'max': 22000, 'n': 3}}
        return name, summary, {}

    def select(self, rows, **kwargs):
        ranking = rank_repeated(rows, completed=True, repeats=2, names=['A', 'B'])
        return select_configuration(rows, ranking, current_gpu=kwargs.pop('gpu', self.gpu), **kwargs)

    def test_quality_before_speed(self):
        rows = [self.trial('A', 10), self.trial('A', 11),
                self.trial('B', 100, passed=False), self.trial('B', 100, passed=False)]
        self.assertEqual(self.select(rows)['candidate'], 'A')

    def test_faster_equal_quality(self):
        rows = [self.trial('A', 40), self.trial('A', 42),
                self.trial('B', 20), self.trial('B', 21)]
        self.assertEqual(self.select(rows)['candidate'], 'A')

    def test_vram_reserve_excludes_faster(self):
        rows = [self.trial('A', 40, 21500), self.trial('A', 42, 21500),
                self.trial('B', 20), self.trial('B', 21)]
        result = self.select(rows)
        self.assertEqual(result['candidate'], 'B')
        self.assertEqual(result['variants']['A']['status'], 'excluded_vram')

    def test_current_background_load_adjusts_peak(self):
        rows = [self.trial('A', 40, 20000), self.trial('A', 42, 20000),
                self.trial('B', 20), self.trial('B', 21)]
        self.assertEqual(self.select(rows, gpu=dict(self.gpu, used_mib=2500))['candidate'], 'B')

    def test_equal_speed_lower_memory(self):
        rows = [self.trial('A', 20, 18000), self.trial('A', 21, 18000),
                self.trial('B', 20, 16000), self.trial('B', 21, 16000)]
        self.assertEqual(self.select(rows)['candidate'], 'B')

    def test_overlapping_speed_and_memory_stay_tied(self):
        rows = [self.trial('A', 20), self.trial('A', 21),
                self.trial('B', 20), self.trial('B', 21)]
        self.assertEqual(self.select(rows)['status'], 'tied')

    def test_unstable_speed_excluded(self):
        rows = [self.trial('A', 40), self.trial('A', 60),
                self.trial('B', 20), self.trial('B', 21)]
        self.assertEqual(self.select(rows)['candidate'], 'B')

    def test_new_multi_gpu_evidence_cannot_use_single_gpu_budget(self):
        rows = [self.trial('A', 40), self.trial('A', 42),
                self.trial('B', 20), self.trial('B', 21)]
        for _, summary, _ in rows:
            summary['gpu_process_telemetry'] = {
                'schema_version': 1, 'status': 'observed', 'inventory_consistent': True,
                'observed_gpu_uuids': [self.gpu['uuid'], 'GPU-other'],
                'devices': {self.gpu['uuid']: {'total_mib': 22000},
                            'GPU-other': {'total_mib': 12000}}}
        result = self.select(rows)
        self.assertIsNone(result['candidate'])
        self.assertEqual(result['variants']['A']['status'], 'missing_placement_evidence')

    def test_new_single_gpu_evidence_preserves_quality_first_selection(self):
        rows = [self.trial('A', 40), self.trial('A', 42),
                self.trial('B', 20), self.trial('B', 21)]
        for _, summary, _ in rows:
            summary['gpu_process_telemetry'] = {
                'schema_version': 1, 'status': 'observed', 'inventory_consistent': True,
                'scope': 'owned_compute_tree_after_readiness', 'truncated': False,
                'samples': 3, 'valid_samples': 3,
                'observed_gpu_uuids': [self.gpu['uuid']],
                'devices': {self.gpu['uuid']: {'total_mib': 22000, 'samples': 3,
                            'process_peak_mib': 15000, 'device_peak_mib': 17000}}}
        self.assertEqual(self.select(rows)['candidate'], 'A')
        rows[0][1]['gpu_process_telemetry']['status'] = 'incomplete'
        self.assertIsNone(self.select(rows)['candidate'])

    def test_process_peak_prevents_background_load_from_hiding_memory(self):
        rows = [self.trial('A', 40, 19000), self.trial('A', 42, 19000),
                self.trial('B', 20, 16000), self.trial('B', 21, 16000)]
        for name, summary, _ in rows:
            summary['gpu_resource_start']['used_mib'] = 6000
            summary['gpu_process_telemetry'] = {
                'schema_version': 1, 'status': 'observed', 'inventory_consistent': True,
                'scope': 'owned_compute_tree_after_readiness', 'truncated': False,
                'samples': 3, 'valid_samples': 3,
                'observed_gpu_uuids': [self.gpu['uuid']],
                'devices': {self.gpu['uuid']: {'total_mib': 22000, 'samples': 3,
                            'process_peak_mib': 18000 if name == 'A' else 10000,
                            'device_peak_mib': 19000 if name == 'A' else 16000}}}
        result = self.select(rows, gpu=dict(self.gpu, used_mib=4000))
        self.assertEqual(result['candidate'], 'B')
        self.assertEqual(result['variants']['A']['required_delta_mib'], 18000)
        self.assertEqual(result['variants']['A']['status'], 'excluded_vram')

    def test_missing_gpu_coverage_blocks(self):
        rows = [self.trial('A'), self.trial('A'), self.trial('B'), self.trial('B')]
        rows[0][1]['hardware']['vram_mib']['n'] = 2
        self.assertIsNone(self.select(rows)['candidate'])

    def test_gpu_identity_and_current_missing(self):
        rows = [self.trial('A'), self.trial('A'), self.trial('B'), self.trial('B')]
        for gpu in (None, dict(self.gpu, uuid='GPU-other')):
            self.assertIsNone(self.select(rows, gpu=gpu)['candidate'])

    def test_workload_and_missing_speed(self):
        rows = [self.trial('A'), self.trial('A'), self.trial('B'), self.trial('B')]
        rows[0][1]['suites']['speed']['runs'][0]['input_tokens'] = 500
        self.assertIn('different_speed_workload', self.select(rows)['reasons'])
        rows[0][1]['suites']['speed']['runs'][0]['status'] = 'EMPTY'
        self.assertIn('missing_measurements', self.select(rows)['reasons'])

    def test_unstable_speed_cannot_hide_different_workload(self):
        rows = [self.trial('A', 40), self.trial('A', 60),
                self.trial('B', 20), self.trial('B', 21)]
        rows[0][1]['suites']['speed']['runs'][0]['input_tokens'] = 500
        self.assertIn('different_speed_workload', self.select(rows)['reasons'])

    def test_incomplete_queue_does_not_select(self):
        rows = [self.trial('A'), self.trial('A'), self.trial('B')]
        self.assertIsNone(self.select(rows)['candidate'])

    def test_single_round_is_not_evidence(self):
        rows = [self.trial('A'), self.trial('B')]
        rank = rank_queue([(name, summary) for name, summary, _ in rows], completed=True)
        self.assertIsNone(select_configuration(rows, rank, current_gpu=self.gpu)['candidate'])


if __name__ == '__main__':
    unittest.main()

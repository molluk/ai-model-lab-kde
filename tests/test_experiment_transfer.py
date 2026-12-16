import unittest

import benchmark_experiments as ex


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.profile = {'id': 'bonsai', 'path': '/models/bonsai.gguf',
                        'context': 65536, 'batch': 1024, 'ubatch': 256}
        self.base = ex.fingerprint(self.profile)
        self.changes = {'context': 32768, 'ngl': 0}
        self.record = {'kind': 'benchmark_v2', 'alias': 'bonsai', 'summary': {
            'alias': 'bonsai', 'experiment': {'base': self.base, 'changes': self.changes},
            'profile': dict(self.profile, **self.changes)}}

    def test_candidate_roundtrip_and_base_unchanged(self):
        draft = ex.draft_from_candidate(self.profile, 'bonsai', self.base, self.changes)
        self.assertEqual(ex.parse_fields(self.profile, draft['fields']), self.changes)
        self.assertEqual(draft['fields']['cache_type_k'], '')
        self.assertEqual(self.profile['context'], 65536)
        self.assertNotIn('ngl', self.profile)

    def test_wrong_alias_or_stale_base_rejected(self):
        for alias, base in [('other', self.base), ('bonsai', 'wrong')]:
            with self.subTest(alias=alias, base=base), self.assertRaises(ValueError):
                ex.draft_from_candidate(self.profile, alias, base, self.changes)

    def test_invalid_changes_rejected(self):
        for changes in ({}, {'port': 9999}, {'context': 0}, {'ngl': True}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                ex.draft_from_candidate(self.profile, 'bonsai', self.base, changes)

    def test_report_restores_only_explicit_overrides(self):
        self.record['summary']['actual_command'] = ['ignored', '--port', '9999']
        self.assertEqual(ex.draft_from_report(self.profile, self.record),
                         ex.draft_from_candidate(self.profile, 'bonsai', self.base, self.changes))

    def test_mismatched_report_snapshot_rejected(self):
        self.record['summary']['profile']['context'] = 65536
        with self.assertRaises(ValueError):
            ex.draft_from_report(self.profile, self.record)

    def test_normal_report_rejected(self):
        self.record['summary']['experiment'] = None
        with self.assertRaises(ValueError):
            ex.draft_from_report(self.profile, self.record)

    def test_report_alias_and_kind_rejected(self):
        self.record['kind'] = 'speed'
        with self.assertRaises(ValueError):
            ex.draft_from_report(self.profile, self.record)
        self.record['kind'] = 'benchmark_v2'
        self.record['summary']['alias'] = 'other'
        with self.assertRaises(ValueError):
            ex.draft_from_report(self.profile, self.record)




    def _queue_fixture(self, context_tested=False):
        import experiment_comparison as comparison
        gpu = {'uuid': 'GPU-0123456789abcdef', 'used_mib': 1000, 'total_mib': 22000}
        names = ['Fast', 'Baseline']
        items, summaries, inputs = [], [], []
        for name, context, rate, peak, changes in (
                ('Fast', 32768, 40, 17000, {'context': 32768}),
                ('Baseline', 65536, 20, 15000, {})):
            for round_number in (1, 2):
                summary = {
                    'alias': 'bonsai', 'status': 'completed', 'started_by_benchmark': True,
                    'shutdown_status': 'stopped', 'queue_variant': name,
                    'queue_round': round_number, 'queue_repeats': 2,
                    'experiment': {'base': self.base, 'changes': changes},
                    'profile': dict(self.profile, context=context),
                    'comparison_conditions': {
                        'runner_sha256': 'runner', 'arguments': {'budget': 600, 'speed_repeats': 1,
                            'long_context_max': 32768 if context_tested else 0},
                        'host': 'host', 'base_fingerprint': 'base'},
                    'backend': {'id': 'llama', 'server_bin': '/bin/llama', 'version': '1'},
                    'suites': {
                        'kotlin_di': {'status': 'PASS', 'compiled': True,
                            'runtime_passed': True, 'runtime_status': 'PASS'},
                        **{key: {'status': 'PASS', 'passed': 4, 'total': 4}
                           for key in comparison.SCORED},
                        'speed': {'status': 'completed', 'runs': [{
                            'status': 'OK', 'finish_reason': 'length', 'input_tokens': 100,
                            'output_tokens': 120, 'elapsed_s': 120 / rate}]},
                    },
                    'gpu_resource_start': dict(gpu),
                    'hardware': {'samples': 3,
                        'vram_mib': {'max': peak, 'n': 3},
                        'vram_total_mib': {'min': 22000, 'max': 22000, 'n': 3}},
                }
                if context_tested:
                    summary['suites']['long_context'] = {'status': 'PASS', 'tiers': [{
                        'target_context': 32768, 'target_input_tokens': 30720,
                        'actual_input_tokens': 30000, 'minimum_input_tokens': 27648,
                        'status': 'PASS', 'passed': 7,
                        'total': 7, 'prompt_sha256': 'fixture'}]}
                item = {'name': name, 'base': self.base, 'changes': changes,
                        'round': round_number, 'status': 'completed',
                        'metrics': {'generation_tps': rate, 'vram_peak_mib': peak}}
                items.append(item)
                summaries.append(summary)
                inputs.append((name, summary, item['metrics']))
        ranking = comparison.rank_repeated(inputs, completed=True, repeats=2, names=names)
        selection = comparison.select_configuration(inputs, ranking, current_gpu=gpu, reserve_mib=1024)
        selection['experiment'] = {'base': self.base, 'changes': {'context': 32768}}
        manifest = {'kind': 'experiment_queue', 'status': 'completed', 'alias': 'bonsai',
                    'repeats': 2, 'items': items, 'ranking': ranking, 'selection': selection}
        return manifest, summaries, gpu

    def test_queue_recommendation_recomputes_and_builds_guarded_draft(self):
        manifest, summaries, gpu = self._queue_fixture(context_tested=True)
        draft = ex.queue_selection_draft(self.profile, manifest, summaries)
        self.assertEqual(ex.parse_fields(self.profile, draft['fields']), {'context': 32768})
        self.assertEqual(draft['selection_guard']['context_tier'], 32768)
        self.assertEqual(draft['selection_guard']['verified_context_tokens'], 30000)
        ready = ex.selection_resource_preflight(self.profile, draft, gpu)
        self.assertEqual(ready['status'], 'ready')
        self.assertEqual(ready['context_status'], 'verified')
        self.assertEqual(self.profile['context'], 65536)

    def test_fractional_vram_delta_is_rounded_up_conservatively(self):
        import experiment_comparison as comparison
        manifest, summaries, gpu = self._queue_fixture()
        summaries[0]['hardware']['vram_mib']['max'] = 17000.5
        inputs = [(item['name'], summary, item['metrics'])
                  for item, summary in zip(manifest['items'], summaries)]
        ranking = comparison.rank_repeated(inputs, completed=True, repeats=2,
                                            names=['Fast', 'Baseline'])
        selection = comparison.select_configuration(inputs, ranking,
                                                     current_gpu=gpu, reserve_mib=1024)
        selection['experiment'] = {'base': self.base, 'changes': {'context': 32768}}
        manifest['ranking'], manifest['selection'] = ranking, selection
        draft = ex.queue_selection_draft(self.profile, manifest, summaries)
        self.assertEqual(draft['selection_guard']['required_delta_mib'], 16001)

    def test_unverified_context_is_explicit_not_fabricated(self):
        manifest, summaries, gpu = self._queue_fixture(context_tested=False)
        draft = ex.queue_selection_draft(self.profile, manifest, summaries)
        self.assertIsNone(draft['selection_guard']['context_tier'])
        self.assertEqual(ex.selection_resource_preflight(self.profile, draft, gpu)['context_status'],
                         'not_tested')

    def test_resource_preflight_rejects_changed_gpu_and_low_headroom(self):
        manifest, summaries, gpu = self._queue_fixture()
        draft = ex.queue_selection_draft(self.profile, manifest, summaries)
        self.assertIn('gpu_identity_changed',
                      ex.selection_resource_preflight(self.profile, draft,
                          dict(gpu, uuid='GPU-fedcba9876543210'))['reasons'])
        self.assertIn('insufficient_vram',
                      ex.selection_resource_preflight(self.profile, draft,
                          dict(gpu, used_mib=21000))['reasons'])

    def test_missing_gpu_telemetry_blocks_resource_preflight(self):
        manifest, summaries, _ = self._queue_fixture()
        draft = ex.queue_selection_draft(self.profile, manifest, summaries)
        result = ex.selection_resource_preflight(self.profile, draft, None)
        self.assertEqual(result['status'], 'blocked')
        self.assertIn('gpu_telemetry_unavailable', result['reasons'])

    def test_edited_candidate_blocks_resource_preflight(self):
        manifest, summaries, gpu = self._queue_fixture()
        draft = ex.queue_selection_draft(self.profile, manifest, summaries)
        draft['fields']['context'] = '65536'
        self.assertIn('candidate_changed_since_benchmark',
                      ex.selection_resource_preflight(self.profile, draft, gpu)['reasons'])

    def test_tampered_queue_or_run_report_is_rejected(self):
        manifest, summaries, _ = self._queue_fixture()
        summaries[0]['queue_round'] = 2
        with self.assertRaises(ValueError):
            ex.queue_selection_draft(self.profile, manifest, summaries)
        manifest, summaries, _ = self._queue_fixture()
        manifest['selection']['variants']['Fast']['required_delta_mib'] = 1
        with self.assertRaises(ValueError):
            ex.queue_selection_draft(self.profile, manifest, summaries)


if __name__ == '__main__':
    unittest.main()

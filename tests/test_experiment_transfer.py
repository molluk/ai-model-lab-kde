import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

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
                        'host': 'host', 'base_fingerprint': self.base},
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

    def _write_real_queue_layout(self, root):
        import experiment_comparison as comparison
        from model_dashboard import overview_rows
        manifest, summaries, gpu = self._queue_fixture()
        queue_dir = root / 'experiment_queue_test'
        queue_dir.mkdir()
        for index, (item, summary) in enumerate(zip(manifest['items'], summaries)):
            run = root / f'benchmark_v2_trial_{index}'
            model = run / 'models' / 'bonsai'
            model.mkdir(parents=True)
            summary.update(report_dir=str(model), queue_report=str(queue_dir))
            item.update(report_dir=str(run), metrics=next(overview_rows([summary])))
            (model / 'summary.json').write_text(json.dumps(summary), encoding='utf-8')
            batch = {'benchmark': 'AI Model Lab Benchmark v2', 'status': 'completed',
                     'selected_profiles': 1, 'processed_profiles': 1, 'models': [summary],
                     'queue_report': str(queue_dir), 'queue_variant': item['name'],
                     'queue_round': item['round'], 'queue_repeats': manifest['repeats']}
            (run / 'summary.json').write_text(json.dumps(batch), encoding='utf-8')
        inputs = [(item['name'], summary, item['metrics'])
                  for item, summary in zip(manifest['items'], summaries)]
        ranking = comparison.rank_repeated(inputs, completed=True, repeats=2,
                                            names=['Fast', 'Baseline'])
        selection = comparison.select_configuration(inputs, ranking, current_gpu=gpu, reserve_mib=1024)
        selection['experiment'] = {'base': self.base, 'changes': {'context': 32768}}
        manifest.update(ranking=ranking, selection=selection)
        report = queue_dir / 'summary.json'
        report.write_text(json.dumps(manifest), encoding='utf-8')
        return report, manifest, gpu

    def test_load_queue_recommendation_from_real_batch_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report, _, gpu = self._write_real_queue_layout(root)
            with mock.patch.object(ex, 'gpu_resource_snapshot', return_value=gpu):
                result = ex.load_queue_recommendation(report, root, [self.profile])
            self.assertEqual(result['alias'], 'bonsai')
            self.assertEqual(result['candidate'], 'Fast')
            self.assertEqual(result['preflight']['status'], 'ready')
            self.assertEqual(ex.parse_fields(self.profile, result['draft']['fields']), {'context': 32768})

    def test_load_queue_rejects_divergent_batch_and_model_copies(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report, manifest, _ = self._write_real_queue_layout(root)
            nested = Path(manifest['items'][0]['report_dir']) / 'models' / 'bonsai' / 'summary.json'
            data = json.loads(nested.read_text(encoding='utf-8'))
            data['hardware']['vram_mib']['max'] -= 100
            nested.write_text(json.dumps(data), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'Batch and model reports disagree'):
                ex.load_queue_recommendation(report, root, [self.profile])

    def test_load_queue_rejects_duplicate_run_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report, manifest, _ = self._write_real_queue_layout(root)
            manifest['items'][1]['report_dir'] = manifest['items'][0]['report_dir']
            report.write_text(json.dumps(manifest), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'Duplicate benchmark directory'):
                ex.load_queue_recommendation(report, root, [self.profile])

    def _placement_fixture(self):
        import gpu_placement
        manifest, summaries, gpu = self._queue_fixture()
        uuid = gpu['uuid']
        inventory = {uuid: {'index': 0, 'total_mib': 22000, 'used_mib': 1000}}
        for summary in summaries:
            summary['gpu_inventory_start'] = inventory
            summary['gpu_process_telemetry'] = {
                'schema_version': 1, 'scope': 'owned_compute_tree_after_readiness',
                'status': 'observed', 'inventory_consistent': True, 'truncated': False,
                'samples': 3, 'valid_samples': 3, 'observed_gpu_uuids': [uuid],
                'devices': {uuid: {'total_mib': 22000, 'samples': 3,
                    'device_peak_mib': 17000, 'process_peak_mib': 16000}}}
        inputs = [(item['name'], summary, item['metrics'])
                  for item, summary in zip(manifest['items'], summaries)]
        manifest['gpu_placement'] = gpu_placement.assess_queue(
            inputs, manifest['ranking'], current=inventory, reserve_mib=1024)
        return manifest, summaries, inventory

    def test_placement_recheck_is_independent_of_single_gpu_recommendation(self):
        manifest, summaries, inventory = self._placement_fixture()
        manifest['selection'] = {'status': 'insufficient_evidence', 'reserve_mib': 1024}
        original = json.dumps(manifest, sort_keys=True)
        now = {uuid: dict(row, used_mib=7000) for uuid, row in inventory.items()}
        result = ex.queue_placement_recheck(self.profile, manifest, summaries, current=now)
        self.assertEqual(result['placement']['variants']['Fast']['status'], 'insufficient_vram')
        self.assertEqual(json.dumps(manifest, sort_keys=True), original)

    def test_placement_recheck_rejects_tampered_saved_vector(self):
        manifest, summaries, inventory = self._placement_fixture()
        uuid = next(iter(inventory))
        manifest['gpu_placement']['variants']['Fast']['devices'][uuid]['required_delta_mib'] = 1
        with self.assertRaisesRegex(ValueError, 'Saved placement'):
            ex.queue_placement_recheck(self.profile, manifest, summaries, current=inventory)

    def test_placement_recheck_rejects_changed_trial(self):
        manifest, summaries, inventory = self._placement_fixture()
        summaries[0]['profile']['batch'] = 512
        with self.assertRaisesRegex(ValueError, 'Trial profile snapshot'):
            ex.queue_placement_recheck(self.profile, manifest, summaries, current=inventory)

    def test_placement_recheck_missing_inventory_is_not_fit(self):
        manifest, summaries, _ = self._placement_fixture()
        result = ex.queue_placement_recheck(self.profile, manifest, summaries, current=None)
        self.assertEqual(result['placement']['status'], 'insufficient_evidence')

    def test_placement_recheck_changed_uuid_is_not_fit(self):
        manifest, summaries, inventory = self._placement_fixture()
        now = {'GPU-other': next(iter(inventory.values()))}
        result = ex.queue_placement_recheck(self.profile, manifest, summaries, current=now)
        self.assertEqual(result['placement']['variants']['Fast']['status'], 'insufficient_evidence')

    def test_queue_rejects_unexpected_profile_parameter_in_any_variant(self):
        manifest, summaries, _ = self._queue_fixture()
        # Even a consistent change in all repetitions of a nonwinner is invalid.
        for summary in summaries:
            if summary['queue_variant'] == 'Baseline':
                summary['profile']['batch'] = 512
        with self.assertRaisesRegex(ValueError, 'Trial profile snapshot'):
            ex.queue_selection_draft(self.profile, manifest, summaries)

    def test_queue_rejects_wrong_report_base_fingerprint(self):
        manifest, summaries, _ = self._queue_fixture()
        for summary in summaries:
            summary['comparison_conditions']['base_fingerprint'] = 'unrelated'
        with self.assertRaisesRegex(ValueError, 'Trial does not match'):
            ex.queue_selection_draft(self.profile, manifest, summaries)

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

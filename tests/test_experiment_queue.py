"""Isolated queue tests. No live model, GPU, port or user configuration is touched."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import benchmark_experiments as ex
import benchmark_v2 as bench


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.profile = {'id': 'test-model', 'context': 65536, 'batch': 1024,
                        'ubatch': 256, 'port': 19099, 'favorite': True}
        self.base = ex.fingerprint(self.profile)
        self.entries = [{'name': 'Baseline', 'base': self.base, 'changes': {}},
                        {'name': '32K', 'base': self.base, 'changes': {'context': 32768}}]
        bench.STOP.clear()
        bench.UNCONFIRMED_RUNTIME.clear()
        self.addCleanup(bench.STOP.clear)
        self.addCleanup(bench.UNCONFIRMED_RUNTIME.clear)

    def test_validates_without_mutation(self):
        before = copy.deepcopy(self.profile)
        prepared = ex.prepare_queue(self.profile, self.entries)
        self.assertEqual([p['context'] for _, p in prepared], [65536, 32768])
        self.assertEqual(self.profile, before)
        self.assertTrue(all(p['favorite'] for _, p in prepared))

    def test_rejects_duplicate_effective_config_and_stale_base(self):
        for entry in ({'name': 'other', 'base': self.base, 'changes': {'context': 65536}},
                      {'name': 'baseline', 'base': self.base, 'changes': {'context': 32768}},
                      {'name': 'other', 'base': 'stale', 'changes': {'context': 32768}},
                      {'name': 'other', 'base': self.base, 'changes': {'port': 1234}}):
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                ex.prepare_queue(self.profile, [self.entries[0], entry])

    def test_size_and_cli_conflicts(self):
        for entries in ([], self.entries[:1], self.entries * 7):
            with self.assertRaises(ValueError):
                ex.prepare_queue(self.profile, entries)
        with self.assertRaises(SystemExit):
            bench.parse_args(['--all', '--experiment-queue', '[]'])

    def test_release_requires_exact_success_and_free_port(self):
        good = {'started_by_benchmark': True, 'shutdown_status': 'stopped'}
        with patch.object(bench.core, 'port_open', return_value=False):
            self.assertTrue(bench.queue_release_confirmed(good, 19099))
            for status in ('NOT_RUN', 'reused_server_left_running', 'killed_after_timeout', 'unknown'):
                self.assertFalse(bench.queue_release_confirmed(dict(good, shutdown_status=status), 19099))
            self.assertFalse(bench.queue_release_confirmed(dict(good, started_by_benchmark=False), 19099))
            bench.UNCONFIRMED_RUNTIME.set()
            self.assertFalse(bench.queue_release_confirmed(good, 19099))
        bench.UNCONFIRMED_RUNTIME.clear()
        with patch.object(bench.core, 'port_open', return_value=True):
            self.assertFalse(bench.queue_release_confirmed(good, 19099))

    def run_queue(self, folder, shutdown='stopped', cancel=False, stale=False, repeats=1):
        args = bench.parse_args(['--profile', 'test-model', '--experiment-queue',
                                 json.dumps(self.entries), '--queue-repeats', str(repeats)])
        prepared = ex.prepare_queue(self.profile, self.entries)
        def fake_run(profile, index, total, root, progress, args, *, experiment):
            target = root / 'models' / 'fixture'
            target.mkdir(parents=True)
            if cancel:
                bench.STOP.set()
            return {'alias': profile['id'], 'name': 'Test', 'status': 'cancelled' if cancel else 'completed',
                    'started_by_benchmark': True, 'shutdown_status': shutdown,
                    'report_dir': str(target), 'experiment': experiment, 'suites': {}}
        def atomic(path, value):
            Path(path).write_text(json.dumps(value), encoding='utf-8')
        profile = dict(self.profile, context=32768) if stale else self.profile
        with patch.object(bench.core, 'REPORTS', folder), \
             patch.object(bench.core, 'prepare'), \
             patch.object(bench.core, 'config', return_value={'models': [profile]}), \
             patch.object(bench.core, 'atomic_json', side_effect=atomic), \
             patch.object(bench.core, 'port_open', return_value=False), \
             patch.object(bench.multi, 'all_states', return_value={}), \
             patch.object(bench, 'load_stage_history', return_value={}), \
             patch.object(bench, 'gpu_resource_snapshot', return_value=None), \
             patch.object(bench.gpu_telemetry, 'inventory_snapshot', return_value=None), \
             patch.object(bench, 'emit'), \
             patch.object(bench, 'run_model', side_effect=fake_run) as run, \
             patch.object(bench.model_dashboard, 'overview_rows', side_effect=lambda models: iter([{}])), \
             patch.object(bench.model_dashboard, 'render_model_report', return_value='model report'), \
             patch.object(bench.model_dashboard, 'render_run_report', return_value='report'):
            status = bench.run_experiment_queue(args, self.profile, prepared, 1)
        manifest = json.loads(next(folder.glob('experiment_queue_*/summary.json')).read_text())
        return status, manifest, run.call_count

    def test_sequential_distinct_reports(self):
        with tempfile.TemporaryDirectory() as directory:
            status, report, calls = self.run_queue(Path(directory))
            self.assertEqual((status, calls), (0, 2))
            self.assertEqual(report['status'], 'completed')
            self.assertEqual(len({i['report_dir'] for i in report['items']}), 2)
            self.assertEqual([i['name'] for i in report['items']], ['Baseline', '32K'])

    def test_repeated_rounds_rotate_and_keep_unique_reports(self):
        with tempfile.TemporaryDirectory() as directory:
            status, report, calls = self.run_queue(Path(directory), repeats=3)
            self.assertEqual((status, calls), (0, 6))
            self.assertEqual(report['repeats'], 3)
            self.assertEqual([(i['name'], i['round']) for i in report['items']],
                [('Baseline', 1), ('32K', 1), ('32K', 2), ('Baseline', 2),
                 ('Baseline', 3), ('32K', 3)])
            self.assertEqual(len({i['report_dir'] for i in report['items']}), 6)
            self.assertEqual(report['ranking']['variants']['Baseline']['runs'], 3)
            self.assertIsNone(report['selection']['candidate'])
            self.assertEqual(report['selection']['reserve_mib'], 1024)
            self.assertTrue(report['gpu_placement']['advisory_only'])
            self.assertEqual(report['gpu_placement']['status'], 'insufficient_evidence')
            markdown = next(Path(directory).glob('experiment_queue_*/summary.md')).read_text()
            self.assertIn('EXP-10f2', markdown)

    def test_repeated_cancel_blocks_all_later_rounds(self):
        with tempfile.TemporaryDirectory() as directory:
            status, report, calls = self.run_queue(Path(directory), cancel=True, repeats=3)
            self.assertEqual((status, calls), (130, 1))
            self.assertEqual([i['status'] for i in report['items']], ['cancelled'] + ['not_run'] * 5)
            self.assertIsNone(report['ranking']['candidate'])

    def test_cli_repeats_requires_queue(self):
        for flags in (['--queue-repeats', '3'], ['--queue-repeats', '6'],
                      ['--queue-vram-reserve', '0'], ['--queue-vram-reserve', '2048']):
            with self.assertRaises(SystemExit):
                bench.parse_args(['--profile', 'test-model', *flags])

    def test_unconfirmed_stop_blocks_next(self):
        with tempfile.TemporaryDirectory() as directory:
            status, report, calls = self.run_queue(Path(directory), shutdown='unknown')
            self.assertEqual((status, calls), (1, 1))
            self.assertEqual([i['status'] for i in report['items']], ['error', 'not_run'])

    def test_cancel_blocks_next(self):
        with tempfile.TemporaryDirectory() as directory:
            status, report, calls = self.run_queue(Path(directory), cancel=True)
            self.assertEqual((status, calls), (130, 1))
            self.assertEqual([i['status'] for i in report['items']], ['cancelled', 'not_run'])

    def test_stale_profile_prevents_any_launch(self):
        with tempfile.TemporaryDirectory() as directory:
            status, report, calls = self.run_queue(Path(directory), stale=True)
            self.assertEqual((status, calls), (1, 0))
            self.assertEqual([i['status'] for i in report['items']], ['error', 'not_run'])


if __name__ == '__main__':
    unittest.main()

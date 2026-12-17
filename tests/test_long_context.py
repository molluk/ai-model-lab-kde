"""Long-context capacity and quality regression tests; no HTTP or real GPU."""
import copy
from contextlib import contextmanager
import json
import re
import unittest
from unittest.mock import patch

import benchmark_v2 as bench
import model_dashboard


class LongContextTests(unittest.TestCase):
    def setUp(self):
        bench.STOP.clear()
        self.addCleanup(bench.STOP.clear)

    def fake_chat(self, port, alias, messages, timeout, max_tokens):
        prompt = messages[0]['content']
        blocks = len(re.findall(r'// File: features/f[0-9]+/', prompt))
        _, expected = bench.long_context_fixture(blocks)
        return {'input_tokens': blocks * 100, 'output_tokens': 100,
                'answer': json.dumps(expected), 'finish_reason': 'stop', 'elapsed_s': 1}

    def suite(self, maximum=131072, slot=131072, side_effect=None):
        with patch.object(bench, 'chat', side_effect=side_effect or self.fake_chat) as chat, \
             patch.object(bench, 'log'):
            result = bench.long_context_suite(19099, 'test', 100, maximum, slot, 20)
        return result, chat.call_count

    def test_scope_tracks_only_requests_within_slot(self):
        events = []
        @contextmanager
        def scope(label):
            events.append(('before', label))
            try:
                yield
            finally:
                events.append(('after', label))
        with patch.object(bench, 'chat', side_effect=self.fake_chat) as chat, patch.object(bench, 'log'):
            result = bench.long_context_suite(19099, 'test', 100, 131072, 65536, 20,
                                              request_scope=scope)
        self.assertEqual(result['status'], 'PASS')
        self.assertEqual(chat.call_count, 3)
        self.assertEqual(events, [(phase, label) for label in ('calibration', '32768', '65536')
                                 for phase in ('before', 'after')])

    def test_scope_cancellation_before_chat_closes_scope(self):
        events = []
        @contextmanager
        def scope(label):
            events.append(('before', label))
            bench.STOP.set()
            try:
                yield
            finally:
                events.append(('after', label))
        with patch.object(bench, 'chat') as chat:
            result = bench.long_context_suite(19099, 'test', 100, 32768, 32768, 20,
                                              request_scope=scope)
        self.assertEqual(result['status'], 'CANCELLED')
        chat.assert_not_called()
        self.assertEqual(events, [('before', 'calibration'), ('after', 'calibration')])

    def test_fixture_is_deterministic_and_distributes_facts(self):
        prompt, expected = bench.long_context_fixture(512)
        self.assertEqual((prompt, expected), bench.long_context_fixture(512))
        for value, lower, upper in [('ARCTIC-573', 0, .1), ('AuroraPlayback', .1, .35),
                                    ('QuartzTransport', .5, .75), ('CEDAR-918', .9, 1)]:
            location = prompt.index(value) / len(prompt)
            self.assertTrue(lower <= location <= upper, (value, location))
        self.assertNotIn(expected['start_chain'], prompt)
        self.assertGreater(len(prompt), len(bench.long_context_fixture(64)[0]))

    def test_four_measured_tiers(self):
        result, count = self.suite()
        self.assertEqual(count, 5)
        self.assertEqual(result['status'], 'PASS')
        self.assertEqual([c['target_context'] for c in result['tiers']], list(bench.LONG_CONTEXT_TIERS))
        for c in result['tiers']:
            self.assertEqual(c['status'], 'PASS')
            self.assertLessEqual(c['minimum_input_tokens'], c['actual_input_tokens'])
            self.assertLessEqual(c['actual_input_tokens'], c['target_input_tokens'])
            self.assertEqual(c['passed'], 7)
        self.assertGreater(result['verified_context_tokens'], 115000)

    def test_configured_slot_limit(self):
        self.assertEqual(bench.long_context_slot({'context': 131072, 'parallel': 2}, {}), 65536)
        self.assertEqual(bench.long_context_slot({'context': 131072},
            {'props': {'default_generation_settings': {'n_ctx': 32768}}}), 32768)
        result, count = self.suite(slot=65536)
        self.assertEqual(count, 3)
        self.assertEqual([c['status'] for c in result['tiers']],
                         ['PASS', 'PASS', 'NA_CONTEXT_LIMIT', 'NA_CONTEXT_LIMIT'])

    def test_insufficient_slot_never_requests(self):
        result, count = self.suite(slot=16384)
        self.assertEqual(count, 0)
        self.assertEqual(result['status'], 'NA_CONTEXT_LIMIT')

    def test_missing_usage_never_guesses(self):
        result, count = self.suite(side_effect=lambda *args: {'answer': '{}'})
        self.assertEqual(count, 1)
        self.assertEqual(result['status'], 'UNVERIFIED_USAGE')

    def test_correct_answer_with_short_usage_does_not_pass(self):
        def chat(*args):
            run = self.fake_chat(*args)
            if run['input_tokens'] > 6400:
                run['input_tokens'] = 1000
            return run
        result, _ = self.suite(maximum=32768, side_effect=chat)
        self.assertEqual(result['tiers'][0]['status'], 'UNDER_TARGET')
        self.assertEqual(result['tiers'][0]['quality_status'], 'PASS')
        self.assertIsNone(result['verified_context_tokens'])

    def test_under_target_blocks_larger_requests(self):
        def chat(*args):
            run = self.fake_chat(*args)
            if run['input_tokens'] > 6400:
                run['input_tokens'] = 1000
            return run
        result, count = self.suite(side_effect=chat)
        self.assertEqual(count, 2)
        self.assertEqual([c['status'] for c in result['tiers']],
                         ['UNDER_TARGET', 'NOT_RUN', 'NOT_RUN', 'NOT_RUN'])

    def test_over_target_blocks_larger_requests(self):
        def chat(*args):
            run = self.fake_chat(*args)
            if run['input_tokens'] > 6400:
                run['input_tokens'] = 50000
            return run
        result, count = self.suite(side_effect=chat)
        self.assertEqual(count, 2)
        self.assertEqual([c['status'] for c in result['tiers']],
                         ['OVER_TARGET', 'NOT_RUN', 'NOT_RUN', 'NOT_RUN'])

    def test_wrong_chain_is_quality_failure(self):
        def chat(*args):
            run = self.fake_chat(*args)
            answer = json.loads(run['answer'])
            answer['start_chain'] = 'wrong'
            run['answer'] = json.dumps(answer)
            return run
        result, _ = self.suite(maximum=32768, side_effect=chat)
        self.assertEqual(result['status'], 'FAIL')
        self.assertEqual(result['tiers'][0]['passed'], 6)

    def test_incomplete_finish_is_unverified(self):
        def chat(*args):
            return dict(self.fake_chat(*args), finish_reason='length')
        result, _ = self.suite(maximum=32768, side_effect=chat)
        self.assertEqual(result['tiers'][0]['status'], 'UNVERIFIED_COMPLETION')

    def test_cancel_during_calibration(self):
        def chat(*args):
            bench.STOP.set()
            return self.fake_chat(*args)
        result, count = self.suite(side_effect=chat)
        self.assertEqual(count, 1)
        self.assertEqual(result['status'], 'CANCELLED')

    def test_dashboard_only_counts_measured_pass(self):
        result, _ = self.suite(maximum=32768)
        record = {'summary': {'suites': {'long_context': result}}}
        value = model_dashboard.extract_metrics(record)['verified_context_tokens']
        self.assertEqual(value, result['tiers'][0]['actual_input_tokens'])
        bad = copy.deepcopy(record)
        bad['summary']['suites']['long_context']['tiers'][0]['actual_input_tokens'] = 1
        self.assertIsNone(model_dashboard.extract_metrics(bad)['verified_context_tokens'])

    def test_cli_opt_in(self):
        self.assertEqual(bench.parse_args(['--profile', 'm']).long_context_max, 0)
        self.assertEqual(bench.parse_args(['--profile', 'm', '--long-context-max', '131072']).long_context_max, 131072)
        with self.assertRaises(SystemExit):
            bench.parse_args(['--profile', 'm', '--long-context-max', '100000'])


if __name__ == '__main__':
    unittest.main()

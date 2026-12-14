import copy
import unittest

from benchmark_experiments import FIELDS, display, fingerprint, inspect_draft


class ExperimentFeedbackTests(unittest.TestCase):
    def setUp(self):
        self.profile = {'id': 'bonsai', 'context': 65536, 'ngl': 99,
                        'batch': 1024, 'ubatch': 256, 'no_kv_offload': True}
        self.draft = {'base': fingerprint(self.profile),
                      'fields': {key: display(self.profile.get(key)) for key in FIELDS}}

    def test_saved_and_semantically_unchanged(self):
        self.assertEqual(inspect_draft(self.profile, None), ('saved', 0, ''))
        self.draft['fields']['context'] = ''
        self.assertEqual(inspect_draft(self.profile, self.draft), ('saved', 0, ''))

    def test_count_typed_false_and_zero(self):
        self.draft['fields'].update(ngl='0', no_kv_offload='false')
        original = copy.deepcopy((self.profile, self.draft))
        self.assertEqual(inspect_draft(self.profile, self.draft), ('modified', 2, ''))
        self.assertEqual((self.profile, self.draft), original)

    def test_invalid_integer(self):
        self.draft['fields']['context'] = 'abc'
        status, count, reason = inspect_draft(self.profile, self.draft)
        self.assertEqual((status, count), ('invalid', 0))
        self.assertIn('context', reason)

    def test_invalid_batch_pair(self):
        self.draft['fields']['batch'] = '128'
        self.assertEqual(inspect_draft(self.profile, self.draft)[0], 'invalid')

    def test_stale_profile(self):
        self.profile['context'] = 32768
        self.assertEqual(inspect_draft(self.profile, self.draft), ('stale', 0, ''))

    def test_conflicting_extra_args(self):
        self.profile['extra_args'] = ['--ctx-size', '65536']
        self.draft['base'] = fingerprint(self.profile)
        self.draft['fields']['context'] = '32768'
        self.assertEqual(inspect_draft(self.profile, self.draft)[0], 'invalid')


if __name__ == '__main__':
    unittest.main()

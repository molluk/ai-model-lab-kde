import unittest
import benchmark_experiments as ex


class ExperimentTests(unittest.TestCase):
    def setUp(self):
        self.base = {'id': 'bonsai', 'context': 65536, 'batch': 1024,
                     'ubatch': 256, 'extra_args': ['--spec-type', 'draft-mtp'],
                     'sampling': {'temp': .7}}

    def test_inherited_and_blank_fields(self):
        self.assertEqual(ex.parse_fields(self.base, {'context': '65536', 'ngl': ''}), {})
        self.assertEqual(ex.display(None), '')
        self.assertEqual(ex.parse_fields(self.base, {'ngl': '0', 'no_kv_offload': 'false'}),
                         {'ngl': 0, 'no_kv_offload': False})

    def test_candidate_does_not_mutate_base(self):
        updated = ex.apply(self.base, {'context': 32768})
        updated['sampling']['temp'] = 1
        self.assertEqual(self.base['context'], 65536)
        self.assertEqual(self.base['sampling']['temp'], .7)
        self.assertEqual(updated['extra_args'], self.base['extra_args'])

    def test_validate_ranges_types_and_keys(self):
        for changes in ({'context': 1024}, {'ngl': True}, {'port': 9000}, {'cache_type_k': 'bad'},
                        {'no_kv_offload': 'false'}, {'batch': 64}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                ex.apply(self.base, changes)

    def test_conflicting_extra_args(self):
        self.base['extra_args'] = '--batch-size=1024'
        with self.assertRaises(ValueError):
            ex.apply(self.base, {'batch': 512})

    def test_per_model_and_stale_base(self):
        other = {'id': 'other', 'context': 32768}
        entry = {'base': ex.fingerprint(self.base), 'changes': {'context': 32768}}
        profiles = ex.prepare([self.base, other], {'bonsai': entry})
        self.assertEqual(profiles[0]['context'], 32768)
        self.assertEqual(profiles[1], other)
        with self.assertRaises(ValueError):
            ex.prepare([dict(self.base, context=131072)], {'bonsai': entry})
        with self.assertRaises(ValueError):
            ex.prepare([other], {'bonsai': entry})

    def test_bad_draft_text(self):
        for value in ('32K', '-1', '3.2', '1e5'):
            with self.assertRaises(ValueError):
                ex.parse_fields(self.base, {'context': value})


if __name__ == '__main__':
    unittest.main()

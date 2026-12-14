import unittest

import benchmark_experiments as ex


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.profile = {'id': 'bonsai', 'context': 65536, 'batch': 1024, 'ubatch': 256}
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


if __name__ == '__main__':
    unittest.main()

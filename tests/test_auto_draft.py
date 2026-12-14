import unittest
from benchmark_experiments import automatic_draft_decision


class AutomaticDraftTests(unittest.TestCase):
    def test_new_draft_is_automatic(self):
        self.assertEqual(automatic_draft_decision(None, {'context': 8192}, None), 'apply')

    def test_equal_candidate_needs_no_confirmation(self):
        draft = {'context': 8192}
        self.assertEqual(automatic_draft_decision(draft, draft.copy(), None), 'unchanged')

    def test_existing_draft_needs_confirmation(self):
        old = {'context': 65536}
        self.assertEqual(automatic_draft_decision(old, {'context': 8192}, old.copy()), 'confirm')

    def test_new_manual_edit_is_preserved(self):
        self.assertEqual(automatic_draft_decision({'context': 32768}, {'context': 8192}, None), 'conflict')

    def test_edit_during_calculation_is_preserved(self):
        self.assertEqual(automatic_draft_decision({'context': 32768}, {'context': 8192}, {'context': 65536}), 'conflict')

    def test_clear_during_calculation_is_preserved(self):
        self.assertEqual(automatic_draft_decision(None, {'context': 8192}, {'context': 65536}), 'conflict')


if __name__ == '__main__':
    unittest.main()

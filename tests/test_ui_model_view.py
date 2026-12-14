import unittest
from ui_model_view import hidden_columns, model_status, TECHNICAL_COLUMNS


class ModelViewTests(unittest.TestCase):
    def test_compact_and_expert(self):
        self.assertEqual(hidden_columns(False, {}, 0), TECHNICAL_COLUMNS)
        self.assertEqual(hidden_columns(True, {}, 0), ())

    def test_filtered_column_stays_visible(self):
        self.assertNotIn(5, hidden_columns(False, {5: set()}, 0))

    def test_sort_column_stays_visible(self):
        self.assertNotIn(4, hidden_columns(False, {}, 4))

    def test_stale_and_missing_not_stopped(self):
        self.assertEqual(model_status({}, {}, True), 'no_selection')
        self.assertEqual(model_status({'id': 'm'}, {}, False), 'unknown')
        self.assertEqual(model_status({'id': 'm'}, {'state': 'stopped'}, True), 'unknown')

    def test_running_requires_ownership_and_liveness(self):
        p = {'id': 'm'}
        self.assertEqual(model_status(p, {'state': 'running', 'managed': True, 'alive': True}), 'running')
        self.assertEqual(model_status(p, {'state': 'running', 'managed': False, 'alive': True}), 'unknown')
        self.assertEqual(model_status(p, {'state': 'running', 'managed': True, 'alive': False}), 'unknown')

    def test_conflict_not_running(self):
        self.assertEqual(model_status({'id': 'm'}, {'state': 'port_conflict'}), 'port_conflict')


if __name__ == '__main__':
    unittest.main()

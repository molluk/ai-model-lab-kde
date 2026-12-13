import unittest

from ui_monitor import model_profile_index, model_row_cells, model_row_changes


class ModelTreeTests(unittest.TestCase):
    def setUp(self):
        self.profile = {'id': 'm', 'gpu': 'GPU-A', 'port': 8080}
        self.state = {'managed': True, 'alive': True, 'gpu': 'GPU-A', 'port': 8090, 'pid': 123}
        self.cells = model_row_cells(self.profile, self.state, 'running', '#green')

    def test_unchanged_snapshot_does_not_mutate_sort_or_filter(self):
        self.assertEqual(model_row_changes(self.cells, self.cells.copy(), 5, {2, 5}),
                         ((), False, False))

    def test_pid_changes_only_pid_column(self):
        current = model_row_cells(self.profile, dict(self.state, pid=124), 'running', '#green')
        self.assertEqual(model_row_changes(self.cells, current, 6, {2}), ((6,), True, False))
        self.assertEqual(model_row_changes(self.cells, current, 1, {6}), ((6,), False, True))

    def test_color_only_does_not_sort_or_filter(self):
        current = model_row_cells(self.profile, self.state, 'running', '#other')
        self.assertEqual(model_row_changes(self.cells, current, 2, {2}), ((2,), False, False))

    def test_stopped_uses_profile_port_and_no_pid(self):
        current = model_row_cells(self.profile, dict(self.state, alive=False), 'stopped', '#gray')
        self.assertEqual(current[5][3], 8080)
        self.assertEqual(current[6][0], '—')
        self.assertEqual(current[6][3], -1)
        self.assertEqual(model_row_changes(self.cells, current, 5, {2}), ((2, 4, 5, 6), True, True))

    def test_first_render_and_invalid_numbers(self):
        cells = model_row_cells({}, {'managed': True, 'alive': True, 'pid': 'bad', 'port': 'bad'},
                                'running', '#green')
        self.assertEqual(cells[5][3], -1)
        self.assertEqual(cells[6][3], -1)
        self.assertEqual(model_row_changes({}, cells, 5, {2}), ((2, 4, 5, 6), True, True))

    def test_index_preserves_first_match(self):
        self.assertEqual(model_profile_index([self.profile, {'id': 'm', 'port': 1}, {'id': 'n'}]),
                         {'m': self.profile, 'n': {'id': 'n'}})


if __name__ == '__main__':
    unittest.main()

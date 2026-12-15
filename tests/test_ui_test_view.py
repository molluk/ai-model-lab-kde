import unittest
from ui_test_view import PAGE_ATTRIBUTES, active_page, selected_aliases


class TestWorkspaceTests(unittest.TestCase):
    def test_checked_only_and_preserve_order(self):
        self.assertEqual(selected_aliases([('a', True), ('b', False), ('c', True)]), ['a', 'c'])

    def test_placeholder_and_unknown_are_not_selected(self):
        self.assertEqual(selected_aliases([(None, True), ('', True), ('a', None), ('b', 1)]), [])

    def test_empty_selection(self):
        self.assertEqual(selected_aliases([]), [])

    def test_active_benchmark_page(self):
        self.assertEqual(active_page(True, True), 'progress')

    def test_active_classic_page(self):
        self.assertEqual(active_page(True, False), 'classic')

    def test_idle_keeps_page(self):
        self.assertIsNone(active_page(False, False))
        self.assertIsNone(active_page(False, True))

    def test_route_attributes_unique(self):
        self.assertEqual(set(PAGE_ATTRIBUTES), {'prepare', 'progress', 'classic'})
        self.assertEqual(len(set(PAGE_ATTRIBUTES.values())), 3)


if __name__ == '__main__':
    unittest.main()

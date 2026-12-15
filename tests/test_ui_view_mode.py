import unittest
from ui_view_mode import normalize, expert, apply_disclosures


class Disclosure:
    def __init__(self, checked):
        self.checked = checked
        self.calls = []

    def isChecked(self):
        return self.checked

    def setChecked(self, checked):
        self.checked = checked
        self.calls.append(checked)


class ViewModeTests(unittest.TestCase):
    def test_invalid_settings_fall_back(self):
        for value in (None, True, 1, '', 'EXPERT', [], {}):
            self.assertEqual(normalize(value), 'simple')

    def test_valid_values(self):
        self.assertFalse(expert('simple'))
        self.assertTrue(expert('expert'))

    def test_expert_expands_only_closed(self):
        a, b = Disclosure(False), Disclosure(True)
        apply_disclosures('expert', [a, b])
        self.assertEqual(a.calls, [True])
        self.assertEqual(b.calls, [])

    def test_simple_closes_without_redundant_changes(self):
        a, b = Disclosure(True), Disclosure(False)
        apply_disclosures('simple', [a, b])
        self.assertEqual(a.calls, [False])
        self.assertEqual(b.calls, [])

    def test_local_override_reset(self):
        a = Disclosure(True)
        apply_disclosures('simple', [a])
        a.setChecked(True)
        apply_disclosures('expert', [a])
        apply_disclosures('simple', [a])
        self.assertFalse(a.checked)


if __name__ == '__main__':
    unittest.main()

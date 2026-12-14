import unittest
from ui_theme import color, columns, compact, normalize, resolve, stylesheet


class ThemeTests(unittest.TestCase):
    def test_unknown_setting_keeps_existing_dark(self):
        for value in (None, True, [], 'LIGHT'):
            self.assertEqual(normalize(value), 'dark')

    def test_system_respects_qt_background(self):
        self.assertEqual(resolve('system', (239, 240, 241)), 'light')
        self.assertEqual(resolve('system', (35, 38, 41)), 'dark')
        self.assertEqual(resolve('dark', (255, 255, 255)), 'dark')
        self.assertEqual(resolve('light', (0, 0, 0)), 'light')

    def test_system_invalid(self):
        self.assertEqual(resolve('system', (255, -1, 0)), 'dark')
        self.assertEqual(resolve('system', (1, 2)), 'dark')

    def test_light_stylesheet_is_single_pass(self):
        self.assertEqual(stylesheet('background:#1a2333;color:#ffffff;', 'light'),
                         'background:#ffffff;color:#172536;')
        self.assertEqual(stylesheet('color:white', 'light'), 'color:#172536')
        self.assertEqual(color('#63D6AC', 'light'), '#176344')

    def test_dark_stylesheet_unchanged(self):
        self.assertEqual(stylesheet('color:#ffffff', 'dark'), 'color:#ffffff')
        self.assertEqual(color('#e58f9b', 'dark'), '#e58f9b')

    def test_hysteresis(self):
        self.assertTrue(compact(999))
        self.assertFalse(compact(1000))
        self.assertTrue(compact(1030, True))
        self.assertFalse(compact(1060, True))
        self.assertEqual(columns(900), 2)
        self.assertEqual(columns(1200, 2), 4)


if __name__ == '__main__':
    unittest.main()

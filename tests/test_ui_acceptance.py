import tempfile
import unittest
from pathlib import Path

from ui_acceptance import contract_errors, window_methods


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.source = 'class Window:\n    def show(self):\n        self.tab_main = object()\n'
        (self.root / 'gui.py').write_text(self.source, encoding='utf-8')
        (self.root / 'ui_example.py').touch()
        for name in ('install.sh', 'release_preflight.py'):
            (self.root / name).write_text('ui_example.py', encoding='utf-8')
        self.routes = [('main', 'tab_main', 'Main')]
        self.groups = [('Group', [('Show', 'show')])]

    def errors(self):
        return contract_errors(self.root, self.routes, self.groups, window_methods(self.source))

    def test_valid_contract(self):
        self.assertEqual(self.errors(), [])

    def test_missing_action(self):
        self.groups = [('Group', [('Show', 'not_present')])]
        self.assertIn('Missing agent action: not_present', self.errors())

    def test_missing_route(self):
        self.routes = [('main', 'tab_other', 'Main')]
        self.assertIn('Missing route widget: tab_other', self.errors())

    def test_duplicate_route(self):
        self.routes.append(self.routes[0])
        self.assertIn('Duplicate route', self.errors())

    def test_missing_installer_entry(self):
        (self.root / 'install.sh').write_text('', encoding='utf-8')
        self.assertIn('Missing installation/preflight entry: ui_example.py', self.errors())

    def test_only_window_methods(self):
        source = 'class Other:\n    def other(self): pass\nclass Window:\n    def show(self): pass\n'
        self.assertEqual(window_methods(source), {'show'})


if __name__ == '__main__':
    unittest.main()

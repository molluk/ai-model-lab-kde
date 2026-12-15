"""Isolated tests: no local catalogue, services or real user state is touched."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import state_migration as migration
import state_paths


class StateMigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.installed = root / 'installed'
        self.checkout = root / 'checkout'
        self.target = root / 'state'
        for folder in (self.installed, self.checkout):
            folder.mkdir()
            (folder / 'data' / 'reports').mkdir(parents=True)
        self.original = {'models': [
            {'id': 'ultra-128k', 'context': 131072, 'port': 8099, 'favorite': True},
            {'id': 'bonsai', 'context': 65536, 'port': 8092, 'favorite': True}]}
        self.preview = {'models': [{'id': 'other', 'context': 32768, 'port': 8099}]}
        for folder, config in ((self.installed, self.original), (self.checkout, self.preview)):
            (folder / 'models.json').write_text(json.dumps(config))
            (folder / 'settings.json').write_text('{}')
            (folder / 'services.json').write_text('{"services":[]}')
            (folder / 'data' / 'reports' / 'summary.json').write_text(json.dumps(config))

    def test_installed_profiles_win_and_checkout_archived(self):
        result = migration.migrate(self.installed, self.checkout, self.target)
        self.assertEqual(result['profiles'], 2)
        self.assertEqual(result['favorites'], 2)
        self.assertEqual(json.loads((self.target / 'models.json').read_text()), self.original)
        self.assertEqual((self.installed / 'models.json').read_bytes(),
                         (self.target / 'models.json').read_bytes())
        self.assertEqual(json.loads((self.target / 'data/reports/summary.json').read_text()), self.original)
        archived = list((self.target / 'data/migration-snapshots').glob('*/checkout/models.json'))
        self.assertEqual(len(archived), 1)
        self.assertEqual(json.loads(archived[0].read_text()), self.preview)

    def test_reinstall_preserves_new_state(self):
        migration.migrate(self.installed, self.checkout, self.target)
        modified = {'models': [{'id': 'new', 'favorite': True}]}
        (self.target / 'models.json').write_text(json.dumps(modified))
        result = migration.migrate(self.installed, self.checkout, self.target)
        self.assertEqual(result['status'], 'already_initialized')
        self.assertEqual(json.loads((self.target / 'models.json').read_text()), modified)

    def test_refuses_conflicting_unmarked_state(self):
        self.target.mkdir()
        original = self.target / 'models.json'
        original.write_text('{}')
        with self.assertRaises(RuntimeError):
            migration.migrate(self.installed, self.checkout, self.target)
        self.assertEqual(original.read_text(), '{}')
        self.assertFalse((self.target / state_paths.MARKER).exists())

    def test_refuses_active_runtime(self):
        with patch.object(migration, 'active_records', return_value=[self.installed / 'data/instances/a.json']):
            with self.assertRaises(RuntimeError):
                migration.migrate(self.installed, self.checkout, self.target)
        self.assertFalse((self.target / 'models.json').exists())

    def test_invalid_catalogue_does_not_commit(self):
        (self.installed / 'models.json').write_text('broken')
        with self.assertRaises(ValueError):
            migration.migrate(self.installed, self.checkout, self.target)
        self.assertFalse((self.target / state_paths.MARKER).exists())
        self.assertFalse((self.target / 'models.json').exists())


if __name__ == '__main__':
    unittest.main()

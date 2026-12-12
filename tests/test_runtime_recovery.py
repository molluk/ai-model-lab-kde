"""Recovery inventory contracts, no Qt or CUDA."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import core
import multi
import custom_services
import runtime_recovery


class RecoveryInventoryTests(unittest.TestCase):
    def test_inventory_reports_orphan_intent_without_mutation(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'prepare'), mock.patch.object(core, 'DATA', Path(td)), mock.patch.object(multi, 'INSTANCES', Path(td) / 'instances'), mock.patch.object(custom_services, 'STATE_DIR', Path(td) / 'custom'):
            multi.INSTANCES.mkdir()
            path = multi.meta_path('removed')
            core.begin_local_launch(path, port=8091)
            original = core.launch_journal(path).read_bytes()
            rows = runtime_recovery.inventory()
            self.assertEqual(rows, [{'kind': 'model', 'id': 'removed', 'state': 'launch_unconfirmed'}])
            self.assertEqual(core.launch_journal(path).read_bytes(), original)
            self.assertFalse(path.exists())

    def test_corrupt_record_reported_without_exposing_content(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'DATA', Path(td)), mock.patch.object(multi, 'INSTANCES', Path(td) / 'instances'), mock.patch.object(custom_services, 'STATE_DIR', Path(td) / 'custom'):
            path = core.pid_file('office')
            path.write_text('{ secret data')
            rows = runtime_recovery.inventory()
            self.assertEqual(rows[0]['state'], 'record_error')
            self.assertNotIn('secret', str(rows))
            self.assertEqual(len(runtime_recovery.unresolved(rows)), 1)

    def test_ui_and_installer_contract(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / 'gui.py').read_text(encoding='utf-8')
        self.assertIn('self.open_runtime_recovery', source)
        self.assertIn('runtime_recovery.inventory()', source)
        self.assertIn('runtime_recovery.py', (root / 'install.sh').read_text(encoding='utf-8'))
        self.assertIn('runtime_recovery.py', (root / 'release_preflight.py').read_text(encoding='utf-8'))

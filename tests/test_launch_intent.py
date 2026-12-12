"""Local launch intent regression tests."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import core
import multi


class LaunchIntentTests(unittest.TestCase):
    def test_intent_blocks_duplicate_until_commit(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'prepare'):
            path = Path(td) / 'model.json'
            with mock.patch.object(core, 'boot_id', return_value='boot-a'):
                token = core.begin_local_launch(path, port=8091)
                self.assertEqual(core.pending_launch(path)['port'], 8091)
                with self.assertRaises(RuntimeError):
                    core.begin_local_launch(path)
                core.atomic_json(path, {'launch_id': token, 'pid': 123, 'ticks': 42})
                self.assertIsNone(core.pending_launch(path))
                self.assertTrue(core.launch_journal(path).exists())

    def test_only_confirmed_reboot_releases_uncommitted_intent(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'prepare'):
            path = Path(td) / 'service.json'
            with mock.patch.object(core, 'boot_id', return_value='boot-a'):
                core.begin_local_launch(path)
            with mock.patch.object(core, 'boot_id', return_value=None):
                self.assertIsNotNone(core.pending_launch(path))
            with mock.patch.object(core, 'boot_id', return_value='boot-b'):
                self.assertIsNone(core.pending_launch(path))

    def test_model_journal_reserves_port_across_aliases(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'prepare'), mock.patch.object(multi, 'INSTANCES', Path(td)):
            core.begin_local_launch(multi.meta_path('old'), port=8091)
            with self.assertRaises(RuntimeError):
                multi.check_local_journals('new', 8091)
            multi.check_local_journals('new', 8092)

    def test_corrupt_intent_is_not_silently_replaced(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'prepare'):
            path = Path(td) / 'model.json'
            core.launch_journal(path).write_text('{broken')
            with self.assertRaises(ValueError):
                core.begin_local_launch(path)
            self.assertEqual(core.launch_journal(path).read_text(), '{broken')

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import client_launcher
from ui_monitor import benchmark_profile_rows, collect_benchmark_profiles


class BenchmarkProfilesTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.models = self.root / 'models.json'
        module = SimpleNamespace(MODELS=self.models, ROOT=self.root)
        modules = patch.dict(sys.modules, {'core': module})
        modules.start()
        self.addCleanup(modules.stop)

    def test_display_signature_changes_only_for_visible_fields(self):
        profile = {'id': 'm', 'context': 32768, 'gpu': '0', 'port': 8090}
        rows = benchmark_profile_rows([profile])
        self.assertEqual(rows, (('m', 'm · m · 32K · GPU 0 · :8090'),))
        self.assertEqual(rows, benchmark_profile_rows([dict(profile, favorite=True)]))
        self.assertNotEqual(rows, benchmark_profile_rows([dict(profile, port=8091)]))

    def test_invalid_context_does_not_break_list(self):
        rows = benchmark_profile_rows([None, {}, {'id': 'm', 'context': 'bad'}])
        self.assertEqual(rows, (('m', 'm · m · — · GPU авто · :8080'),))

    def test_missing_config_uses_example_and_empty_is_valid(self):
        (self.root / 'models.example.json').write_text(json.dumps({'models': [{'id': 'example'}]}))
        self.assertEqual(collect_benchmark_profiles()[0][0], 'example')
        self.models.write_text('{"models": []}')
        self.assertEqual(collect_benchmark_profiles(), ())

    def test_invalid_config_is_error_not_empty_list(self):
        for content in ('{broken', '{}', '{"models": null}'):
            with self.subTest(content=content):
                self.models.write_text(content)
                with self.assertRaises(ValueError):
                    collect_benchmark_profiles()


class TerminalLaunchTests(unittest.TestCase):
    def setUp(self):
        for name, value in (
                ('find_executable', Mock(return_value='/bin/pi')),
                ('effective_instance', Mock(return_value={'port': 8090})),
                ('workspace_dir', Mock(return_value=Path('/workspace'))),
                ('multi', SimpleNamespace(validate_alias=Mock())),
                ('core', SimpleNamespace(ROOT=Path('/app'))),
                ('shutil', SimpleNamespace(which=Mock(return_value='/bin/konsole'))),
                ('subprocess', SimpleNamespace(Popen=Mock(), DEVNULL=-3))):
            patcher = patch.object(client_launcher, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_launch_has_fresh_preflight_and_fixed_argv(self):
        result = client_launcher.open_in_terminal('pi', 'm')
        self.assertEqual(result, dict(status='opened', client='pi', alias='m', port=8090,
                                      workspace='/workspace'))
        client_launcher.effective_instance.assert_called_once_with('m')
        client_launcher.find_executable.assert_called_once_with('pi')
        client_launcher.subprocess.Popen.assert_called_once_with(
            ['/bin/konsole', '--noclose', '-e', sys.executable, '-u', '/app/client_launcher.py',
             '--client', 'pi', '--model', 'm'], stdin=-3, stdout=-3, stderr=-3, start_new_session=True)

    def test_missing_client_never_spawns_terminal(self):
        client_launcher.find_executable.side_effect = FileNotFoundError('pi')
        self.assertEqual(client_launcher.open_in_terminal('pi', 'm')['status'], 'missing')
        client_launcher.effective_instance.assert_not_called()
        client_launcher.subprocess.Popen.assert_not_called()

    def test_failed_runtime_and_missing_terminal_never_spawn(self):
        client_launcher.effective_instance.side_effect = RuntimeError('wrong model')
        with self.assertRaises(RuntimeError):
            client_launcher.open_in_terminal('pi', 'm')
        client_launcher.effective_instance.side_effect = None
        client_launcher.shutil.which.return_value = None
        with self.assertRaises(FileNotFoundError):
            client_launcher.open_in_terminal('pi', 'm')
        client_launcher.subprocess.Popen.assert_not_called()

    def test_unknown_client_is_rejected(self):
        with self.assertRaises(ValueError):
            client_launcher.open_in_terminal('other', 'm')
        client_launcher.subprocess.Popen.assert_not_called()


if __name__ == '__main__':
    unittest.main()

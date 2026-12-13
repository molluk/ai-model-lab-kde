"""Headless isolation probe contracts; never starts a real systemd scope in unittest."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import runtime_isolation as iso


class IsolationTests(unittest.TestCase):
    unit = 'ai-model-lab-probe-' + 'a' * 32 + '.scope'

    def test_unified_path_strict(self):
        self.assertEqual(iso.unified_path('0::/user.slice/test.scope\n'), '/user.slice/test.scope')
        for bad in ('1:cpu:/a', '0::/a/../b', '0::relative', '0::/a\n0::/b'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                iso.unified_path(bad)

    def test_scope_identity_and_populated(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            group = root / 'user.slice' / self.unit
            group.mkdir(parents=True)
            raw = '/user.slice/' + self.unit
            self.assertEqual(iso.scope_path(raw, self.unit, root), group)
            for value in ('0', '1'):
                (group / 'cgroup.events').write_text('populated ' + value + '\nfrozen 0\n')
                self.assertEqual(iso.populated(group), value == '1')
            (group / 'cgroup.events').write_text('frozen 0\n')
            with self.assertRaises(ValueError):
                iso.populated(group)
            with self.assertRaises(ValueError):
                iso.scope_path('/user.slice', self.unit, root)

    def test_probe_requires_confirmation_and_availability(self):
        with mock.patch.object(iso.subprocess, 'run') as run, mock.patch.object(iso, 'capability', return_value={'ready_for_probe': False}):
            with self.assertRaises(ValueError):
                iso.smoke_probe()
            self.assertEqual(iso.smoke_probe(confirmed=True)['scope_probe'], 'unavailable')
            run.assert_not_called()

    def test_probe_accepts_only_confirmed_child_result(self):
        import json
        import subprocess
        data = {key: True for key in iso.PROBE_FIELDS}
        with mock.patch.object(iso, 'capability', return_value={'ready_for_probe': True}), mock.patch.object(iso.subprocess, 'run') as run:
            run.return_value = subprocess.CompletedProcess([], 0, json.dumps(data), '')
            self.assertEqual(iso.smoke_probe(confirmed=True)['scope_probe'], 'passed')
            args = run.call_args.args[0]
            self.assertEqual(args[:4], ['systemd-run', '--user', '--scope', '--quiet'])
            self.assertIn('--', args)
            run.return_value = subprocess.CompletedProcess([], 0, json.dumps({**data, 'same_cgroup': False}), '')
            self.assertEqual(iso.smoke_probe(confirmed=True)['scope_probe'], 'failed')
            for key in ('launcher_exited', 'descendant_alive', 'scope_identity_verified'):
                for bad in ({k: v for k, v in data.items() if k != key}, {**data, key: False}):
                    run.return_value = subprocess.CompletedProcess([], 0, json.dumps(bad), '')
                    self.assertEqual(iso.smoke_probe(confirmed=True)['scope_probe'], 'failed')
            run.side_effect = subprocess.TimeoutExpired('systemd-run', 15)
            report = iso.smoke_probe(confirmed=True)
            self.assertEqual(report['scope_probe'], 'unconfirmed')
            self.assertRegex(report['unit'], iso.SCOPE_RE)

    @unittest.skipUnless(Path('/proc/self/cgroup').is_file() and hasattr(iso.os, 'getsid'),
                         'Linux procfs required')
    def test_detached_child_survives_reaped_launcher(self):
        try:
            own = iso.unified_path(Path('/proc/self/cgroup').read_text())
        except ValueError:
            self.skipTest('unified cgroup required')
        report = iso._detached_child_snapshot()
        self.assertEqual(report['cgroup'], own)
        self.assertTrue(report['different_session'])
        self.assertTrue(report['launcher_exited'])
        self.assertTrue(report['descendant_alive'])

    def test_runtime_scope_plan_is_explicit_and_pure(self):
        token = 'b' * 32
        argv = ['/usr/bin/llama-server', '--model', '/tmp/a b.gguf']
        with mock.patch.object(iso.subprocess, 'run') as run:
            with self.assertRaises(ValueError):
                iso.runtime_scope_plan(token, argv)
            plan = iso.runtime_scope_plan(token, argv, opted_in=True)
            self.assertEqual(plan['unit'], 'ai-model-lab-runtime-' + token + '.scope')
            self.assertEqual(plan['argv'][-3:], argv)
            self.assertEqual(plan['argv'][5], '--')
            for bad in ('../bad', 'B' * 32, '', None):
                with self.assertRaises(ValueError):
                    iso.runtime_scope_plan(bad, argv, opted_in=True)
            for bad in ([], '--bad', ['--bad'], [''], ['a', None], ['a', '\x00']):
                with self.assertRaises(ValueError):
                    iso.runtime_scope_plan(token, bad, opted_in=True)
            run.assert_not_called()

    def test_scope_identity_fail_closed(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            group = root / self.unit
            group.mkdir()
            events = group / 'cgroup.events'
            events.write_text('populated 1\n')
            identity = iso.capture_scope_identity(self.unit, '/' + self.unit, root)
            self.assertEqual(iso.scope_state(identity, root), 'populated')
            events.write_text('populated 0\n')
            self.assertEqual(iso.scope_state(identity, root), 'empty')
            self.assertEqual(iso.scope_state({**identity, 'inode': identity['inode'] + 1}, root), 'unconfirmed')
            self.assertEqual(iso.scope_state({**identity, 'uid': identity['uid'] + 1}, root), 'unconfirmed')
            self.assertEqual(iso.scope_state({**identity, 'boot_id': 'bad'}, root), 'unconfirmed')
            with mock.patch.object(iso, '_boot_id', return_value='00000000-0000-0000-0000-000000000000'):
                self.assertEqual(iso.scope_state(identity, root), 'previous_boot')
            events.unlink()
            self.assertEqual(iso.scope_state(identity, root), 'unconfirmed')
            group.rmdir()
            self.assertEqual(iso.scope_state(identity, root), 'unconfirmed')

    def test_install_and_gui_contract(self):
        root = Path(__file__).resolve().parents[1]
        for name in ('install.sh', 'release_preflight.py'):
            self.assertIn('runtime_isolation.py', (root / name).read_text())
        self.assertIn('self.open_runtime_isolation', (root / 'gui.py').read_text())

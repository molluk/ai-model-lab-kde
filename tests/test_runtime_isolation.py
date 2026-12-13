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
            self.assertEqual(plan['argv'][9], '--')
            self.assertIn('--property=SendSIGKILL=no', plan['argv'])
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

    def test_scope_invocation_requires_matching_active_unit(self):
        import subprocess
        identity = {'unit': self.unit, 'cgroup': '/user.slice/' + self.unit}
        invocation = 'b' * 32
        response = {'Id': self.unit, 'LoadState': 'loaded', 'ActiveState': 'active',
                    'ControlGroup': identity['cgroup'], 'InvocationID': invocation}

        def result(values):
            return subprocess.CompletedProcess([], 0, ''.join(
                key + '=' + value + '\n' for key, value in values.items()), '')

        with mock.patch.object(iso, 'scope_state', return_value='populated') as state, mock.patch.object(iso.subprocess, 'run') as run:
            run.return_value = result(response)
            self.assertEqual(iso.scope_invocation(identity), invocation)
            self.assertEqual(run.call_args.args[0][-2:], ['--', self.unit])
            for key, bad in (('Id', 'other.scope'), ('LoadState', 'not-found'),
                             ('ActiveState', 'inactive'), ('ControlGroup', '/other'),
                             ('InvocationID', '0' * 32), ('InvocationID', 'bad')):
                run.return_value = result({**response, key: bad})
                self.assertIsNone(iso.scope_invocation(identity))
            run.return_value = result(response)
            run.return_value.stdout += 'Id=duplicate\n'
            self.assertIsNone(iso.scope_invocation(identity))
            run.return_value = result(response)
            state.side_effect = ['populated', 'unconfirmed']
            self.assertIsNone(iso.scope_invocation(identity))
            state.side_effect = None
            run.side_effect = subprocess.TimeoutExpired('systemctl', 5)
            self.assertIsNone(iso.scope_invocation(identity))
            run.reset_mock()
            state.return_value = 'unconfirmed'
            self.assertIsNone(iso.scope_invocation(identity))
            run.assert_not_called()

    def test_finished_scope_requires_empty_cgroup_and_inactive_manager(self):
        import subprocess
        unit = iso.runtime_scope_unit('a' * 32)
        invocation = 'b' * 32
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / 'cgroup.controllers').touch()
            group = root / unit
            group.mkdir()
            events = group / 'cgroup.events'
            events.write_text('populated 0\n')
            identity = iso.capture_scope_identity(unit, '/' + unit, root)
            values = {'Id': unit, 'LoadState': 'loaded', 'ActiveState': 'inactive',
                      'SubState': 'dead', 'ControlGroup': '/' + unit,
                      'InvocationID': invocation, 'Job': '0'}
            def response(fields, code=0):
                return subprocess.CompletedProcess([], code, ''.join(
                    key + '=' + value + '\n' for key, value in fields.items()), '')
            with mock.patch.object(iso.subprocess, 'run') as run:
                run.return_value = response(values)
                self.assertTrue(iso.scope_finished(identity, invocation, root))
                for key, bad in (('ActiveState', 'active'), ('SubState', 'running'),
                                 ('Job', '42'), ('InvocationID', 'c' * 32),
                                 ('ControlGroup', '/other')):
                    run.return_value = response({**values, key: bad})
                    self.assertFalse(iso.scope_finished(identity, invocation, root))
                run.return_value = response(values, code=1)
                self.assertFalse(iso.scope_finished(identity, invocation, root))
                run.return_value = response(values)
                events.write_text('populated 1\n')
                self.assertFalse(iso.scope_finished(identity, invocation, root))
                events.unlink()
                group.rmdir()
                run.return_value = response({**values, 'LoadState': 'not-found',
                                             'ControlGroup': '', 'InvocationID': ''})
                self.assertTrue(iso.scope_finished(identity, invocation, root))
                group.symlink_to(root)
                self.assertFalse(iso.scope_finished(identity, invocation, root))
                group.unlink()
                run.side_effect = subprocess.TimeoutExpired('systemctl', 5)
                self.assertFalse(iso.scope_finished(identity, invocation, root))

    def test_scope_stop_requires_exact_transient_graceful_policy(self):
        import subprocess
        unit = iso.runtime_scope_unit('a' * 32)
        invocation = 'b' * 32
        identity = {'unit': unit, 'cgroup': '/' + unit}
        fields = {'Id': unit, 'LoadState': 'loaded', 'ActiveState': 'active',
                  'ControlGroup': '/' + unit, 'InvocationID': invocation,
                  'Transient': 'yes', 'KillMode': 'control-group', 'KillSignal': '15',
                  'SendSIGKILL': 'no', 'SendSIGHUP': 'no', 'Job': '',
                  'RequiredBy': '', 'RequisiteOf': '', 'BoundBy': '', 'ConsistsOf': '',
                  'PropagatesStopTo': ''}
        def response(data):
            return subprocess.CompletedProcess([], 0, ''.join(
                key + '=' + value + '\n' for key, value in data.items()), '')
        with mock.patch.object(iso, 'scope_state', return_value='populated'), mock.patch.object(iso.subprocess, 'run') as run:
            run.return_value = response(fields)
            self.assertTrue(iso.scope_stop_ready(identity, invocation))
            for key, value in (('InvocationID', 'c' * 32), ('Transient', 'no'),
                               ('KillMode', 'process'), ('SendSIGKILL', 'yes'),
                               ('KillSignal', '9'), ('Job', '123'), ('BoundBy', 'other.service')):
                run.return_value = response({**fields, key: value})
                self.assertFalse(iso.scope_stop_ready(identity, invocation))
            run.reset_mock()
            with self.assertRaises(ValueError):
                iso.request_scope_stop(identity, invocation)
            run.assert_not_called()
            run.return_value = response(fields)
            self.assertEqual(iso.request_scope_stop(identity, invocation, confirmed=True), 'requested')
            self.assertEqual(run.call_args.args[0][-3:], ['stop', '--', unit])
            self.assertIn('--no-block', run.call_args.args[0])
            with mock.patch.object(iso, 'scope_stop_ready', return_value=True):
                run.side_effect = subprocess.TimeoutExpired('systemctl', 8)
                self.assertEqual(iso.request_scope_stop(identity, invocation, confirmed=True), 'unconfirmed')

    def test_install_and_gui_contract(self):
        root = Path(__file__).resolve().parents[1]
        for name in ('install.sh', 'release_preflight.py'):
            self.assertIn('runtime_isolation.py', (root / name).read_text())
        self.assertIn('self.open_runtime_isolation', (root / 'gui.py').read_text())

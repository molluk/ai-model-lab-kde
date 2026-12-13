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

    def test_missing_checkpoint_cannot_be_resolved(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'prepare'), mock.patch.object(multi, 'INSTANCES', Path(td)):
            path = multi.meta_path('old')
            core.begin_local_launch(path, port=8091)
            with self.assertRaisesRegex(RuntimeError, 'No checkpointed'):
                runtime_recovery.resolution_plan('model', 'old')
            self.assertIsNotNone(core.pending_launch(path))

    def test_restore_verified_live_child_with_explicit_plan(self):
        import os
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'prepare'), mock.patch.object(custom_services, 'STATE_DIR', Path(td)):
            path = custom_services.meta_path('test')
            token = core.begin_local_launch(path)
            argv = [sys.executable, '-c', 'import time; time.sleep(30)']
            proc = subprocess.Popen(argv, start_new_session=True)
            try:
                candidate = {'pid': proc.pid, 'ticks': core.start_ticks(proc.pid),
                             'exe': str(Path(f'/proc/{proc.pid}/exe').resolve()),
                             'argv': argv, 'launch_id': token, 'state': 'starting'}
                core.checkpoint_local_launch(path, token, candidate)
                plan = runtime_recovery.resolution_plan('custom', 'test')
                self.assertEqual(plan['action'], 'restore_record')
                with self.assertRaises(ValueError):
                    runtime_recovery.resolve('custom', 'test', plan['revision'], plan['action'])
                with self.assertRaises(RuntimeError):
                    runtime_recovery.resolve('custom', 'test', 'stale', plan['action'], confirmed=True)
                self.assertFalse(path.exists())
                runtime_recovery.resolve('custom', 'test', plan['revision'], plan['action'], confirmed=True)
                self.assertTrue(custom_services.owned(core.runtime_record(path)))
                self.assertIsNone(core.pending_launch(path))
                self.assertIsNone(proc.poll())
            finally:
                proc.terminate()
                proc.wait(timeout=5)

    def test_release_exited_checkpoint_requires_empty_session(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'prepare'), mock.patch.object(custom_services, 'STATE_DIR', Path(td)):
            path = custom_services.meta_path('test')
            token = core.begin_local_launch(path)
            argv = [sys.executable, '-c', 'import time; time.sleep(30)']
            proc = subprocess.Popen(argv, start_new_session=True)
            try:
                core.checkpoint_local_launch(path, token, {
                    'pid': proc.pid, 'ticks': core.start_ticks(proc.pid),
                    'exe': str(Path(f'/proc/{proc.pid}/exe').resolve()),
                    'argv': argv, 'launch_id': token, 'state': 'starting'})
            finally:
                proc.terminate()
                proc.wait(timeout=5)
            with mock.patch.object(runtime_recovery, 'session_members', return_value=[987]):
                with self.assertRaisesRegex(RuntimeError, 'remain'):
                    runtime_recovery.resolution_plan('custom', 'test')
            with mock.patch.object(runtime_recovery, 'session_members', return_value=[]):
                plan = runtime_recovery.resolution_plan('custom', 'test')
                self.assertEqual(plan['action'], 'release_reservation')
                runtime_recovery.resolve('custom', 'test', plan['revision'], plan['action'], confirmed=True)
            self.assertFalse(path.exists())
            self.assertIsNone(core.pending_launch(path))

    def test_changed_record_blocks_recovery(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'prepare'), mock.patch.object(custom_services, 'STATE_DIR', Path(td)):
            path = custom_services.meta_path('test')
            token = core.begin_local_launch(path)
            journal = core.launch_journal(path)
            intent = core.runtime_record(journal)
            intent['candidate'] = {'pid': 123, 'ticks': 42, 'exe': '/bin/test',
                                   'boot_id': core.boot_id(), 'launch_id': token}
            core.atomic_json(journal, intent)
            core.atomic_json(path, {'pid': 999, 'ticks': 99})
            with self.assertRaisesRegex(RuntimeError, 'record changed'):
                runtime_recovery.resolution_plan('custom', 'test')
            self.assertEqual(core.runtime_record(path)['pid'], 999)

    def test_session_remaining_blocks_duplicate_and_full_exit_inventory(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'prepare'), mock.patch.object(core, 'DATA', Path(td)), mock.patch.object(multi, 'INSTANCES', Path(td) / 'instances'), mock.patch.object(custom_services, 'STATE_DIR', Path(td) / 'custom'):
            path = core.pid_file('office')
            saved = {'service': 'office', 'pid': 123, 'ticks': 42,
                     'exe': '/bin/python', 'boot_id': core.boot_id(), 'session_id': 123}
            core.atomic_json(path, saved)
            with mock.patch.object(core, 'verified', return_value=None), mock.patch.object(core, 'session_members', return_value=[456]) as scan:
                rows = runtime_recovery.inventory()
                self.assertEqual(rows[0]['state'], 'session_remaining')
                self.assertEqual(rows[0]['remaining_pids'], [456])
                self.assertEqual(runtime_recovery.unresolved(rows), rows)
                with self.assertRaisesRegex(RuntimeError, 'live processes'):
                    core.begin_local_launch(path)
                with self.assertRaisesRegex(RuntimeError, 'live processes'):
                    core.stop('office')
                self.assertEqual(core.runtime_record(path), saved)
                scan.assert_called_with(123)

    def test_previous_boot_does_not_claim_current_session(self):
        with mock.patch.object(core, 'boot_id', return_value='new'), mock.patch.object(core, 'session_members') as scan:
            self.assertEqual(core.remaining_session({'boot_id': 'old', 'pid': 123}), [])
            scan.assert_not_called()

    def test_session_probe_failure_is_not_success(self):
        with mock.patch.object(core, 'boot_id', return_value='boot'), mock.patch.object(core, 'session_members', side_effect=PermissionError('proc')):
            with self.assertRaises(PermissionError):
                core.require_empty_session({'boot_id': 'boot', 'pid': 123})

    def test_model_reserves_port_until_workers_exit(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'prepare'), mock.patch.object(multi, 'INSTANCES', Path(td)), mock.patch.object(multi, 'owned', return_value=False), mock.patch.object(core, 'session_members', return_value=[456]):
            core.atomic_json(multi.meta_path('old'), {'pid': 123, 'boot_id': core.boot_id(), 'port': 8091})
            with self.assertRaisesRegex(RuntimeError, 'live processes'):
                multi.check_local_journals('new', 8091)
            multi.check_local_journals('new', 8092)

    def test_scope_intent_reserves_alias_and_port_without_spawning(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'prepare'), mock.patch.object(multi, 'INSTANCES', Path(td)), mock.patch.object(core, 'DATA', Path(td) / 'builtin'), mock.patch.object(custom_services, 'STATE_DIR', Path(td) / 'custom'):
            path = multi.meta_path('scope')
            with mock.patch.object(core.subprocess, 'Popen') as spawn:
                with self.assertRaises(ValueError):
                    core.begin_scope_launch(path, ['/bin/true'])
                self.assertFalse(core.launch_journal(path).exists())
                plan = core.begin_scope_launch(path, ['/bin/true', 'private-argument'], port=8091, opted_in=True)
                spawn.assert_not_called()
            intent = core.pending_launch(path)
            self.assertEqual(intent['scope_unit'], plan['unit'])
            self.assertNotIn('private-argument', str(intent))
            self.assertNotIn('argv', intent)
            with self.assertRaisesRegex(RuntimeError, 'неподтверждённый запуск'):
                multi.check_local_journals('other', 8091)
            multi.check_local_journals('other', 8092)
            with self.assertRaisesRegex(RuntimeError, 'separate recovery'):
                core.finish_local_launch(path, plan['launch_id'])
            with self.assertRaisesRegex(RuntimeError, 'separate checkpoint'):
                core.checkpoint_local_launch(path, plan['launch_id'], {})
            self.assertEqual(runtime_recovery.inventory(), [
                {'kind': 'model', 'id': 'scope', 'state': 'scope_pending', 'scope_state': 'unconfirmed',
                 'scope_phase': 'prepared', 'can_cancel_prepared': True}])
            self.assertTrue(runtime_recovery.unresolved(runtime_recovery.inventory()))
            cancel_plan = runtime_recovery.resolution_plan('model', 'scope')
            self.assertEqual(cancel_plan['action'], 'cancel_prepared_scope')
            core.mark_scope_dispatch(path, plan['launch_id'])
            with self.assertRaises(RuntimeError):
                runtime_recovery.resolve('model', 'scope', cancel_plan['revision'], cancel_plan['action'], confirmed=True)
            with self.assertRaisesRegex(RuntimeError, 'separate recovery'):
                runtime_recovery.resolution_plan('model', 'scope')
            # A matching legacy record must not hide the pending scope.
            core.atomic_json(path, {'launch_id': plan['launch_id'], 'pid': 123, 'ticks': 42})
            self.assertIsNotNone(core.pending_launch(path))
            with self.assertRaisesRegex(RuntimeError, 'separate recovery'):
                multi.stop('scope')

    def test_scope_checkpoint_is_diagnostic_only(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'prepare'), mock.patch.object(core, 'DATA', Path(td)), mock.patch.object(multi, 'INSTANCES', Path(td) / 'instances'), mock.patch.object(custom_services, 'STATE_DIR', Path(td) / 'custom'):
            path = core.pid_file('office')
            plan = core.begin_scope_launch(path, ['/bin/true'], opted_in=True)
            token = plan['launch_id']
            identity = {'unit': plan['unit'], 'boot_id': core.boot_id(), 'uid': 1000, 'device': 1, 'inode': 42, 'cgroup': '/' + plan['unit']}
            with mock.patch.object(core.runtime_isolation, 'capture_process_scope', return_value=identity) as capture, mock.patch.object(core.runtime_isolation, 'scope_invocation', return_value='a' * 32) as invocation:
                with self.assertRaises(RuntimeError):
                    core.checkpoint_scope_launch(path, token, 123)
                core.mark_scope_dispatch(path, token)
                with self.assertRaises(RuntimeError):
                    core.mark_scope_dispatch(path, token)
                invocation.return_value = None
                with self.assertRaisesRegex(RuntimeError, 'cannot be confirmed'):
                    core.checkpoint_scope_launch(path, token, 123)
                self.assertEqual(core.pending_launch(path)['scope_phase'], 'dispatching')
                invocation.return_value = 'a' * 32
                self.assertEqual(core.checkpoint_scope_launch(path, token, 123), identity)
                capture.assert_called_with(123, plan['unit'])
                invocation.return_value = 'b' * 32
                with self.assertRaisesRegex(RuntimeError, 'invocation changed'):
                    core.checkpoint_scope_launch(path, token, 123)
                invocation.return_value = 'a' * 32
                with self.assertRaises(RuntimeError):
                    core.checkpoint_scope_launch(path, '0' * 32, 123)
                capture.return_value = {**identity, 'inode': 43}
                with self.assertRaisesRegex(RuntimeError, 'different identity'):
                    core.checkpoint_scope_launch(path, token, 123)
            self.assertFalse(path.exists())
            with self.assertRaisesRegex(RuntimeError, 'separate recovery'):
                core.stop('office')
            self.assertEqual(core.pending_launch(path)['scope_identity'], identity)
            for state in ('populated', 'empty', 'unconfirmed'):
                with mock.patch.object(core.runtime_isolation, 'scope_state', return_value=state), mock.patch.object(core.runtime_isolation, 'scope_invocation', return_value='a' * 32):
                    rows = runtime_recovery.inventory()
                    self.assertEqual(rows[0]['scope_state'], state)
                    self.assertEqual(runtime_recovery.unresolved(rows), rows)
            with mock.patch.object(core.runtime_isolation, 'scope_state', return_value='populated'), mock.patch.object(core.runtime_isolation, 'scope_invocation', return_value='b' * 32):
                self.assertEqual(runtime_recovery.inventory()[0]['scope_state'], 'unconfirmed')
            with mock.patch.object(core, 'boot_id', return_value='other-boot'):
                self.assertIsNone(core.pending_launch(path))

    def test_cancel_undispatched_scope_requires_fresh_confirmation(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'prepare'), mock.patch.object(core, 'DATA', Path(td)):
            path = core.pid_file('office')
            plan = core.begin_scope_launch(path, ['/bin/true'], opted_in=True)
            cancel = runtime_recovery.resolution_plan('service', 'office')
            self.assertEqual(cancel['action'], 'cancel_prepared_scope')
            with self.assertRaises(ValueError):
                runtime_recovery.resolve('service', 'office', cancel['revision'], cancel['action'])
            with self.assertRaises(RuntimeError):
                runtime_recovery.resolve('service', 'office', 'stale', cancel['action'], confirmed=True)
            self.assertIsNotNone(core.pending_launch(path))
            runtime_recovery.resolve('service', 'office', cancel['revision'], cancel['action'], confirmed=True)
            self.assertFalse(core.launch_journal(path).exists())
            self.assertFalse(path.exists())
            with self.assertRaises(RuntimeError):
                core.mark_scope_dispatch(path, plan['launch_id'])

    def test_legacy_scope_journal_not_cancellable(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'prepare'), mock.patch.object(core, 'DATA', Path(td)):
            path = core.pid_file('office')
            core.begin_scope_launch(path, ['/bin/true'], opted_in=True)
            intent = core.pending_launch(path)
            del intent['scope_phase']
            core.atomic_json(core.launch_journal(path), intent)
            with self.assertRaisesRegex(RuntimeError, 'separate recovery'):
                runtime_recovery.resolution_plan('service', 'office')

    def test_scope_record_commit_recovers_after_unlink_failure(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'prepare'), mock.patch.object(core, 'DATA', Path(td)), mock.patch.object(multi, 'INSTANCES', Path(td) / 'instances'), mock.patch.object(custom_services, 'STATE_DIR', Path(td) / 'custom'):
            path = core.pid_file('office')
            plan = core.begin_scope_launch(path, ['/bin/true'], opted_in=True)
            token = plan['launch_id']
            core.mark_scope_dispatch(path, token)
            identity = {'unit': plan['unit'], 'boot_id': core.boot_id(), 'uid': 1000,
                        'device': 1, 'inode': 42, 'cgroup': '/' + plan['unit']}
            with mock.patch.object(core.runtime_isolation, 'capture_process_scope', return_value=identity), mock.patch.object(core.runtime_isolation, 'scope_invocation', return_value='a' * 32), mock.patch.object(core.runtime_isolation, 'scope_state', return_value='populated'):
                core.checkpoint_scope_launch(path, token, 123)
                action = runtime_recovery.resolution_plan('service', 'office')
                self.assertEqual(action['action'], 'record_scope')
                original_unlink = Path.unlink
                def interrupted(target, *args, **kwargs):
                    if target == core.launch_journal(path):
                        raise OSError('interrupted')
                    return original_unlink(target, *args, **kwargs)
                with mock.patch.object(Path, 'unlink', autospec=True, side_effect=interrupted):
                    with self.assertRaises(OSError):
                        runtime_recovery.resolve('service', 'office', action['revision'], action['action'], confirmed=True)
                saved = core.runtime_record(path)
                self.assertEqual(saved['scope_phase'], 'recorded')
                self.assertNotIn('pid', saved)
                self.assertIsNotNone(core.pending_launch(path))
                self.assertEqual(runtime_recovery.resolution_plan('service', 'office'), action)
                runtime_recovery.resolve('service', 'office', action['revision'], action['action'], confirmed=True)
                self.assertIsNone(core.pending_launch(path))
                self.assertEqual(core.runtime_record(path), saved)
                rows = runtime_recovery.inventory()
                self.assertEqual(rows[0]['state'], 'scope_recorded')
                self.assertEqual(runtime_recovery.unresolved(rows), rows)
                with self.assertRaisesRegex(RuntimeError, 'separate recovery'):
                    core.stop('office')
                with self.assertRaisesRegex(RuntimeError, 'separate recovery'):
                    core.begin_local_launch(path)
                with mock.patch.object(core.runtime_isolation, 'scope_invocation', return_value='b' * 32):
                    self.assertEqual(runtime_recovery.inventory()[0]['scope_state'], 'unconfirmed')
                with mock.patch.object(core, 'boot_id', return_value='other-boot'):
                    self.assertFalse(core.scope_record_reserved(saved))
                    self.assertEqual(runtime_recovery.inventory()[0]['state'], 'stopped')

    def test_scope_record_blocks_other_model_on_same_port(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'prepare'), mock.patch.object(multi, 'INSTANCES', Path(td)):
            path = multi.meta_path('old')
            core.atomic_json(path, {'scope_unit': 'test', 'boot_id': core.boot_id(), 'port': 8091})
            with self.assertRaisesRegex(RuntimeError, 'separate recovery'):
                multi.check_local_journals('new', 8091)
            multi.check_local_journals('new', 8092)
            with self.assertRaisesRegex(RuntimeError, 'separate recovery'):
                multi.stop('old')
            core.atomic_json(path, {'scope_unit': 'test', 'boot_id': core.boot_id(), 'port': None})
            with self.assertRaisesRegex(RuntimeError, 'separate recovery'):
                multi.check_local_journals('new', 8092)

    def test_release_finished_record_requires_fresh_proof(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'prepare'), mock.patch.object(core, 'DATA', Path(td)):
            path = core.pid_file('office')
            plan = core.begin_scope_launch(path, ['/bin/true'], port=8091, opted_in=True)
            core.mark_scope_dispatch(path, plan['launch_id'])
            identity = {'unit': plan['unit'], 'boot_id': core.boot_id()}
            with mock.patch.object(core.runtime_isolation, 'capture_process_scope', return_value=identity), mock.patch.object(core.runtime_isolation, 'scope_invocation', return_value='a' * 32):
                core.checkpoint_scope_launch(path, plan['launch_id'], 123)
            record = core.scope_runtime_record(core.pending_launch(path))
            core.atomic_json(path, record)
            core.launch_journal(path).unlink()
            with mock.patch.object(runtime_recovery.runtime_isolation, 'scope_finished', return_value=True) as finished, mock.patch.object(core, 'port_open', return_value=False) as port:
                action = runtime_recovery.resolution_plan('service', 'office')
                self.assertEqual(action['action'], 'release_finished_scope')
                with self.assertRaises(ValueError):
                    runtime_recovery.resolve('service', 'office', action['revision'], action['action'])
                port.return_value = True
                with self.assertRaises(RuntimeError):
                    runtime_recovery.resolve('service', 'office', action['revision'], action['action'], confirmed=True)
                port.return_value = False
                finished.return_value = False
                with self.assertRaises(RuntimeError):
                    runtime_recovery.resolve('service', 'office', action['revision'], action['action'], confirmed=True)
                self.assertEqual(core.runtime_record(path), record)
                finished.return_value = True
                runtime_recovery.resolve('service', 'office', action['revision'], action['action'], confirmed=True)
                self.assertFalse(path.exists())

    def test_release_finished_checkpoint_preserves_prior_record(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'prepare'), mock.patch.object(core, 'DATA', Path(td)):
            path = core.pid_file('office')
            prior = {'state': 'stopped'}
            core.atomic_json(path, prior)
            plan = core.begin_scope_launch(path, ['/bin/true'], opted_in=True)
            core.mark_scope_dispatch(path, plan['launch_id'])
            identity = {'unit': plan['unit'], 'boot_id': core.boot_id()}
            with mock.patch.object(core.runtime_isolation, 'capture_process_scope', return_value=identity), mock.patch.object(core.runtime_isolation, 'scope_invocation', return_value='a' * 32):
                core.checkpoint_scope_launch(path, plan['launch_id'], 123)
            with mock.patch.object(runtime_recovery.runtime_isolation, 'scope_finished', return_value=True):
                action = runtime_recovery.resolution_plan('service', 'office')
                self.assertEqual(action['action'], 'release_finished_scope')
                runtime_recovery.resolve('service', 'office', action['revision'], action['action'], confirmed=True)
            self.assertEqual(core.runtime_record(path), prior)
            self.assertIsNone(core.pending_launch(path))

    def test_scope_stop_intent_is_persisted_before_request_and_never_retried(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(core, 'prepare'), mock.patch.object(core, 'DATA', Path(td)):
            path = core.pid_file('office')
            plan = core.begin_scope_launch(path, ['/bin/true'], opted_in=True)
            core.mark_scope_dispatch(path, plan['launch_id'])
            identity = {'unit': plan['unit'], 'boot_id': core.boot_id()}
            with mock.patch.object(core.runtime_isolation, 'capture_process_scope', return_value=identity), mock.patch.object(core.runtime_isolation, 'scope_invocation', return_value='a' * 32):
                core.checkpoint_scope_launch(path, plan['launch_id'], 123)
            record = core.scope_runtime_record(core.pending_launch(path))
            core.atomic_json(path, record)
            core.launch_journal(path).unlink()
            def send(*args, **kwargs):
                self.assertEqual(core.runtime_record(path)['scope_stop']['state'], 'dispatching')
                return 'unconfirmed'
            with mock.patch.object(runtime_recovery.runtime_isolation, 'scope_finished', return_value=False) as finished, mock.patch.object(runtime_recovery.runtime_isolation, 'scope_stop_ready', return_value=True) as ready, mock.patch.object(runtime_recovery.runtime_isolation, 'request_scope_stop', side_effect=send) as request:
                action = runtime_recovery.resolution_plan('service', 'office')
                self.assertEqual(action['action'], 'stop_scope')
                with self.assertRaises(ValueError):
                    runtime_recovery.resolve('service', 'office', action['revision'], action['action'])
                ready.return_value = False
                with self.assertRaises(RuntimeError):
                    runtime_recovery.resolve('service', 'office', action['revision'], action['action'], confirmed=True)
                request.assert_not_called()
                ready.return_value = True
                result = runtime_recovery.resolve('service', 'office', action['revision'], action['action'], confirmed=True)
                self.assertEqual(result['stop_result'], 'unconfirmed')
                self.assertEqual(core.runtime_record(path)['scope_stop']['state'], 'unconfirmed')
                with self.assertRaises(RuntimeError):
                    runtime_recovery.resolution_plan('service', 'office')
                request.assert_called_once()
                finished.return_value = True
                release = runtime_recovery.resolution_plan('service', 'office')
                self.assertEqual(release['action'], 'release_finished_scope')
                runtime_recovery.resolve('service', 'office', release['revision'], release['action'], confirmed=True)
                self.assertFalse(path.exists())

    def test_ui_and_installer_contract(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / 'gui.py').read_text(encoding='utf-8')
        self.assertIn('self.open_runtime_recovery', source)
        self.assertIn('runtime_recovery.inventory()', source)
        self.assertIn('runtime_recovery.py', (root / 'install.sh').read_text(encoding='utf-8'))
        self.assertIn('runtime_recovery.py', (root / 'release_preflight.py').read_text(encoding='utf-8'))

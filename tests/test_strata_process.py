import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

import strata_process as sp


class StrataProcessTests(unittest.TestCase):
    def test_exact_native_launcher_observation(self):
        preset = 'lab-' + 'a' * 32
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            def fake(pid, args):
                directory = root / str(pid)
                directory.mkdir()
                (directory / 'cmdline').write_bytes(b'\0'.join(a.encode() for a in args) + b'\0')
            fake(11, ['python3.12', 'strata.py', 'launch', '--save-preset', preset])
            fake(12, ['strata', 'launch', '--save-preset', preset + 'extra'])
            fake(13, ['strata', 'runtime', 'status', '--profile', 'launch-' + preset])
            fake(14, ['strata', 'launch', '--save-preset', 'lab-' + 'b' * 32])
            self.assertEqual(sp.native_launcher_pids(preset, root), [11])
            self.assertIsNone(sp.native_launcher_pids('bad', root))
            self.assertIsNone(sp.native_launcher_pids(preset, root / 'missing'))

    def test_live_stdout_separate_from_stderr(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / 'run.log'
            result = []
            code = "import sys,time; print('notice',flush=True); print('stderr',file=sys.stderr,flush=True); time.sleep(1.5); print('{\"ok\":true}',flush=True)"
            worker = threading.Thread(target=lambda: result.append(sp.run_logged(
                [sys.executable, '-S', '-c', code], env=os.environ, timeout=5, log_path=log)))
            worker.start()
            try:
                end = time.monotonic() + 1.4
                while time.monotonic() < end:
                    if log.exists() and 'notice' in log.read_text():
                        break
                    time.sleep(.03)
                self.assertTrue(worker.is_alive())
                self.assertIn('notice', log.read_text())
            finally:
                worker.join(7)
            self.assertEqual(result[0].stdout, 'notice\n{"ok":true}\n')
            self.assertIn('stderr', log.read_text())
            self.assertIn('CLI exited: code=0', log.read_text())

    def test_inherited_stdout_does_not_wait_for_eof(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / 'run.log'
            code = "import subprocess,sys; subprocess.Popen([sys.executable,'-S','-c','import time; time.sleep(2)']); print('{\"ok\":true}',flush=True)"
            result = sp.run_logged([sys.executable, '-S', '-c', code], env=os.environ,
                                   timeout=1, log_path=log)
            self.assertEqual(result.returncode, 0)
            self.assertIn('{"ok":true}', result.stdout)

    def test_cancel_before_spawn(self):
        from unittest import mock
        event = threading.Event()
        event.set()
        with tempfile.TemporaryDirectory() as td, mock.patch.object(sp.subprocess, 'Popen') as spawn:
            with self.assertRaises(sp.LaunchCancelled):
                sp.run_logged(['unused'], env=os.environ, timeout=30,
                              log_path=Path(td) / 'run.log', cancel_event=event)
            spawn.assert_not_called()

    def test_cancel_live_cli_without_waiting_for_long_timeout(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / 'run.log'
            event = threading.Event()
            errors = []
            def worker():
                try:
                    sp.run_logged([sys.executable, '-S', '-c', "import time; print('started',flush=True); time.sleep(30)"],
                                  env=os.environ, timeout=60, log_path=log, cancel_event=event)
                except Exception as exc:
                    errors.append(exc)
            thread = threading.Thread(target=worker)
            thread.start()
            try:
                deadline = time.monotonic() + 4
                while time.monotonic() < deadline:
                    if log.exists() and 'started' in log.read_text():
                        break
                    time.sleep(.05)
                self.assertIn('started', log.read_text())
            finally:
                event.set()
                thread.join(8)
            self.assertFalse(thread.is_alive())
            self.assertEqual(len(errors), 1)
            self.assertIsInstance(errors[0], sp.LaunchCancelled)
            self.assertIn('Cancellation requested', log.read_text())

    def test_timeout_preserves_output_and_reports_unconfirmed(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / 'run.log'
            with self.assertRaises(subprocess.TimeoutExpired):
                sp.run_logged([sys.executable, '-S', '-c', "import time; print('before timeout',flush=True); time.sleep(10)"],
                              env=os.environ, timeout=.3, log_path=log)
            self.assertIn('before timeout', log.read_text())
            self.assertIn('runtime status is unconfirmed', log.read_text())


if __name__ == '__main__':
    unittest.main()

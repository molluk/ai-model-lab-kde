"""Fake /proc tests: no live STRATA process or GPU required."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import backend_manager as bm
import benchmark_v2 as bench


class EngineIdentityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.proc = self.base / 'proc'
        self.proc.mkdir()
        self.engine = self.base / 'engine' / '0.1.77-linux-x86_64-cuda-cuda13' / 'strata-q4-lite'
        self.engine.parent.mkdir(parents=True)
        self.engine.write_bytes(b'\x7fELF' + b'test executable')
        self.model = self.base / 'Ultra.strata'
        self.model.touch()
        self.profile = {'path': str(self.model), 'context': 131072}
        self.argv = [str(self.engine), '--serve', '--model', str(self.model), '--max-ctx', '131072']
        self.process(100, 1, 1000, '/usr/bin/python3', ['python3'])
        self.process(101, 100, 1001, self.engine, self.argv)

    def process(self, pid, parent, ticks, exe, argv):
        folder = self.proc / str(pid)
        folder.mkdir(exist_ok=True)
        (folder / 'stat').write_text(f'{pid} (process name) S {parent} ' + '0 ' * 17 + str(ticks))
        if (folder / 'exe').is_symlink():
            (folder / 'exe').unlink()
        (folder / 'exe').symlink_to(exe)
        (folder / 'cmdline').write_bytes(b'\0'.join(os.fsencode(x) for x in argv) + b'\0')

    def capture(self):
        return bm.strata_engine_evidence(self.profile, 100, proc=self.proc)

    def test_real_child_binary_not_control_wrapper(self):
        evidence = self.capture()
        self.assertEqual(evidence['pid'], 101)
        self.assertEqual(evidence['identity']['sha256'], hashlib.sha256(self.engine.read_bytes()).hexdigest())
        self.assertEqual(evidence['identity']['release'], self.engine.parent.name)

    def test_unrelated_same_model_process_not_selected(self):
        self.process(102, 1, 1002, self.engine, self.argv)
        self.assertEqual(self.capture()['pid'], 101)

    def test_ambiguous_descendants_fail_closed(self):
        self.process(102, 100, 1002, self.engine, self.argv)
        with self.assertRaisesRegex(ValueError, 'not uniquely'):
            self.capture()

    def test_wrong_context_is_not_evidence(self):
        self.profile['context'] = 65536
        with self.assertRaisesRegex(ValueError, 'not uniquely'):
            self.capture()

    def test_non_elf_is_not_evidence(self):
        self.engine.write_bytes(b'not ELF')
        with self.assertRaisesRegex(ValueError, 'not an ELF'):
            self.capture()

    def test_lease_change_rejects_snapshot(self):
        server = {'native_alias': 'bench', 'native_identity': {'lease': 'expected'}}
        state = {'state': 'running', 'pid': 100}
        with patch.object(bench.multi, 'inspect', return_value=state), \
             patch.object(bench.multi, 'stop_identity', side_effect=[{'lease': 'expected'}, {'lease': 'different'}]), \
             patch.object(bm, 'strata_engine_evidence', return_value=self.capture()):
            with self.assertRaisesRegex(ValueError, 'lease changed'):
                bench.native_engine_snapshot(self.profile, server)

    def test_changed_executable_not_verified_at_end(self):
        result = {'backend': {}}
        first = self.capture()
        self.engine.write_bytes(b'\x7fELF changed')
        second = self.capture()
        with patch.object(bench, 'native_engine_snapshot', side_effect=[first, second]):
            bench.update_native_engine_evidence(self.profile, {}, result)
            bench.update_native_engine_evidence(self.profile, {}, result, final=True)
        self.assertFalse(result['backend']['engine_verified'])
        self.assertNotIn('engine_identity', result['backend'])

    def test_same_executable_verified_at_end(self):
        result = {'backend': {}}
        with patch.object(bench, 'native_engine_snapshot', return_value=self.capture()):
            bench.update_native_engine_evidence(self.profile, {}, result)
            bench.update_native_engine_evidence(self.profile, {}, result, final=True)
        self.assertTrue(result['backend']['engine_verified'])


if __name__ == '__main__':
    unittest.main()

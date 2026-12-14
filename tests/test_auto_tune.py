import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import auto_tune as at


class FitTests(unittest.TestCase):
    def test_simple_fit(self):
        result = at.parse_fit('-c 8192 -ngl 35\n', 8192)
        self.assertEqual(result['changes'], dict(context=8192, ngl=35, parallel=1, batch=256, ubatch=128))

    def test_overrides_require_manual_review(self):
        result = at.parse_fit('-c 8192 -ngl 35 -ot "blk.1=CPU"\n', 8192)
        self.assertEqual(result['status'], 'manual_review')
        self.assertIsNone(result['changes'])

    def test_reject_bad_output(self):
        for output in ('', '-c 4096 -ngl 35', '-c 8192 -ngl 1000', 'log\n-c 8192 -ngl 35'):
            with self.subTest(output=output), self.assertRaises(ValueError):
                at.parse_fit(output, 8192)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.model = root / 'model.gguf'
        self.model.touch()
        self.tool = root / 'llama-fit-params'
        self.tool.touch()
        self.tool.chmod(0o755)
        self.profile = {'id': 'm', 'context': 32768}
        self.backend = {'id': 'upstream', 'kind': 'llama', 'server_bin': str(root / 'llama-server')}
        self.multi = SimpleNamespace(validate_alias=Mock(), profile_by_id=Mock(return_value=self.profile),
                                     gpu_inventory=Mock(return_value=[{'index': 0, 'uuid': 'GPU-test'}]), gpu_of=lambda p: '')
        self.bm = SimpleNamespace(resolve=Mock(return_value=self.backend), build_environment=Mock(return_value={'CUDA_VISIBLE_DEVICES': 'GPU-test'}))
        modules = patch.dict(sys.modules, {'core': SimpleNamespace(resolve_gguf=lambda p: self.model),
                                           'multi': self.multi, 'backend_manager': self.bm})
        modules.start()
        self.addCleanup(modules.stop)
        runner = patch.object(at.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout='-c 8192 -ngl 35\n', stderr=''))
        self.run_tool = runner.start()
        self.addCleanup(runner.stop)

    def test_recommend_preserves_profile_and_uses_selected_backend(self):
        before = self.profile.copy()
        result = at.recommend('m')
        self.assertEqual(self.profile, before)
        self.assertEqual(result['changes']['ngl'], 35)
        argv = self.run_tool.call_args.args[0]
        self.assertEqual(argv[0], str(self.tool))
        self.assertIn('--fit-target', argv)
        self.assertNotIn('-ngl', argv)
        self.assertEqual(self.run_tool.call_args.kwargs['timeout'], 120)

    def test_unsupported_profile_does_not_run(self):
        self.profile['extra_args'] = ['--spec-type', 'draft-mtp']
        with self.assertRaises(ValueError):
            at.recommend('m')
        self.run_tool.assert_not_called()

    def test_missing_tool_does_not_fallback_to_path(self):
        self.tool.unlink()
        with self.assertRaises(FileNotFoundError):
            at.recommend('m')
        self.run_tool.assert_not_called()

    def test_multigpu_ambiguous_is_rejected(self):
        self.multi.gpu_inventory.return_value.append({'index': 1, 'uuid': 'GPU-other'})
        with self.assertRaises(ValueError):
            at.recommend('m')
        self.run_tool.assert_not_called()

    def test_failed_fit_does_not_return_candidate(self):
        self.run_tool.return_value.returncode = 1
        with self.assertRaises(RuntimeError):
            at.recommend('m')


if __name__ == '__main__':
    unittest.main()

from __future__ import annotations

import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import agent_tools


class AgentToolsTests(unittest.TestCase):
    def test_executable_prefers_home_local_bin(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            binary = home / ".local" / "bin" / "dreamteam"
            binary.parent.mkdir(parents=True)
            binary.write_text("#!/bin/sh\nexit 0\n")
            binary.chmod(0o755)
            with mock.patch.object(agent_tools.core, "HOME", home), \
                 mock.patch("agent_tools.shutil.which", return_value=None):
                self.assertEqual(agent_tools.executable("dreamteam"), str(binary))

    def test_unknown_executable_is_rejected(self):
        with self.assertRaises(ValueError):
            agent_tools.executable("unknown")

    def test_missing_executable_is_not_installed(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(agent_tools.core, "HOME", Path(td)), \
                 mock.patch("agent_tools.shutil.which", return_value=None):
                self.assertFalse(agent_tools.installed("dreamteam"))

    def test_run_uses_argv_and_creates_private_log(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            logs = root / "logs"
            logs.mkdir()
            with mock.patch.object(agent_tools.core, "HOME", root), \
                 mock.patch.object(agent_tools.core, "LOGS", logs), \
                 mock.patch.object(agent_tools.core, "prepare") as prepare, \
                 mock.patch("agent_tools.subprocess.run", return_value=SimpleNamespace(returncode=0)) as run:
                message = agent_tools._run(["tool-name", "arg with spaces"], timeout=17)
            prepare.assert_called_once_with()
            args, kwargs = run.call_args
            self.assertEqual(args[0], ["tool-name", "arg with spaces"])
            self.assertEqual(kwargs["cwd"], root)
            self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
            self.assertEqual(kwargs["timeout"], 17)
            self.assertFalse(kwargs.get("shell", False))
            log_path = Path(message.removeprefix("Log: "))
            self.assertTrue(log_path.is_file())
            self.assertEqual(stat.S_IMODE(log_path.stat().st_mode), 0o600)

    def test_install_commands_are_explicit_and_tool_specific(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(agent_tools.core, "HOME", Path(td)), \
                 mock.patch("agent_tools.installed", return_value=False), \
                 mock.patch("agent_tools._run", return_value="ok") as run:
                self.assertEqual(agent_tools.install("dreamteam"), "ok")
                self.assertEqual(run.call_args.args[0], [
                    "uv", "tool", "install",
                    "git+https://github.com/VictorAboba/DreamTeam.git",
                ])
                agent_tools.install("skillspector")
                self.assertEqual(run.call_args.args[0], [
                    "uv", "tool", "install", "--python", "3.13",
                    "git+https://github.com/NVIDIA/skillspector.git",
                ])
                agent_tools.install("ocr")
                self.assertEqual(run.call_args.args[0], [
                    "npm", "install", "-g", "--prefix", str(Path(td) / ".local"),
                    "@alibaba-group/open-code-review@1.14.4",
                ])

    def test_ocr_environment_isolated_and_uses_local_endpoint(self):
        with tempfile.TemporaryDirectory() as td:
            data = Path(td) / "data"
            info = {"alias": "blend-q4", "url": "http://127.0.0.1:8091/v1"}
            with mock.patch.object(agent_tools.core, "DATA", data), \
                 mock.patch.object(agent_tools.core, "atomic_json") as save, \
                 mock.patch.dict(os.environ, {
                     "OPENAI_API_KEY": "must-not-leak",
                     "ANTHROPIC_API_KEY": "must-not-leak",
                     "OCR_LLM_TOKEN": "old-token",
                     "HTTP_PROXY": "http://proxy.invalid",
                     "PATH": "/usr/bin",
                 }, clear=True):
                env = agent_tools._ocr_env(info)
            self.assertEqual(env["HOME"], str(data / "ocr_home"))
            self.assertEqual(env["OCR_LLM_URL"], info["url"])
            self.assertEqual(env["OCR_LLM_MODEL"], "blend-q4")
            self.assertEqual(env["OCR_LLM_TOKEN"], "local")
            self.assertEqual(env["NO_PROXY"], "127.0.0.1,localhost,::1")
            self.assertEqual(env["PATH"], "/usr/bin")
            self.assertNotIn("OPENAI_API_KEY", env)
            self.assertNotIn("ANTHROPIC_API_KEY", env)
            self.assertNotIn("HTTP_PROXY", env)
            config_path, config = save.call_args.args
            self.assertEqual(config_path, data / "ocr_home" / ".opencodereview" / "config.json")
            self.assertEqual(config["model"], "blend-q4")
            self.assertEqual(config["custom_providers"]["ai-model-lab-local"]["url"], info["url"])

    def test_scan_uses_static_no_llm_mode(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "skill"
            target.mkdir()
            logs = Path(td) / "logs"
            logs.mkdir()
            with mock.patch.object(agent_tools.core, "LOGS", logs), \
                 mock.patch.object(agent_tools.core, "prepare"), \
                 mock.patch("agent_tools.executable", return_value="/usr/bin/skillspector"), \
                 mock.patch("agent_tools._run", return_value="Log: scan.log") as run:
                result = agent_tools.scan(str(target))
            argv = run.call_args.args[0]
            self.assertEqual(argv[:3], ["/usr/bin/skillspector", "scan", str(target)])
            self.assertIn("--no-llm", argv)
            self.assertIn("--format", argv)
            self.assertIn("json", argv)
            self.assertIn("Report:", result)

    def test_review_uses_selected_local_model_and_git_worktree(self):
        import client_launcher

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            info = {"alias": "blend-q4", "url": "http://127.0.0.1:8091/v1"}
            git_results = [SimpleNamespace(returncode=0, stdout="true\n"),
                           SimpleNamespace(returncode=0, stdout=str(repo) + "\n")]
            with mock.patch.object(client_launcher, "effective_instance", return_value=info), \
                 mock.patch("agent_tools._ocr_env", return_value={"HOME": td}), \
                 mock.patch("agent_tools.executable", return_value="/usr/bin/ocr"), \
                 mock.patch("agent_tools.subprocess.run", side_effect=git_results) as git, \
                 mock.patch("agent_tools._run", return_value="Log: review.log") as run:
                result = agent_tools.review("blend-q4", str(repo), workspace=repo)
            self.assertEqual(git.call_count, 2)
            self.assertEqual(git.call_args_list[0].args[0][:4], ["git", "-C", str(repo), "rev-parse"])
            self.assertIn("--show-toplevel", git.call_args_list[1].args[0])
            argv = run.call_args.args[0]
            self.assertEqual(argv[:3], ["/usr/bin/ocr", "review", "--provider"])
            self.assertIn("ai-model-lab-local", argv)
            self.assertIn("--model", argv)
            self.assertIn("blend-q4", argv)
            self.assertIn("--concurrency", argv)
            self.assertEqual(argv[argv.index("--concurrency") + 1], "2")
            self.assertEqual(run.call_args.kwargs["cwd"], repo)
            self.assertIn("Report:", result)

    def test_workspace_path_rejects_escape_and_symlinks(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "workspace"
            outside = Path(td) / "outside"
            root.mkdir()
            outside.mkdir()
            (outside / "secret.txt").write_text("secret")
            with self.assertRaises(ValueError):
                agent_tools.resolve_workspace_path("../outside/secret.txt", root)
            link = root / "escape"
            try:
                link.symlink_to(outside, target_is_directory=True)
            except OSError:
                self.skipTest("Symlink creation is unavailable")
            with self.assertRaises(ValueError):
                agent_tools.resolve_workspace_path("escape/secret.txt", root)

    def test_review_rejects_git_root_outside_workspace(self):
        import client_launcher

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            workspace = repo / "nested"
            workspace.mkdir()
            info = {"alias": "blend-q4", "url": "http://127.0.0.1:8091/v1"}
            git_results = [
                SimpleNamespace(returncode=0, stdout="true\n"),
                SimpleNamespace(returncode=0, stdout=str(repo) + "\n"),
            ]
            with mock.patch.object(client_launcher, "effective_instance", return_value=info), \
                 mock.patch("agent_tools._ocr_env", return_value={}), \
                 mock.patch("agent_tools.executable", return_value="/usr/bin/ocr"), \
                 mock.patch("agent_tools.subprocess.run", side_effect=git_results), \
                 mock.patch("agent_tools._run") as run:
                with self.assertRaises(ValueError):
                    agent_tools.review("blend-q4", str(workspace), workspace=workspace)
            run.assert_not_called()

    def test_review_rejects_non_git_directory(self):
        import client_launcher

        with tempfile.TemporaryDirectory() as td:
            info = {"alias": "blend-q4", "url": "http://127.0.0.1:8091/v1"}
            with mock.patch.object(client_launcher, "effective_instance", return_value=info), \
                 mock.patch("agent_tools._ocr_env", return_value={}), \
                 mock.patch("agent_tools.executable", return_value="/usr/bin/ocr"), \
                 mock.patch("agent_tools.subprocess.run", return_value=SimpleNamespace(returncode=1, stdout="")), \
                 mock.patch("agent_tools._run") as run:
                with self.assertRaises(ValueError):
                    agent_tools.review("blend-q4", td, workspace=td)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()

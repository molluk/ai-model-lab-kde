"""Backend registry and dynamic-loader isolation tests."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import backend_manager
import core


FAKE_SERVER = """#!/usr/bin/env python3
import sys
if '--version' in sys.argv:
    print('llama.cpp 0.9.0-dev (build test, commit abc123)')
elif '--help' in sys.argv:
    print('--spec-type draft-mtp --spec-draft-n-max --n-cpu-moe --mmproj')
elif '--list-devices' in sys.argv:
    print('CUDA0: NVIDIA GeForce RTX 2080 Ti (21998 MiB)')
"""


class BackendManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.binary = self.root / "llama-server"
        self.binary.write_text(FAKE_SERVER, encoding="utf-8")
        self.binary.chmod(0o700)
        self.runtime = self.root / "runtime"
        self.runtime.mkdir()
        self.settings = {}
        self.model_config = {"server_bin": str(self.binary)}
        self.settings_patch = mock.patch.object(core, "settings", side_effect=lambda: self.settings)
        self.config_patch = mock.patch.object(core, "config", side_effect=lambda: self.model_config)
        self.atomic_patch = mock.patch.object(core, "atomic_json", side_effect=lambda path, data: None)
        self.settings_patch.start()
        self.config_patch.start()
        self.atomic_patch.start()
        self.addCleanup(self.settings_patch.stop)
        self.addCleanup(self.config_patch.stop)
        self.addCleanup(self.atomic_patch.stop)

    def tearDown(self):
        self.temp.cleanup()

    def test_legacy_profiles_resolve_to_upstream_server_bin(self):
        item = backend_manager.resolve(profile={"id": "legacy-model"})
        self.assertEqual(item["id"], "upstream")
        self.assertEqual(item["server_bin"], str(self.binary.resolve()))
        self.assertEqual(backend_manager.resolve(profile={"backend": "upstream"})["id"], "upstream")

    def test_custom_backend_resolves_from_settings(self):
        self.settings["backends"] = {
            "upstream": {"name": "Upstream", "server_bin": str(self.binary)},
            "prism": {
                "name": "PrismML",
                "server_bin": str(self.binary),
                "library_dirs": [str(self.runtime)],
                "env": {"CUDA_HOME": "/opt/cuda-12"},
            },
        }
        item = backend_manager.resolve(profile={"backend": "prism"})
        self.assertEqual(item["id"], "prism")
        self.assertEqual(item["name"], "PrismML")
        self.assertEqual(item["env"]["CUDA_HOME"], "/opt/cuda-12")

    def test_unknown_backend_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "неизвестный backend"):
            backend_manager.resolve(profile={"backend": "missing"})

    def test_environment_removes_parent_loader_and_gpu_selection(self):
        self.settings["backends"] = {
            "prism": {
                "name": "PrismML",
                "server_bin": str(self.binary),
                "library_dirs": [str(self.runtime)],
                "env": {"CUDA_HOME": "/opt/cuda-12"},
            }
        }
        item = backend_manager.resolve("prism")
        env = backend_manager.build_environment(
            item,
            gpu="GPU-12345678-aaaa-bbbb-cccc-000000000000",
            base_env={
                "PATH": "/usr/bin",
                "HOME": "/tmp/home",
                "LD_LIBRARY_PATH": "/wrong/prism:/wrong/upstream",
                "LD_PRELOAD": "/tmp/inject.so",
                "LD_AUDIT": "/tmp/audit.so",
                "DYLD_LIBRARY_PATH": "/wrong",
                "CUDA_VISIBLE_DEVICES": "7",
                "CUDA_DEVICE_ORDER": "FASTEST_FIRST",
                "CUDA_HOME": "/opt/cuda-13",
                "KEEP_ME": "yes",
            },
        )
        self.assertEqual(
            env["LD_LIBRARY_PATH"],
            os.pathsep.join([str(self.binary.parent.resolve()), str(self.runtime.resolve())]),
        )
        self.assertNotIn("LD_PRELOAD", env)
        self.assertNotIn("LD_AUDIT", env)
        self.assertNotIn("DYLD_LIBRARY_PATH", env)
        self.assertEqual(env["CUDA_VISIBLE_DEVICES"], "GPU-12345678-aaaa-bbbb-cccc-000000000000")
        self.assertEqual(env["CUDA_DEVICE_ORDER"], "PCI_BUS_ID")
        self.assertEqual(env["CUDA_HOME"], "/opt/cuda-12")
        self.assertEqual(env["KEEP_ME"], "yes")

    def test_environment_does_not_inherit_global_ld_library_path_for_upstream(self):
        item = backend_manager.resolve()
        env = backend_manager.build_environment(
            item, base_env={"PATH": "/usr/bin", "LD_LIBRARY_PATH": "/prism", "LD_PRELOAD": "/tmp/x"}
        )
        self.assertEqual(env["LD_LIBRARY_PATH"], str(self.binary.parent.resolve()))
        self.assertNotIn("LD_PRELOAD", env)

    def test_backend_environment_cannot_override_loader_or_gpu_identity(self):
        for key in ("LD_LIBRARY_PATH", "LD_PRELOAD", "CUDA_VISIBLE_DEVICES", "CUDA_DEVICE_ORDER"):
            with self.subTest(key=key):
                self.settings["backends"] = {
                    "prism": {"server_bin": str(self.binary), "env": {key: "bad"}}
                }
                with self.assertRaises(ValueError):
                    backend_manager.resolve("prism")

    def test_save_registry_preserves_other_settings(self):
        self.settings.update({"language": "ru", "autosave_profiles": True})
        backend_manager.save_registry({
            "upstream": {"name": "Upstream", "server_bin": str(self.binary)},
            "prism": {"name": "PrismML", "server_bin": str(self.binary),
                      "library_dirs": [str(self.runtime)], "env": {}},
        })
        self.assertEqual(self.settings["language"], "ru")
        self.assertTrue(self.settings["autosave_profiles"])
        self.assertIn("upstream", self.settings["backends"])
        self.assertIn("prism", self.settings["backends"])

    def test_probe_reports_version_mtp_capability_and_cuda_device(self):
        result = backend_manager.probe("upstream")
        self.assertEqual(result["version"], "llama.cpp 0.9.0-dev (build test, commit abc123)")
        self.assertTrue(result["capabilities"]["draft_mtp"])
        self.assertTrue(result["capabilities"]["--spec-draft-n-max"])
        self.assertTrue(result["cuda_detected"])
        self.assertIn("RTX 2080 Ti", result["devices"][0])

    def test_strata_command_uses_native_config_and_preserves_python_venv(self):
        import json
        script = self.root / "server.py"
        script.touch()
        config = self.root / "strata-qwen.json"
        config.write_text(json.dumps({"model_name": "qwen4", "aliases": ["lab-qwen"]}))
        link = self.root / "python"
        link.symlink_to(sys.executable)
        self.settings["backends"] = {"strata": {"kind": "strata", "server_bin": str(link),
                                                    "server_script": str(script)}}
        profile = {"id": "lab-qwen", "backend": "strata", "strata_config": str(config),
                   "port": 8098, "context": 32768, "gpu": "0"}
        backend = backend_manager.resolve(profile=profile)
        cmd = core.server_command(profile, backend=backend)
        self.assertEqual(cmd[0], str(link))
        self.assertEqual(cmd[1], str(script))
        self.assertIn("--offline", cmd)
        self.assertIn("--strict-model", cmd)
        self.assertEqual(cmd[cmd.index("--port") + 1], "8098")
        self.assertNotIn("-ngl", cmd)
        with mock.patch.object(core, "json_api", return_value={"data": [{"id": "lab-qwen"}]}):
            self.assertTrue(backend_manager.ready_for_profile(profile, backend,
                {"status": "ok", "loaded": True, "max_context": 32768}))
            self.assertFalse(backend_manager.ready_for_profile(profile, backend,
                {"status": "ok", "loaded": False, "max_context": 32768}))
            with self.assertRaises(RuntimeError):
                backend_manager.ready_for_profile(profile, backend,
                    {"status": "ok", "loaded": True, "max_context": 4096})
        with mock.patch.object(core, "json_api", return_value={"data": [{"id": "another"}]}):
            with self.assertRaises(RuntimeError):
                backend_manager.ready_for_profile(profile, backend,
                    {"status": "ok", "loaded": True, "max_context": 32768})
        profile["id"] = "other"
        with self.assertRaises(ValueError):
            core.server_command(profile, backend=backend)

    def test_binary_must_exist_and_be_executable(self):
        self.settings["backends"] = {
            "missing": {"name": "Missing", "server_bin": str(self.root / "absent")}
        }
        with self.assertRaises(FileNotFoundError):
            backend_manager.build_environment(backend_manager.resolve("missing"))
        self.settings["backends"] = {
            "not-executable": {"name": "No execute", "server_bin": str(self.binary)}
        }
        self.binary.chmod(0o600)
        with self.assertRaises(PermissionError):
            backend_manager.build_environment(backend_manager.resolve("not-executable"))




class StrataCliBackendTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.model = self.root / "Qwen4-35B-A3B-Ultra.strata"
        self.model.write_text("mock model", encoding="utf-8")
        self.config = self.root / "strata-ultra.json"
        self.config.write_text(
            __import__("json").dumps({
                "model_name": "Qwen4-35B-A3B Ultra",
                "args": ["--model", str(self.model), "--max-ctx", "32768"],
            }),
            encoding="utf-8",
        )
        self.cli = self.root / "strata"
        self.argv_log = self.root / "argv.json"
        self.cli.write_text(
            "#!/usr/bin/env python3\n"
            "import json,sys\n"
            f"open({str(self.argv_log)!r}, 'w').write(json.dumps(sys.argv[1:]))\n"
            "a=sys.argv[1:]\n"
            f"config={str(self.config)!r}\n"
            "if a == ['--version']:\n"
            " print('strata 0.1.77 (build test)')\n"
            "elif a == ['launch','--help']:\n"
            " print('--model-path --context --kv --vision --mtp --port --no-tui --output')\n"
            "elif a == ['runtime','start','--help']:\n"
            " print('--profile --die-with-pid --wait --output')\n"
            "elif a == ['profile','list','--output','json']:\n"
            " print(json.dumps({'ok':True,'profiles':[{'id':'launch-ultra-32k','source_config':config}]}))\n"
            "elif len(a) >= 3 and a[:2] == ['profile','show']:\n"
            " print(json.dumps({'ok':True,'profile':{'id':a[2],'source_config':config,'overrides':{'port':8098}}}))\n"
            "elif a[:2] == ['runtime','status']:\n"
            " print(json.dumps({'ok':True,'profile':'launch-ultra-32k','state':'ready','owner_id':'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa','instance_id':'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'}))\n"
            "elif a[:2] == ['runtime','start']:\n"
            " print(json.dumps({'ok':True,'profile':'launch-ultra-32k','state':'ready','owner_id':'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa','instance_id':'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb','host_pid':1234}))\n"
            "elif a[:2] == ['runtime','stop']:\n"
            " print(json.dumps({'ok':True,'profile':'launch-ultra-32k','state':'stopped'}))\n"
            "else:\n"
            " print(json.dumps({'ok':False,'error':{'message':'unsupported'}})); sys.exit(2)\n",
            encoding="utf-8",
        )
        self.cli.chmod(0o700)
        self.settings = {
            "backends": {
                "strata-cli": {
                    "name": "STRATA CLI",
                    "kind": "strata-cli",
                    "server_bin": str(self.cli),
                    "library_dirs": [],
                    "env": {},
                }
            }
        }
        self.settings_patch = mock.patch.object(core, "settings", side_effect=lambda: self.settings)
        self.config_patch = mock.patch.object(core, "config", return_value={"server_bin": str(self.cli)})
        self.settings_patch.start()
        self.config_patch.start()
        self.addCleanup(self.settings_patch.stop)
        self.addCleanup(self.config_patch.stop)

    def tearDown(self):
        self.temp.cleanup()

    def test_strata_cli_is_builtin_and_keeps_its_own_loader_environment(self):
        item = backend_manager.resolve("strata-cli")
        self.assertEqual(item["kind"], "strata-cli")
        env = backend_manager.build_environment(
            item,
            gpu="0",
            base_env={
                "PATH": "/usr/bin",
                "LD_LIBRARY_PATH": "/foreign/lib",
                "LD_PRELOAD": "/foreign/preload.so",
                "CUDA_VISIBLE_DEVICES": "7",
                "CUDA_DEVICE_ORDER": "FASTEST_FIRST",
                "KEEP_ME": "yes",
            },
        )
        self.assertNotIn("LD_LIBRARY_PATH", env)
        self.assertNotIn("LD_PRELOAD", env)
        self.assertNotIn("CUDA_VISIBLE_DEVICES", env)
        self.assertNotIn("CUDA_DEVICE_ORDER", env)
        self.assertEqual(env["KEEP_ME"], "yes")

    def test_probe_checks_current_launch_and_runtime_cli_without_loading_weights(self):
        result = backend_manager.probe("strata-cli")
        self.assertEqual(result["version"], "strata 0.1.77 (build test)")
        self.assertTrue(result["capabilities"]["--model-path"])
        self.assertTrue(result["capabilities"]["--die-with-pid"])

    def test_profile_discovery_matches_exact_model_context_and_port(self):
        item = backend_manager.resolve("strata-cli")
        profile = {
            "id": "qwen4-35b-a3b-ultra",
            "path": str(self.model),
            "context": 32768,
            "port": 8098,
            "strata_profile": "",
        }
        self.assertEqual(
            backend_manager.strata_cli_profile_for_model(profile, item),
            "launch-ultra-32k",
        )

    def test_runtime_start_and_stop_are_scoped_to_saved_profile_and_owner(self):
        item = backend_manager.resolve("strata-cli")
        payload, _, code = backend_manager.strata_cli_runtime_start(
            item, "launch-ultra-32k", owner_pid=4567, wait=60
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["state"], "ready")
        argv = __import__("json").loads(self.argv_log.read_text(encoding="utf-8"))
        self.assertEqual(argv[:3], ["runtime", "start", "--profile"])
        self.assertIn("launch-ultra-32k", argv)
        self.assertEqual(argv[argv.index("--die-with-pid") + 1], "4567")
        stopped, _, stop_code = backend_manager.strata_cli_runtime_stop(
            item, "launch-ultra-32k",
            owner_id="a" * 32, instance_id="b" * 32, wait=30,
        )
        self.assertEqual(stop_code, 0)
        self.assertEqual(stopped["state"], "stopped")
        stop_argv = __import__("json").loads(self.argv_log.read_text(encoding="utf-8"))
        self.assertEqual(stop_argv[:3], ["runtime", "stop", "--profile"])
        self.assertEqual(stop_argv[stop_argv.index("--if-owner-id") + 1], "a" * 32)
        self.assertEqual(stop_argv[stop_argv.index("--if-instance-id") + 1], "b" * 32)


if __name__ == "__main__":
    unittest.main()

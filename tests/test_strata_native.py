"""Offline STRATA 0.2.29 native launch contract and lifecycle regression tests."""
from __future__ import annotations
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backend_manager as bm
import client_launcher
import core
import model_catalog
import model_inventory
import multi


class NativeStrataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data_dir = self.root / "Censored/Qwen4-35B-A3B"
        self.model = self.data_dir / "models/qwen4-35b-a3b/Qwen4-35B-A3B-Ultra.strata"
        self.model.parent.mkdir(parents=True)
        self.model.write_bytes(b"test fixture")
        self.profile = bm.ultra_profile(self.model)
        self.profile["strata_launch"]["data_dir"] = str(self.data_dir)
        self.alias = self.profile["id"]
        self.backend = {"id": "strata-cli", "kind": "strata-cli",
                        "name": "STRATA CLI", "server_bin": "/tmp/strata"}
        self.preset = "lab-" + "a" * 32
        self.runtime = "launch-" + self.preset
        self.owner = "b" * 32
        self.instance = "c" * 32

    def test_cli_json_handles_pretty_payload_and_notices(self):
        payload = {"ok": True, "plan": {"download": {"gb": 0}}}
        pretty = json.dumps(payload, indent=2)
        for stdout in (pretty, "STRATA notice\n" + pretty + "\nFinished",
                       '{"ok":false}\n' + pretty, json.dumps(payload)):
            self.assertEqual(bm._strata_json_payload(stdout), payload)
        self.assertIsNone(bm._strata_json_payload("not a JSON response"))
        self.assertIsNone(bm._strata_json_payload('{\n  {"ok":true}\n'))

    def test_exact_native_argv_and_no_llama_flags(self):
        self.profile["gpu"] = "0"
        args = bm.strata_launch_args(self.profile, self.preset)
        expected = {
            "--family": "qwen4-35b-a3b", "--model": "ultra",
            "--context": "32768", "--parallel": "1", "--effort": "high",
            "--kv": "fp16", "--ple": "q8", "--mtp": "off", "--vision": "off",
            "--loop": "off", "--port": "8098", "--access": "local",
            "--tune": "skip", "--set": "vram-reserve=2048",
            "--gpu": "0", "--data-dir": str(self.data_dir),
            "--save-preset": self.preset, "--output": "json",
        }
        self.assertEqual(args[0], "launch")
        for flag, value in expected.items():
            self.assertEqual(args[args.index(flag)+1], value)
        for flag in ("--yes", "--no-tui", "--no-api-key"):
            self.assertIn(flag, args)
        for flag in ("--restart", "-ngl", "--model-path", "--deterministic"):
            self.assertNotIn(flag, args)

    def test_sidecar_wrong_quant_bad_gpu_and_invalid_reserve_rejected(self):
        sidecar = self.model.parent / "Qwen4-35B-A3B-MTP.strata"
        sidecar.touch()
        bad = copy.deepcopy(self.profile)
        bad["path"] = str(sidecar)
        with self.assertRaises(ValueError):
            bm.strata_launch_args(bad, self.preset)
        bad = copy.deepcopy(self.profile)
        bad["strata_launch"]["model"] = "compact"
        with self.assertRaises(ValueError):
            bm.strata_launch_args(bad, self.preset)
        bad = copy.deepcopy(self.profile)
        bad["gpu"] = "GPU-aaaaaaaa-bbbb"
        with self.assertRaises(ValueError):
            bm.strata_launch_args(bad, self.preset)
        bad = copy.deepcopy(self.profile)
        bad["strata_launch"]["vram_reserve"] = -1
        with self.assertRaises(ValueError):
            bm.strata_launch_args(bad, self.preset)

    def test_preflight_requires_zero_download_and_exact_runtime(self):
        args = bm.strata_launch_args(self.profile, self.preset)
        plan = {"profile": self.runtime, "download": {"gb": 0, "parts": [], "engine_usable": True}}
        with mock.patch.object(bm, "strata_cli_call", return_value=({"ok": True, "plan": plan}, "", 0)) as call:
            self.assertEqual(bm.strata_launch_preflight(self.backend, args, self.runtime), plan)
            self.assertIn("--plan", call.call_args.args[1])
        for download in ({"gb": 1, "parts": [], "engine_usable": True},
                         {"gb": 0, "parts": [], "engine_usable": False},
                         {"gb": None, "parts": [], "engine_usable": True}):
            with mock.patch.object(bm, "strata_cli_call", return_value=(
                    {"ok": True, "plan": {**plan, "download": download}}, "", 0)):
                with self.assertRaises(RuntimeError):
                    bm.strata_launch_preflight(self.backend, args, self.runtime)

    def test_no_unconditional_stop_and_no_adoption_of_mismatched_lease(self):
        meta = {"backend_kind": "strata-cli", "strata_profile": self.runtime,
                "strata_preset": self.preset, "owner_id": self.owner, "instance_id": self.instance}
        ready = {"profile": self.runtime, "state": "ready", "owner_id": self.owner,
                 "instance_id": self.instance, "child_pid": 500}
        self.assertTrue(multi.owned(meta, status=ready))
        for wrong in ({"owner_id": "d"*32}, {"instance_id": "d"*32},
                      {"instance_id": None}, {"state": "stale"}, {"profile": "launch-foreign"}):
            self.assertFalse(multi.owned(meta, status={**ready, **wrong}))
        with mock.patch.object(bm, "strata_cli_call") as command:
            with self.assertRaises(ValueError):
                bm.strata_cli_runtime_stop(self.backend, self.runtime, owner_id=None, instance_id=None)
            command.assert_not_called()

    def lifecycle(self, *, reused=False, busy=False, bad_plan=False, stop_during_validation=False):
        data = self.root / "app"
        logs = data / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        st = {"state": "stopped"}
        stop_args = []
        calls = []
        def status(backend, profile):
            return {"ok": True, "profile": profile, "state": st["state"],
                    **({"owner_id": self.owner, "instance_id": self.instance,
                       "child_pid": 12345, "host_pid": 54321} if st["state"] == "ready" else {})}
        def command(backend, args, **kwargs):
            calls.append(args)
            pid = "launch-" + args[args.index("--save-preset")+1]
            if "--plan" in args:
                return {"ok": True, "plan": {"profile": pid, "download":
                    {"gb": 2 if bad_plan else 0, "parts": [], "engine_usable": True}}}, "", 0
            st["state"] = "ready"
            return {"ok": True, "profile": pid, "name": pid[7:], "reused": reused}, "", 0
        def stop(backend, profile, **kwargs):
            stop_args.append((profile, kwargs))
            st["state"] = "stopped"
            return {"ok": True, "state": "stopped"}, "", 0
        with ExitStack() as stack:
            def patch(obj, name, **kw):
                return stack.enter_context(mock.patch.object(obj, name, **kw))
            patch(multi, "INSTANCES", new=data / "instances")
            patch(core, "DATA", new=data)
            patch(core, "LOGS", new=logs)
            patch(core, "REPORTS", new=data / "reports")
            patch(multi, "profile_by_id", return_value=self.profile)
            patch(core, "verified", return_value=None)
            patch(core, "port_open", return_value=busy)
            patch(bm, "resolve", return_value=self.backend)
            patch(bm, "strata_cli_call", side_effect=command)
            patch(bm, "strata_cli_runtime_status", side_effect=status)
            patch(bm, "strata_cli_runtime_stop", side_effect=stop)
            def verify(*args):
                if stop_during_validation:
                    multi.stop(self.alias)
                return ""
            patch(bm, "strata_verify_launch_config", side_effect=verify)
            patch(bm, "strata_api_identity", return_value=("Qwen4 Ultra", {}))
            patch(multi.uuid, "uuid4", return_value=mock.Mock(hex="a"*32))
            if reused or busy or bad_plan:
                with self.assertRaises(RuntimeError):
                    multi.launch(self.alias)
                self.assertFalse(multi.metadata(self.alias).get("owner_id"))
                self.assertEqual(len(calls), 0 if busy else 1 if bad_plan else 2)
                self.assertEqual(stop_args, [])
                return
            if stop_during_validation:
                with self.assertRaisesRegex(RuntimeError, "остановлен или заменён"):
                    multi.launch(self.alias)
                self.assertEqual(multi.metadata(self.alias)["state"], "stopped")
                self.assertFalse(multi.metadata(self.alias)["owner_id"])
                self.assertEqual(len(stop_args), 1)
                return
            multi.launch(self.alias)
            state = multi.inspect(self.alias)
            self.assertEqual(state["state"], "running")
            self.assertEqual(state["pid"], 12345)
            self.assertEqual(state["host_pid"], 54321)
            self.assertEqual(state["api_model"], "Qwen4 Ultra")
            self.assertEqual(len(calls), 2)
            multi.stop(self.alias)
            self.assertEqual(stop_args[0][0], self.runtime)
            self.assertEqual(stop_args[0][1]["owner_id"], self.owner)
            self.assertEqual(stop_args[0][1]["instance_id"], self.instance)
            self.assertEqual(multi.metadata(self.alias)["state"], "stopped")

    def test_launch_detached_server_and_scoped_stop(self):
        self.lifecycle()

    def test_stop_during_api_validation_does_not_resurrect_runtime(self):
        self.lifecycle(stop_during_validation=True)

    def test_reused_runtime_refused(self):
        self.lifecycle(reused=True)

    def test_external_port_refused(self):
        self.lifecycle(busy=True)

    def test_missing_weights_refused_before_launch(self):
        self.lifecycle(bad_plan=True)

    def test_ambiguous_launch_reserves_port_until_exact_stopped_status(self):
        data = self.root / "ambiguous-app"
        logs = data / "logs"
        logs.mkdir(parents=True)
        active = {"ok": True, "profile": self.runtime, "state": "stopped"}

        def status(*args):
            return dict(active)

        def timeout(*args, **kwargs):
            active.update(state="starting", owner_id=self.owner, instance_id=self.instance)
            raise subprocess.TimeoutExpired("strata", 1830)

        with ExitStack() as stack:
            def patch(obj, name, **kw):
                return stack.enter_context(mock.patch.object(obj, name, **kw))
            patch(multi, "INSTANCES", new=data / "instances")
            patch(core, "DATA", new=data)
            patch(core, "LOGS", new=logs)
            patch(core, "prepare", return_value=None)
            patch(multi, "profile_by_id", return_value=self.profile)
            patch(core, "verified", return_value=None)
            patch(core, "port_open", return_value=False)
            patch(bm, "resolve", return_value=self.backend)
            patch(bm, "strata_launch_preflight", return_value={})
            patch(bm, "strata_cli_runtime_status", side_effect=status)
            command = patch(bm, "strata_cli_call", side_effect=timeout)
            stop = patch(bm, "strata_cli_runtime_stop")
            patch(multi.uuid, "uuid4", return_value=mock.Mock(hex="a"*32))

            with self.assertRaises(RuntimeError):
                multi.launch(self.alias)
            meta = multi.metadata(self.alias)
            self.assertTrue(meta["launch_unconfirmed"])
            self.assertFalse(meta.get("owner_id"))
            self.assertFalse(multi.inspect(self.alias)["managed"])
            with self.assertRaises(RuntimeError):
                multi.launch(self.alias)
            with self.assertRaises(RuntimeError):
                multi.launch("another-profile")
            command.assert_called_once()
            multi.stop(self.alias)
            stop.assert_not_called()

            # Neither an error nor a stopped result for another runtime clears it.
            active.update(state="stopped", profile="foreign")
            multi.inspect(self.alias)
            self.assertTrue(multi.metadata(self.alias)["launch_unconfirmed"])
            active.update(profile=self.runtime, ok=False)
            multi.inspect(self.alias)
            self.assertTrue(multi.metadata(self.alias)["launch_unconfirmed"])
            active.update(ok=True)
            for observed in ([69715], None):
                with mock.patch.object(multi.strata_process, "native_launcher_pids", return_value=observed):
                    state = multi.inspect(self.alias)
                    self.assertEqual(state["state"], "error")
                    self.assertTrue(multi.metadata(self.alias)["launch_unconfirmed"])
                    self.assertEqual(state["launcher_pids"], observed)
            with mock.patch.object(multi.strata_process, "native_launcher_pids", return_value=[]):
                with mock.patch.object(core, "port_open", return_value=True):
                    self.assertEqual(multi.inspect(self.alias)["state"], "error")
                state = multi.inspect(self.alias)
            self.assertEqual(state["state"], "stopped")
            self.assertFalse(multi.metadata(self.alias)["launch_unconfirmed"])

    def test_cancel_native_launch_preserves_dispatch_reservation(self):
        import threading
        data = self.root / "cancel-app"
        logs = data / "logs"
        logs.mkdir(parents=True)
        event = threading.Event()
        def cancel(*args, **kwargs):
            self.assertIs(kwargs["cancel_event"], event)
            event.set()
            raise multi.strata_process.LaunchCancelled("cancelled")
        with ExitStack() as stack:
            def patch(obj, name, **kw):
                return stack.enter_context(mock.patch.object(obj, name, **kw))
            patch(multi, "INSTANCES", new=data / "instances")
            patch(core, "DATA", new=data)
            patch(core, "LOGS", new=logs)
            patch(core, "prepare", return_value=None)
            patch(multi, "profile_by_id", return_value=self.profile)
            patch(core, "verified", return_value=None)
            patch(core, "port_open", return_value=False)
            patch(bm, "resolve", return_value=self.backend)
            patch(bm, "strata_launch_preflight", return_value={})
            patch(bm, "strata_cli_runtime_status", return_value={"ok": True, "profile": self.runtime, "state": "stopped"})
            patch(bm, "strata_cli_call", side_effect=cancel)
            stop = patch(bm, "strata_cli_runtime_stop")
            patch(multi.uuid, "uuid4", return_value=mock.Mock(hex="a"*32))
            result = multi.launch(self.alias, cancel_event=event)
            self.assertIn("отменён", result)
            meta = multi.metadata(self.alias)
            self.assertFalse(meta["launch_pending"])
            self.assertTrue(meta["launch_unconfirmed"])
            self.assertEqual(meta["state"], "error")
            stop.assert_not_called()

    def test_delayed_stop_cannot_overwrite_a_new_runtime(self):
        data = self.root / "lease-app"
        old = {"alias": self.alias, "started_at": "old", "strata_profile": self.runtime,
               "strata_preset": self.preset, "owner_id": self.owner, "instance_id": self.instance,
               "backend_id": self.backend["id"], "backend_kind": "strata-cli",
               "managed": True, "alive": True, "state": "running"}
        new = {**old, "started_at": "new", "strata_profile": "launch-lab-" + "d"*32,
               "strata_preset": "lab-" + "d"*32, "owner_id": "e"*32}
        with mock.patch.object(multi, "INSTANCES", data / "instances"), \
             mock.patch.object(core, "prepare"), \
             mock.patch.object(multi, "inspect", return_value=old), \
             mock.patch.object(bm, "resolve", return_value=self.backend), \
             mock.patch.object(bm, "strata_cli_runtime_stop") as stop:
            multi.record(self.alias, **{k: v for k, v in old.items() if k != "alias"})

            def delayed(*args, **kwargs):
                multi.record(self.alias, **{k: v for k, v in new.items() if k != "alias"})
                return {"ok": True, "state": "stopped", "profile": self.runtime}, "", 0

            stop.side_effect = delayed
            multi.stop(self.alias)
            self.assertEqual(multi.metadata(self.alias), new)
            self.assertEqual(stop.call_args.kwargs["instance_id"], self.instance)

    def test_client_uses_api_id_but_mcp_uses_profile_id(self):
        state = {"managed": True, "state": "running", "backend_kind": "strata-cli",
                 "port": 8098, "context": 32768, "api_model": "Qwen4 Ultra"}
        def api(url, **kw):
            if url.endswith("/health"):
                return {"status": "ok", "loaded": True, "max_context": 32768}
            if url.endswith("/v1/models"):
                return {"data": [{"id": "Qwen4 Ultra"}]}
            return {}
        with mock.patch.object(multi, "inspect", return_value=state), \
             mock.patch.object(multi, "profile_by_id", return_value=self.profile), \
             mock.patch.object(core, "json_api", side_effect=api):
            info = client_launcher.effective_instance(self.alias)
            self.assertEqual(info["alias"], "Qwen4 Ultra")
            self.assertEqual(info["profile_alias"], self.alias)
            self.assertEqual(client_launcher._agent_tools_environment(
                info, self.root)["AI_MODEL_LAB_MODEL_ALIAS"], self.alias)
            self.assertEqual(client_launcher.isolated_pi_config(info)["providers"]["ai-model-lab"]["models"][0]["id"], "Qwen4 Ultra")

    def test_import_native_and_skip_sidecars_without_losing_llama_mtp(self):
        for name in ("Qwen4-35B-A3B-MTP.strata", "Qwen4-35B-A3B-PLE-Q8_0.gguf",
                     "Qwen4-35B-A3B-Vision.strata", "Other-MTP.strata"):
            (self.model.parent / name).touch()
        gguf = self.data_dir / "Bonsai-PTQ1_0-MTP.gguf"
        gguf.write_bytes(b"GGUF")
        other = self.data_dir / "Inkling-2-Mini.strata"
        other.touch()
        existing = {"id": "keep", "path": "/absent.gguf", "port": 8100, "custom": 1}
        original = {"models": [existing]}
        with mock.patch.object(model_catalog, "_occupied", return_value=False):
            plan = model_catalog.plan_import(original, [self.data_dir.parent])
        self.assertEqual({p["path"] for p in plan["added"]}, {str(self.model), str(gguf), str(other)})
        self.assertEqual(plan["config"]["models"][0], existing)
        ultra = next(p for p in plan["added"] if p["path"] == str(self.model))
        self.assertEqual(ultra["port"], 8098)
        self.assertEqual(ultra["strata_launch"]["kv"], "fp16")
        self.assertEqual(ultra["strata_launch"]["data_dir"], str(self.data_dir))
        self.assertEqual(next(p for p in plan["added"] if p["path"] == str(other))["backend"], "strata-cli")
        inventory = model_inventory.scan_weights(self.root)
        self.assertEqual(inventory["by_path"][str(self.model)]["kind"], "model")
        self.assertEqual(inventory["by_path"][str(self.model.parent / "Qwen4-35B-A3B-MTP.strata")]["kind"], "projector")

    def test_migration_adds_with_backup_and_is_idempotent(self):
        path = self.root / "models.json"
        original = {"models": [{"id": "keep", "port": 8080, "path": "/old.gguf"}]}
        path.write_text(json.dumps(original))
        with mock.patch.object(core, "MODELS", path), \
             mock.patch.object(bm, "ultra_profile", return_value=copy.deepcopy(self.profile)), \
             mock.patch.object(core, "port_open", return_value=False):
            bm.install_ultra_profile()
            updated = json.loads(path.read_text())
            self.assertEqual(updated["models"][0], original["models"][0])
            self.assertEqual(updated["models"][1]["id"], self.alias)
            backups = list((self.root / "data/backups").glob("models_import_*.json"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(json.loads(backups[0].read_text()), original)
            before = path.read_bytes()
            bm.install_ultra_profile()
            self.assertEqual(path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()

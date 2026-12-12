import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest import mock

import model_switch as m


class ModelSwitchTests(unittest.TestCase):
    def setUp(self):
        self.source = {"managed": True, "alive": True, "state": "running", "backend_id": "llama",
                       "backend_kind": "llama", "pid": 123, "ticks": 456, "started_at": "time"}
        self.target = {"state": "stopped", "backend_id": "strata"}
        patches = [
            mock.patch.object(m, "config_identity", side_effect=lambda a:
                              ({}, {"id": "llama" if a == "old" else "strata", "kind": "strata-cli"}, a)),
            mock.patch.object(m.multi, "all_states", return_value={"old": self.source, "new": self.target}),
            mock.patch.object(m.core, "verified", return_value=None),
            mock.patch.object(m.core, "all_gpu_metrics", return_value=[{"index": 0, "vram": 18000, "vram_total": 22000}]),
            mock.patch.object(m.core, "ram_metrics", return_value={"ram": 20, "ram_total": 64}),
            mock.patch.object(m, "sessions", return_value=[]),
            mock.patch.object(m.rs, "_admission_lock", return_value=nullcontext()),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def plan(self):
        return m.plan("old", "new", 18000, 16000)

    def test_plan_allows_release_but_checks_total(self):
        self.assertEqual(self.plan()["status"], "ready_to_stop")
        self.assertIn("target_exceeds_total_vram", m.plan("old", "new", 22000, 16000)["blockers"])

    def test_active_and_unknown_sessions_block(self):
        for records in (None, [{"status": "running"}]):
            with mock.patch.object(m, "sessions", return_value=records):
                self.assertEqual(self.plan()["status"], "blocked")

    def test_checked_stop_refuses_changed_identity(self):
        with mock.patch.object(m.multi, "inspect", return_value=self.source), \
             mock.patch.object(m.multi.os, "kill") as kill:
            with self.assertRaises(RuntimeError):
                m.multi.stop("old", expected_identity={"pid": 999})
            kill.assert_not_called()

    def test_changed_source_fingerprint(self):
        p = self.plan()
        self.source["ticks"] = 999
        with mock.patch.object(m.multi, "stop") as stop:
            with self.assertRaises(RuntimeError):
                m.execute("old", "new", 18000, 16000, p["fingerprint"])
            stop.assert_not_called()

    def test_no_launch_after_unconfirmed_stop(self):
        p = self.plan()
        with tempfile.TemporaryDirectory() as td, mock.patch.object(m.sm, "_private_dir", return_value=Path(td)), \
             mock.patch.object(m.multi, "stop"), mock.patch.object(m.multi, "inspect", return_value=self.source), \
             mock.patch.object(m.multi, "launch") as launch:
            r = m.execute("old", "new", 18000, 16000, p["fingerprint"])
            self.assertEqual(r["status"], "source_stop_unconfirmed")
            launch.assert_not_called()

    def test_no_launch_if_memory_still_insufficient(self):
        p = self.plan()
        with tempfile.TemporaryDirectory() as td, mock.patch.object(m.sm, "_private_dir", return_value=Path(td)), \
             mock.patch.object(m.multi, "stop") as stop, mock.patch.object(m.multi, "inspect", return_value={"state": "stopped"}), \
             mock.patch.object(m.rs, "snapshot", return_value={"profile_hash": "new", "status": "blocked", "blockers": ["insufficient_vram"]}), \
             mock.patch.object(m.multi, "launch") as launch:
            r = m.execute("old", "new", 18000, 16000, p["fingerprint"])
            self.assertEqual(r["status"], "blocked_after_stop")
            stop.assert_called_once_with("old", expected_identity=p["source_identity"])
            launch.assert_not_called()

    def test_successful_switch(self):
        p = self.plan()
        with tempfile.TemporaryDirectory() as td, mock.patch.object(m.sm, "_private_dir", return_value=Path(td)), \
             mock.patch.object(m.multi, "stop"), mock.patch.object(m.multi, "inspect", side_effect=[
                 {"state": "stopped"}, {"state": "running", "managed": True, "alive": True, "backend_id": "strata"}]), \
             mock.patch.object(m.rs, "snapshot", return_value={"profile_hash": "new", "status": "ready"}), \
             mock.patch.object(m.multi, "launch") as launch:
            r = m.execute("old", "new", 18000, 16000, p["fingerprint"])
            self.assertEqual(r["status"], "complete")
            launch.assert_called_once_with("new")
            self.assertEqual(len(list(Path(td).glob("*.json"))), 5)

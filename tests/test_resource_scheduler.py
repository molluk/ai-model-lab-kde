import unittest
from contextlib import nullcontext
from unittest import mock

import resource_scheduler as r


class AdmissionTests(unittest.TestCase):
    def plan(self, states=None, sessions=(), free=22000, ram=48, gpu=0, **kw):
        return r.assess("qwen4", "strata", states if states is not None else {"qwen4": {"state": "unstarted"}},
                        sessions, [{"index": 0, "free_mib": free}], {"ram_total": 64, "ram": 64-ram},
                        gpu, 18000, 12000, **kw)

    def test_ready_with_measured_headroom(self):
        self.assertEqual(self.plan()["status"], "ready")
        self.assertIn("insufficient_vram", self.plan(free=18000)["blockers"])
        self.assertIn("insufficient_ram", self.plan(ram=14)["blockers"])

    def test_unknown_and_active_session_block(self):
        self.assertIn("dreamteam_session_status_unknown", self.plan(sessions=None)["blockers"])
        self.assertIn("dreamteam_session_active_or_unknown", self.plan(sessions=[{"status": "running"}])["blockers"])
        self.assertIn("gpu_selection_or_telemetry_unknown", self.plan(gpu=None)["blockers"])

    def test_reuse_and_second_model_block(self):
        state = {"qwen4": {"state": "running", "managed": True, "alive": True, "backend_id": "strata"}}
        self.assertEqual(self.plan(states=state, sessions=None)["status"], "reuse")
        state["other"] = {"state": "running", "managed": True, "alive": True}
        self.assertIn("managed_model_active_or_reserved", self.plan(states=state)["blockers"])

    def test_zero_gpu_requirement_only_for_explicit_cpu(self):
        for profile, backend in (({}, {"kind": "llama"}), ({"ngl": 0}, {"kind": "strata-cli"}),
                                 ({"ngl": 0, "no_kv_offload": False}, {"kind": "llama"}),
                                 ({"ngl": 0, "mmproj": "vision"}, {"kind": "llama"})):
            with self.assertRaises(ValueError):
                r.validate_gpu_requirement(profile, backend, 0)
        r.validate_gpu_requirement({"ngl": 0}, {"kind": "llama"}, 0)
        r.validate_gpu_requirement({}, {"kind": "strata-cli"}, 1000)

    def test_raw_session_records_fail_closed(self):
        for data in ({"sessions": [{}]}, {"sessions": [{"id": "x"}]},
                     {"sessions": [{"id": 123, "status": "stopped"}]}, {}):
            with mock.patch.object(r.sm, "request", return_value=data):
                self.assertIsNone(r.sessions())
        with mock.patch.object(r.sm, "request", return_value={"sessions": []}):
            self.assertEqual(r.sessions(), [])

    def test_ambiguous_launch_and_external_block(self):
        self.assertIn("managed_model_active_or_reserved", self.plan(states={"qwen4": {"state": "error",
                      "launch_unconfirmed": True}})["blockers"])
        self.assertIn("external_endpoint_detected", self.plan(states={"qwen4": {"state": "external"}})["blockers"])

    def test_exclusive_operation_refuses_conflicting_lock(self):
        @r.exclusive_operation
        def operation():
            return "called"
        with mock.patch.object(r, "_admission_lock", side_effect=RuntimeError("busy")):
            with self.assertRaises(RuntimeError):
                operation()
        with mock.patch.object(r, "_admission_lock", return_value=nullcontext()):
            self.assertEqual(operation(), "called")

    def test_checked_launch_revalidates_and_never_stops(self):
        with mock.patch.object(r, "_admission_lock", return_value=nullcontext()), \
             mock.patch.object(r, "snapshot", return_value={"status": "blocked", "blockers": ["insufficient_vram"],
                               "profile_hash": "hash"}), mock.patch.object(r.multi, "launch") as launch:
            with self.assertRaises(RuntimeError):
                r.launch_checked("qwen4", 18000, 12000, "hash")
            launch.assert_not_called()
        with mock.patch.object(r, "_admission_lock", return_value=nullcontext()), \
             mock.patch.object(r, "snapshot", return_value={"status": "ready", "profile_hash": "hash"}), \
             mock.patch.object(r.multi, "launch", return_value="started") as launch, \
             mock.patch.object(r.multi, "inspect", return_value={"state": "running"}):
            with self.assertRaises(RuntimeError):
                r.launch_checked("qwen4", 18000, 12000, "old")
            launch.assert_not_called()
            self.assertEqual(r.launch_checked("qwen4", 18000, 12000, "hash")["status"], "running")
            launch.assert_called_once_with("qwen4")

import tempfile
import json
import unittest
from pathlib import Path
from unittest import mock

import context_budget as cb


def profile(key):
    return {"key": key, "description": "description", "instructions": "instructions", "skills": []}


def server(**kw):
    return dict({"alias": "qwen4", "backend": "strata-cli", "configured_context": 32768,
                 "slot_context": None}, **kw)


class ContextBudgetTests(unittest.TestCase):
    def test_sequential_and_capacity(self):
        p = cb.build_plan("Team", [profile("architect"), profile("hr / career agent")], server())
        self.assertEqual(p["max_target"], 32768)
        self.assertEqual(p["roles"][1]["total"], 4096)
        self.assertIn("slot_capacity_unverified", p["roles"][0]["warnings"])
        self.assertEqual(p["parallel_calls"], 1)
        self.assertEqual(p["shared_window_target"], 32768)
        self.assertFalse(p["shared_window_verified"])
        verified = cb.build_plan("Team", [profile("architect")], server(slot_context=32768))
        self.assertTrue(verified["shared_window_verified"])
        p = cb.build_plan("Team", [profile("architect")], server(slot_context=8192))
        self.assertIn("exceeds_measured_slot", p["roles"][0]["warnings"])
        self.assertEqual(p["roles"][0]["total"], 32768)

    def test_private_save_stale_and_changed_role(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(cb.sm, "_private_dir", return_value=Path(td)):
            profiles = [profile("developer")]
            p = cb.build_plan("Team", profiles, server(), edits={"developer": (16384, 2048)})
            path = cb.save(p, {})
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            saved = cb.load("Team", "qwen4", "strata-cli")
            self.assertEqual(cb.build_plan("Team", profiles, server(), saved)["roles"][0]["total"], 16384)
            with self.assertRaises(RuntimeError):
                cb.save(p, {})
            profiles[0]["instructions"] = "changed"
            row = cb.build_plan("Team", profiles, server(), saved)["roles"][0]
            self.assertEqual(row["total"], 32768)
            self.assertIn("saved_role_changed", row["warnings"])
            self.assertEqual(cb.load("Team", "qwen4", "upstream"), {})

    def test_evidence_does_not_shrink_default(self):
        p = profile("architect")
        name, prompt, expected = cb.tb.role_tasks(p, 1)[0]
        report = {"format": cb.tb.FORMAT, "team": "Team", "alias": "qwen4",
                  "server": {"backend": "strata-cli", "context": 32768},
                  "status": "complete", "cases": 1, "output_cap": 1024,
                  "include_skills": False, "role_hashes": {"architect": cb.ab.hash_text(cb.tb.system_prompt(p, {}))},
                  "task_hashes": {"architect": {name: cb.ab.hash_text(prompt + json.dumps(expected, sort_keys=True))}},
                  "rows": [{"role": "architect", "task": name, "level": "compact", "status": "OK",
                            "prompt_hash": cb.ab.hash_text(cb.tb.user_prompt(prompt, 0)),
                            "score": {"exact": True}, "run": {"answer": json.dumps(expected), "prompt_tokens": 500}}]}
        evidence = cb.report_evidence(report, server(), "Team", [p])
        row = cb.build_plan("Team", [p], server(), evidence=evidence)["roles"][0]
        self.assertEqual(row["synthetic_floor"], 4596)
        self.assertEqual(row["total"], 32768)
        report["rows"][0]["run"]["finish_reason"] = "length"
        self.assertNotIn("architect", cb.report_evidence(report, server(), "Team", [p]))
        report["rows"][0]["run"]["finish_reason"] = "stop"
        report["rows"][0]["prompt_hash"] = "wrong"
        self.assertNotIn("architect", cb.report_evidence(report, server(), "Team", [p]))
        report["rows"][0]["prompt_hash"] = cb.ab.hash_text(cb.tb.user_prompt(prompt, 0))
        report["rows"][0]["run"]["answer"] = "{}"
        self.assertNotIn("architect", cb.report_evidence(report, server(), "Team", [p]))
        report["include_skills"] = True
        self.assertEqual(cb.report_evidence(report, server(), "Team", [p])["architect"]["status"],
                         "skill_hash_unverified")
        with self.assertRaises(ValueError):
            cb.report_evidence(report, server(), "Other", [p])

    def test_strata_does_not_probe_llama(self):
        import multi
        with mock.patch.object(multi, "inspect", return_value={"backend_kind": "strata-cli"}), \
             mock.patch.object(cb.ab, "_identity", return_value={"port": 8091, "context": 32768, "backend": "strata-cli"}), \
             mock.patch.object(cb.sm, "_llama_slot_properties") as probe:
            self.assertEqual(cb.server_info("qwen4")["capacity_status"], "configured_only")
            probe.assert_not_called()

    def test_policy_keeps_required_evidence_and_command(self):
        plan = cb.build_plan("Team", [profile("developer")], server())
        self.assertIn("Never silently discard", cb.policy_text(plan))
        with mock.patch.object(cb.sm, "career_team_launch_command", return_value="dreamteam --team Team 'task'"):
            args = cb.shlex.split(cb.launch_command({}, {}, plan))
        self.assertEqual(args[:3], ["dreamteam", "--team", "Team"])
        self.assertTrue(args[-1].startswith("task\n\nContext budgets"))

import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import team_benchmark as tb


def profile(key="developer"):
    return {"key": key, "description": "Code", "instructions": "Check", "skills": []}


class TeamBenchmarkTests(unittest.TestCase):
    def test_levels_preserve_identical_current_task(self):
        for _, size in tb.LEVELS:
            self.assertEqual(len(tb.archive(size)), size)
            self.assertTrue(tb.user_prompt("task", size).endswith("task"))
        self.assertEqual(tb.role_tasks(profile(), 1)[0][0], "seek-terminal")
        self.assertEqual(tb.role_tasks(profile("hr / career agent"), 1)[0][0], "ownership")
        self.assertEqual(tb.role_tasks(profile("оркестратор"), 1)[0][0], "role-handoff")

    def test_recommendation_requires_exact_and_measured_usage(self):
        def row(level, tokens, exact):
            return {"role": "r", "level": level, "status": "OK",
                    "elapsed_s": 1, "run": {"prompt_tokens": tokens}, "score": {"exact": exact}}
        rows = [row("compact", 100, False), row("medium", 500, True), row("expanded", 2000, True)]
        self.assertEqual(tb.summary(rows, ["r"], 1, 256)["r"]["recommendation"],
                         {"level": "medium", "observed_input_tokens_max": 500,
                          "observed_input_plus_output_cap": 756})
        self.assertIsNone(tb.summary(rows, ["r"], 2, 256)["r"]["recommendation"])
        self.assertIsNone(tb.summary([row("compact", None, True)], ["r"], 1, 256)["r"]["recommendation"])
        truncated = row("compact", 100, True)
        truncated["run"]["finish_reason"] = "length"
        self.assertIsNone(tb.summary([truncated], ["r"], 1, 256)["r"]["recommendation"])

    def test_distinct_profiles_keep_roster_order(self):
        with mock.patch.object(tb.sm, "resolve_team", return_value={
            "roles": [{"key": "b"}, {"key": "a"}, {"key": "b"}], "missing": [], "hidden": []}), \
             mock.patch.object(tb.sm, "agent_profiles", return_value=[profile("a"), profile("b")]):
            self.assertEqual([p["key"] for p in tb.profiles_for_team({}, {})], ["b", "a"])

    def test_sequential_requests_report_and_cancel(self):
        from contextlib import nullcontext
        with mock.patch.object(tb.rs, "_admission_lock", return_value=nullcontext()), tempfile.TemporaryDirectory() as td, \
             mock.patch.object(tb.core, "REPORTS", Path(td)), \
             mock.patch.object(tb.core, "prepare"), \
             mock.patch.object(tb.core, "atomic_json", side_effect=lambda p, d: p.write_text(json.dumps(d))), \
             mock.patch.object(tb.ab, "_identity", return_value={"port": 8091, "backend": "strata-cli"}), \
             mock.patch.object(tb.ab, "resource_snapshot", return_value={}), \
             mock.patch.object(tb.ab, "_chat", return_value={"answer": "{}", "prompt_tokens": 100}) as chat:
            report = tb.run("qwen", [profile("architect"), profile("hr / career agent")], "team", cases=1)
            self.assertEqual(report["status"], "complete")
            self.assertEqual(chat.call_count, 6)
            self.assertEqual([r["role"] for r in report["rows"]],
                             ["architect"] * 3 + ["hr / career agent"] * 3)
            self.assertEqual(json.loads(Path(report["report_path"]).read_text())["server"]["backend"], "strata-cli")
            stop = threading.Event()
            stop.set()
            report = tb.run("qwen", [profile()], "team", cases=1, cancel=stop)
            self.assertEqual(report["status"], "cancelled")
            self.assertEqual(chat.call_count, 6)

    def test_missing_skill_fails_without_model_call(self):
        p = dict(profile(), skills=["missing"])
        with mock.patch.object(tb.sm, "show", return_value={"error": "missing"}):
            with self.assertRaises(ValueError):
                tb.assigned_skills([p])


if __name__ == "__main__":
    unittest.main()

import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import agent_benchmark as ab


class AgentBenchmarkTests(unittest.TestCase):
    def profile(self):
        return {"name": "Developer", "description": "Code", "instructions": "Review"}

    def test_variants_and_strict_score(self):
        rows = ab.variants(self.profile(), {"audit": "Audit", "docs": "Docs"})
        self.assertEqual([r[0] for r in rows], ["baseline", "role", "role+skill:audit", "role+skill:docs", "role+all-skills"])
        self.assertNotIn("Review", rows[0][1])
        self.assertNotIn("Docs", rows[2][1])
        self.assertTrue(ab.score('{"x":1}', {"x": 1})["exact"])
        self.assertFalse(ab.score('{"x":true}', {"x": 1})["exact"])
        self.assertFalse(ab.score('{"x":1,"y":2}', {"x": 1})["exact"])
        self.assertFalse(ab.score("bad", {"x": 1})["exact"])
        self.assertFalse(ab.score('{"x":0,"x":1}', {"x": 1})["exact"])

    def test_truncated_exact_response_is_not_success(self):
        r = ab.response_score({"answer": '{"x":1}', "finish_reason": "length"}, {"x": 1})
        self.assertFalse(r["exact"])

    def test_report_errors_and_cancel(self):
        from contextlib import nullcontext
        with mock.patch.object(ab.rs, "_admission_lock", return_value=nullcontext()), tempfile.TemporaryDirectory() as td, mock.patch.object(ab.core, "REPORTS", Path(td)), \
             mock.patch.object(ab.core, "prepare"), \
             mock.patch.object(ab.core, "atomic_json", side_effect=lambda p, d: p.write_text(json.dumps(d))), \
             mock.patch.object(ab, "_identity", return_value={"port": 8091}), \
             mock.patch.object(ab, "_chat", side_effect=OSError("offline")):
            r = ab.run("model", self.profile(), {}, "android")
            self.assertEqual(r["status"], "failed")
            self.assertEqual(r["summary"]["baseline"]["errors"], 3)
            self.assertIsNone(r["summary"]["baseline"]["prompt_tokens"])
            stop = threading.Event()
            stop.set()
            r = ab.run("model", self.profile(), {}, "android", cancel=stop)
            self.assertEqual(r["status"], "cancelled")
            self.assertEqual(json.loads(Path(r["report_path"]).read_text())["rows"], [])

    def test_patch_score_is_in_memory_and_rejects_extra_files(self):
        _, before, after, _ = ab.PATCH_FIXTURES[0]
        name = next(iter(before))
        expected = {"__patch__": {"before": before, "after": after}}
        edit = {"file": name, "old": "fun error() { }", "new": "fun error() { locked = false }"}
        self.assertTrue(ab.score(json.dumps({"edits": [edit]}), expected)["exact"])
        self.assertFalse(ab.score(json.dumps({"edits": [dict(edit, file="../outside")]}), expected)["exact"])
        self.assertFalse(ab.score(json.dumps({"edits": [dict(edit, old="locked")]}), expected)["exact"])
        self.assertFalse(ab.score(json.dumps({"edits": [dict(edit, new="fun error() { locked = true }")]}), expected)["exact"])
        self.assertFalse(ab.score(json.dumps({"edits": [edit], "command": "anything"}), expected)["exact"])
        self.assertEqual(ab.suite_output("code-repair"), 768)
        self.assertEqual(ab.suite_output("android"), 256)

    def test_variant_names_do_not_collide_with_all_skill(self):
        names = [name for name, _ in ab.variants(self.profile(), {"all": "Skill", "other": "Other"})]
        self.assertEqual(len(names), len(set(names)))

    def test_only_managed_running_server(self):
        with mock.patch.object(ab.multi, "inspect", return_value={"managed": False, "alive": True, "state": "running"}):
            with self.assertRaises(RuntimeError):
                ab._identity("model")

if __name__ == "__main__":
    unittest.main()

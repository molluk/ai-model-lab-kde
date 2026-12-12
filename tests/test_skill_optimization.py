import tempfile
import unittest
from pathlib import Path
from unittest import mock

import skill_optimization as s

ORIGINAL = "---\nname: sample\ndescription: Example\n---\nOriginal body\n"
CANDIDATE = ORIGINAL.replace("Original body", "Revised body")


class SkillOptimizationTests(unittest.TestCase):
    def test_validate_and_diff(self):
        self.assertEqual(s.check_text("sample", ORIGINAL), ORIGINAL)
        with self.assertRaises(ValueError):
            s.check_text("different", ORIGINAL)
        self.assertIn("+Revised body", s.diff({"original": ORIGINAL, "candidate": CANDIDATE}))

    def test_version_snapshot(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(s, "_folder", return_value=Path(td)), \
             mock.patch.object(s, "current", return_value=({"key": "dev"}, ORIGINAL)):
            r = s.save("dev", "sample", s.ab.hash_text(ORIGINAL), CANDIDATE, "Improve error handling")
            self.assertEqual(s.load(r["id"]), r)
            self.assertEqual(s.history()[0]["id"], r["id"])
            with self.assertRaises(RuntimeError):
                s.save("dev", "sample", "stale", CANDIDATE, "reason")

    def test_quality_gate(self):
        def row(v, task, exact):
            return {"variant": v, "pair": [task, 0], "success": True, "exact": exact, "truncated": False,
                    "input_tokens": 10, "output_tokens": 10, "elapsed_s": 1}
        rows = [row("original", "a", False), row("candidate", "a", True),
                row("original", "b", True), row("candidate", "b", False)]
        self.assertEqual(s.verdict(rows, 2)["status"], "regression")
        rows[-1]["exact"] = True
        self.assertEqual(s.verdict(rows, 2)["status"], "observed_gain")
        self.assertEqual(s.verdict(rows[:-1], 2)["status"], "incomplete")
        self.assertEqual(s.verdict([rows[0], rows[0], rows[2], rows[3]], 2)["status"], "incomplete")
        rows[-1]["success"] = False
        self.assertEqual(s.verdict(rows, 2)["status"], "incomplete")

    def test_no_install(self):
        with mock.patch.object(s.sm, "import_skill") as install, tempfile.TemporaryDirectory() as td, \
             mock.patch.object(s, "_folder", return_value=Path(td)), \
             mock.patch.object(s, "current", return_value=({"key": "dev"}, ORIGINAL)):
            s.save("dev", "sample", s.ab.hash_text(ORIGINAL), CANDIDATE, "reason")
            install.assert_not_called()

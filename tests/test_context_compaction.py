import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context_compaction as c
import context_handoff as h


class CompactionTests(unittest.TestCase):
    def setUp(self):
        self.profiles = [{"key": "developer", "skills": []}]
        self.card = dict(h.template(self.profiles[0]), goal="Fix seek",
                         acceptance=["Tests pass"], constraints=["Keep API"],
                         evidence=["Seek.kt:17"], optional_context="Old notes " * 120 + "\n\nCurrent issue")

    def test_required_fields_unchanged(self):
        p = c.plan("Team", self.profiles, self.card, [0], "Obsolete log")
        self.assertLess(p["after_bytes"], p["before_bytes"])
        self.assertIsNone(p["token_savings"])
        self.assertIn("Current issue", p["compacted"]["optional_context"])
        for k in self.card:
            if k != "optional_context":
                self.assertEqual(p["compacted"][k], self.card[k])

    def test_explicit_archive_and_no_gain(self):
        for selected in ([], [True], [99], [1]):
            with self.assertRaises(ValueError):
                c.plan("Team", self.profiles, self.card, selected, "Reason")

    def test_private_round_trip_and_scope(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(c.sm, "_private_dir", return_value=Path(td)):
            p = c.save("Team", self.profiles, self.card, [0], "Obsolete")
            path = Path(td) / (p["id"] + ".json")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(c.restore("Team", self.profiles, p["compacted"], p["id"]), self.card)
            with self.assertRaises(ValueError):
                c.restore("Other", self.profiles, p["compacted"], p["id"])
            with self.assertRaises(ValueError):
                c.restore("Team", self.profiles, dict(p["compacted"], goal="Changed"), p["id"])

    def test_structured_context_not_split_and_duplicate_hint(self):
        self.assertEqual(len(c.blocks("note\n\n```\ncode\n\nmore\n```")), 1)
        self.assertTrue(c.blocks("same\n\nsame")[1]["duplicate"])
        self.assertEqual(c.blocks("first\n\n    indented")[1]["text"], "    indented")

    def test_pressure_unknown_and_verified(self):
        self.assertEqual(c.pressure({})["status"], "unknown")
        p = c.pressure({"configured_context": 32768, "largest_agent_context": 27000, "max_output": 4096})
        self.assertEqual(p["status"], "review_context")
        self.assertFalse(p["verified_slot"])
        self.assertTrue(c.pressure({"slot_context": 32768, "largest_agent_context": 10})["verified_slot"])

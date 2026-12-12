import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context_handoff as h


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.profiles = [{"key": "developer", "skills": ["studio-agent-handoff"]},
                         {"key": "reviewer", "skills": []}]
        self.card = dict(h.template(self.profiles[0]), goal="Repair seek",
                         acceptance=["Failure releases lock"], evidence=["SeekState.kt:complete"],
                         skills=["studio-agent-handoff"])

    def test_validate_and_render(self):
        result = h.render(self.card, self.profiles)
        self.assertIsNone(result["token_count"])
        self.assertIn("SeekState.kt:complete", result["text"])
        self.assertEqual(result["utf8_bytes"], len(result["text"].encode("utf-8")))
        self.assertNotIn("reviewer", result["text"])

    def test_reject_unknown_role_or_skill(self):
        with self.assertRaises(ValueError):
            h.validate(dict(self.card, recipient="unknown"), self.profiles)
        with self.assertRaises(ValueError):
            h.validate(dict(self.card, recipient="reviewer"), self.profiles)

    def test_require_goal_and_acceptance_no_truncation(self):
        for updates in ({"goal": ""}, {"acceptance": []}, {"optional_context": "x" * 24001}):
            with self.assertRaises(ValueError):
                h.validate(dict(self.card, **updates), self.profiles)

    def test_private_round_trip(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(h.sm, "_private_dir", return_value=Path(td)):
            path = h.save(self.card, self.profiles)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(h.read(path, self.profiles), self.card)
            self.assertNotEqual(h.save(self.card, self.profiles), path)

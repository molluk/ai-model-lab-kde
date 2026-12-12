import tempfile
import unittest
from pathlib import Path
from unittest import mock

import agent_memory as m
import context_handoff as h


class TechnicalMemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        def directory(*parts):
            path = root.joinpath(*parts)
            path.mkdir(parents=True, exist_ok=True, mode=0o700)
            return path
        patcher = mock.patch.object(m.sm, "_private_dir", side_effect=directory)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(m.sm, "memory_cards", return_value=[])
        self.personal = patcher.start()
        self.addCleanup(patcher.stop)
        self.card = dict(m.template("Peers"), date="2026-12-12", summary="VLC seek lock",
                         contribution="private contribution", evidence="SeekState.kt")
        self.profile = {"key": "developer", "skills": []}

    def test_review_and_project_isolation(self):
        identifier = m.add("Studio", "project", "Peers", self.card)
        self.assertEqual(m.search("Studio", "Peers", "developer", "VLC"), [])
        m.review("Studio", "project", "Peers", identifier, "accepted")
        row = m.search("Studio", "Peers", "developer", "VLC")[0]
        self.assertEqual(row["id"], identifier)
        self.assertEqual(row["scope"], "project")
        self.assertEqual(m.search("Studio", "Launcher", "developer", "VLC"), [])
        self.assertEqual(m.search("Other", "Peers", "developer", "VLC"), [])

    def test_shared_scope_requires_explicit_shared_marker(self):
        with self.assertRaises(ValueError):
            m.add("Studio", "team", "", self.card)
        identifier = m.add("Studio", "team", "", dict(self.card, project="shared"))
        m.review("Studio", "team", "", identifier, "accepted")
        rows = m.search("Studio", "Launcher", "developer", "VLC")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["scope"], "team")
        draft = dict(h.template(self.profile), goal="Repair VLC", acceptance=["Tests pass"])
        self.assertIn("SeekState.kt", m.attach("Studio", "Launcher", self.profile, draft,
                                             [("team", identifier)])["optional_context"])

    def test_career_is_never_read(self):
        with self.assertRaises(ValueError):
            m.available("Studio", "Peers", m.sm.HR_KEY)
        self.personal.assert_not_called()

    def test_personal_memory_exact_project_and_accepted(self):
        self.personal.return_value = [{"id": "a"*32, "status": "accepted", "card": self.card},
                                      {"id": "b"*32, "status": "candidate", "card": self.card},
                                      {"id": "c"*32, "status": "accepted", "card": dict(self.card, project="Launcher")}]
        self.assertEqual([r["id"] for r in m.search("Studio", "Peers", "developer", "VLC")], ["a"*32])

    def test_attach_revalidates_and_excludes_contribution(self):
        identifier = m.add("Studio", "project", "Peers", self.card)
        draft = dict(h.template(self.profile), goal="Repair VLC", acceptance=["Tests pass"])
        refs = [("project", identifier)]
        with self.assertRaises(ValueError):
            m.attach("Studio", "Peers", self.profile, draft, refs)
        m.review("Studio", "project", "Peers", identifier, "accepted")
        updated = m.attach("Studio", "Peers", self.profile, draft, refs)
        self.assertIn("SeekState.kt", updated["optional_context"])
        self.assertNotIn("private contribution", updated["optional_context"])
        self.assertEqual(updated["acceptance"], draft["acceptance"])
        self.assertEqual(draft["optional_context"], "")
        with self.assertRaises(ValueError):
            m.attach("Studio", "Launcher", self.profile, draft, refs)

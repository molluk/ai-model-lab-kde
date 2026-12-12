"""Offscreen regression checks for Skill Optimization draft ownership."""
import importlib.util
import os
import unittest
from unittest import mock

@unittest.skipUnless(importlib.util.find_spec("PySide6"), "PySide6 not installed")
class SkillOptimizationQtTests(unittest.TestCase):
    def setUp(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtWidgets import QApplication
        import gui
        self.gui = gui
        self.app = QApplication.instance() or QApplication(["skill-opt-test"])
        self.profiles = [{"key": "dev", "display_name": "Developer", "skills": ["alpha", "beta"]},
                         {"key": "review", "display_name": "Reviewer", "skills": ["alpha"]}]
        with mock.patch.object(gui.agent_benchmark, "ready_models", return_value=[]), \
             mock.patch.object(gui.QTimer, "singleShot"):
            self.dialog = gui.SkillOptimizationDialog(None, self.profiles)
        self.addCleanup(self.dialog.deleteLater)
        self.original = "---\nname: alpha\n---\nOriginal"
        self.dialog.loaded((self.profiles[0], self.original))

    def test_selection_change_preserves_draft_and_blocks_wrong_save(self):
        d = self.dialog
        d.draft.setPlainText("Unsaved text")
        d.skill.setCurrentIndex(1)
        self.assertEqual(d.draft.toPlainText(), "Unsaved text")
        with mock.patch.object(d, "run_job") as run:
            d.save()
            run.assert_not_called()
        d.role.setCurrentIndex(1)
        self.assertEqual(d.draft.toPlainText(), "Unsaved text")
        d.role.setCurrentIndex(0)
        self.assertEqual(d.selection(), ("dev", "alpha"))
        self.assertTrue(d.dirty())

    def test_saved_candidate_reopens_bound_to_role(self):
        d = self.dialog
        record = {"role": "review", "skill": "alpha", "original": self.original,
                  "candidate": self.original + "\nNew", "base_hash": "hash", "reason": "reason"}
        d.edit_record(record)
        self.assertEqual(d.loaded_selection, ("review", "alpha"))
        self.assertEqual(d.draft.toPlainText(), record["candidate"])
        self.assertFalse(d.dirty())

    def test_dirty_reject_requires_confirmation(self):
        d = self.dialog
        d.draft.setPlainText("Changed")
        with mock.patch.object(d, "allow_replace", return_value=False) as confirm:
            d.reject()
            confirm.assert_called_once()
            self.assertEqual(d.draft.toPlainText(), "Changed")

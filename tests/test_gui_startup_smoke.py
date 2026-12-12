"""Actual Qt startup regression for a real models.json with an 88-character alias.

This test is skipped in the stdlib-only CI matrix and executed in the dedicated
PySide6/offscreen job. No processes/models are started and no user data is read.
"""
from __future__ import annotations
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "PySide6 not installed")
class QtStartupSmokeTest(unittest.TestCase):
    def test_window_opens_with_invalid_legacy_alias(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        import core
        import custom_services
        import gui
        import multi

        app = QApplication.instance() or QApplication(["ai-model-lab-test"])
        bad = "uncensored-" + "very-long-ai-model-name-" * 5
        self.assertGreater(len(bad), 80)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "models.json"
            config.write_text(json.dumps({
                "version": "3.7",
                "model_root": str(root),
                "server_bin": "/does-not-exist/llama-server",
                "models": [
                    {"id": bad, "name": "Previously imported invalid model",
                     "path": str(root / "not-present.gguf"),
                     "context": 32768, "port": 8081,
                     "purpose": "Импортирован из Uncensored"},
                    {"id": "normal-model", "name": "Working profile",
                     "path": str(root / "valid.gguf"), "context": 32768,
                     "port": 8082, "purpose": "Code", "backend": "prism"}
                ],
            }), encoding="utf-8")
            settings = root / "settings.json"
            settings.write_text(json.dumps({
                "language": "ru", "logs_retention_days": 0, "reports_retention_days": 0,
                "backends": {
                    "prism": {"name": "PrismML", "server_bin": "/does-not-exist/prism/llama-server",
                              "library_dirs": [], "env": {}}
                }
            }), encoding="utf-8")
            data = root / "data"
            with mock.patch.object(core, "MODELS", config), \
                 mock.patch.object(core, "SETTINGS", settings), \
                 mock.patch.object(core, "DATA", data), \
                 mock.patch.object(core, "LOGS", data / "logs"), \
                 mock.patch.object(core, "REPORTS", data / "reports"), \
                 mock.patch.object(multi, "INSTANCES", data / "instances"), \
                 mock.patch.object(custom_services, "STATE_DIR", data / "custom_services"):
                window = gui.Window()
                try:
                    models = list(window.iter_model_items())
                    self.assertEqual(len(models), 2)
                    self.assertIn('backend', window.edit_fields)
                    self.assertEqual(window.edit_fields['backend'].currentData(), 'upstream')
                    normal_editor_item = next(
                        window.settings_tree.topLevelItem(i)
                        for i in range(window.settings_tree.topLevelItemCount())
                        if window.settings_tree.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole) == 'normal-model'
                    )
                    window.settings_tree.setCurrentItem(normal_editor_item)
                    self.assertEqual(window.edit_fields['backend'].currentData(), 'prism')
                    aliases = [item.data(0, Qt.ItemDataRole.UserRole)
                               for item in models]
                    self.assertIn(bad, aliases)
                    invalid_item = models[aliases.index(bad)]
                    self.assertIn("Исправить ID", invalid_item.text(2))
                    self.assertIsNotNone(invalid_item.parent())
                    self.assertTrue(hasattr(window, 'tab_lab'))
                    self.assertTrue(hasattr(window, 'tab_image_tools'))
                    self.assertTrue(hasattr(window, 'lab_history'))
                    self.assertGreaterEqual(window.tabs.count(), 7)
                    window.refresh_lab_dashboard()
                    window.refresh_status()
                finally:
                    window.exit_requested = True
                    window.close()
                    window.deleteLater()
            app.processEvents()


    def test_editor_scroll_and_backend_specific_fields(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtWidgets import QApplication, QScrollArea
        import core
        import custom_services
        import gui
        import multi
        import backend_manager

        app = QApplication.instance() or QApplication(["ai-model-lab-test"])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "data"
            ultra = backend_manager.ultra_profile(root / "Qwen4-35B-A3B-Ultra.strata")
            ultra["sampling"] = {"temp": 0.42, "custom": 99}
            llama = {"id": "llama", "name": "llama", "path": "/missing.gguf",
                     "context": 32768, "port": 8081, "gpu": "GPU-12345678-abcd"}
            config = root / "models.json"
            config.write_text(json.dumps({"models": [ultra, llama]}))
            settings = root / "settings.json"
            settings.write_text(json.dumps({"language": "ru", "logs_retention_days": 0,
                                           "reports_retention_days": 0}))
            inventory = [{"index": 0, "name": "RTX test", "uuid": llama["gpu"], "memory": "22 GiB"}]
            with mock.patch.object(core, "MODELS", config), \
                 mock.patch.object(core, "SETTINGS", settings), \
                 mock.patch.object(core, "DATA", data), \
                 mock.patch.object(core, "LOGS", data / "logs"), \
                 mock.patch.object(core, "REPORTS", data / "reports"), \
                 mock.patch.object(core, "port_open", return_value=False), \
                 mock.patch.object(multi, "INSTANCES", data / "instances"), \
                 mock.patch.object(multi, "gpu_inventory", return_value=inventory), \
                 mock.patch.object(custom_services, "STATE_DIR", data / "custom_services"):
                window = gui.Window()
                try:
                    window.show()
                    window.tabs.setCurrentWidget(window.tab_settings)
                    window.select_tree_alias(window.settings_tree, ultra["id"])
                    app.processEvents()
                    ef = window.edit_fields
                    tabs = window.editor_tabs
                    self.assertEqual([tabs.isTabVisible(i) for i in range(5)],
                                     [True, True, False, False, False])
                    self.assertFalse(tabs.findChildren(QScrollArea))
                    form = window.editor_basic_form
                    self.assertTrue(form.isRowVisible(ef["parallel"]))
                    self.assertFalse(form.isRowVisible(ef["match"]))
                    self.assertFalse(form.isRowVisible(ef["strata_profile"]))
                    self.assertEqual(ef["gpu"].itemData(1), "0")
                    self.assertEqual(window.collect_editor_model()["sampling"], ultra["sampling"])
                    self.assertNotIn("ngl", window.collect_editor_model())
                    self.assertFalse(window.editor_dirty)
                    bar = window.settings_scroll.verticalScrollBar()
                    bar.setValue(0)
                    self.assertGreater(bar.maximum(), 0)
                    for field in (ef["context"], ef["backend"], ef["gpu"].lineEdit()):
                        before = (ef["context"].value(), ef["backend"].currentData(),
                                  window.editor_gpu_value())
                        event = QWheelEvent(QPointF(3, 3), QPointF(3, 3), QPoint(),
                                            QPoint(0, -120), Qt.MouseButton.NoButton,
                                            Qt.KeyboardModifier.NoModifier,
                                            Qt.ScrollPhase.NoScrollPhase, False)
                        field.setFocus()
                        app.processEvents()
                        bar.setValue(0)
                        QApplication.sendEvent(field, event)
                        self.assertGreater(bar.value(), 0)
                        self.assertEqual(before, (ef["context"].value(), ef["backend"].currentData(),
                                                  window.editor_gpu_value()))
                    self.assertGreater(bar.value(), 0)
                    self.assertFalse(window.editor_dirty)

                    window.select_tree_alias(window.settings_tree, llama["id"])
                    app.processEvents()
                    self.assertEqual([tabs.isTabVisible(i) for i in range(5)],
                                     [True, False, True, True, True])
                    self.assertTrue(form.isRowVisible(ef["match"]))
                    self.assertEqual(window.editor_gpu_value(), llama["gpu"])
                    self.assertFalse(window.editor_dirty)

                    # Switching the runtime mode must not reveal llama.cpp knobs.
                    window.select_tree_alias(window.settings_tree, ultra["id"])
                    ef["strata_mode"].setCurrentIndex(ef["strata_mode"].findData("saved"))
                    self.assertTrue(form.isRowVisible(ef["strata_profile"]))
                    self.assertFalse(form.isRowVisible(ef["gpu"]))
                    self.assertFalse(form.isRowVisible(ef["parallel"]))
                    self.assertFalse(window.editor_strata_form.isRowVisible(ef["strata_kv"]))
                    window.editor_dirty = False
                finally:
                    window.exit_requested = True
                    window.close()
                    window.deleteLater()
            app.processEvents()


    def test_skill_manager_load_and_preview(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        import time
        from PySide6.QtWidgets import QApplication
        import gui
        import skill_manager

        app = QApplication.instance() or QApplication(["ai-model-lab-test"])
        def drain(dialog):
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                app.processEvents()
                if dialog.job is None:
                    return
                time.sleep(0.01)
            self.fail("Skill manager worker did not finish")

        library = {"library_dir": "/tmp/skills", "library": [
            {"name": "audit", "description": "Audit classes", "origin": "zip", "files": 1},
            {"name": "docs", "description": "Documentation", "origin": "folder", "files": 2}],
            "install": {"enabled": False}}
        with mock.patch.object(skill_manager, "library", return_value=library), \
             mock.patch.object(skill_manager, "show", return_value={"skill_md": "# Audit"}) as show:
            dialog = gui.SkillManagerDialog(None)
            try:
                dialog.show()
                app.processEvents()
                drain(dialog)
                self.assertEqual(dialog.table.rowCount(), 2)
                dialog.search.setText("audit")
                self.assertEqual(dialog.table.rowCount(), 1)
                dialog.table.selectRow(0)
                dialog.show_skill()
                drain(dialog)
                show.assert_called_once_with("audit")
                self.assertEqual(dialog.preview.toPlainText(), "# Audit")
            finally:
                dialog.close()
                dialog.deleteLater()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()

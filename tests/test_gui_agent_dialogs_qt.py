"""Qt smoke tests for new agent tool dialogs; no model/hub I/O."""
import importlib.util
import os
import unittest
from unittest import mock


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "PySide6 not installed")
class AgentDialogSmokeTests(unittest.TestCase):
    def test_dialog_buttons_without_running_model(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtWidgets import QApplication, QPushButton
        import gui
        app = QApplication.instance() or QApplication(["agent-dialog-smoke"])
        p = {"key": "developer", "name": "Developer", "display_name": "Developer",
             "description": "Code", "instructions": "Review", "skills": []}
        profiles = [p]
        team = {"name": "Studio", "roles": ["developer"]}
        cases = [
            (gui.AgentBenchmarkDialog, (None, p, set()), ["Запустить Benchmark", "Отменить Benchmark"]),
            (gui.TeamBenchmarkDialog, (None, profiles, "Studio"), ["Запустить Benchmark", "Открыть отчёт"]),
            (gui.TeamDeliveryBenchmarkDialog, (None, profiles, "Studio"), ["Запустить Benchmark", "Открыть отчёт"]),
            (gui.AgentAnalyticsDialog, (None,), ["Анализировать", "Открыть сохранённый отчёт"]),
            (gui.TeamBuilderDialog, (None,), ["Полный состав разработки", "Пресеты студии", "Убрать дубли команд"]),
            (gui.ContextBudgetDialog, (None, {}, team, profiles), ["Копировать JSON-план", "Копировать инструкцию"]),
            (gui.ContextHandoffDialog, (None, profiles, "Studio", []), ["Подобрать Skills", "Сократить контекст"]),
            (gui.ResourceSchedulerDialog, (None,), ["Проверить ресурсы", "Калибровать"]),
            (gui.ModelSwitchDialog, (None,), ["Проверить переключение", "Открыть журнал"]),
            (gui.DreamTeamIntegrationDialog, (None, "Studio"), ["Проверить план", "Остановить тестовую сессию"]),
            (gui.SkillOptimizationDialog, (None, profiles), ["Загрузить кандидат из файла", "Запустить A/B тест"]),
            (gui.AgentMemoryManagerDialog, (None, "Studio", profiles), ["Поиск", "Добавить карточку"]),
        ]
        with mock.patch.object(gui, "QTimer"), \
             mock.patch.object(gui.agent_benchmark, "ready_models", return_value=[]), \
             mock.patch.object(gui.core, "config", return_value={"models": []}):
            for cls, args, labels in cases:
                with self.subTest(dialog=cls.__name__):
                    d = cls(*args)
                    try:
                        actual = {b.text() for b in d.findChildren(QPushButton)}
                        for label in labels:
                            self.assertIn(gui.T(label), actual)
                    finally:
                        d.deleteLater()
            app.processEvents()

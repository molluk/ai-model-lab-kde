#!/usr/bin/env python3
"""Developer acceptance: static contracts and opt-in isolated Qt widget smoke."""
from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent


def window_methods(source):
    tree = ast.parse(source)
    window = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'Window')
    return {node.name for node in window.body if isinstance(node, ast.FunctionDef)}


def contract_errors(root, routes, groups, methods):
    errors = []
    attrs = [attribute for _, attribute, _ in routes]
    if len(attrs) != len(set(attrs)) or len({key for key, _, _ in routes}) != len(routes):
        errors.append('Duplicate route')
    for _, entries in groups:
        for _, handler in entries:
            if handler not in methods:
                errors.append('Missing agent action: ' + handler)
    gui = (root / 'gui.py').read_text(encoding='utf-8')
    install = (root / 'install.sh').read_text(encoding='utf-8')
    preflight = (root / 'release_preflight.py').read_text(encoding='utf-8')
    for attribute in attrs:
        if f'self.{attribute} = ' not in gui:
            errors.append('Missing route widget: ' + attribute)
    for path in sorted(root.glob('ui_*.py')):
        if path.name == 'ui_acceptance.py':
            continue
        if path.name not in install or path.name not in preflight:
            errors.append('Missing installation/preflight entry: ' + path.name)
    return errors


def static_check(root=ROOT):
    import ui_routes
    import ui_agent_view
    import release_preflight

    release_preflight.check_source(root)
    methods = window_methods((root / 'gui.py').read_text(encoding='utf-8'))
    errors = contract_errors(root, ui_routes.ROUTES, ui_agent_view.GROUPS, methods)
    if errors:
        raise RuntimeError('\n'.join(errors))
    print(f'STATIC OK: {len(methods)} Window methods; {len(ui_routes.ROUTES)} routes; installation/preflight')


def qt_child(mode):
    # Only the parent-created isolated fixture may run this routine.
    if os.environ.get('AI_LAB_ACCEPTANCE_ROOT') != str(ROOT) or not (ROOT / '.acceptance-fixture').is_file():
        raise RuntimeError('Qt smoke must run in its isolated fixture')
    from contextlib import ExitStack
    from unittest.mock import patch
    import gui
    import core
    import ui_routes
    import ui_monitor
    import ui_view_mode
    import ui_theme

    app = gui.QApplication([])
    app.setApplicationName('AI Model Lab acceptance')
    prefs = gui.QSettings('AI Model Lab Local', 'AI Model Lab UI')
    prefs.setValue(ui_theme.SETTINGS_KEY, mode if mode != 'classic' else 'dark')
    prefs.setValue(ui_view_mode.SETTINGS_KEY, 'simple')
    prefs.sync()
    original = core.MODELS.read_bytes()
    original_settings = core.settings()
    slot_errors = []
    sys.excepthook = lambda kind, value, trace: slot_errors.append(f'{kind.__name__}: {value}')
    with ExitStack() as stack:
        stack.enter_context(patch.object(ui_monitor.SnapshotPoller, 'request', return_value=False))
        stack.enter_context(patch.object(gui.multi, 'gpu_inventory', return_value=[]))
        for name in ('setup_tray', 'apply_retention_cleanup', 'check_auto_cache_cleanup', 'poll_career_sources'):
            stack.enter_context(patch.object(gui.Window, name, return_value=None))
        window = gui.Window()
        try:
            window.show()
            app.processEvents()
            preview = mode != 'classic'
            assert window._sidebar_preview == preview
            assert window.tabs.count() == (9 if preview else 7)
            for route, _, _ in ui_routes.ROUTES:
                expected = preview or route not in ('overview', 'agents')
                assert ui_routes.navigate(window, route) == expected, route
                if expected:
                    assert ui_routes.current_route(window) == route
            # Force Qt's native paint path, not just QWidget construction.
            assert ui_routes.navigate(window, 'lab')
            window.lab_chart.set_samples([{'seconds': 0, 'gpu_percent': 15},
                                          {'seconds': 1, 'gpu_percent': 75}], 'gpu_percent')
            assert callable(window.lab_chart.metric), 'Qt paint-device method shadowed'
            assert not window.lab_chart.grab().isNull()
            window.graph_gpu.add(15)
            window.graph_gpu.add(75)
            assert not window.graph_gpu.grab().isNull()
            window.graph_cpu.add(25)
            window.graph_cpu.add_gap()
            window.graph_cpu.add(70)
            assert not window.graph_cpu.grab().isNull()
            cpu = {'util': 50, 'logical_count': 2, 'frequency_avg_mhz': 2500,
                   'temperature_max_c': 55, 'temperatures': [], 'cores': [
                       {'index': 0, 'util': 80, 'mhz': 3000, 'frequency_source': 'cpufreq'},
                       {'index': 1, 'util': 20, 'mhz': 2000, 'frequency_source': 'proc_cpuinfo'}]}
            dialog = gui.CpuMonitorDialog(window)
            dialog.refresh(cpu, [cpu, {}, cpu])
            assert dialog.table.rowCount() == 2
            assert list(dialog.util_plot.samples) == [50, None, 50]
            dialog.selector.setCurrentIndex(1)
            assert list(dialog.thread_plot.samples) == [20, None, 20]
            dialog.refresh(cpu, [cpu, {}], 'fixture failure')
            assert dialog.table.item(0, 1).text() == '—'
            assert not dialog.grab().isNull()
            dialog.close()
            history = gui.ResourceHistoryDialog(window, window._telemetry_archive)
            history.set_report(None)
            history.plot.set_samples([{'seconds': 15, 'cpu_percent': 30},
                                      {'seconds': 60, 'cpu_percent': 80}],
                                     'cpu_percent', gap_seconds=22.5)
            assert not history.plot.grab().isNull()
            assert history.period.findData(604800) >= 0
            assert not history.export_button.isEnabled()
            history.set_report(core.REPORTS / 'fixture' / 'summary.json')
            assert history.period.currentData() == -1
            history.close()
            app.processEvents()
            assert ui_routes.navigate(window, 'models')
            items = {item.data(0, gui.Qt.ItemDataRole.UserRole): item for item in window.iter_model_items()}
            assert set(items) == {'test-a', 'test-b'}, 'profiles missing from model tree'
            assert items['test-a'].parent().data(0, gui.FOLDER_ROLE) == gui.FAVORITES_FOLDER
            assert items['test-a'].text(0) == '★'
            assert window.model_logs_splitter.count() == 2
            assert window.reports_splitter.count() == 2
            window.populate_model_tree()
            assert {item.data(0, gui.Qt.ItemDataRole.UserRole) for item in window.iter_model_items()} == set(items)
            assert window.tree.topLevelItem(0).data(0, gui.FOLDER_ROLE) == gui.FAVORITES_FOLDER
            assert window.bench_v2_models.count() == 2
            window.select_all_benchmark_v2()
            assert len(window.selected_benchmark_aliases()) == 2
            window.clear_benchmark_v2_selection()
            assert not window.selected_benchmark_aliases()
            if preview:
                window.show_test_page('prepare')
                alias = window.benchmark_experiment_alias()
                assert alias
                window.edit_benchmark_experiment('context', '65536')
                window.show_benchmark_experiment()
                assert window.experiment_fields['context'].text() == '65536'
                a, b = 'GPU-0123456789abcdef', 'GPU-fedcba9876543210'
                rows = [{'uuid': uuid, 'index': i, 'name': 'Fixture GPU',
                         'free_mib': 8000, 'total_mib': 12000} for i, uuid in enumerate((a, b))]
                picker = gui.PlacementPickerDialog(window, rows, {})
                assert not picker.apply_button.isEnabled()
                for device in picker.devices:
                    device.setCurrentIndex(device.findData(a))
                assert not picker.apply_button.isEnabled()
                picker.devices[1].setCurrentIndex(picker.devices[1].findData(b))
                assert picker.apply_button.isEnabled()
                picker.weights[0].setValue(2)
                picker.apply_placement()
                assert picker.selection['placement_gpus'] == a + ',' + b
                assert picker.selection['placement_tensor_split'] == '2,1'
                missing = gui.PlacementPickerDialog(window, rows[:1], picker.selection)
                assert not missing.apply_button.isEnabled()
                missing.clear_placement()
                assert not any(missing.selection.values())
                advanced = window.bench_v2_advanced_group.isChecked()
                timeout = window.bench_v2_request_timeout.value()
                window.bench_v2_long_context.setCurrentIndex(window.bench_v2_long_context.findData(131072))
                for value in ('expert', 'simple'):
                    window.view_mode_combo.setCurrentIndex(window.view_mode_combo.findData(value))
                    assert window._model_expert == (value == 'expert')
                    assert window.bench_v2_advanced_group.isChecked() == advanced
                    assert window.bench_v2_request_timeout.value() == timeout
                    assert window.bench_v2_long_context.currentData() == 131072
                    assert window.experiment_fields['context'].text() == '65536'
                assert window._applied_theme == mode
                assert prefs.value(ui_view_mode.SETTINGS_KEY) == 'simple'
                window.show_test_page('progress')
                assert window.test_workspace.currentWidget() is window.test_progress_page
                window.show_test_page('classic')
                assert window.test_workspace.currentWidget() is window.test_classic_page
                window.toggle_navigation_preview()
                assert window.navigation_panel.isHidden()
                window.toggle_navigation_preview()
                assert not window.navigation_panel.isHidden()
                window._service_monitor_errors.discard('builtins')
                window.update_builtin_services({'comfy': 'external'})
                assert not window.service_buttons['comfy'].isEnabled()
                assert window.media_comfy_open.isEnabled()
                window.resize(980, 700)
                app.processEvents()
                window.resize(1700, 1000)
                app.processEvents()
            # A separate process may update a profile after the GUI opened.
            # The GUI must refuse a stale write, without replacing the on-disk favorite.
            stale = json.loads(original)
            external = json.loads(original)
            external['models'][1]['favorite'] = True
            try:
                core.atomic_json(core.MODELS, external)
                with patch.object(gui.QMessageBox, 'warning', return_value=None):
                    assert not window.persist_profiles(stale)
                assert core.config() == external
            finally:
                core.MODELS.write_bytes(original)
            assert core.MODELS.read_bytes() == original, 'model configuration changed'
            current_settings = core.settings()
            # Column width persistence is an independent UI preference.
            current_settings.pop('ui_columns', None)
            original_settings.pop('ui_columns', None)
            assert current_settings == original_settings, 'runtime settings changed'
            assert not slot_errors, slot_errors
            print('QT SMOKE OK:', mode)
        finally:
            window.exit_requested = True
            window.close()
            app.processEvents()


def qt_child_command(mode):
    return [sys.executable, '-c', 'import sys; import ui_acceptance; ui_acceptance.qt_child(sys.argv[1])', mode]


def qt_check(root=ROOT):
    if not any(importlib.util.find_spec(name) for name in ('PySide6', 'PyQt6')):
        raise RuntimeError('Qt6 bindings unavailable; install PySide6 or PyQt6')
    for mode in ('classic', 'dark', 'light'):
        with tempfile.TemporaryDirectory(prefix='ai-lab-ui-acceptance-') as directory:
            fixture = Path(directory) / 'lab'
            fixture.mkdir()
            for path in root.glob('*.py'):
                if not path.is_symlink():
                    shutil.copy2(path, fixture / path.name)
            shutil.copytree(root / 'locales', fixture / 'locales')
            profile = {'id': 'test-a', 'name': 'Test A', 'path': 'fixture.gguf', 'context': 32768, 'port': 18080, 'favorite': True}
            data = {'model_root': str(fixture), 'models': [profile, dict(profile, id='test-b', name='Test B', port=18081, favorite=False)]}
            (fixture / 'models.json').write_text(json.dumps(data), encoding='utf-8')
            (fixture / 'settings.json').write_text(json.dumps({'language': 'ru', 'logs_retention_days': 0, 'reports_retention_days': 0}), encoding='utf-8')
            (fixture / 'services.json').write_text('{"services": []}', encoding='utf-8')
            (fixture / '.acceptance-fixture').touch()
            home = Path(directory) / 'home'
            home.mkdir()
            env = {key: value for key, value in os.environ.items() if not key.startswith(('AI_LAB_', 'DREAMTEAM_', 'LLAMA_ARG_', 'PYTHONPATH', 'PYTHONHOME', 'PYTHONOPTIMIZE'))}
            env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / 'config'), XDG_DATA_HOME=str(home / 'data'),
                       XDG_CACHE_HOME=str(home / 'cache'), QT_QPA_PLATFORM='offscreen',
                       AI_LAB_ACCEPTANCE_ROOT=str(fixture), AI_LAB_STATE_DIR=str(fixture), AI_LAB_UI_PREVIEW='0' if mode == 'classic' else '1')
            subprocess.run(qt_child_command(mode),
                           cwd=fixture, env=env, check=True, timeout=90)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qt', action='store_true', help='also run isolated Qt smoke; no live services')
    args = parser.parse_args()
    static_check()
    if args.qt:
        qt_check()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

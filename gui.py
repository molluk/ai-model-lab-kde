#!/usr/bin/env python3
"""AI Model Lab KDE — Qt6 frontend for standalone local AI laboratory."""
from __future__ import annotations
import json
import copy
import math
import os
import codecs
import sys
import shutil
import subprocess
import threading
import time
from pathlib import Path
from collections import deque

try:
    from PySide6.QtCore import Qt, QThread, Signal, QTimer, QProcess, QProcessEnvironment, QPoint, QObject, QEvent, QSettings
    from PySide6.QtGui import QPainter, QColor, QPen, QFont, QDesktopServices, QTextCursor, QIcon, QAction, QBrush, QPainterPath, QLinearGradient
    from PySide6.QtWidgets import (
        QApplication, QMainWindow, QWidget, QLabel, QPushButton, QVBoxLayout,
        QHBoxLayout, QGridLayout, QTabWidget, QTreeWidget, QTreeWidgetItem, QGroupBox,
        QComboBox, QLineEdit, QSpinBox, QFileDialog, QMessageBox, QTextEdit, QSplitter,
        QTableWidget, QTableWidgetItem, QHeaderView, QFormLayout, QAbstractItemView,
        QScrollArea, QCheckBox, QDoubleSpinBox, QSystemTrayIcon, QMenu, QDialog, QPlainTextEdit, QDialogButtonBox, QStyle, QToolButton, QInputDialog, QWidgetAction, QListWidget, QListWidgetItem, QProgressBar
    )
    from PySide6.QtCore import QUrl
except ImportError:
    try:
        from PyQt6.QtCore import Qt, QThread, pyqtSignal as Signal, QTimer, QProcess, QProcessEnvironment, QUrl, QPoint, QObject, QEvent, QSettings
        from PyQt6.QtGui import QPainter, QColor, QPen, QFont, QDesktopServices, QTextCursor, QIcon, QAction, QBrush, QPainterPath, QLinearGradient
        from PyQt6.QtWidgets import (
            QApplication, QMainWindow, QWidget, QLabel, QPushButton, QVBoxLayout,
            QHBoxLayout, QGridLayout, QTabWidget, QTreeWidget, QTreeWidgetItem, QGroupBox,
            QComboBox, QLineEdit, QSpinBox, QFileDialog, QMessageBox, QTextEdit, QSplitter,
            QTableWidget, QTableWidgetItem, QHeaderView, QFormLayout, QAbstractItemView,
            QScrollArea, QCheckBox, QDoubleSpinBox, QSystemTrayIcon, QMenu, QDialog, QPlainTextEdit, QDialogButtonBox, QStyle, QToolButton, QInputDialog, QListWidget, QListWidgetItem, QProgressBar
        )
    except ImportError:
        print('Qt6 Python required. On CachyOS/Arch run: sudo pacman -S pyside6', file=sys.stderr)
        raise SystemExit(2)

import core
import ui_monitor
import telemetry_history
import ui_routes
import ui_overview
import ui_model_view
import ui_agent_view
import ui_team_view
import ui_test_view
import ui_compare_view
import ui_service_view
import ui_view_mode
import ui_theme
from gui_diagnostics import GuiDiagnostics
from gui_load import GuiLoadPlan
from model_details import ModelDetailsCache
import multi
import backend_manager
import model_catalog
import model_maintenance
import model_folders
import model_dashboard
import artifact_cleanup
import cache_scheduler
import offline_client
import client_launcher
import custom_services
import agent_tools
import skill_manager
import shutdown_manager
import runtime_recovery
import runtime_isolation
import service_browser
import image_tools
import agent_benchmark
import team_benchmark
import team_delivery_benchmark
import agent_analytics
import context_budget
import context_handoff
import skill_selector
import agent_memory
import context_compaction
import resource_scheduler
import model_switch
import adaptive_resources
import auto_tune
import benchmark_experiments as experiments
import experiment_library
import experiment_comparison
import gpu_telemetry
import dreamteam_integration
import skill_optimization
import pi_bridge_manager
import version_info
from i18n import T, set_language, get_language, available_languages

COLORS = {
    'bg': '#111723', 'surface': '#1a2333', 'panel': '#222d40', 'line': '#33445d', 'text': '#e9f0fb',
    'muted': '#a1b4cf', 'accent': '#62a9ff', 'good': '#63d6ac', 'warn': '#ffc578', 'bad': '#e58f9b'
}
STYLE = f'''
QMainWindow,QWidget {{ background:{COLORS['bg']};color:{COLORS['text']};font-size:13px; }}
QLabel#Header {{ font-size:24px;font-weight:700; }}
QLabel#Subheader {{ font-size:13px;color:{COLORS['muted']}; }}
QGroupBox {{ border:1px solid {COLORS['line']};border-radius:10px;margin-top:16px;padding:12px;
           background:{COLORS['surface']};font-weight:600; }}
QGroupBox::title {{ subcontrol-origin:margin;left:12px;padding:0 6px; }}
QPushButton,QToolButton {{ background:{COLORS['panel']};border:1px solid {COLORS['line']};
             padding:8px 13px;border-radius:7px;min-height:21px; }}
QPushButton:hover,QToolButton:hover {{ background:#324563;border-color:{COLORS['accent']}; }}
QPushButton:disabled,QToolButton:disabled {{ color:#6e7d93;background:#202736;border-color:#253449; }}
QPushButton#Primary {{ background:#245e9a;border:1px solid #438de1;font-weight:700; }}
QPushButton#Danger {{ background:#63333b;border:1px solid #ae5364; }}
QPushButton#Slim {{ padding:5px 10px; min-height:18px; font-size:12px; border-radius:6px; }}
QTabWidget::pane {{ border:1px solid {COLORS['line']};border-radius:8px; }}
QTabBar::tab {{ padding:11px 17px;background:{COLORS['surface']};color:{COLORS['muted']}; }}
QTabBar::tab:selected {{ color:white;background:#2a405c;border-bottom:2px solid #62a9ff; }}
QTreeWidget,QTableWidget,QTextEdit,QPlainTextEdit,QLineEdit,QComboBox,QSpinBox,QDoubleSpinBox {{ background:#141e2b;
        border:1px solid #31415a;border-radius:6px;padding:5px;selection-background-color:#2b6197; }}
QHeaderView::section {{ background:#25344a;color:#dfe9f7;border-right:2px solid #56708c;
                           border-bottom:2px solid #56708c;padding:8px; }}
QTreeWidget::item {{ border-right:1px solid #2b3e57;border-bottom:1px solid #25364b; }}
QTreeWidget::item:selected {{ background:#235b94;color:#ffffff;border-bottom:1px solid #83c6ff; }}
QTreeWidget::item:selected:!active {{ background:#285176;color:#ffffff;border-bottom:1px solid #6eaddd; }}
QTreeWidget::item:hover:!selected {{ background:#223950; }}
QScrollBar:vertical {{ background:#1e2a3a;width:10px; }}
QScrollBar::handle:vertical {{ background:#536983;border-radius:4px; }}
QScrollBar:horizontal {{ background:#1e2a3a;height:10px; }}
QScrollBar::handle:horizontal {{ background:#536983;border-radius:4px; }}
'''


_ACTIVE_THEME = 'dark'


def theme_color(value):
    return ui_theme.color(value, _ACTIVE_THEME)


def theme_css(value):
    return ui_theme.stylesheet(value, _ACTIVE_THEME)


def btn(text, callback, primary=False, danger=False, slim=False):
    b = QPushButton(text)
    names = []
    if primary:
        names.append('Primary')
    if danger:
        names.append('Danger')
    if slim:
        names.append('Slim')
    if names:
        b.setObjectName(' '.join(names))
        # fallback for styles that rely on substring matching
        b.setProperty('class', ' '.join(names))
    b.clicked.connect(callback)
    return b


def slim_btn(text, callback, primary=False, danger=False):
    b = btn(text, callback, primary=primary, danger=danger)
    b.setProperty('slim', True)
    b.setStyleSheet('padding:5px 10px; min-height:18px; font-size:12px; border-radius:6px;')
    return b


def cell(text):
    item = QTableWidgetItem(str(text if text is not None else '—'))
    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
    return item


class Worker(QThread):
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            self.done.emit(str(self.fn()))
        except Exception as exc:
            self.failed.emit(f'{type(exc).__name__}: {exc}')


def panel_splitter(parent, key, widgets, sizes, orientation=Qt.Orientation.Vertical):
    """Resizable independent panes; store only UI preferences, not model config."""
    splitter = QSplitter(orientation, parent)
    splitter.setObjectName(key)
    splitter.setChildrenCollapsible(False)
    splitter.setHandleWidth(8)
    splitter.setStyleSheet(theme_css('QSplitter::handle { background:#384e68; } QSplitter::handle:hover { background:#69b6ff; }'))
    for widget in widgets:
        splitter.addWidget(widget)
    splitter.setSizes(sizes)
    prefs = QSettings('AI Model Lab Local', 'AI Model Lab UI')
    stored = prefs.value('splitters/' + key)
    if stored is not None:
        splitter.restoreState(stored)
    splitter.splitterMoved.connect(lambda *_: prefs.setValue('splitters/' + key, splitter.saveState()))
    return splitter


class Sparkline(QWidget):
    """Bounded live history; painting never polls the hardware."""
    COLORS = {'CPU': '#6bc5ff', 'GPU': '#63d6ac', 'VRAM': '#e58f9b', 'RAM': '#b99aff', 'GPU °C': '#ffc578', 'GPU W': '#62a9ff'}

    def __init__(self, title, unit, max_value=None):
        super().__init__()
        self.title = title
        self.unit = unit
        self.maximum = max_value
        self.samples = deque(maxlen=60)
        self.setMinimumSize(185, 110)
        self.setMaximumHeight(150)

    def add(self, value):
        if value is not None:
            try:
                value = float(value)
            except (ValueError, TypeError):
                return
            if math.isfinite(value) and value >= 0:
                self.samples.append(value)
                self.update()

    def add_gap(self):
        self.samples.append(None)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(theme_color('#1a2333')))
        accent = QColor(theme_color(self.COLORS.get(self.title, '#69b6ff')))
        muted = QColor(theme_color('#aec4df'))
        p.setPen(muted)
        p.setFont(QFont('Sans', 9))
        p.drawText(12, 19, self.title)
        values = list(self.samples)
        valid = [v for v in values if v is not None]
        value = '—' if not values or values[-1] is None else f'{values[-1]:.1f} {self.unit}'
        p.setFont(QFont('Sans', 10, QFont.Weight.DemiBold))
        p.setPen(accent)
        p.drawText(self.width() - 12 - p.fontMetrics().horizontalAdvance(value), 19, value)
        left, top, right, bottom = 36, 35, self.width() - 12, self.height() - 17
        vmax = max(self.maximum or (max(valid) * 1.12 if valid else 1), 0.1)
        p.setFont(QFont('Sans', 8))
        for fraction in (0, .5, 1):
            y = int(bottom - fraction * (bottom - top))
            p.setPen(QPen(QColor(theme_color('#384e68')), 1, Qt.PenStyle.DotLine))
            p.drawLine(left, y, right, y)
            p.setPen(muted)
            p.drawText(4, y + 3, f'{fraction * vmax:g}')
        if not valid:
            p.drawText(left + 6, top + 15, '—')
            return
        segments = []
        current = []
        for i, v in enumerate(values):
            if v is None:
                if current:
                    segments.append(current)
                    current = []
                continue
            current.append((right - (right - left) * (len(values)-1-i) / max(1, self.samples.maxlen-1),
                            bottom - min(v / vmax, 1) * (bottom - top)))
        if current:
            segments.append(current)
        gradient = QLinearGradient(0, top, 0, bottom)
        upper = QColor(accent)
        upper.setAlpha(82)
        lower = QColor(accent)
        lower.setAlpha(4)
        gradient.setColorAt(0, upper)
        gradient.setColorAt(1, lower)
        for points in segments:
            line = QPainterPath()
            line.moveTo(*points[0])
            for point in points[1:]:
                line.lineTo(*point)
            area = QPainterPath(line)
            area.lineTo(points[-1][0], bottom)
            area.lineTo(points[0][0], bottom)
            area.closeSubpath()
            p.fillPath(area, QBrush(gradient))
            p.setPen(QPen(accent, 2))
            p.drawPath(line)
            p.setBrush(accent)
            p.drawEllipse(int(points[-1][0])-2, int(points[-1][1])-2, 5, 5)



def cpu_summary(cpu):
    if not cpu:
        return 'CPU: —'
    def fmt(value, unit):
        return f'{value:.1f}{unit}' if value is not None else '—'
    return (f"CPU {fmt(cpu.get('util'), '%')} · {cpu.get('logical_count', '—')} " +
            T('логических процессоров') + '\n' +
            fmt(cpu.get('frequency_avg_mhz'), ' MHz') + ' · ' +
            fmt(cpu.get('temperature_max_c'), ' °C'))


class PlacementPickerDialog(QDialog):
    """Local inventory snapshot; writes no profile and starts no model."""
    def __init__(self, parent, rows, values):
        super().__init__(parent)
        self.setWindowTitle(T('Распределение модели между GPU'))
        self.resize(650, 310)
        self.selection = None
        layout = QVBoxLayout(self)
        note = QLabel(T('Свободная VRAM — снимок на момент открытия. Веса относительные, не объём памяти. Первый GPU — основной для row.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        self.devices = [QComboBox(), QComboBox()]
        self.weights = [QSpinBox(), QSpinBox()]
        selected = values.get('placement_gpus', '').split(',')
        weights = values.get('placement_tensor_split', '').split(',')
        for index, (picker, weight) in enumerate(zip(self.devices, self.weights)):
            picker.addItem(T('Выбери GPU'), '')
            for row in rows:
                label = f"GPU {row['index']} · {row['name']} · {row['free_mib']}/{row['total_mib']} MiB"
                picker.addItem(label, row['uuid'])
                picker.setItemData(picker.count() - 1, row['uuid'], Qt.ItemDataRole.ToolTipRole)
            uuid = selected[index] if len(selected) == 2 else ''
            # Missing historical UUID is visible but never silently remapped.
            if uuid and picker.findData(uuid) < 0:
                picker.addItem(T('GPU недоступен: ') + uuid, '')
                picker.setCurrentIndex(picker.count() - 1)
            else:
                picker.setCurrentIndex(max(0, picker.findData(uuid)))
            weight.setRange(1, 9999)
            raw = weights[index] if len(weights) == 2 else ''
            weight.setValue(int(raw) if raw.isascii() and raw.isdigit() and len(raw) <= 4
                            and 1 <= int(raw) <= 9999 else 1)
            row_widget = QWidget()
            row_layout = QHBoxLayout(row_widget)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.addWidget(picker, 1)
            row_layout.addWidget(QLabel(T('Вес')))
            row_layout.addWidget(weight)
            form.addRow(f"CUDA{index}", row_widget)
        self.mode = QComboBox()
        self.mode.addItems(['layer', 'row'])
        self.mode.setCurrentText(values.get('placement_split_mode') or 'layer')
        form.addRow('Split mode', self.mode)
        layout.addLayout(form)
        self.hint = QLabel('')
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.apply_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.apply_button.setText(T('Применить к тесту'))
        reset = buttons.addButton(T('Убрать GPU split'), QDialogButtonBox.ButtonRole.ResetRole)
        reset.clicked.connect(self.clear_placement)
        buttons.accepted.connect(self.apply_placement)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        for picker in self.devices:
            picker.currentIndexChanged.connect(self.update_validity)
        self.update_validity()

    def update_validity(self, *_):
        first, second = (picker.currentData() for picker in self.devices)
        valid = bool(first and second and first != second)
        self.apply_button.setEnabled(valid)
        self.hint.setText(T('Параметры только для эксперимента.') if valid
                          else T('Выбери две разные доступные GPU.'))

    def clear_placement(self):
        self.selection = {key: '' for key in experiments.PLACEMENT_FIELDS}
        self.accept()

    def apply_placement(self):
        first, second = (picker.currentData() for picker in self.devices)
        if not first or not second or first == second:
            return
        self.selection = {'placement_gpus': first + ',' + second,
                          'placement_split_mode': self.mode.currentText(),
                          'placement_tensor_split': ','.join(str(w.value()) for w in self.weights)}
        self.accept()


class CpuMonitorDialog(QDialog):
    """Read-only view of the existing single-flight resource snapshots."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(T('Мониторинг CPU'))
        self.resize(850, 650)
        self.history = []
        layout = QVBoxLayout(self)
        self.summary = QLabel('—')
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        charts = QGridLayout()
        self.util_plot = Sparkline('CPU', '%', 100)
        self.freq_plot = Sparkline(T('Частота CPU'), 'GHz')
        self.temp_plot = Sparkline(T('Температура CPU'), '°C', 100)
        self.thread_plot = Sparkline(T('Выбранный поток'), '%', 100)
        for i, graph in enumerate((self.util_plot, self.freq_plot, self.temp_plot, self.thread_plot)):
            charts.addWidget(graph, i // 2, i % 2)
        layout.addLayout(charts)
        row = QHBoxLayout()
        row.addWidget(QLabel(T('Логический процессор')))
        self.selector = QComboBox()
        self.selector.currentIndexChanged.connect(self.refresh_selected)
        row.addWidget(self.selector, 1)
        row.addWidget(QLabel(T('Последние 60 замеров')))
        layout.addLayout(row)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(['CPU', T('Загрузка, %'), T('Частота, MHz'), T('Источник')])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)
        self.sensors = QLabel()
        self.sensors.setWordWrap(True)
        layout.addWidget(self.sensors)
        layout.addWidget(btn(T('Закрыть'), self.close))

    @staticmethod
    def fill(graph, values):
        graph.samples.clear()
        graph.samples.extend(v if type(v) in (int, float) and math.isfinite(v) and v >= 0 else None for v in values)
        graph.update()

    def refresh_selected(self, *_):
        selected = self.selector.currentData()
        self.fill(self.thread_plot, [next((c.get('util') for c in sample.get('cores', [])
                  if c['index'] == selected), None) for sample in self.history])

    def refresh(self, cpu, history, error=None):
        self.history = history
        self.summary.setText(cpu_summary(cpu if not error else None) +
                             ('\n' + T('Данные не обновлены') + ': ' + str(error) if error else ''))
        self.fill(self.util_plot, [s.get('util') for s in history])
        self.fill(self.freq_plot, [s['frequency_avg_mhz'] / 1000 if s.get('frequency_avg_mhz') is not None else None for s in history])
        self.fill(self.temp_plot, [s.get('temperature_max_c') for s in history])
        cores = cpu.get('cores', [])
        indices = [c['index'] for c in cores]
        if indices != [self.selector.itemData(i) for i in range(self.selector.count())]:
            selected = self.selector.currentData()
            old = self.selector.blockSignals(True)
            self.selector.clear()
            for i in indices:
                self.selector.addItem(f'CPU {i}', i)
            self.selector.setCurrentIndex(max(0, self.selector.findData(selected)))
            self.selector.blockSignals(old)
        self.refresh_selected()
        self.table.setRowCount(len(cores))
        for i, c in enumerate(cores):
            values = (str(c['index']), '—' if error or c.get('util') is None else f"{c['util']:.1f}",
                      '—' if error or c.get('mhz') is None else f"{c['mhz']:.1f}",
                      '—' if error else c.get('frequency_source') or '—')
            for j, value in enumerate(values):
                item = self.table.item(i, j)
                if item is None:
                    self.table.setItem(i, j, QTableWidgetItem(value))
                elif item.text() != value:
                    item.setText(value)
        sensors = [] if error else cpu.get('temperatures', [])
        self.sensors.setText(T('Датчики CPU') + ': ' +
            (' · '.join(f"{x['driver']} / {x['device']} / {x['label']}: {x['celsius']:.1f} °C"
                        for x in sensors[:32]) or '—'))


class TelemetryPlot(QWidget):
    """Lightweight Qt painter chart for a selected benchmark telemetry series."""
    METRICS = {
        "gpu_percent": ("GPU", "%"),
        "vram_mib": ("VRAM", "MiB"),
        "ram_gib": ("RAM", "GiB"),
        "power_w": ("Мощность", "W"),
        "temperature_c": ("Температура", "°C"),
        "cpu_percent": ("CPU", "%"), "cpu_mhz": ("CPU", "MHz"),
        "cpu_temp": ("CPU", "°C"), "swap_gib": ("Swap", "GiB"),
        "gpu_temp": ("GPU", "°C"),
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.samples = []
        self._selected_metric = "gpu_percent"
        self.gap_seconds = None
        self.setMinimumSize(420, 210)

    def set_samples(self, samples, metric=None, *, gap_seconds=None):
        self.samples = list(samples or [])
        self.gap_seconds = gap_seconds
        if metric in self.METRICS:
            self._selected_metric = metric
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(theme_color('#1a2333')))
        title, unit = self.METRICS.get(self._selected_metric, (self._selected_metric, ""))
        painter.setPen(QColor(theme_color('#e9f0fb')))
        painter.setFont(QFont("Sans", 10, QFont.Weight.DemiBold))
        painter.drawText(14, 23, f"{title} · {unit}")

        values = []
        for row in self.samples:
            value = row.get(self._selected_metric)
            seconds = row.get("seconds")
            if isinstance(value, (int, float)) and isinstance(seconds, (int, float)):
                values.append((float(seconds), float(value)))
        if not values:
            painter.setPen(QColor(theme_color('#a1b4cf')))
            painter.setFont(QFont("Sans", 10))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Нет данных телеметрии для выбранного периода")
            return
        if len(values) == 1:
            painter.setPen(QColor(theme_color('#a1b4cf')))
            painter.drawText(14, 45, f"Одна точка: {values[0][1]:.2f} {unit}")
            return

        left, top = 58, 48
        right, bottom = max(left + 2, self.width() - 18), max(top + 2, self.height() - 34)
        low = min(value for _, value in values)
        high = max(value for _, value in values)
        if high <= low:
            pad = max(abs(high) * 0.08, 1.0)
            low -= pad
            high += pad
        else:
            pad = (high - low) * 0.08
            low -= pad
            high += pad
        first_time, last_time = values[0][0], values[-1][0]
        span = max(0.001, last_time - first_time)

        painter.setFont(QFont("Sans", 8))
        for index in range(5):
            fraction = index / 4
            y = int(bottom - fraction * (bottom - top))
            tick = low + fraction * (high - low)
            painter.setPen(QPen(QColor(theme_color('#34465f')), 1))
            painter.drawLine(left, y, right, y)
            painter.setPen(QColor(theme_color('#a1b4cf')))
            painter.drawText(5, y + 4, f"{tick:.1f}")

        points = []
        for seconds, value in values:
            x = left + (seconds - first_time) / span * (right - left)
            y = bottom - (value - low) / (high - low) * (bottom - top)
            points.append((int(x), int(y)))
        painter.setPen(QPen(QColor(theme_color('#69b6ff')), 2))
        for i, (first, second) in enumerate(zip(points, points[1:])):
            if self.gap_seconds is None or values[i+1][0] - values[i][0] <= self.gap_seconds:
                painter.drawLine(first[0], first[1], second[0], second[1])
        painter.setBrush(QColor(theme_color('#69b6ff')))
        for i, (x, y) in enumerate(points):
            if (i in (0, len(points)-1) or self.gap_seconds is not None and
                    (values[i][0] - values[i-1][0] > self.gap_seconds or
                     values[i+1][0] - values[i][0] > self.gap_seconds)):
                painter.drawEllipse(x - 3, y - 3, 6, 6)
        painter.setPen(QColor(theme_color('#a1b4cf')))
        painter.drawText(left, self.height() - 10, f"{first_time:.0f} с")
        painter.drawText(max(left + 5, right - 55), self.height() - 10, f"{last_time:.0f} с")
        painter.setPen(QColor(theme_color('#e9f0fb')))
        painter.drawText(right - 145, 23, f"последнее: {values[-1][1]:.2f} {unit}")



class ResourceHistoryDialog(QDialog):
    """Archive queries and exports run in a single-flight worker, never in Qt."""
    def __init__(self, parent, archive):
        super().__init__(parent)
        self.archive = archive
        self.report = None
        self.bounds = None
        self.operation = None
        self.poller = ui_monitor.SnapshotPoller(lambda fn, *args: fn(*args))
        self.setWindowTitle(T('История ресурсов'))
        self.resize(820, 520)
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.period = QComboBox()
        for label, seconds in (('1 h',3600), ('6 h',21600), ('24 h',86400), ('7 d',604800)):
            self.period.addItem(label, seconds)
        controls.addWidget(self.period)
        self.metric_select = QComboBox()
        for key, label in (('cpu_percent','CPU %'), ('cpu_mhz','CPU MHz'), ('cpu_temp','CPU °C'),
                           ('ram_gib','RAM GiB'), ('swap_gib','Swap GiB'), ('gpu_percent','GPU %'),
                           ('vram_mib','VRAM MiB'), ('gpu_temp','GPU °C'), ('power_w','GPU W')):
            self.metric_select.addItem(label, key)
        controls.addWidget(self.metric_select, 1)
        self.device = QComboBox()
        self.device.addItem('GPU 0', 0)
        controls.addWidget(self.device)
        self.reload = btn(T('↻ Обновить'), self.load_series)
        controls.addWidget(self.reload)
        layout.addLayout(controls)
        self.plot = TelemetryPlot()
        layout.addWidget(self.plot, 1)
        self.details = QLabel('—')
        self.details.setWordWrap(True)
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.details)
        self.note = QLabel(T('Средние значения по временным корзинам. Пропуски не заполняются. CSV содержит исходные замеры всех ресурсов за выбранный период.'))
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        self.export_button = btn(T('Экспорт CSV'), self.export_csv)
        self.export_button.setEnabled(False)
        buttons.addWidget(self.export_button)
        buttons.addStretch()
        buttons.addWidget(btn(T('Закрыть'), self.close))
        layout.addLayout(buttons)
        self.metric_select.currentIndexChanged.connect(self.selection_changed)
        self.period.currentIndexChanged.connect(self.selection_changed)
        self.device.currentIndexChanged.connect(self.selection_changed)
        self.timer = QTimer(self)
        self.timer.setInterval(150)
        self.timer.timeout.connect(self.take_result)
        self.selection_changed()

    def set_report(self, path):
        self.report = path
        old = self.period.blockSignals(True)
        report_index = self.period.findData(-1)
        if report_index >= 0:
            self.period.removeItem(report_index)
        if path is not None:
            self.period.addItem(T('Время отчёта'), -1)
            self.period.setCurrentIndex(self.period.findData(-1))
        self.period.blockSignals(old)
        self.bounds = None
        self.export_button.setEnabled(False)

    def selection_changed(self, *_):
        self.bounds = None
        self.export_button.setEnabled(False)
        self.device.setEnabled(not self.poller.pending and telemetry_history.METRICS[self.metric_select.currentData()][0] == 'gpu')
        if not self.poller.pending:
            self.plot.set_samples([], self.metric_select.currentData())
            self.details.setText(T('Выбери параметры и обнови историю.'))

    def busy(self, value):
        self.period.setEnabled(not value)
        self.metric_select.setEnabled(not value)
        self.device.setEnabled(not value and telemetry_history.METRICS[self.metric_select.currentData()][0] == 'gpu')
        self.reload.setEnabled(not value)
        self.export_button.setEnabled(not value and self.bounds is not None)

    def load_series(self):
        if self.poller.pending:
            return
        metric = self.metric_select.currentData()
        device = self.device.currentData()
        period = self.period.currentData()
        report = self.report
        self.bounds = None
        def query():
            if period == -1:
                start, end = telemetry_history.report_range(report)
            else:
                end = int(time.time()) + 1
                start = end - period
            return self.archive.series(metric, device, start, end)
        if self.poller.request(query):
            self.operation = 'read'
            self.busy(True)
            self.status.setText(T('Чтение истории…'))
            self.timer.start()

    def export_csv(self):
        if self.bounds is None or self.poller.pending:
            return
        path, _ = QFileDialog.getSaveFileName(self, T('Экспорт CSV'),
                    str(Path.home() / ('ai-lab-telemetry-' + time.strftime('%Y%m%d-%H%M%S') + '.csv')), 'CSV (*.csv)')
        if not path:
            return
        if not path.lower().endswith('.csv'):
            path += '.csv'
        if self.poller.request(self.archive.export_csv, path, *self.bounds):
            self.operation = 'export'
            self.busy(True)
            self.status.setText(T('Экспорт истории…'))
            self.timer.start()

    def take_result(self):
        outcome = self.poller.take()
        if outcome is None:
            return
        self.timer.stop()
        operation, self.operation = self.operation, None
        if outcome['error']:
            self.status.setText(outcome['error'])
            self.busy(False)
            return
        data = outcome['data']
        if operation == 'export':
            self.status.setText(T('Экспортировано записей: ') + str(data))
        else:
            selected = self.device.currentData()
            devices = sorted(set(data['devices']) | {selected})
            old = self.device.blockSignals(True)
            self.device.clear()
            for index in devices:
                self.device.addItem(f'GPU {index}', index)
            self.device.setCurrentIndex(self.device.findData(selected))
            self.device.blockSignals(old)
            self.bounds = (data['start'], data['end'])
            self.plot.set_samples(data['samples'], data['metric'], gap_seconds=data['width'] * 1.5)
            def fmt(value):
                return '—' if value is None else f'{value:.2f}'
            period = ' — '.join(time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(t)) for t in self.bounds)
            self.details.setText(period + '\n' + f"n={data['count']} · min={fmt(data['min'])} · mean={fmt(data['mean'])} · max={fmt(data['max'])}")
            self.status.setText('; '.join(f'{k}: {v}' for k,v in data['errors'].items()) or
                                T('История загружена.'))
        self.busy(False)

    def closeEvent(self, event):
        if self.poller.pending:
            # Do not discard an export result or allow a second concurrent query.
            event.ignore()
            return
        self.timer.stop()
        event.accept()


FOLDER_ROLE = int(Qt.ItemDataRole.UserRole) + 1
FAVORITES_FOLDER = '__ai_lab_favorites__'



class ModelTreeItem(QTreeWidgetItem):
    """Numeric sort inside folders; folders sort alphabetically."""
    def __lt__(self, other):
        tree = self.treeWidget()
        column = tree.sortColumn() if tree else 0
        if column in (3, 5, 6) and self.parent() is not None:
            try:
                return int(self.data(column, Qt.ItemDataRole.UserRole)) < int(
                    other.data(column, Qt.ItemDataRole.UserRole))
            except (ValueError, TypeError):
                pass
        return self.text(column).casefold() < other.text(column).casefold()


class ModelFolderTree(QTreeWidget):
    """Drag a *profile* onto a folder; favorites stay pinned to the first group."""
    modelDropped = Signal(str, str)
    favoriteDropped = Signal(str)

    def sortItems(self, column, order):
        super().sortItems(column, order)
        # Qt reverses root folders for descending sorts. Favorites should be
        # pinned above every folder regardless of sorting direction.
        roots = [self.topLevelItem(i) for i in range(self.topLevelItemCount())]
        ranked = sorted(roots, key=lambda item: (
            0 if item.data(0, FOLDER_ROLE) == FAVORITES_FOLDER else 1,
            (item.text(1).casefold() if item.data(0, FOLDER_ROLE) != model_folders.UNFILED else '\uffff')))
        if roots != ranked:
            current = self.currentItem()
            column = self.currentColumn()
            selected = self.selectedItems()
            expanded = [item.isExpanded() for item in ranked]
            scroll = self.verticalScrollBar().value()
            previous = self.blockSignals(True)
            try:
                for item in roots:
                    self.takeTopLevelItem(self.indexOfTopLevelItem(item))
                for idx, item in enumerate(ranked):
                    self.insertTopLevelItem(idx, item)
                    item.setExpanded(expanded[idx])
                if current is not None:
                    self.setCurrentItem(current, max(0, column))
                for item in selected:
                    item.setSelected(True)
                self.verticalScrollBar().setValue(scroll)
            finally:
                self.blockSignals(previous)

    def dropEvent(self, event):
        source = self.currentItem()
        pos = event.position().toPoint()
        target = self.itemAt(pos)
        if source is None or source.parent() is None or target is None:
            event.ignore()
            return
        folder_item = target if target.parent() is None else target.parent()
        folder = folder_item.data(0, FOLDER_ROLE)
        alias = source.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(alias, str) or not isinstance(folder, str):
            event.ignore()
            return
        event.acceptProposedAction()
        if folder == FAVORITES_FOLDER:
            self.favoriteDropped.emit(alias)
        else:
            self.modelDropped.emit(alias, folder)


class SkillManagerDialog(QDialog):
    """Native front end for the local DreamTeam hub; slow operations use Worker."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(T('Менеджер Skills · DreamTeam'))
        self.resize(1100, 740)
        self.entries = []
        self.root = ''
        self.local_library = False
        self.job = None
        self.after = None
        layout = QVBoxLayout(self)
        self.note = QLabel(T('Библиотека DreamTeam. Импорт не запускает инструкции; проверяй содержимое перед назначением.'))
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.catalog_button = slim_btn(T('Встроенные Skills') + f' ({len(skill_manager.STUDIO_SKILLS)})',
                                       self.open_bundled_catalog)
        layout.addWidget(self.catalog_button)
        self.search = QLineEdit()
        self.search.setPlaceholderText(T('Поиск Skills'))
        layout.addWidget(self.search)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([T('Название'), T('Описание'), T('Источник'), T('Файлов')])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText('SKILL.md')
        self.content_splitter = panel_splitter(self, 'SkillManagerDialog', (self.table, self.preview), (240, 360))
        layout.addWidget(self.content_splitter, 1)
        self.actions = QWidget()
        actions = QVBoxLayout(self.actions)
        for specs in [
            [(T('Обновить'), self.refresh), (T('Импорт папки'), lambda: self.start_import('folder')),
             (T('Импорт ZIP'), lambda: self.start_import('zip')), (T('Импорт GitHub'), lambda: self.start_import('git'))],
            [(T('Рекомендуемые Skills'), self.open_curated_sources),
             (T('Импорт стартового набора'), self.import_starter),
             (T('Импорт локальных Skills'), self.import_local_skills)],
            [(T('Skills студии'), self.import_studio), (T('Роли студии'), self.create_studio_roles),
             (T('Карьерная память'), self.open_career_workspace)],
            [(T('Каталог агентов'), self.open_agents), (T('Обновить правила HR'), self.upgrade_hr)],
            [(T('Развернуть профили студии'), self.apply_profiles), (T('Матрица агентов и Skills'), self.profile_matrix)],
            [(T('Показать SKILL.md'), self.show_skill), (T('Проверить SkillSpector'), self.scan),
             (T('Назначить ролям'), self.assign), (T('Удалить из библиотеки'), self.delete_skill)],
            [(T('Экспорт в OpenCode'), lambda: self.export_client('opencode')),
             (T('Экспорт в Pi'), lambda: self.export_client('pi')),
             (T('Открыть DreamTeam'), lambda: parent.open_url(skill_manager.BASE)), (T('Закрыть'), self.reject)],
        ]:
            row = QHBoxLayout()
            for title, action in specs:
                row.addWidget(slim_btn(title, action))
            actions.addLayout(row)
        layout.addWidget(self.actions)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.search.textChanged.connect(self.render)
        self.table.currentItemChanged.connect(lambda *_: self.preview.clear())
        self.table.itemDoubleClicked.connect(lambda *_: self.show_skill())
        QTimer.singleShot(0, self.refresh)

    def reject(self):
        if self.job is None:
            super().reject()

    def closeEvent(self, event):
        if self.job is not None:
            event.ignore()
        else:
            super().closeEvent(event)

    def run_job(self, fn, after):
        if self.job is not None:
            return
        self.actions.setEnabled(False)
        self.table.setEnabled(False)
        self.search.setEnabled(False)
        self.status.setText(T('Выполняется операция…'))
        self.result = None
        self.error = None
        self.after = after
        self.job = Worker(lambda: json.dumps(fn(), ensure_ascii=False), self)
        self.job.done.connect(self.capture_result)
        self.job.failed.connect(self.capture_error)
        self.job.finished.connect(self.finish_job)
        self.job.start()

    def capture_result(self, value):
        self.result = json.loads(value)

    def capture_error(self, value):
        self.error = value

    def finish_job(self):
        job, self.job = self.job, None
        job.deleteLater()
        self.actions.setEnabled(True)
        self.table.setEnabled(True)
        self.search.setEnabled(True)
        if self.error:
            self.status.setText(self.error)
            QMessageBox.warning(self, 'Skills', self.error)
            return
        self.status.setText(T('Готово'))
        try:
            self.after(self.result)
        except Exception as exc:
            self.status.setText(str(exc))
            QMessageBox.warning(self, 'Skills', str(exc))

    def refresh(self):
        def read():
            try:
                return {'data': skill_manager.library()}
            except RuntimeError as exc:
                return {'error': str(exc)}
        def done(result):
            if 'error' not in result:
                self.loaded(result['data'])
                return
            # Do not present stale entries as the current installed library.
            self.entries = []
            self.root = ''
            self.local_library = False
            self.preview.clear()
            self.render()
            self.note.setText(T('Библиотека DreamTeam недоступна. Встроенные Skills можно просмотреть и экспортировать отдельно.'))
            self.status.setText(result['error'])
        self.run_job(read, done)

    def open_bundled_catalog(self):
        dialog = QDialog(self)
        dialog.setWindowTitle(T('Встроенные Skills'))
        dialog.resize(900, 620)
        layout = QVBoxLayout(dialog)
        note = QLabel(T('Skills поставляются с AI Model Lab. Наличие в этом каталоге не означает установку в DreamTeam.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        search = QLineEdit()
        search.setPlaceholderText(T('Поиск Skills'))
        layout.addWidget(search)
        listing = QListWidget()
        preview = QPlainTextEdit()
        preview.setReadOnly(True)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(listing)
        split.addWidget(preview)
        split.setStretchFactor(1, 2)
        layout.addWidget(split)
        rows = skill_manager.studio_catalog()
        def display(current, _previous):
            if current is None:
                preview.clear()
                return
            row = current.data(Qt.ItemDataRole.UserRole)
            preview.setPlainText(skill_manager.studio_skill_text(row['name']) +
                                 '\n\n' + T('Роли студии') + ': ' + ', '.join(row['roles']))
        def populate(*_):
            query = search.text().casefold()
            listing.clear()
            for row in rows:
                if query and query not in ' '.join((row['name'], row['description'], *row['roles'])).casefold():
                    continue
                item = QListWidgetItem(row['name'])
                item.setData(Qt.ItemDataRole.UserRole, row)
                item.setToolTip(row['description'])
                listing.addItem(item)
            if listing.count():
                listing.setCurrentRow(0)
        def export():
            value, _ = QFileDialog.getSaveFileName(dialog, T('Экспорт встроенных Skills в ZIP'),
                        str(Path.home() / 'ai-model-lab-studio-skills.zip'), 'ZIP (*.zip)')
            if not value:
                return
            if not value.lower().endswith('.zip'):
                value += '.zip'
            try:
                report = skill_manager.export_studio_zip(value)
                QMessageBox.information(dialog, 'Skills', report['path'])
            except (OSError, ValueError) as exc:
                QMessageBox.warning(dialog, 'Skills', str(exc))
        listing.currentItemChanged.connect(display)
        search.textChanged.connect(populate)
        populate()
        layout.addWidget(slim_btn(T('Экспорт встроенных Skills в ZIP'), export))
        layout.addWidget(slim_btn(T('Закрыть'), dialog.accept))
        dialog.exec()

    def loaded(self, result):
        self.entries = result['library']
        self.root = result['library_dir']
        self.local_library = not (result.get('container') or result.get('sandbox'))
        install = result.get('install', {})
        self.note.setText(f"{self.root} · " + T('В библиотеке DreamTeam') + f": {len(self.entries)} · "
                          + T('Встроенные Skills') + f": {len(skill_manager.STUDIO_SKILLS)} · install={install.get('enabled', '?')}")
        self.render()

    def selected(self):
        row = self.table.currentRow()
        item = self.table.item(row, 0) if row >= 0 else None
        return item.text() if item is not None else ''

    def render(self, *_):
        selected = self.selected()
        query = self.search.text().casefold()
        self.table.setRowCount(0)
        for entry in self.entries:
            values = [str(entry.get(k, '')) for k in ('name', 'description', 'origin', 'files')]
            if entry.get('error'):
                values[1] = str(entry['error'])
            if query and query not in ' '.join(values).casefold():
                continue
            row = self.table.rowCount()
            self.table.insertRow(row)
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                self.table.setItem(row, column, item)
            if values[0] == selected:
                self.table.selectRow(row)
        if self.table.currentRow() < 0 and self.table.rowCount():
            self.table.selectRow(0)

    def show_skill(self):
        name = self.selected()
        if name:
            self.run_job(lambda: skill_manager.show(name),
                         lambda r: self.preview.setPlainText(r.get('skill_md') or str(r.get('error', ''))))

    def confirmed(self, message):
        return QMessageBox.question(self, 'Skills', message) == QMessageBox.StandardButton.Yes

    def import_starter(self):
        if self.confirmed(T('Загрузить выбранный стартовый набор GitHub Skills? Существующие не заменяются. Перед назначением проверь новые Skills.')):
            self.run_job(skill_manager.starter_import, self.show_import_report)

    def show_import_report(self, result):
        report = json.dumps(result, ensure_ascii=False, indent=2)
        def refreshed(data):
            self.loaded(data)
            self.preview.setPlainText(report)
        self.run_job(skill_manager.library, refreshed)

    def import_local_skills(self):
        if not self.local_library:
            QMessageBox.warning(self, 'Skills', T('Локальная библиотека недоступна. Используй DreamTeam WebUI.'))
            return
        def loaded(rows):
            picked = self.choose(T('Выбери Skills для импорта'),
                                 [(r['path'], r['name'] + ' · ' + r['path'], False) for r in rows])
            if picked and self.confirmed(T('Импортировать выбранные локальные Skills без замены?')):
                self.run_job(lambda: skill_manager.import_local_selection(picked), self.show_import_report)
        self.run_job(skill_manager.local_skill_candidates, loaded)

    def import_studio(self):
        if self.confirmed(T('Импортировать собственные Markdown Skills студии без замены?')):
            self.run_job(skill_manager.install_studio_skills, self.show_import_report)

    def apply_profiles(self):
        if self.confirmed(T('Установить собственные Skills, дополнить роли и команды, установить лимит одного LLM-запроса и достаточный лимит Skills в DreamTeam? Модели, пользовательские инструкции и сторонние Skills сохраняются.')):
            self.run_job(skill_manager.apply_studio_profiles, self.show_import_report)

    def profile_matrix(self):
        self.run_job(skill_manager.studio_matrix,
                     lambda report: self.preview.setPlainText(json.dumps(report, ensure_ascii=False, indent=2)))

    def create_studio_roles(self):
        if self.confirmed(T('Создать недостающие роли студии? Существующие роли не меняются. Сначала импортируй Skills студии.')):
            self.run_job(skill_manager.register_studio_roles,
                         lambda result: self.preview.setPlainText(json.dumps(result, ensure_ascii=False, indent=2)))

    def open_agents(self):
        AgentCatalogDialog(self).exec()
        self.refresh()

    def upgrade_hr(self):
        if self.confirmed(T('Добавить правило оценки AI-assisted вклада в существующий профиль HR без сброса его настроек?')):
            self.run_job(skill_manager.upgrade_hr, lambda msg: self.status.setText(msg))

    def open_career_workspace(self):
        if self.confirmed(T('Создать или открыть приватную карьерную папку? Выбери ее как отдельный workspace HR в DreamTeam. Не публикуй память.')):
            def done(path):
                self.preview.setPlainText(path)
                QDesktopServices.openUrl(QUrl.fromLocalFile(path))
            self.run_job(skill_manager.career_workspace, done)

    def open_curated_sources(self):
        sources = skill_manager.curated_sources()
        labels = [f"{s['priority']} · {s['repo']} · {s['note']}" for s in sources]
        label, ok = QInputDialog.getItem(self, T('Рекомендуемые Skills'),
                                          T('Выбери источник Skills'), labels, 0, False)
        if not ok or label not in labels:
            return
        source = sources[labels.index(label)]
        if not source['importable']:
            if self.confirmed(T('Это отдельный инструмент или каталог. Открыть GitHub для изучения?')
                              + '\n' + source['url']):
                QDesktopServices.openUrl(QUrl(source['url']))
            return
        if not self.confirmed(T('Источник не проверен на безопасность. DreamTeam загрузит репозиторий. Выбирай только нужные Skills, затем проверь их перед назначением ролям.')
                              + '\n' + source['url']):
            return
        self.run_job(lambda: skill_manager.import_body('git', source['url']),
                     lambda body: self.import_round(body, select_all=False))

    def start_import(self, kind):
        if kind == 'folder':
            value = QFileDialog.getExistingDirectory(self, 'Skills', str(Path.home()))
        elif kind == 'zip':
            value, _ = QFileDialog.getOpenFileName(self, 'Skills', str(Path.home()), 'ZIP (*.zip)')
        else:
            value, ok = QInputDialog.getText(self, 'Skills', 'HTTPS GitHub URL')
            if not ok:
                return
            if value and not self.confirmed(T('DreamTeam загрузит Git-репозиторий из интернета. Продолжить?')):
                return
        if not value:
            return
        self.run_job(lambda: skill_manager.import_body(kind, value),
                     lambda body: self.import_round(body))

    def import_round(self, body, pick=None, replace=False, *, select_all=True):
        def done(result):
            if result.get('need_pick'):
                names = [r['name'] for r in result.get('candidates', []) if not r.get('error')]
                chosen = self.choose(T('Выбери Skills для импорта'), [(n, n, select_all) for n in names])
                if chosen:
                    self.import_round(body, chosen, replace, select_all=select_all)
            elif result.get('exists'):
                if not replace and self.confirmed(T('Заменить существующие Skills?') + '\n' + ', '.join(result['exists'])):
                    self.import_round(body, pick, True, select_all=select_all)
            else:
                self.preview.setPlainText(json.dumps(result.get('imported', []), ensure_ascii=False, indent=2))
                self.refresh()
        self.run_job(lambda: skill_manager.import_skill(body, pick=pick, replace=replace), done)

    def choose(self, title, rows):
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(620, 480)
        layout = QVBoxLayout(dialog)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        panel = QWidget()
        inner = QVBoxLayout(panel)
        checks = {}
        for key, label, checked in rows:
            box = QCheckBox(label)
            box.setChecked(checked)
            checks[key] = box
            inner.addWidget(box)
        inner.addStretch()
        scroll.setWidget(panel)
        layout.addWidget(scroll)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return [key for key, box in checks.items() if box.isChecked()]

    def assign(self):
        name = self.selected()
        if not name:
            return
        def loaded(snapshot):
            rows = [(r['key'], r['name'].get(get_language(), r['key']), name in r.get('skills', []))
                    for r in snapshot['catalog'] if not r.get('hidden')]
            chosen = self.choose(T('Роли для Skill: ') + name, rows)
            if chosen is not None:
                self.run_job(lambda: skill_manager.assign_roles(snapshot, name, chosen),
                             lambda msg: self.status.setText(msg))
        self.run_job(skill_manager.roles, loaded)

    def delete_skill(self):
        name = self.selected()
        if name and self.confirmed(T('Удалить Skill из библиотеки? Копии активных сессий и ссылки ролей не удаляются.') + '\n' + name):
            self.run_job(lambda: skill_manager.remove(name), lambda _: self.refresh())

    def scan(self):
        if not self.local_library:
            QMessageBox.warning(self, 'Skills', T('Локальная библиотека недоступна. Используй DreamTeam WebUI.'))
            return
        name = self.selected()
        if name and self.confirmed(T('Статическая проверка без LLM. Возможны сетевые запросы к OSV.dev. Продолжить?')):
            root = self.root
            self.run_job(lambda: agent_tools.scan(str(skill_manager.source_dir(root, name))),
                         lambda msg: self.preview.setPlainText(msg))

    def export_client(self, client):
        if not self.local_library:
            QMessageBox.warning(self, 'Skills', T('Локальная библиотека недоступна. Используй DreamTeam WebUI.'))
            return
        name = self.selected()
        if name and self.confirmed(T('Скопировать Markdown Skill в глобальный каталог клиента? Существующие файлы не заменяются.') + '\n' + client + ': ' + name):
            root = self.root
            self.run_job(lambda: skill_manager.export_markdown(root, name, client),
                         lambda msg: self.preview.setPlainText(msg))


class AgentCatalogDialog(QDialog):
    """DreamTeam role catalog and portable agent profiles."""
    # Reuse the same Worker lifecycle and checkbox dialog as the Skills manager.
    def reject(self):
        if self.job is None:
            super().reject()

    def closeEvent(self, event):
        if self.job is not None:
            event.ignore()
        else:
            super().closeEvent(event)

    run_job = SkillManagerDialog.run_job
    capture_result = SkillManagerDialog.capture_result
    capture_error = SkillManagerDialog.capture_error
    finish_job = SkillManagerDialog.finish_job
    choose = SkillManagerDialog.choose
    confirmed = SkillManagerDialog.confirmed

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(T('Каталог агентов'))
        self.resize(1050, 740)
        self.job = None
        self.after = None
        self.snapshot = None
        self.profiles = []
        self.available = {}
        self.lib = {}
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText(T('Поиск агентов'))
        layout.addWidget(self.search)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([T('Агент'), T('Описание'), T('Модель'), 'Skills'])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.content_splitter = panel_splitter(self, 'AgentCatalogDialog', (self.table, self.preview), (240, 360))
        layout.addWidget(self.content_splitter, 1)
        self.actions = QWidget()
        buttons = QVBoxLayout(self.actions)
        for specs in [
            [(T('Обновить'), self.refresh), (T('Создать агента'), lambda: self.edit(False)),
             (T('Редактировать агента'), lambda: self.edit(True)), (T('Настроить Skills агента'), self.edit_skills)],
            [(T('Экспорт агентов'), self.export_agents), (T('Импорт агентов'), self.import_agents),
             (T('Память агента'), self.memory), (T('Конструктор команд'), self.open_teams)],
            [(T('История агента'), self.history), (T('Сохранить версию агента'), self.checkpoint),
             (T('Политика роли'), self.policy), (T('Безопасность DreamTeam'), self.safety)],
            [(T('Карточки памяти'), self.cards), (T('Импорт карточки памяти'), self.import_card),
             (T('Импорт папки карточек'), self.import_card_folder)],
            [(T('Копировать протокол памяти'), self.copy_memory_protocol),
             (T('Настроить протокол памяти'), self.configure_memory_protocol),
             (T('Benchmark агента'), self.benchmark_agent)],
            [(T('Агент в OpenCode'), lambda: self.export_client('opencode')),
             (T('Профиль в Pi'), lambda: self.export_client('pi')),
             (T('Обновить правила HR'), self.upgrade_hr), (T('Закрыть'), self.reject)],
            [(T('Включить карьерный аудит'), self.enable_career_audit),
             (T('Собрать карьерный аудит'), self.collect_career_audit),
             (T('Приёмка карьерных карточек'), self.career_acceptance)],
            [(T('Развернуть профили студии'), self.apply_profiles), (T('Матрица агентов и Skills'), self.profile_matrix),
             (T('Рекомендуемые Skills роли'), self.review_external)],
        ]:
            row = QHBoxLayout()
            for title, action in specs:
                row.addWidget(slim_btn(title, action))
            buttons.addLayout(row)
        layout.addWidget(self.actions)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.search.textChanged.connect(self.render)
        self.table.currentItemChanged.connect(lambda *_: self.details())
        QTimer.singleShot(0, self.refresh)

    def refresh(self, report=None):
        def load():
            return {"roles": skill_manager.roles(), "library": skill_manager.library()}
        def done(data):
            self.snapshot = data["roles"]
            self.lib = data["library"]
            self.available = {e["name"]: e for e in self.lib["library"] if not e.get("error")}
            self.profiles = skill_manager.agent_profiles(self.snapshot, get_language())
            self.render()
            if report is not None:
                self.preview.setPlainText(json.dumps(report, ensure_ascii=False, indent=2))
        self.run_job(load, done)

    def selected(self):
        item = self.table.item(self.table.currentRow(), 0)
        key = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        return next((p for p in self.profiles if p["key"] == key), None)

    def render(self, *_):
        selected = self.selected()
        query = self.search.text().casefold()
        self.table.setRowCount(0)
        for p in self.profiles:
            if query not in json.dumps(p, ensure_ascii=False).casefold():
                continue
            row = self.table.rowCount()
            self.table.insertRow(row)
            missing = len(set(p["skills"]) - self.available.keys())
            label = p["display_name"] + (" [hidden]" if p["hidden"] else "")
            for col, value in enumerate((label, p["description"], p["model"] or "default",
                                         str(len(p["skills"])) + (f" · missing {missing}" if missing else ""))):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                item.setData(Qt.ItemDataRole.UserRole, p["key"])
                self.table.setItem(row, col, item)
            if selected and selected["key"] == p["key"]:
                self.table.selectRow(row)
        if self.table.currentRow() < 0 and self.table.rowCount():
            self.table.selectRow(0)
        self.details()

    def details(self):
        p = self.selected()
        if not p:
            self.preview.clear()
            return
        skills = [n + " — " + str(self.available[n].get("description", "")) if n in self.available
                  else n + " [missing]" for n in p["skills"]]
        self.preview.setPlainText(p["display_name"] + "\n\n" + p["description"] + "\n\n"
                                  + p["instructions"] + "\n\nSkills:\n" + "\n".join(skills))

    def edit(self, existing):
        if self.snapshot is None:
            return
        p = self.selected() if existing else None
        if existing and p is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(T('Редактировать агента') if existing else T('Создать агента'))
        dialog.resize(760, 600)
        form = QFormLayout(dialog)
        name = QLineEdit(p["name"] if p else "")
        name.setReadOnly(existing)
        description = QPlainTextEdit(p["description"] if p else "")
        instructions = QPlainTextEdit(p["instructions"] if p else "")
        model = QLineEdit((p["model"] or "") if p else "")
        hidden = QCheckBox()
        hidden.setChecked(p["hidden"] if p else False)
        form.addRow(T('Название'), name)
        form.addRow(T('Описание'), description)
        form.addRow(T('Инструкции агента'), instructions)
        form.addRow(T('Модель') + ' (alias / default)', model)
        form.addRow(T('Скрыть агента'), hidden)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        form.addRow(buttons)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        data = {"name": name.text(), "description": description.toPlainText(),
                "instructions": instructions.toPlainText(), "hidden": hidden.isChecked(),
                "skills": p["skills"] if p else []}
        snapshot = self.snapshot
        key = p["key"] if p else None
        model_alias = model.text().strip()
        self.run_job(lambda: skill_manager.save_agent(snapshot, data, key=key, model=model_alias),
                     self.refresh)

    def review_external(self):
        p = self.selected()
        if not p:
            return
        snapshot, key = self.snapshot, p["key"]
        def loaded(report):
            self.preview.setPlainText(json.dumps(report["unavailable"], ensure_ascii=False, indent=2))
            rows = report["rows"]
            if not rows:
                QMessageBox.information(self, 'Skills', T('Нет доступных рекомендаций для подключения. Проверь отчёт и библиотеку.'))
                return
            selected = self.choose(T('Рекомендуемые Skills роли'),
                                   [(r["name"], r["name"] + " · " + r["origin"], False) for r in rows])
            if not selected:
                return
            reviewed = [r for r in rows if r["name"] in selected]
            dialog = QDialog(self)
            dialog.setWindowTitle(T('Проверка содержимого Skills'))
            dialog.resize(850, 650)
            layout = QVBoxLayout(dialog)
            note = QLabel(T('Проверь все файлы. Сторонние инструкции могут быть вредоносными даже без скриптов. Подтверждение подключает только выбранные Skills.'))
            note.setWordWrap(True)
            layout.addWidget(note)
            text = QPlainTextEdit("\n\n".join(r["name"] + " · " + r["origin"] + "\n" + r["preview"] for r in reviewed))
            text.setReadOnly(True)
            layout.addWidget(text)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                selection = {r["name"]: r["digest"] for r in reviewed}
                self.run_job(lambda: skill_manager.attach_reviewed_external(snapshot, key, selection), self.refresh)
        self.run_job(lambda: skill_manager.external_skill_review(snapshot, key, skill_manager.library()), loaded)

    def edit_skills(self):
        p = self.selected()
        if not p:
            return
        names = sorted(set(self.available) | set(p["skills"]))
        rows = [(n, n + " · " + str(self.available.get(n, {}).get("description", "[missing]")),
                 n in p["skills"]) for n in names]
        selected = self.choose(T('Настроить Skills агента') + ': ' + p["display_name"], rows)
        if selected is None:
            return
        if not self.confirmed(T('Сохранить набор Skills? Проверь новые навыки перед наймом агента.')):
            return
        snapshot = self.snapshot
        self.run_job(lambda: skill_manager.set_agent_skills(snapshot, p["key"], selected), self.refresh)

    def upgrade_hr(self):
        if self.confirmed(T('Добавить правило оценки AI-assisted вклада в существующий профиль HR без сброса его настроек?')):
            self.run_job(skill_manager.upgrade_hr, self.refresh)

    def memory(self):
        p = self.selected()
        if not p:
            return
        if not self.confirmed(T('Создать или открыть приватную память выбранной роли? Для работы с ней выбери этот каталог как отдельный постоянный workspace.')):
            return
        def done(data):
            self.preview.setPlainText(str(Path(data["directory"]) / data["file"]))
            QDesktopServices.openUrl(QUrl.fromLocalFile(data["directory"]))
        self.run_job(lambda: skill_manager.agent_memory_workspace(p["key"]), done)

    def apply_profiles(self):
        if self.confirmed(T('Установить собственные Skills, дополнить роли и команды, установить лимит одного LLM-запроса и достаточный лимит Skills в DreamTeam? Модели, пользовательские инструкции и сторонние Skills сохраняются.')):
            self.run_job(skill_manager.apply_studio_profiles, self.refresh)

    def profile_matrix(self):
        self.run_job(skill_manager.studio_matrix,
                     lambda report: self.preview.setPlainText(json.dumps(report, ensure_ascii=False, indent=2)))

    def enable_career_audit(self):
        if self.confirmed(T('Настроить HR как карьерного аудитора и добавить его в существующие команды разработки? Модели и другие роли сохранятся.')):
            self.run_job(skill_manager.enable_career_audit, self.refresh)

    def career_acceptance(self):
        def loaded(rows):
            if not rows:
                self.preview.setPlainText(T('Очередь карьерной приёмки пуста'))
                return
            labels = [r["status"] + " · " + r["audit"]["project"] + " · " +
                      r["audit"]["milestone"] + " · " + r["id"][:8] for r in rows]
            label, ok = QInputDialog.getItem(self, T('Приёмка карьерных карточек'),
                                             T('Выбери карточку'), labels, 0, False)
            if not ok:
                return
            row = rows[labels.index(label)]
            dialog = QDialog(self)
            dialog.setWindowTitle(T('Приёмка карьерных карточек'))
            dialog.resize(800, 650)
            layout = QVBoxLayout(dialog)
            note = QLabel(T('Подтверди только реально завершённый и проверенный результат. Это допускает карточку в память HR как кандидат, но не разрешает публикацию в резюме.'))
            note.setWordWrap(True)
            layout.addWidget(note)
            text = QPlainTextEdit(json.dumps(row, ensure_ascii=False, indent=2))
            text.setReadOnly(True)
            layout.addWidget(text)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
            approve = buttons.addButton(T('Результат принят пользователем'), QDialogButtonBox.ButtonRole.AcceptRole)
            reject = buttons.addButton(T('Отклонить карьерную карточку'), QDialogButtonBox.ButtonRole.DestructiveRole)
            approve.setEnabled(row["status"] in ("pending", "accepted"))
            reject.setEnabled(row["status"] == "pending")
            buttons.rejected.connect(dialog.reject)
            choice = []
            def select(decision):
                choice.append(decision)
                dialog.accept()
            approve.clicked.connect(lambda: select("accepted"))
            reject.clicked.connect(lambda: select("rejected"))
            layout.addWidget(buttons)
            if dialog.exec() == QDialog.DialogCode.Accepted and choice:
                self.run_job(lambda: skill_manager.decide_career_audit(row["id"], choice[0], user_confirmed=True),
                             lambda r: self.preview.setPlainText(json.dumps(r, ensure_ascii=False, indent=2)))
        self.run_job(skill_manager.career_inbox, loaded)

    def collect_career_audit(self):
        path = QFileDialog.getExistingDirectory(self, T('Собрать карьерный аудит'), str(Path.home()))
        if not path:
            return
        def loaded(report):
            self.preview.setPlainText(json.dumps(report, ensure_ascii=False, indent=2))
            rows = report["cards"]
            if not rows:
                return
            selected = self.choose(T('Выбери достижения для памяти HR'),
                                   [(r["id"], r["audit"]["project"] + " · " + r["audit"]["milestone"], False) for r in rows])
            if not selected:
                return
            cards = [r["audit"] for r in rows if r["id"] in selected]
            dialog = QDialog(self)
            dialog.setWindowTitle(T('Карьерный аудит'))
            dialog.resize(780, 600)
            layout = QVBoxLayout(dialog)
            note = QLabel(T('Карточки попадут в отдельную очередь приёмки, не в память HR.'))
            note.setWordWrap(True)
            layout.addWidget(note)
            preview = QPlainTextEdit(json.dumps(cards, ensure_ascii=False, indent=2))
            preview.setReadOnly(True)
            layout.addWidget(preview)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.run_job(lambda: skill_manager.import_career_audits(cards),
                             lambda result: self.preview.setPlainText(json.dumps(result, ensure_ascii=False, indent=2)))
        self.run_job(lambda: skill_manager.read_career_audit_folder(path), loaded)

    def benchmark_agent(self):
        p = self.selected()
        if p:
            AgentBenchmarkDialog(self, p, self.available).exec()

    def checkpoint(self):
        p = self.selected()
        if p:
            snapshot = self.snapshot
            self.run_job(lambda: skill_manager.checkpoint_role(snapshot, p["key"]),
                         lambda r: self.preview.setPlainText(json.dumps(r, ensure_ascii=False, indent=2)))

    def history(self):
        p = self.selected()
        if not p:
            return
        def loaded(rows):
            if not rows:
                self.preview.setPlainText(T('Версий пока нет'))
                return
            labels = [r["time"] + " · " + r["reason"] + " · " + r["id"][:8] for r in rows]
            label, ok = QInputDialog.getItem(self, T('История агента'), T('Выбери версию'), labels, 0, False)
            if not ok:
                return
            record = rows[labels.index(label)]
            text = json.dumps(record, ensure_ascii=False, indent=2)
            self.preview.setPlainText(text)
            if self.confirmed(T('Восстановить выбранную версию? Текущая конфигурация будет сохранена в истории.') + "\n\n" + text):
                snapshot = self.snapshot
                self.run_job(lambda: skill_manager.restore_role(snapshot, p["key"], record["id"]), self.refresh)
        self.run_job(lambda: skill_manager.role_history(p["key"]), loaded)

    def policy(self):
        p = self.selected()
        if not p:
            return
        labels = ["read-only", "developer", "research", "career", "none"]
        value, ok = QInputDialog.getItem(self, T('Политика роли'),
                                         T('Инструкция модели, не принудительное ограничение ОС'), labels, 0, False)
        if not ok:
            return
        if self.confirmed(T('Сохранить инструкцию роли? Это не песочница.') + "\n\n" +
                          skill_manager.ROLE_POLICIES.get(value, value)):
            snapshot = self.snapshot
            self.run_job(lambda: skill_manager.set_role_policy(snapshot, p["key"], value), self.refresh)

    def safety(self):
        def loaded(flags):
            rows = [(k, k, v) for k, v in flags.items()]
            chosen = self.choose(T('Глобальные ограничения DreamTeam'), rows)
            if chosen is None:
                return
            desired = {k: k in chosen for k in flags}
            if self.confirmed(T('Изменить глобальные настройки для всех ролей DreamTeam? Это не блокирует произвольные shell-команды или сеть.')):
                self.run_job(lambda: skill_manager.save_safety_settings(flags, desired),
                             lambda r: self.preview.setPlainText(json.dumps(r, indent=2)))
        self.run_job(skill_manager.safety_settings, loaded)

    def copy_memory_protocol(self):
        p = self.selected()
        if p:
            text = skill_manager.memory_protocol(p["key"])
            QApplication.clipboard().setText(text)
            self.preview.setPlainText(text)

    def configure_memory_protocol(self):
        p = self.selected()
        if not p:
            return
        labels = [T('Включить'), T('Отключить')]
        current = 0 if skill_manager._MEMORY_START in p["instructions"] else 1
        label, ok = QInputDialog.getItem(self, T('Настроить протокол памяти'),
                                         T('Подготовка карточек агентом после задачи (инструкция, не фоновая синхронизация)'),
                                         labels, current, False)
        if ok and self.confirmed(T('Изменить инструкции выбранной роли? Применяется при следующем найме.')):
            snapshot = self.snapshot
            self.run_job(lambda: skill_manager.set_memory_protocol(snapshot, p["key"], label == labels[0]),
                         self.refresh)

    def import_card_folder(self):
        p = self.selected()
        if not p:
            return
        path = QFileDialog.getExistingDirectory(self, T('Импорт папки карточек'), str(Path.home()))
        if not path:
            return
        def loaded(report):
            self.preview.setPlainText(json.dumps(report, ensure_ascii=False, indent=2))
            rows = report["cards"]
            if not rows:
                return
            selected = self.choose(T('Выбери карточки для импорта'),
                                   [(r["id"], r["file"] + " · " + r["card"]["project"], False) for r in rows])
            if not selected:
                return
            cards = [r["card"] for r in rows if r["id"] in selected]
            text = json.dumps(cards, ensure_ascii=False, indent=2)
            # Use a scrollable review instead of an unbounded message box.
            dialog = QDialog(self)
            dialog.setWindowTitle(T('Проверка карточки'))
            dialog.resize(760, 560)
            layout = QVBoxLayout(dialog)
            label = QLabel(T('Проверь выбранные карточки. Они будут импортированы только как кандидаты.'))
            label.setWordWrap(True)
            layout.addWidget(label)
            preview = QPlainTextEdit(text)
            preview.setReadOnly(True)
            layout.addWidget(preview)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.run_job(lambda: skill_manager.import_memory_selection(p["key"], cards),
                             lambda r: self.preview.setPlainText(json.dumps(r, ensure_ascii=False, indent=2)))
        self.run_job(lambda: skill_manager.read_memory_folder(path), loaded)

    def import_card(self):
        p = self.selected()
        if not p:
            return
        path, _ = QFileDialog.getOpenFileName(self, T('Импорт карточки памяти'), str(Path.home()), 'JSON (*.json)')
        if not path:
            return
        def loaded(card):
            text = json.dumps(card, ensure_ascii=False, indent=2)
            self.preview.setPlainText(text)
            if self.confirmed(T('Добавить карточку в приватную память как кандидат? Проверь отсутствие секретов.') + "\n\n" + text):
                self.run_job(lambda: skill_manager.import_memory_card(p["key"], card),
                             lambda identifier: self.status.setText(identifier))
        self.run_job(lambda: skill_manager.read_memory_card(path), loaded)

    def cards(self):
        p = self.selected()
        if not p:
            return
        def loaded(rows):
            if not rows:
                self.preview.setPlainText(T('Карточек пока нет'))
                return
            labels = [r["card"]["date"] + " · " + r["status"] + " · " + r["card"]["project"] +
                      " · " + r["id"][:8] for r in rows]
            label, ok = QInputDialog.getItem(self, T('Карточки памяти'), T('Выбери карточку'), labels, 0, False)
            if not ok:
                return
            record = rows[labels.index(label)]
            text = json.dumps(record, ensure_ascii=False, indent=2)
            self.preview.setPlainText(text)
            if record["status"] != "candidate":
                return
            decision, ok = QInputDialog.getItem(self, T('Проверка карточки'),
                                               T('Принятие карточки не подтверждает карьерный факт') + "\n" + text,
                                               ["accepted", "rejected"], 0, False)
            if ok and self.confirmed(T('Сохранить решение по карточке?') + "\n" + decision):
                self.run_job(lambda: skill_manager.review_memory_card(p["key"], record["id"], decision),
                             lambda r: self.preview.setPlainText(json.dumps(r, ensure_ascii=False, indent=2)))
        self.run_job(lambda: skill_manager.memory_cards(p["key"]), loaded)

    def open_teams(self):
        TeamBuilderDialog(self).exec()
        self.refresh()

    def export_agents(self):
        if self.snapshot is None or not self.profiles:
            return
        p = self.selected()
        selected = self.choose(T('Экспорт агентов'),
                               [(r["key"], r["display_name"], p is not None and p["key"] == r["key"])
                                for r in self.profiles])
        if not selected:
            return
        with_files = self.confirmed(T('Включить файлы Skills? Проверь их на приватные данные. Нет — только профили и ссылки на Skills.'))
        root = None
        if with_files:
            if self.lib.get("container") or self.lib.get("sandbox"):
                QMessageBox.warning(self, 'Agents', T('Локальная библиотека недоступна. Используй DreamTeam WebUI.'))
                return
            root = self.lib["library_dir"]
        path, _ = QFileDialog.getSaveFileName(self, T('Экспорт агентов'), str(Path.home() / "agents.agent.json"),
                                              'Agent bundle (*.json)')
        if not path:
            return
        snapshot, language = self.snapshot, get_language()
        self.run_job(lambda: skill_manager.write_agent_bundle(path, skill_manager.make_agent_bundle(
            snapshot, selected, language=language, root=root)), lambda result: self.preview.setPlainText(result))

    def export_client(self, client):
        p = self.selected()
        if not p:
            return
        if self.lib.get("container") or self.lib.get("sandbox"):
            QMessageBox.warning(self, 'Agents', T('Локальная библиотека недоступна. Используй DreamTeam WebUI.'))
            return
        slug, ok = QInputDialog.getText(self, T('Экспорт агентов'), 'ID (a-z, 0-9, -)', text='studio-agent')
        if not ok or not slug:
            return
        if not self.confirmed(T('Экспортировать профиль и Markdown Skills в глобальный каталог клиента? Проверь содержимое. Существующие файлы не заменяются.')):
            return
        snapshot, root = self.snapshot, self.lib["library_dir"]
        self.run_job(lambda: skill_manager.export_agent_client(snapshot, p["key"], root, client, slug),
                     lambda report: self.preview.setPlainText(json.dumps(report, ensure_ascii=False, indent=2)))

    def import_agents(self):
        path, _ = QFileDialog.getOpenFileName(self, T('Импорт агентов'), str(Path.home()), 'Agent bundle (*.json)')
        if not path:
            return
        def loaded(data):
            summary = "\n".join(r["name"] + ": " + ", ".join(r["skills"]) for r in data["agents"])
            if self.confirmed(T('Импортировать профили и вложенные Skills? Существующие агенты не заменяются. Проверь инструкции и файлы перед наймом.')
                              + "\n\n" + summary):
                self.run_job(lambda: skill_manager.import_agent_bundle(data), self.refresh)
        self.run_job(lambda: skill_manager.read_agent_bundle(path), loaded)


class AgentBenchmarkWorker(QThread):
    progress = Signal(str)
    result = Signal(str)
    failed = Signal(str)

    def __init__(self, alias, profile, names, suite, repeats, timeout, parent):
        super().__init__(parent)
        import threading
        self.cancel = threading.Event()
        self.args = (alias, profile, names, suite, repeats, timeout)

    def run(self):
        try:
            alias, profile, names, suite, repeats, timeout = self.args
            report = agent_benchmark.run(alias, profile, agent_benchmark.load_skills(names), suite,
                                         repeats=repeats, timeout=timeout, cancel=self.cancel,
                                         progress=self.progress.emit)
            self.result.emit(json.dumps(report, ensure_ascii=False))
        except Exception as exc:
            self.failed.emit(str(exc))


class AgentBenchmarkDialog(QDialog):
    def __init__(self, parent, profile, available):
        super().__init__(parent)
        self.setWindowTitle(T('Benchmark агента') + ' · ' + profile["display_name"])
        self.resize(880, 670)
        self.profile = profile
        self.job = None
        self.report_path = None
        layout = QVBoxLayout(self)
        note = QLabel(T('Benchmark: baseline, роль, роль + каждый Skill, роль + все Skills. Набор code-repair проверяет точные исправления синтетического кода без его исполнения. Только работающая локальная модель.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        self.model = QComboBox()
        for model in agent_benchmark.ready_models():
            self.model.addItem(f"{model['alias']} · :{model['port']}", model["alias"])
        self.suite = QComboBox()
        for suite in agent_benchmark.TASKS:
            self.suite.addItem(suite, suite)
        self.repeats = QSpinBox()
        self.repeats.setRange(1, 3)
        self.timeout = QSpinBox()
        self.timeout.setRange(5, 180)
        self.timeout.setValue(60)
        form = QFormLayout()
        form.addRow(T('Модель'), self.model)
        form.addRow(T('Набор задач'), self.suite)
        form.addRow(T('Повторы'), self.repeats)
        form.addRow(T('Таймаут запроса, с'), self.timeout)
        layout.addLayout(form)
        self.skills = QListWidget()
        for name in profile["skills"]:
            item = QListWidgetItem(name + ('' if name in available else ' [missing]'))
            item.setData(Qt.ItemDataRole.UserRole, name)
            if name in available:
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Unchecked)
            else:
                item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.skills.addItem(item)
        layout.addWidget(self.skills, 1)
        self.status = QLabel(T('Выбери до пяти Skills.'))
        layout.addWidget(self.status)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        layout.addWidget(self.preview, 2)
        row = QHBoxLayout()
        self.start = slim_btn(T('Запустить Benchmark'), self.start_run)
        self.stop = slim_btn(T('Отменить Benchmark'), self.cancel_run)
        self.stop.setEnabled(False)
        self.open = slim_btn(T('Открыть отчёт'), self.open_report)
        self.open.setEnabled(False)
        for button in (self.start, self.stop, self.open, slim_btn(T('Закрыть'), self.reject)):
            row.addWidget(button)
        layout.addLayout(row)

    def start_run(self):
        if self.job:
            return
        alias = self.model.currentData()
        names = [self.skills.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.skills.count())
                 if self.skills.item(i).checkState() == Qt.CheckState.Checked]
        if not alias or len(names) > agent_benchmark.MAX_SKILLS:
            QMessageBox.warning(self, 'Benchmark', T('Запусти локальную модель и выбери до пяти Skills.'))
            return
        if QMessageBox.question(self, 'Benchmark', T('Передать инструкции роли и выбранные SKILL.md локальной модели для тестирования? Не включай секреты.') +
                                "\n\n" + T('Однопоточный режим DreamTeam') + ": " +
                                T('Останови параллельные запросы других клиентов перед тестированием.')) != QMessageBox.StandardButton.Yes:
            return
        self.preview.clear()
        self.report_path = None
        self.open.setEnabled(False)
        self.start.setEnabled(False)
        self.stop.setEnabled(True)
        for control in (self.model, self.suite, self.repeats, self.timeout, self.skills):
            control.setEnabled(False)
        self.job = AgentBenchmarkWorker(alias, self.profile, names, self.suite.currentData(),
                                        self.repeats.value(), self.timeout.value(), self)
        self.job.progress.connect(self.status.setText)
        self.job.result.connect(self.show_result)
        self.job.failed.connect(self.status.setText)
        self.job.finished.connect(self.finish)
        self.job.start()

    def show_result(self, value):
        report = json.loads(value)
        self.report_path = report["report_path"]
        self.open.setEnabled(True)
        self.status.setText(report["status"] + ' · ' + self.report_path)
        self.preview.setPlainText(json.dumps({"summary": report["summary"], "error": report.get("error"),
            "evaluation": report.get("evaluation"), "resource_start": report.get("resource_start"),
            "resource_end": report.get("resource_end")}, ensure_ascii=False, indent=2))

    def finish(self):
        job, self.job = self.job, None
        job.deleteLater()
        self.start.setEnabled(True)
        self.stop.setEnabled(False)
        for control in (self.model, self.suite, self.repeats, self.timeout, self.skills):
            control.setEnabled(True)

    def cancel_run(self):
        if self.job:
            self.job.cancel.set()
            self.stop.setEnabled(False)
            self.status.setText(T('Отмена после текущего запроса…'))

    def open_report(self):
        if self.report_path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.report_path))

    def reject(self):
        if self.job is None:
            super().reject()

    def closeEvent(self, event):
        if self.job:
            event.ignore()
        else:
            super().closeEvent(event)


class TeamBenchmarkWorker(AgentBenchmarkWorker):
    def __init__(self, alias, profiles, name, cases, timeout, max_tokens, skills, parent):
        QThread.__init__(self, parent)
        import threading
        self.cancel = threading.Event()
        self.args = (alias, profiles, name, cases, timeout, max_tokens, skills)

    def run(self):
        try:
            alias, profiles, name, cases, timeout, max_tokens, skills = self.args
            report = team_benchmark.run(alias, profiles, name, cases=cases, timeout=timeout,
                                        max_tokens=max_tokens, include_skills=skills,
                                        cancel=self.cancel, progress=self.progress.emit)
            self.result.emit(json.dumps(report, ensure_ascii=False))
        except Exception as exc:
            self.failed.emit(str(exc))


class TeamBenchmarkDialog(AgentBenchmarkDialog):
    def __init__(self, parent, profiles, name):
        QDialog.__init__(self, parent)
        self.profiles, self.team_name = profiles, name
        self.job = None
        self.report_path = None
        self.setWindowTitle('Team Benchmark · ' + name)
        self.resize(900, 700)
        layout = QVBoxLayout(self)
        note = QLabel(T('Последовательное сравнение контекста ролей: компактный, архив 4 и 16 КиБ. Это синтетический тест, не живой запуск DreamTeam.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        self.model = QComboBox()
        for model in agent_benchmark.ready_models():
            self.model.addItem(f"{model['alias']} · {model.get('backend') or '?'} · :{model['port']}", model["alias"])
        self.cases = QSpinBox()
        self.cases.setRange(1, 3)
        self.cases.setValue(2)
        self.timeout = QSpinBox()
        self.timeout.setRange(5, 180)
        self.timeout.setValue(120)
        self.output = QSpinBox()
        self.output.setRange(256, 4096)
        self.output.setValue(1024)
        self.include_skills = QCheckBox(T('Включить все назначенные Skills'))
        form = QFormLayout()
        form.addRow(T('Модель'), self.model)
        form.addRow(T('Набор задач'), self.cases)
        form.addRow(T('Таймаут запроса, с'), self.timeout)
        form.addRow(T('Лимит выходных токенов'), self.output)
        layout.addLayout(form)
        layout.addWidget(self.include_skills)
        self.controls = (self.model, self.cases, self.timeout, self.output, self.include_skills)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.cases.valueChanged.connect(self.plan)
        self.plan()
        layout.addWidget(self.status)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        layout.addWidget(self.preview, 2)
        row = QHBoxLayout()
        self.start = slim_btn(T('Запустить Benchmark'), self.start_run)
        self.stop = slim_btn(T('Отменить Benchmark'), self.cancel_run)
        self.stop.setEnabled(False)
        self.open = slim_btn(T('Открыть отчёт'), self.open_report)
        self.open.setEnabled(False)
        for button in (self.start, self.stop, self.open, slim_btn(T('Закрыть'), self.reject)):
            row.addWidget(button)
        layout.addLayout(row)

    def plan(self, *_):
        self.status.setText(f"{T('Агенты')}: {len(self.profiles)} · {T('Запросы')}: "
                            f"{len(self.profiles) * self.cases.value() * len(team_benchmark.LEVELS)}")

    def start_run(self):
        if self.job:
            return
        alias = self.model.currentData()
        if not alias:
            QMessageBox.warning(self, 'Team Benchmark', T('Запусти локальную модель.'))
            return
        if QMessageBox.question(self, 'Team Benchmark',
                T('Передать инструкции команды локальной модели? Не включай секреты.') + "\n\n" +
                T('Останови параллельные запросы других клиентов перед тестированием.')) != QMessageBox.StandardButton.Yes:
            return
        self.report_path = None
        self.preview.clear()
        self.open.setEnabled(False)
        self.start.setEnabled(False)
        self.stop.setEnabled(True)
        for control in self.controls:
            control.setEnabled(False)
        self.job = TeamBenchmarkWorker(alias, self.profiles, self.team_name, self.cases.value(),
                                       self.timeout.value(), self.output.value(),
                                       self.include_skills.isChecked(), self)
        self.job.progress.connect(self.status.setText)
        self.job.result.connect(self.show_result)
        self.job.failed.connect(self.status.setText)
        self.job.finished.connect(self.finish)
        self.job.start()

    def finish(self):
        job, self.job = self.job, None
        job.deleteLater()
        self.start.setEnabled(True)
        self.stop.setEnabled(False)
        for control in self.controls:
            control.setEnabled(True)


class TeamDeliveryBenchmarkWorker(AgentBenchmarkWorker):
    def __init__(self, alias, profiles, name, repeats, timeout, max_tokens, skills, parent):
        QThread.__init__(self, parent)
        import threading
        self.cancel = threading.Event()
        self.args = (alias, profiles, name, repeats, timeout, max_tokens, skills)

    def run(self):
        try:
            alias, profiles, name, repeats, timeout, max_tokens, skills = self.args
            report = team_delivery_benchmark.run(alias, profiles, name, repeats=repeats,
                timeout=timeout, max_tokens=max_tokens, include_skills=skills,
                cancel=self.cancel, progress=self.progress.emit)
            self.result.emit(json.dumps(report, ensure_ascii=False))
        except Exception as exc:
            self.failed.emit(str(exc))


class TeamDeliveryBenchmarkDialog(TeamBenchmarkDialog):
    def __init__(self, parent, profiles, name):
        QDialog.__init__(self, parent)
        self.profiles, self.team_name = profiles, name
        self.job = None
        self.report_path = None
        self.setWindowTitle('End-to-End Team Benchmark · ' + name)
        self.resize(940, 740)
        layout = QVBoxLayout(self)
        note = QLabel(T('Сравнение одиночного разработчика и цепочки ролей на двух одинаковых синтетических задачах. Проверка исправлений без исполнения кода; реальная сессия DreamTeam не создаётся.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        self.model = QComboBox()
        for model in agent_benchmark.ready_models():
            self.model.addItem(f"{model['alias']} · {model.get('backend') or '?'} · :{model['port']}", model["alias"])
        self.repeats = QSpinBox()
        self.repeats.setRange(1, 3)
        self.timeout = QSpinBox()
        self.timeout.setRange(5, 180)
        self.timeout.setValue(120)
        self.output = QSpinBox()
        self.output.setRange(256, 4096)
        self.output.setValue(2048)
        self.include_skills = QCheckBox(T('Включить все назначенные Skills'))
        form = QFormLayout()
        form.addRow(T('Модель'), self.model)
        form.addRow(T('Повторы'), self.repeats)
        form.addRow(T('Таймаут запроса, с'), self.timeout)
        form.addRow(T('Лимит выходных токенов'), self.output)
        layout.addLayout(form)
        layout.addWidget(self.include_skills)
        self.controls = (self.model, self.repeats, self.timeout, self.output, self.include_skills)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.repeats.valueChanged.connect(self.plan)
        self.plan()
        layout.addWidget(self.status)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        layout.addWidget(self.preview, 2)
        row = QHBoxLayout()
        self.start = slim_btn(T('Запустить Benchmark'), self.start_run)
        self.stop = slim_btn(T('Отменить Benchmark'), self.cancel_run)
        self.stop.setEnabled(False)
        self.open = slim_btn(T('Открыть отчёт'), self.open_report)
        self.open.setEnabled(False)
        for button in (self.start, self.stop, self.open, slim_btn(T('Закрыть'), self.reject)):
            row.addWidget(button)
        layout.addLayout(row)

    def plan(self, *_):
        self.status.setText(f"{T('Запросы')} ≤ {self.repeats.value() * len(team_delivery_benchmark.CASES) * len(team_delivery_benchmark.STAGES)}")

    def start_run(self):
        if self.job:
            return
        alias = self.model.currentData()
        if not alias:
            QMessageBox.warning(self, 'End-to-End Team Benchmark', T('Запусти локальную модель.'))
            return
        if QMessageBox.question(self, 'End-to-End Team Benchmark',
                T('Передать инструкции команды локальной модели? Не включай секреты.') + "\n\n" +
                T('Останови параллельные запросы других клиентов перед тестированием.')) != QMessageBox.StandardButton.Yes:
            return
        self.report_path = None
        self.preview.clear()
        self.open.setEnabled(False)
        self.start.setEnabled(False)
        self.stop.setEnabled(True)
        for control in self.controls:
            control.setEnabled(False)
        self.job = TeamDeliveryBenchmarkWorker(alias, self.profiles, self.team_name, self.repeats.value(),
            self.timeout.value(), self.output.value(), self.include_skills.isChecked(), self)
        self.job.progress.connect(self.status.setText)
        self.job.result.connect(self.show_result)
        self.job.failed.connect(self.status.setText)
        self.job.finished.connect(self.finish)
        self.job.start()


class AgentAnalyticsDialog(QDialog):
    """Read-only analytics of saved synthetic benchmark reports."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('Agent Performance Analytics')
        self.resize(1120, 780)
        self.job = None
        self.report = None
        layout = QVBoxLayout(self)
        note = QLabel(T('Сравнение только сопоставимых задач внутри одного отчёта. Синтетические результаты не определяют качество специалиста в реальном проекте.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        row = QHBoxLayout()
        self.source = QComboBox()
        row.addWidget(self.source, 1)
        self.refresh_button = slim_btn(T('Обновить'), self.refresh)
        self.load_button = slim_btn(T('Анализировать'), self.load)
        row.addWidget(self.refresh_button)
        row.addWidget(self.load_button)
        self.browse_button = slim_btn(T('Открыть сохранённый отчёт'), self.browse_report)
        row.addWidget(self.browse_button)
        layout.addLayout(row)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.table = QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels([T('Роль'), T('Вариант'), T('Попытки'), T('Точные'), T('Ошибки'),
                                              T('Обрезанные'), T('Токены вход'), T('Токены выход'), T('Время, с')])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.pairs = QTableWidget(0, 7)
        self.pairs.setHorizontalHeaderLabels([T('Роль'), T('Базовый вариант'), T('Сравниваемый вариант'),
                                              T('Парные задачи'), T('Улучшения'), T('Регрессии'), T('Без изменений')])
        self.pairs.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.pairs.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.content_splitter = panel_splitter(self, 'AgentAnalyticsDialog', (self.table, self.pairs, self.preview), (240, 240, 120))
        layout.addWidget(self.content_splitter, 1)
        row = QHBoxLayout()
        self.copy_button = slim_btn(T('Копировать аналитику'), self.copy)
        self.copy_button.setEnabled(False)
        row.addWidget(self.copy_button)
        row.addWidget(slim_btn(T('Закрыть'), self.reject))
        layout.addLayout(row)
        self.source.currentIndexChanged.connect(self.clear_report)
        QTimer.singleShot(0, self.refresh)

    def clear_report(self, *_):
        self.report = None
        self.copy_button.setEnabled(False)
        self.table.setRowCount(0)
        self.pairs.setRowCount(0)
        self.preview.clear()

    def submit(self, fn, after):
        if self.job is not None:
            return
        self.after = after
        self.result = None
        self.error = None
        self.source.setEnabled(False)
        self.refresh_button.setEnabled(False)
        self.load_button.setEnabled(False)
        self.browse_button.setEnabled(False)
        self.copy_button.setEnabled(False)
        self.status.setText(T('Выполняется операция…'))
        self.job = Worker(lambda: json.dumps(fn(), ensure_ascii=False), self)
        self.job.done.connect(self.capture)
        self.job.failed.connect(self.capture_error)
        self.job.finished.connect(self.finish)
        self.job.start()

    def capture(self, text):
        self.result = json.loads(text)

    def capture_error(self, text):
        self.error = text

    def finish(self):
        job, self.job = self.job, None
        job.deleteLater()
        self.source.setEnabled(True)
        self.refresh_button.setEnabled(True)
        self.load_button.setEnabled(True)
        self.browse_button.setEnabled(True)
        if self.error:
            self.status.setText(self.error)
            return
        try:
            self.after(self.result)
        except Exception as exc:
            self.status.setText(str(exc))

    def refresh(self):
        self.clear_report()
        self.submit(agent_analytics.list_reports, self.show_reports)

    def show_reports(self, result):
        self.source.clear()
        for r in result["reports"]:
            self.source.addItem(r["kind"] + " · " + r["name"], r)
        self.status.setText(T('Отчёты') + ": " + str(len(result["reports"])) +
                            " · " + T('Не показано') + ": " + str(result["omitted"]))

    def browse_report(self):
        if self.job is not None:
            return
        path, _ = QFileDialog.getOpenFileName(self, T('Открыть сохранённый отчёт'),
            str(core.REPORTS), 'JSON (*.json)')
        if not path:
            return
        try:
            selected = Path(path)
            if selected.is_symlink() or not agent_analytics.NAME.fullmatch(selected.name):
                raise ValueError(T('Выбери отчёт Agent, Team или Delivery Benchmark.'))
            matches = [kind for kind in agent_analytics.FORMATS
                       if selected.parent.resolve() == agent_analytics._directory(core.REPORTS, kind).resolve()]
            if len(matches) != 1:
                raise ValueError(T('Выбери отчёт Agent, Team или Delivery Benchmark.'))
            ref = {"kind": matches[0], "name": selected.name}
            i = next((i for i in range(self.source.count()) if self.source.itemData(i) == ref), -1)
            if i < 0:
                self.source.addItem(ref["kind"] + " · " + ref["name"], ref)
                i = self.source.count() - 1
            self.source.setCurrentIndex(i)
            self.load()
        except (ValueError, RuntimeError, OSError) as exc:
            self.status.setText(str(exc))

    def load(self):
        ref = self.source.currentData()
        if not ref:
            return
        self.clear_report()
        self.submit(lambda: agent_analytics.read_report(ref["kind"], ref["name"]), self.show_report)

    def show_report(self, report):
        self.report = report
        self.copy_button.setEnabled(True)
        self.status.setText(f"{report['alias']} · {report['backend']} · {report['status']} · {report['rows']}")
        for table, rows, keys in (
            (self.table, report["groups"], ("role", "variant", "attempts", "exact", "errors", "truncated",
                                           "input_tokens", "output_tokens", "elapsed_s")),
            (self.pairs, report["comparisons"], ("role", "baseline", "candidate", "paired", "improved",
                                               "regressed", "unchanged")),
        ):
            table.setRowCount(len(rows))
            for i, row in enumerate(rows):
                for j, key in enumerate(keys):
                    table.setItem(i, j, cell(row.get(key)))
        self.preview.setPlainText(json.dumps(report, ensure_ascii=False, indent=2))

    def copy(self):
        if self.report is not None:
            QApplication.clipboard().setText(json.dumps(self.report, ensure_ascii=False, indent=2))

    def reject(self):
        if self.job is None:
            super().reject()

    def closeEvent(self, event):
        if self.job is not None:
            event.ignore()
        else:
            super().closeEvent(event)


class DreamTeamIntegrationDialog(QDialog):
    """Real benchmark session control through the documented API v1."""
    run_job = SkillManagerDialog.run_job
    capture_result = SkillManagerDialog.capture_result
    capture_error = SkillManagerDialog.capture_error
    finish_job = SkillManagerDialog.finish_job

    def __init__(self, parent, team):
        super().__init__(parent)
        self.team = team
        self.job = None
        self.plan = None
        self.setWindowTitle('DreamTeam Integration Benchmark · ' + team)
        self.resize(1050, 760)
        layout = QVBoxLayout(self)
        note = QLabel(T('Реальная тестовая сессия DreamTeam в новом рабочем каталоге. Требуется HUB token и API v1. Другие клиенты должны быть остановлены. Network off не является файловой песочницей.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        self.search = QWidget()
        form = QFormLayout(self.search)
        self.model = QLineEdit()
        self.model.setPlaceholderText(T('Имя профиля модели DreamTeam'))
        self.case = QComboBox()
        for case in dreamteam_integration.CASES:
            self.case.addItem(case, case)
        self.runs = QComboBox()
        self.clients = QCheckBox(T('Другие клиенты остановлены; разрешаю создать отдельную тестовую сессию'))
        form.addRow(T('Модель'), self.model)
        form.addRow(T('Набор задач'), self.case)
        form.addRow(self.clients)
        form.addRow(T('Тестовая сессия'), self.runs)
        layout.addWidget(self.search)
        self.table = QPlainTextEdit()
        self.table.setReadOnly(True)
        layout.addWidget(self.table, 1)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.actions = QWidget()
        buttons = QVBoxLayout(self.actions)
        for specs in [
            [(T('Проверить план'), self.check), (T('Запустить Benchmark'), self.start),
             (T('Обновить список сессий'), self.refresh)],
            [(T('Проверить результат'), self.observe), (T('Открыть DreamTeam'), self.open_board),
             (T('Остановить тестовую сессию'), self.stop), (T('Закрыть'), self.reject)],
        ]:
            row = QHBoxLayout()
            for title, action in specs:
                row.addWidget(slim_btn(title, action))
            buttons.addLayout(row)
        layout.addWidget(self.actions)
        self.model.textChanged.connect(self.invalidate)
        self.case.currentIndexChanged.connect(self.invalidate)
        QTimer.singleShot(0, self.refresh)

    def invalidate(self, *_):
        self.plan = None
        self.clients.setChecked(False)

    def inputs(self):
        return self.team, self.model.text().strip(), self.case.currentData()

    def check(self):
        self.invalidate()
        args = self.inputs()
        self.run_job(lambda: dreamteam_integration.plan(*args), self.show_plan)

    def show_plan(self, plan):
        self.plan = plan
        self.table.setPlainText(json.dumps(plan, ensure_ascii=False, indent=2))

    def start(self):
        if not self.plan or not self.clients.isChecked():
            QMessageBox.information(self, 'DreamTeam', T('Проверь план и подтверди запуск отдельной тестовой сессии.'))
            return
        if QMessageBox.question(self, 'DreamTeam', T('Создать реальную тестовую сессию с ручными ответами и приёмкой?')) != QMessageBox.StandardButton.Yes:
            return
        args, fingerprint = self.inputs(), self.plan["fingerprint"]
        self.invalidate()
        self.run_job(lambda: dreamteam_integration.start(*args, fingerprint), self.started)

    def started(self, result):
        self.table.setPlainText(json.dumps(result, ensure_ascii=False, indent=2))
        self.status.setText(result["state"])
        self.run_job(dreamteam_integration.list_runs,
                     lambda rows: self.show_runs(rows, result["run_id"]))

    def refresh(self):
        selected = self.runs.currentData()
        self.run_job(dreamteam_integration.list_runs, lambda rows: self.show_runs(rows, selected))

    def show_runs(self, rows, selected=None):
        self.runs.clear()
        for row in rows:
            if row["team"] == self.team:
                self.runs.addItem(row["case"] + " · " + row["id"], row["id"])
        index = self.runs.findData(selected)
        if index >= 0:
            self.runs.setCurrentIndex(index)

    def observe(self):
        run = self.runs.currentData()
        if run:
            self.run_job(lambda: dreamteam_integration.observe(run), self.show_result)

    def show_result(self, result):
        self.table.setPlainText(json.dumps(result, ensure_ascii=False, indent=2))
        self.status.setText(str(result.get("state")))

    def open_board(self):
        run = self.runs.currentData()
        if run:
            self.run_job(lambda: dreamteam_integration.board_name(run), self.show_board)

    def show_board(self, name):
        QDesktopServices.openUrl(QUrl(skill_manager.BASE + "/s/" + name + "/"))

    def stop(self):
        run = self.runs.currentData()
        if run and QMessageBox.question(self, 'DreamTeam', T('Остановить только выбранную тестовую сессию?')) == QMessageBox.StandardButton.Yes:
            self.run_job(lambda: dreamteam_integration.stop(run), self.show_result)

    def reject(self):
        if self.job is None:
            super().reject()

    def closeEvent(self, event):
        if self.job is not None:
            event.ignore()
        else:
            super().closeEvent(event)


class SkillOptimizationWorker(AgentBenchmarkWorker):
    def __init__(self, ident, alias, suite, repeats, parent):
        QThread.__init__(self, parent)
        import threading
        self.cancel = threading.Event()
        self.args = (ident, alias, suite, repeats)

    def run(self):
        try:
            ident, alias, suite, repeats = self.args
            report = skill_optimization.run(ident, alias, suite, repeats=repeats,
                cancel=self.cancel, progress=self.progress.emit)
            self.result.emit(json.dumps(report, ensure_ascii=False))
        except Exception as exc:
            self.failed.emit(str(exc))


class SkillOptimizationDialog(QDialog):
    """Candidate versions and controlled A/B test; never installs a Skill."""
    capture_result = SkillManagerDialog.capture_result
    capture_error = SkillManagerDialog.capture_error

    def __init__(self, parent, profiles):
        super().__init__(parent)
        self.job = None
        self.base_hash = None
        self.original = None
        self.loaded_selection = None
        self.saved_text = None
        self.report_path = None
        self.profiles = {p["key"]: p for p in profiles}
        self.setWindowTitle('Skill Optimization Engine')
        self.resize(1100, 820)
        layout = QVBoxLayout(self)
        note = QLabel(T('Редактирование кандидата и парный A/B тест. Установленный Skill не изменяется. Проверяй текст и не добавляй ответы эталонных задач.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        self.search = QWidget()
        form = QFormLayout(self.search)
        self.role = QComboBox()
        for p in profiles:
            self.role.addItem(p["display_name"], p["key"])
        self.skill = QComboBox()
        self.model = QComboBox()
        for m in agent_benchmark.ready_models():
            self.model.addItem(m["alias"], m["alias"])
        self.suite = QComboBox()
        for name in agent_benchmark.TASKS:
            self.suite.addItem(name, name)
        self.repeats = QSpinBox()
        self.repeats.setRange(1, 3)
        self.evidence_name = QLineEdit()
        self.evidence_name.setPlaceholderText('YYYYMMDD-HHMMSS-xxxxxxxx.json')
        self.reason = QLineEdit()
        self.saved = QComboBox()
        for title, widget in [(T('Роль'), self.role), ('Skill', self.skill),
                              (T('Модель'), self.model), (T('Набор задач'), self.suite),
                              (T('Повторы'), self.repeats), (T('Отчёт Benchmark'), self.evidence_name),
                              (T('Причина изменения'), self.reason), (T('Версия кандидата'), self.saved)]:
            form.addRow(title, widget)
        layout.addWidget(self.search)
        self.draft = QPlainTextEdit()
        self.draft.setPlaceholderText(T('Загрузи Skill, чтобы создать кандидат.'))
        layout.addWidget(self.draft, 2)
        self.table = QPlainTextEdit()
        self.table.setReadOnly(True)
        layout.addWidget(self.table, 2)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.actions = QWidget()
        buttons = QVBoxLayout(self.actions)
        for specs in [
            [(T('Загрузить Skill'), self.load_current), (T('Анализ ошибок'), self.evidence),
             (T('Сохранить кандидата'), self.save), (T('Обновить историю'), self.refresh)],
            [(T('Открыть версию'), self.open_saved), (T('Копировать кандидата'), self.copy),
             (T('Запустить A/B тест'), self.test), (T('Закрыть'), self.reject)],
            [(T('Выбрать отчёт Benchmark'), self.pick_evidence), (T('Редактировать сохранённый кандидат'), self.edit_saved),
             (T('Открыть отчёт A/B'), self.open_ab_report)],
        ]:
            row = QHBoxLayout()
            for title, action in specs:
                row.addWidget(slim_btn(title, action))
            buttons.addLayout(row)
        layout.addWidget(self.actions)
        draft_row = QHBoxLayout()
        self.import_button = slim_btn(T('Загрузить кандидат из файла'), self.import_draft)
        draft_row.addWidget(self.import_button)
        layout.addLayout(draft_row)
        self.cancel_button = slim_btn(T('Отменить Benchmark'), self.cancel_test)
        self.cancel_button.setEnabled(False)
        layout.addWidget(self.cancel_button)
        self.role.currentIndexChanged.connect(self.roles_changed)
        self.skill.currentIndexChanged.connect(self.invalidate)
        self.roles_changed()
        QTimer.singleShot(0, self.refresh)

    def roles_changed(self, *_):
        self.skill.clear()
        p = self.profiles.get(self.role.currentData())
        if p:
            for name in p["skills"]:
                self.skill.addItem(name, name)
        self.invalidate()

    def invalidate(self, *_):
        # Selection changes never discard an edited draft. Saving is bound to
        # the role and Skill whose exact original was loaded.
        if self.loaded_selection is not None and self.selection() != self.loaded_selection:
            self.status.setText(T('Черновик относится к другой роли или Skill. Верни выбор или загрузи новый.'))

    def dirty(self):
        return self.saved_text is not None and self.draft.toPlainText() != self.saved_text

    def allow_replace(self):
        return not self.dirty() or QMessageBox.question(
            self, 'Skill', T('Заменить текущий черновик?')) == QMessageBox.StandardButton.Yes

    def run_job(self, fn, after):
        if self.job is not None:
            return
        self.draft.setEnabled(False)
        self.import_button.setEnabled(False)
        SkillManagerDialog.run_job(self, fn, after)

    def finish_job(self):
        self.draft.setEnabled(True)
        self.import_button.setEnabled(True)
        SkillManagerDialog.finish_job(self)

    def selection(self):
        return self.role.currentData(), self.skill.currentData()

    def load_current(self):
        role, name = self.selection()
        if not role or not name:
            return
        if not self.allow_replace():
            return
        self.run_job(lambda: skill_optimization.current(role, name), self.loaded)

    def loaded(self, result):
        _, text = result
        self.original = text
        self.base_hash = agent_benchmark.hash_text(text)
        self.loaded_selection = self.selection()
        self.draft.setPlainText(text)
        self.saved_text = self.draft.toPlainText()
        self.reason.clear()

    def import_draft(self):
        if self.job is not None:
            return
        if not self.base_hash or self.selection() != self.loaded_selection:
            self.status.setText(T('Сначала загрузи Skill выбранной роли.'))
            return
        if not self.allow_replace():
            return
        path, _ = QFileDialog.getOpenFileName(self, T('Загрузить кандидат из файла'),
            str(core.HOME), 'Markdown (*.md);;Text (*.txt)')
        if not path:
            return
        try:
            selected = Path(path)
            if not selected.is_file():
                raise ValueError(T('Выбери обычный файл Skill.'))
            with selected.open("rb") as stream:
                text = stream.read(skill_optimization.MAX_TEXT + 1).decode("utf-8")
            self.draft.setPlainText(skill_optimization.check_text(self.skill.currentData(), text))
            self.status.setText(T('Черновик загружен; проверь содержимое перед сохранением.'))
        except (ValueError, OSError) as exc:
            self.status.setText(str(exc))

    def pick_evidence(self):
        path, _ = QFileDialog.getOpenFileName(self, T('Выбрать отчёт Benchmark'),
            str(core.REPORTS / 'agent-benchmark'), 'JSON (*.json)')
        if not path:
            return
        selected = Path(path)
        root = core.REPORTS / 'agent-benchmark'
        if selected.is_symlink() or selected.parent.resolve() != root.resolve() or not agent_analytics.NAME.fullmatch(selected.name):
            QMessageBox.warning(self, 'Skill', T('Выбери отчёт из каталога Agent Benchmark.'))
            return
        self.evidence_name.setText(selected.name)

    def evidence(self):
        role, name = self.selection()
        report = self.evidence_name.text().strip()
        if role and name and report:
            self.run_job(lambda: skill_optimization.evidence(role, name, report),
                         lambda result: self.table.setPlainText(json.dumps(result, ensure_ascii=False, indent=2)))

    def save(self):
        role, name = self.selection()
        if not role or not name or not self.base_hash or self.selection() != self.loaded_selection:
            self.status.setText(T('Сначала загрузи Skill выбранной роли.'))
            return
        args = (role, name, self.base_hash, self.draft.toPlainText(), self.reason.text())
        self.run_job(lambda: skill_optimization.save(*args), self.saved_candidate)

    def saved_candidate(self, record):
        self.saved_text = self.draft.toPlainText()
        self.table.setPlainText(skill_optimization.diff(record))
        self.run_job(skill_optimization.history, lambda rows: self.show_history(rows, record["id"]))

    def refresh(self):
        self.run_job(skill_optimization.history, lambda rows: self.show_history(rows, self.saved.currentData()))

    def show_history(self, rows, selected=None):
        self.saved.clear()
        for r in rows:
            if r["role"] in self.profiles:
                self.saved.addItem(r["skill"] + " · " + r["role"] + " · " + r["date"], r["id"])
        i = self.saved.findData(selected)
        if i >= 0:
            self.saved.setCurrentIndex(i)

    def open_saved(self):
        ident = self.saved.currentData()
        if ident:
            self.run_job(lambda: skill_optimization.load(ident), self.show_saved)

    def show_saved(self, r):
        self.table.setPlainText(skill_optimization.diff(r))

    def edit_saved(self):
        ident = self.saved.currentData()
        if ident and self.allow_replace():
            def load():
                record = skill_optimization.load(ident)
                profile, original = skill_optimization.current(record["role"], record["skill"])
                if (agent_benchmark.hash_text(original) != record["base_hash"] or
                        agent_benchmark.hash_text(skill_manager._json_text(profile)) != record["profile_hash"]):
                    raise RuntimeError("Installed Skill or role changed; load current version")
                return record
            self.run_job(load, self.edit_record)

    def edit_record(self, record):
        role_index = self.role.findData(record["role"])
        if role_index < 0 or record["skill"] not in self.profiles[record["role"]]["skills"]:
            raise ValueError("Candidate role or Skill is not available in this team")
        self.role.setCurrentIndex(role_index)
        skill_index = self.skill.findData(record["skill"])
        self.skill.setCurrentIndex(skill_index)
        self.loaded_selection = self.selection()
        self.original, self.base_hash = record["original"], record["base_hash"]
        self.draft.setPlainText(record["candidate"])
        self.saved_text = self.draft.toPlainText()
        self.reason.setText(record["reason"])
        self.show_saved(record)

    def copy(self):
        ident = self.saved.currentData()
        if ident:
            self.run_job(lambda: skill_optimization.load(ident),
                         lambda r: QApplication.clipboard().setText(r["candidate"]))

    def test(self):
        ident, alias = self.saved.currentData(), self.model.currentData()
        if self.job or not ident or not alias:
            return
        if QMessageBox.question(self, 'Skill A/B', T('Остановлены другие клиенты? Передать обе версии Skill локальной модели? Не включай секреты.')) != QMessageBox.StandardButton.Yes:
            return
        self.actions.setEnabled(False)
        self.search.setEnabled(False)
        self.draft.setEnabled(False)
        self.import_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.job = SkillOptimizationWorker(ident, alias, self.suite.currentData(), self.repeats.value(), self)
        self.job.progress.connect(self.status.setText)
        self.job.result.connect(self.test_result)
        self.job.failed.connect(self.status.setText)
        self.job.finished.connect(self.test_finished)
        self.job.start()

    def test_result(self, text):
        report = json.loads(text)
        self.table.setPlainText(json.dumps(report, ensure_ascii=False, indent=2))
        self.report_path = report["report_path"]
        self.status.setText(report["status"] + " · " + self.report_path)

    def open_ab_report(self):
        if self.report_path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.report_path))

    def test_finished(self):
        job, self.job = self.job, None
        job.deleteLater()
        self.actions.setEnabled(True)
        self.search.setEnabled(True)
        self.draft.setEnabled(True)
        self.import_button.setEnabled(True)
        self.cancel_button.setEnabled(False)

    def cancel_test(self):
        if isinstance(self.job, SkillOptimizationWorker):
            self.job.cancel.set()
            self.cancel_button.setEnabled(False)

    def reject(self):
        if self.job is None and self.allow_replace():
            super().reject()

    def closeEvent(self, event):
        # QDialog's default closeEvent calls reject, including the draft guard.
        if self.job is not None:
            event.ignore()
        else:
            super().closeEvent(event)


class CareerDashboardDialog(QDialog):
    """Local career acceptance, memory review, fact and disclosure decisions."""
    run_job = SkillManagerDialog.run_job
    capture_result = SkillManagerDialog.capture_result
    capture_error = SkillManagerDialog.capture_error
    finish_job = SkillManagerDialog.finish_job
    confirmed = SkillManagerDialog.confirmed

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(T('Career Dashboard'))
        self.resize(1200, 820)
        self.job = None
        self.report = None
        self.rows = []
        layout = QVBoxLayout(self)
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        controls = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(T('Поиск по проекту, достижению или технологии'))
        controls.addWidget(self.search, 1)
        self.filter = QComboBox()
        for name, value in [(T('Все записи'), "all"), (T('Ожидают приёмки'), "technical"),
                            (T('Кандидаты в памяти'), "memory"), (T('Подтверждено, приватно'), "confirmed_private"),
                            (T('Разрешено для резюме'), "confirmed_disclosable"), (T('Старые записи'), "legacy")]:
            self.filter.addItem(name, value)
        controls.addWidget(self.filter)
        layout.addLayout(controls)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels([T('Дата'), T('Проект'), T('Достижение'), T('Категория'),
                                               T('Техническая приёмка'), T('Память HR'), T('Карьерный факт')])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.content_splitter = panel_splitter(self, 'CareerDashboardDialog', (self.table, self.preview), (240, 240))
        layout.addWidget(self.content_splitter, 1)
        self.actions = QWidget()
        buttons = QVBoxLayout(self.actions)
        for specs in [
            [(T('Обновить'), self.refresh), (T('Результат принят пользователем'), lambda: self.technical("accepted")),
             (T('Отклонить карьерную карточку'), lambda: self.technical("rejected"))],
            [(T('Принять запись в памяти'), lambda: self.memory("accepted")),
             (T('Отклонить запись в памяти'), lambda: self.memory("rejected")),
             (T('Подтвердить карьерный факт'), lambda: self.fact("confirmed_private"))],
            [(T('Разрешить раскрытие'), lambda: self.fact("confirmed_disclosable")),
             (T('Отозвать раскрытие'), lambda: self.fact("confirmed_private")),
             (T('Снять подтверждение факта'), lambda: self.fact("unconfirmed")),
             (T('Отклонить факт'), lambda: self.fact("rejected"))],
            [(T('Кандидаты для резюме'), self.resume_candidates),
             (T('Открыть карьерную память'), self.open_memory), (T('Закрыть'), self.reject)],
        ]:
            row = QHBoxLayout()
            for label, action in specs:
                row.addWidget(slim_btn(label, action))
            buttons.addLayout(row)
        layout.addWidget(self.actions)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.search.textChanged.connect(self.render)
        self.filter.currentIndexChanged.connect(self.render)
        self.table.currentItemChanged.connect(lambda *_: self.details())
        QTimer.singleShot(0, self.refresh)

    def refresh(self, _report=None):
        self.run_job(skill_manager.career_dashboard, self.loaded)

    def loaded(self, report):
        self.report = report
        counts = report["counts"]
        self.summary.setText(
            T('Ожидают приёмки: ') + str(counts["pending_technical"]) + " · " +
            T('Не перенесены: ') + str(counts["pending_admission"]) + " · " +
            T('Кандидаты в памяти: ') + str(counts["memory_candidates"]) + " · " +
            T('Подтверждено, приватно: ') + str(counts["confirmed_private"]) + " · " +
            T('Разрешено для резюме: ') + str(counts["confirmed_disclosable"]) + " · " +
            T('Старые записи: ') + str(counts["legacy"]) + "\n" +
            T('Память и резюме не переписываются автоматически.'))
        self.render()

    def selected(self):
        index = self.table.currentRow()
        return self.rows[index] if 0 <= index < len(self.rows) else None

    def render(self, *_):
        if self.report is None:
            return
        previous = self.selected()
        query = self.search.text().casefold()
        choice = self.filter.currentData()
        def matches(row):
            if choice == "technical":
                return row["technical"] == "pending" or (row["technical"] == "accepted" and row["memory"] == "not_admitted")
            if choice == "memory":
                return row["memory"] == "candidate"
            if choice == "legacy":
                return row["technical"] == "legacy"
            return choice == "all" or row["fact"] == choice
        self.rows = [row for row in self.report["rows"] if matches(row) and
                     query in json.dumps(row, ensure_ascii=False).casefold()]
        AgentDashboardDialog.fill(self.table, [[row[key] for key in
            ("date", "project", "milestone", "category", "technical", "memory", "fact")] for row in self.rows])
        selected = next((i for i, row in enumerate(self.rows) if previous and row["id"] == previous["id"]), 0)
        if self.rows:
            self.table.selectRow(selected)
        self.details()

    def details(self):
        row = self.selected()
        self.preview.setPlainText(json.dumps(row, ensure_ascii=False, indent=2) if row else "")

    def technical(self, decision):
        row = self.selected()
        if not row or row["technical"] not in ("pending", decision):
            return
        if self.confirmed(T('Подтверди решение по технической приёмке именно этой карточки.') + "\n" + row["milestone"]):
            self.run_job(lambda: skill_manager.decide_career_audit(row["id"], decision, user_confirmed=True), self.refresh)

    def memory(self, decision):
        row = self.selected()
        if not row or row["memory"] != "candidate":
            return
        if self.confirmed(T('Решение по записи памяти не подтверждает достоверность факта и не разрешает раскрытие.') + "\n" + row["milestone"]):
            self.run_job(lambda: skill_manager.review_memory_card(skill_manager.HR_KEY, row["id"], decision), self.refresh)

    def fact(self, target):
        row = self.selected()
        if not row or not row["eligible"]:
            QMessageBox.information(self, 'HR', T('Сначала необходимы техническая приёмка и проверка записи памяти.'))
            return
        if target == "confirmed_disclosable":
            message = T('Разрешить использовать именно эту подтверждённую формулировку в резюме? Это не отправляет и не публикует резюме.')
        elif target == "confirmed_private":
            message = T('Подтвердить достоверность этого факта без разрешения на раскрытие? Если раскрытие было разрешено, оно будет отозвано.')
        else:
            message = T('Изменить статус карьерного факта? Уже сохранённое резюме автоматически не изменится.')
        if self.confirmed(message + "\n" + row["milestone"]):
            self.run_job(lambda: skill_manager.decide_career_fact(row["id"], row["fact"], target, user_confirmed=True), self.refresh)

    def resume_candidates(self):
        self.run_job(skill_manager.career_resume_candidates,
                     lambda rows: self.preview.setPlainText(json.dumps(rows, ensure_ascii=False, indent=2)))

    def open_memory(self):
        if self.report:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.report["workspace"]))

    def reject(self):
        if self.job is None:
            super().reject()

    def closeEvent(self, event):
        if self.job is not None:
            event.ignore()
        else:
            super().closeEvent(event)


class ResourceSchedulerDialog(QDialog):
    """Explicit admission only, never automatically stops or offloads a model."""
    run_job = SkillManagerDialog.run_job
    capture_result = SkillManagerDialog.capture_result
    capture_error = SkillManagerDialog.capture_error
    finish_job = SkillManagerDialog.finish_job

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('VRAM/RAM Scheduler')
        self.resize(850, 640)
        self.job = None
        self.after = None
        self.plan = None
        layout = QVBoxLayout(self)
        note = QLabel(T('Укажи измеренные дополнительные потребности модели с учётом контекста. Проверка не останавливает серверы и не гарантирует отсутствие OOM.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        self.search = QWidget()
        form = QFormLayout(self.search)
        self.model = QComboBox()
        for p in core.config().get('models', []):
            self.model.addItem(p["id"], p["id"])
        self.vram = QSpinBox()
        self.ram = QSpinBox()
        for spin in (self.vram, self.ram):
            spin.setRange(0, 1048576)
            spin.setSingleStep(512)
            spin.setSuffix(' MiB')
        form.addRow(T('Модель'), self.model)
        form.addRow(T('Дополнительная VRAM'), self.vram)
        form.addRow(T('Дополнительная RAM'), self.ram)
        layout.addWidget(self.search)
        self.table = QPlainTextEdit()
        self.table.setReadOnly(True)
        layout.addWidget(self.table, 1)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.actions = QWidget()
        row = QHBoxLayout(self.actions)
        row.addWidget(slim_btn(T('Оценить по замерам'), self.recommend))
        row.addWidget(slim_btn(T('Проверить ресурсы'), self.check))
        row.addWidget(slim_btn(T('Калибровать'), self.calibrate))
        row.addWidget(slim_btn(T('Запустить после проверки'), self.launch))
        row.addWidget(slim_btn(T('Закрыть'), self.reject))
        layout.addWidget(self.actions)
        for signal in (self.model.currentIndexChanged, self.vram.valueChanged, self.ram.valueChanged):
            signal.connect(self.invalidate)

    def invalidate(self, *_):
        self.plan = None
        self.table.clear()

    def inputs(self):
        return self.model.currentData(), self.vram.value(), self.ram.value()

    def check(self):
        self.invalidate()
        alias, vram, ram = self.inputs()
        if not alias:
            return
        self.run_job(lambda: resource_scheduler.snapshot(alias, vram, ram), self.loaded)

    def loaded(self, plan):
        self.plan = plan
        self.table.setPlainText(json.dumps(plan, ensure_ascii=False, indent=2))
        self.status.setText(T('Проверка ресурсов') + ': ' + plan["status"])

    def recommend(self):
        alias, _, _ = self.inputs()
        if alias:
            self.run_job(lambda: adaptive_resources.recommend(alias), self.show_recommendation)

    def show_recommendation(self, result):
        self.invalidate()
        self.table.setPlainText(json.dumps(result, ensure_ascii=False, indent=2))
        if result["status"] != "observed":
            self.status.setText(T('Нет подходящих измерений.'))
            return
        if QMessageBox.question(self, 'Adaptive Resource Manager',
                T('Использовать наблюдаемые требования как начальную оценку? Замер не покрывает максимальную нагрузку.')) == QMessageBox.StandardButton.Yes:
            self.vram.setValue(result["vram_mib"])
            self.ram.setValue(result["ram_mib"])
            self.table.setPlainText(json.dumps(result, ensure_ascii=False, indent=2))
            self.status.setText(T('Оценка заполнена; проверь ресурсы повторно.'))

    def calibrate(self):
        if not self.plan or self.plan["status"] != "ready":
            QMessageBox.information(self, 'Adaptive Resource Manager', T('Для калибровки нужен проверенный план холодного запуска.'))
            return
        if QMessageBox.question(self, 'Adaptive Resource Manager',
                T('Другие клиенты остановлены? Запустить модель, измерить загрузку и выполнить один синтетический текстовый запрос? Модель останется запущенной.')) != QMessageBox.StandardButton.Yes:
            return
        alias, vram, ram = self.inputs()
        digest = self.plan["profile_hash"]
        self.plan = None
        self.run_job(lambda: adaptive_resources.calibrate(alias, vram, ram, digest), self.show_calibration)

    def show_calibration(self, result):
        self.table.setPlainText(json.dumps(result, ensure_ascii=False, indent=2))
        self.status.setText(result["status"])

    def launch(self):
        if not self.plan or self.plan["status"] not in ("ready", "reuse"):
            QMessageBox.information(self, 'VRAM/RAM Scheduler', T('Сначала проверь ресурсы и устрани блокирующие условия.'))
            return
        if self.plan["status"] == "reuse":
            self.status.setText(T('Модель уже запущена; повторный запуск не нужен.'))
            return
        alias, vram, ram = self.inputs()
        if QMessageBox.question(self, 'VRAM/RAM Scheduler',
                T('Запустить выбранную модель после повторной проверки? Другие серверы не будут остановлены.')) != QMessageBox.StandardButton.Yes:
            return
        digest = self.plan["profile_hash"]
        self.plan = None
        self.run_job(lambda: resource_scheduler.launch_checked(alias, vram, ram, digest),
                     lambda result: self.table.setPlainText(json.dumps(result, ensure_ascii=False, indent=2)))

    def reject(self):
        if self.job is None:
            super().reject()

    def closeEvent(self, event):
        if self.job is not None:
            event.ignore()
        else:
            super().closeEvent(event)


class ModelSwitchDialog(QDialog):
    """Explicit transition between owned models, never migrates live sessions."""
    run_job = SkillManagerDialog.run_job
    capture_result = SkillManagerDialog.capture_result
    capture_error = SkillManagerDialog.capture_error
    finish_job = SkillManagerDialog.finish_job

    def __init__(self, parent):
        super().__init__(parent)
        self.job = None
        self.plan = None
        self.setWindowTitle(T('Переключение моделей'))
        self.resize(900, 700)
        layout = QVBoxLayout(self)
        note = QLabel(T('Переключение между завершёнными сессиями. KV-cache не переносится. При недостатке памяти после остановки исходной модели новая не запускается; восстановление выполняется вручную.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        self.search = QWidget()
        form = QFormLayout(self.search)
        self.source = QComboBox()
        self.target = QComboBox()
        for p in core.config().get('models', []):
            self.source.addItem(p["id"], p["id"])
            self.target.addItem(p["id"], p["id"])
        if self.target.count() > 1:
            self.target.setCurrentIndex(1)
        self.vram = QSpinBox()
        self.ram = QSpinBox()
        for spin in (self.vram, self.ram):
            spin.setRange(0, 1048576)
            spin.setSingleStep(512)
            spin.setSuffix(' MiB')
        self.clients = QCheckBox(T('Другие клиенты модели остановлены, задачи и результаты сохранены'))
        form.addRow(T('Исходная модель'), self.source)
        form.addRow(T('Целевая модель'), self.target)
        form.addRow(T('Дополнительная VRAM'), self.vram)
        form.addRow(T('Дополнительная RAM'), self.ram)
        form.addRow(self.clients)
        layout.addWidget(self.search)
        self.table = QPlainTextEdit()
        self.table.setReadOnly(True)
        layout.addWidget(self.table, 1)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.actions = QWidget()
        buttons = QHBoxLayout(self.actions)
        buttons.addWidget(slim_btn(T('Оценить по замерам'), self.recommend))
        buttons.addWidget(slim_btn(T('Проверить переключение'), self.check))
        buttons.addWidget(slim_btn(T('Переключить после проверки'), self.execute))
        buttons.addWidget(slim_btn(T('Открыть журнал'), self.open_journal))
        buttons.addWidget(slim_btn(T('Закрыть'), self.reject))
        layout.addWidget(self.actions)
        for signal in (self.source.currentIndexChanged, self.target.currentIndexChanged,
                       self.vram.valueChanged, self.ram.valueChanged):
            signal.connect(self.invalidate)

    def inputs(self):
        return self.source.currentData(), self.target.currentData(), self.vram.value(), self.ram.value()

    def invalidate(self, *_):
        self.plan = None
        self.clients.setChecked(False)
        self.table.clear()

    def check(self):
        self.invalidate()
        args = self.inputs()
        if not args[0] or not args[1]:
            return
        self.run_job(lambda: model_switch.plan(*args), self.loaded)

    def loaded(self, plan):
        self.plan = plan
        self.table.setPlainText(json.dumps(plan, ensure_ascii=False, indent=2))
        self.status.setText(plan["status"])

    def recommend(self):
        alias = self.target.currentData()
        if alias:
            self.run_job(lambda: adaptive_resources.recommend(alias), self.show_recommendation)

    def show_recommendation(self, result):
        self.invalidate()
        self.table.setPlainText(json.dumps(result, ensure_ascii=False, indent=2))
        if result["status"] != "observed":
            self.status.setText(T('Нет подходящих измерений.'))
            return
        if QMessageBox.question(self, 'Adaptive Resource Manager',
                T('Использовать наблюдаемые требования как начальную оценку? Замер не покрывает максимальную нагрузку.')) == QMessageBox.StandardButton.Yes:
            self.vram.setValue(result["vram_mib"])
            self.ram.setValue(result["ram_mib"])
            self.table.setPlainText(json.dumps(result, ensure_ascii=False, indent=2))
            self.status.setText(T('Оценка заполнена; проверь ресурсы повторно.'))

    def execute(self):
        if not self.plan or self.plan["status"] != "ready_to_stop" or not self.clients.isChecked():
            QMessageBox.information(self, 'Model Switch', T('Проверь план и подтверди остановку других клиентов.'))
            return
        args, digest = self.inputs(), self.plan["fingerprint"]
        if QMessageBox.question(self, 'Model Switch', T('Остановить исходную модель и проверить запуск целевой? Автоматического отката нет.')) != QMessageBox.StandardButton.Yes:
            return
        self.plan = None
        self.clients.setChecked(False)
        self.run_job(lambda: model_switch.execute(*args, digest), self.completed)

    def completed(self, result):
        self.table.setPlainText(json.dumps(result, ensure_ascii=False, indent=2))
        self.status.setText(result["status"])

    def open_journal(self):
        try:
            path = skill_manager._private_dir("model-switches")
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        except Exception as exc:
            self.status.setText(str(exc))

    def reject(self):
        if self.job is None:
            super().reject()

    def closeEvent(self, event):
        if self.job is not None:
            event.ignore()
        else:
            super().closeEvent(event)


class AgentDashboardDialog(QDialog):
    """Read-only, actual DreamTeam session state rather than inferred scheduling."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(T('Agent Dashboard'))
        self.resize(1160, 760)
        self.job = None
        self.after = None
        layout = QVBoxLayout(self)
        self.status = QLabel(T('Выбери работающую сессию DreamTeam.'))
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        controls = QHBoxLayout()
        self.session = QComboBox()
        controls.addWidget(self.session, 1)
        self.auto = QCheckBox(T('Автообновление (5 с)'))
        controls.addWidget(self.auto)
        self.reload = slim_btn(T('Обновить сессии'), self.load_sessions)
        controls.addWidget(self.reload)
        self.refresh_button = slim_btn(T('Обновить'), self.refresh)
        controls.addWidget(self.refresh_button)
        self.trace_button = slim_btn(T('Трассировка агентов'), self.trace_report)
        controls.addWidget(self.trace_button)
        self.resources_button = slim_btn(T('Память и контекст'), self.resource_report)
        controls.addWidget(self.resources_button)
        controls.addWidget(slim_btn(T('Открыть DreamTeam'), self.open_session))
        layout.addLayout(controls)
        self.agents = QTableWidget(0, 11)
        self.agents.setHorizontalHeaderLabels([T('Агент'), T('Роль'), T('Статус'), T('Модель'),
            T('Назначено'), T('Открытые задачи'), T('Завершено'), T('Ожидают ревью'),
            T('Токены вход'), T('Токены выход'), T('Контекст агента')])
        self.tasks = QTableWidget(0, 6)
        self.tasks.setHorizontalHeaderLabels(['ID', T('Название'), T('Статус'), T('Исполнитель'),
                                              T('Ревьюер'), T('Зависимости')])
        for table in (self.agents, self.tasks):
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            layout.addWidget(table, 1)
        self.timer = QTimer(self)
        self.timer.setInterval(5000)
        self.timer.timeout.connect(self.refresh)
        self.auto.toggled.connect(lambda checked: self.timer.start() if checked else self.timer.stop())
        self.session.currentIndexChanged.connect(lambda *_: self.refresh())
        QTimer.singleShot(0, self.load_sessions)

    def submit(self, fn, after):
        if self.job is not None:
            return
        self.session.setEnabled(False)
        self.reload.setEnabled(False)
        self.refresh_button.setEnabled(False)
        self.trace_button.setEnabled(False)
        self.resources_button.setEnabled(False)
        self.job = Worker(lambda: json.dumps(fn(), ensure_ascii=False), self)
        self.after = after
        self.result = None
        self.error = None
        self.job.done.connect(self.capture)
        self.job.failed.connect(self.capture_error)
        self.job.finished.connect(self.finished)
        self.job.start()

    def capture(self, text):
        self.result = json.loads(text)

    def capture_error(self, text):
        self.error = text

    def finished(self):
        job, self.job = self.job, None
        job.deleteLater()
        self.session.setEnabled(True)
        self.reload.setEnabled(True)
        self.refresh_button.setEnabled(True)
        self.trace_button.setEnabled(True)
        self.resources_button.setEnabled(True)
        if self.error:
            self.agents.setRowCount(0)
            self.tasks.setRowCount(0)
            self.status.setText(self.error)
            return
        try:
            self.after(self.result)
        except Exception as exc:
            self.status.setText(str(exc))

    def load_sessions(self):
        self.submit(skill_manager.dashboard_sessions, self.show_sessions)

    def show_sessions(self, rows):
        selected = self.session.currentData()
        self.session.blockSignals(True)
        self.session.clear()
        for row in rows:
            if row["status"] == "running":
                self.session.addItem(row["title"] + " · " + row["id"], row["id"])
        index = self.session.findData(selected)
        if index >= 0:
            self.session.setCurrentIndex(index)
        self.session.blockSignals(False)
        if self.session.count():
            self.refresh()
        else:
            self.agents.setRowCount(0)
            self.tasks.setRowCount(0)
            self.status.setText(T('Нет работающих сессий DreamTeam.'))

    def refresh(self):
        sid = self.session.currentData()
        if sid:
            self.submit(lambda: skill_manager.session_dashboard_extended(sid), self.show_state)

    def resource_report(self):
        sid = self.session.currentData()
        if sid:
            self.submit(lambda: skill_manager.session_resource_report(sid), self.show_resources)

    def show_resources(self, report):
        dialog = QDialog(self)
        dialog.setWindowTitle(T('Память и контекст'))
        dialog.resize(1060, 650)
        layout = QVBoxLayout(dialog)
        note = QLabel(T('Показатели всей системы. Контекст агента не равен объёму VRAM. Не меняет модель, KV-cache или настройки.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        for gpu in report["gpus"]:
            label = QLabel(f"GPU {gpu['index']} · {gpu['name']} · {gpu['used_mib']/1024:.2f}/{gpu['total_mib']/1024:.2f} GiB · free {gpu['free_mib']/1024:.2f} GiB")
            label.setTextFormat(Qt.TextFormat.PlainText)
            layout.addWidget(label)
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(round(100 * gpu["used_mib"] / gpu["total_mib"]) if gpu["total_mib"] else 0)
            layout.addWidget(bar)
        ram = report["ram"]
        if "available_gib" in ram:
            layout.addWidget(QLabel(f"RAM · {ram['ram']:.2f}/{ram['ram_total']:.2f} GiB · available {ram['available_gib']:.2f} GiB · swap {ram.get('swap', 0):.2f} GiB"))
        layout.addWidget(QLabel(T('Лимит LLM сессии: ') + str(report["session_limit"]) +
                                " · " + T('Работающие сессии: ') + str(report["running_sessions"])))
        table = QTableWidget(0, 9)
        table.setHorizontalHeaderLabels([T('Модель'), T('Сервер'), T('Контекст слота'), T('Контекст сервера'), T('Лимит агента'),
                                         T('Макс. контекст'), T('Выход'), T('Рекомендуемый контекст'), T('Предупреждения')])
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.fill(table, [[row.get(k) for k in ("profile", "alias", "slot_context", "server_context", "configured_context",
                  "largest_agent_context", "max_output", "recommended_context", "warnings")] for row in report["models"]])
        layout.addWidget(table, 1)
        if any("long_context_trial_32k" in row.get("warnings", []) for row in report["models"]):
            advisory = QLabel(T('STRATA: начни с пробного лимита истории 32K в профиле DreamTeam; окно сервера можно сохранить. Это рекомендация для измерения скорости, не жёсткий лимит и не автоматическая настройка.'))
            advisory.setWordWrap(True)
            layout.addWidget(advisory)
        pressure_labels = {"normal": T('Нормально'), "monitor": T('Следить за контекстом'),
                           "review_context": T('Проверить необходимость сокращения'), "unknown": T('Неизвестно')}
        for model in report["models"]:
            pressure = context_compaction.pressure(model)
            ratio = pressure["ratio"]
            capacity_kind = T('Контекст слота') if pressure["verified_slot"] else T('Непроверенный лимит')
            reserve_note = "" if pressure.get("output_reserve_known") else " · " + T('Резерв ответа неизвестен')
            label = QLabel(f"{model.get('profile', '?')} · {pressure_labels[pressure['status']]} · " +
                           (f"{ratio * 100:.1f}% · " if ratio is not None else "") + capacity_kind + reserve_note)
            label.setTextFormat(Qt.TextFormat.PlainText)
            layout.addWidget(label)
        preview = QPlainTextEdit(json.dumps(report, ensure_ascii=False, indent=2))
        preview.setReadOnly(True)
        layout.addWidget(preview, 1)
        layout.addWidget(slim_btn(T('Закрыть'), dialog.accept))
        self.timer.stop()
        try:
            dialog.exec()
        finally:
            if self.auto.isChecked():
                self.timer.start()

    def trace_report(self):
        sid = self.session.currentData()
        if sid:
            self.submit(lambda: skill_manager.session_trace_report(sid), self.show_traces)

    def show_traces(self, report):
        if not report.get("available"):
            QMessageBox.information(self, 'DreamTeam', report.get("reason", "Unavailable"))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(T('Трассировка агентов'))
        dialog.resize(1120, 690)
        layout = QVBoxLayout(dialog)
        totals = report["totals"]
        def number(key):
            return str(totals[key]) if totals.get(key) is not None else "—"
        note = QLabel(T('Сохранённые трассы: ') + number("traces") + " · LLM: " + number("llm_calls") +
                      " · Tools: " + number("tool_calls") + " · " + T('Ошибки: ') + number("errors") +
                      "\n" + T('Токены вход') + ": " + number("input_tokens") + " · " +
                      T('Токены выход') + ": " + number("output_tokens") +
                      "\n" + T('Счётчики только по сохранённым трассам; длительность трассы не равна времени LLM.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        tabs = QTabWidget()
        layout.addWidget(tabs)
        def table(title, rows, headers, keys):
            widget = QTableWidget(0, len(keys))
            widget.setHorizontalHeaderLabels(headers)
            widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            self.fill(widget, [[row.get(k) for k in keys] for row in rows])
            tabs.addTab(widget, title)
        table(T('Последние 100 трасс'), report["recent"],
              ["ID", T('Агент'), T('Модель'), T('Статус'), T('Задачи'), "LLM", "Tools",
               T('Ошибки'), T('Токены вход'), T('Токены выход'), "ms"],
              ["id", "agent", "model", "status", "tasks", "llm_calls", "tool_calls", "errors",
               "input_tokens", "output_tokens", "duration_ms"])
        table(T('Инструменты'), report["tools"], [T('Название'), T('Вызовы'), T('Ошибки'), "avg ms", "max ms"],
              ["name", "calls", "errors", "avg_ms", "max_ms"])
        table(T('Модели'), report["models"], [T('Модель'), T('Вызовы'), T('Ошибки'), "avg ms", T('Токены выход')],
              ["name", "calls", "errors", "avg_ms", "output_tokens"])
        layout.addWidget(slim_btn(T('Закрыть'), dialog.accept))
        # Suspend auto-refresh while the user examines the immutable snapshot.
        self.timer.stop()
        try:
            dialog.exec()
        finally:
            if self.auto.isChecked():
                self.timer.start()

    @staticmethod
    def fill(table, values):
        table.setSortingEnabled(False)
        table.setRowCount(len(values))
        for i, row in enumerate(values):
            for j, value in enumerate(row):
                text = "—" if value is None else (", ".join(map(str, value)) if isinstance(value, list) else str(value))
                cell = QTableWidgetItem(text)
                cell.setToolTip(text)
                table.setItem(i, j, cell)

    def show_state(self, state):
        self.fill(self.agents, [[a[k] for k in ("name", "role", "status", "model", "assigned_total",
            "open_tasks", "done", "reviews_waiting", "tokens_in", "tokens_out", "context_tokens")] for a in state["agents"]])
        self.fill(self.tasks, [[t[k] for k in ("id", "title", "status", "assignee", "reviewer", "depends_on")]
                               for t in state["tasks"]])
        text = T('Агенты: ') + str(len(state["agents"])) + " · " + T('Задачи: ') + str(len(state["tasks"]))
        text += " · " + T('Ревью пользователя: ') + str(len(state["user_reviews"]))
        limit = state.get("max_parallel_llm_calls")
        text += " · " + T('Лимит LLM сессии: ') + (str(limit) if limit is not None else "—")
        if limit is not None and limit != 1:
            text += "\n" + T('Сессия не в однопоточном режиме.')
        attached, capacity = state.get("attached_skill_count"), state.get("max_attached_skills")
        text += " · Skills: " + (str(attached) if attached is not None else "—") + "/" + (str(capacity) if capacity is not None else "—")
        if state.get("execution_error"):
            text += "\n" + state["execution_error"]
        if state["paused"]:
            text += " · " + T('Пауза')
        if state["auto_reply"]:
            text += "\n" + T('Включены автоответы: техническая приёмка не гарантирует реальное подтверждение.')
        if state["mode"] == "thread":
            text += "\n" + T('Режим обсуждения: граф задач недоступен.')
        self.status.setText(text)

    def open_session(self):
        sid = self.session.currentData()
        if sid:
            QDesktopServices.openUrl(QUrl(skill_manager.BASE + "/s/" + sid + "/"))

    def reject(self):
        if self.job is None:
            self.timer.stop()
            super().reject()

    def closeEvent(self, event):
        if self.job is not None:
            event.ignore()
        else:
            self.timer.stop()
            super().closeEvent(event)


class ContextBudgetDialog(QDialog):
    """Edit and copy local advisory budgets for a team and running model."""
    def __init__(self, parent, snapshot, team, profiles):
        super().__init__(parent)
        self.snapshot, self.team, self.profiles = snapshot, team, profiles
        self.plan = None
        self.saved, self.evidence = {}, {}
        self.report = None
        self.setWindowTitle('Context Budget Manager · ' + team["name"])
        self.resize(1100, 720)
        layout = QVBoxLayout(self)
        note = QLabel(T('Бюджеты контекста — рекомендации, не ограничения DreamTeam. Качество важнее сокращения контекста.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        self.model = QComboBox()
        for model in agent_benchmark.ready_models():
            self.model.addItem(f"{model['alias']} · {model.get('backend') or '?'}", model["alias"])
        layout.addWidget(self.model)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels([T('Агент'), T('Всего токенов'), T('Резерв ответа'),
            T('Синтетический минимум'), T('Источник'), T('Предупреждения')])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.content_splitter = panel_splitter(self, 'ContextBudgetDialog', (self.table, self.preview), (360, 240))
        layout.addWidget(self.content_splitter, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        row = QHBoxLayout()
        for title, action in [(T('Обновить'), self.reload), (T('Импорт отчёта Benchmark'), self.import_report),
                              (T('Проверить бюджеты'), self.check), (T('Сохранить'), self.save),
                              (T('Копировать инструкцию'), self.copy_policy),
                              (T('Копировать команду запуска'), self.copy_command),
                              (T('Закрыть'), self.reject)]:
            row.addWidget(slim_btn(title, action))
        layout.addLayout(row)
        layout.addWidget(slim_btn(T('Копировать JSON-план'), self.copy_json))
        self.model.currentIndexChanged.connect(self.reload)
        QTimer.singleShot(0, self.reload)

    def reload(self, *_):
        self.plan = None
        self.evidence = {}
        self.report = None
        self.saved = {}
        self.table.setRowCount(0)
        self.preview.clear()
        try:
            alias = self.model.currentData()
            if not alias:
                raise ValueError(T('Запусти локальную модель.'))
            self.server = context_budget.server_info(alias)
            self.saved = context_budget.load(self.team["name"], alias, self.server["backend"])
            self.render(context_budget.build_plan(self.team["name"], self.profiles, self.server, self.saved))
        except Exception as exc:
            self.status.setText(str(exc))

    def edits(self):
        if self.plan is None:
            raise ValueError(T('Запусти локальную модель.'))
        return {r["key"]: (self.table.cellWidget(i, 1).value(), self.table.cellWidget(i, 2).value())
                for i, r in enumerate(self.plan["roles"])}

    def render(self, plan):
        self.plan = plan
        self.table.setRowCount(len(plan["roles"]))
        for i, r in enumerate(plan["roles"]):
            for col, value in ((0, r["name"]), (3, r["synthetic_floor"]), (4, r["source"]),
                               (5, ", ".join(r["warnings"]))):
                self.table.setItem(i, col, QTableWidgetItem(str(value if value is not None else '—')))
            for col, key, low, high in ((1, "total", 2048, 262144), (2, "output", 256, 32768)):
                spin = QSpinBox()
                spin.setRange(low, high)
                spin.setSingleStep(256)
                spin.setValue(r[key])
                self.table.setCellWidget(i, col, spin)
        self.preview.setPlainText(context_budget.policy_text(plan))
        server = plan["server"]
        self.status.setText(f"{server['backend']} · {server['capacity_status']} · "
                            f"{T('Контекст')}: {server.get('slot_context') or server.get('configured_context') or '—'} · "
                            f"{T('Максимальный бюджет')}: {plan['max_target']}")

    def check(self):
        try:
            edits = self.edits()
            server = context_budget.server_info(self.model.currentData())
            if (server["alias"], server["backend"]) != (self.server["alias"], self.server["backend"]):
                raise RuntimeError(T('Модель или backend изменились. Обнови профиль.'))
            if self.report is not None:
                self.evidence = context_budget.report_evidence(self.report, server, self.team["name"], self.profiles)
            self.server = server
            self.render(context_budget.build_plan(self.team["name"], self.profiles, self.server,
                                                  self.saved, self.evidence, edits))
            return True
        except Exception as exc:
            self.status.setText(str(exc))
            return False

    def import_report(self):
        if self.plan is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, T('Импорт отчёта Benchmark'),
            str(core.REPORTS / 'team-benchmark'), 'JSON (*.json)')
        if not path:
            return
        try:
            report = context_budget.read_report(path)
            evidence = context_budget.report_evidence(report, self.server, self.team["name"], self.profiles)
            self.report, self.evidence = report, evidence
            self.check()
        except Exception as exc:
            self.status.setText(str(exc))

    def save(self):
        if not self.check():
            return
        try:
            path = context_budget.save(self.plan, self.saved)
            self.saved = context_budget.load(self.team["name"], self.server["alias"], self.server["backend"])
            self.status.setText(T('Сохранено') + ' · ' + str(path))
        except Exception as exc:
            self.status.setText(str(exc))

    def copy_json(self):
        if self.check():
            QApplication.clipboard().setText(json.dumps(self.plan, ensure_ascii=False, indent=2))

    def copy_policy(self):
        if self.check():
            QApplication.clipboard().setText(context_budget.policy_text(self.plan))

    def copy_command(self):
        if self.check():
            QApplication.clipboard().setText(context_budget.launch_command(self.snapshot, self.team, self.plan))


class AgentMemoryManagerDialog(QDialog):
    def __init__(self, parent, team, profiles):
        super().__init__(parent)
        self.team = team
        self.setWindowTitle('Agent Memory Manager · ' + team)
        self.resize(980, 700)
        layout = QVBoxLayout(self)
        note = QLabel(T('Техническая память: общая, проектная и персональная. Только принятые записи участвуют в поиске. HR изолирован.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        self.project = QLineEdit()
        self.role = QComboBox()
        for p in profiles:
            if p["key"] != skill_manager.HR_KEY:
                self.role.addItem(p.get("display_name", p["key"]), p["key"])
        self.scope = QComboBox()
        self.scope.addItem(T('Общая память команды'), 'team')
        self.scope.addItem(T('Проектная память'), 'project')
        self.scope.addItem(T('Персональная память'), 'personal')
        self.scope.setCurrentIndex(1)
        self.query = QLineEdit()
        form.addRow(T('Проект'), self.project)
        form.addRow(T('Агент'), self.role)
        form.addRow(T('Область'), self.scope)
        form.addRow(T('Поиск'), self.query)
        layout.addLayout(form)
        self.items = QListWidget()
        layout.addWidget(self.items, 2)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        layout.addWidget(self.preview, 3)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        row = QHBoxLayout()
        for title, action in [(T('Обновить'), self.refresh), (T('Поиск'), self.search),
                              (T('Добавить карточку'), self.add_card),
                              (T('Принять'), lambda: self.review('accepted')),
                              (T('Отклонить'), lambda: self.review('rejected')),
                              (T('Закрыть'), self.reject)]:
            row.addWidget(slim_btn(title, action))
        layout.addLayout(row)
        self.rows = []
        self.items.currentRowChanged.connect(self.details)
        for signal in (self.project.textChanged, self.role.currentIndexChanged, self.scope.currentIndexChanged):
            signal.connect(self.clear)

    def clear(self, *_):
        self.rows = []
        self.items.clear()
        self.preview.clear()

    def render(self, rows):
        self.clear()
        self.rows = rows
        for r in rows:
            card = r["card"]
            self.items.addItem(f"{r['scope']} · {r['status']} · {card['date']} · {card['summary'][:100]}")
        self.status.setText(str(len(rows)))
        if rows:
            self.items.setCurrentRow(0)

    def details(self, index):
        self.preview.setPlainText(json.dumps(self.rows[index], ensure_ascii=False, indent=2)
                                  if 0 <= index < len(self.rows) else "")

    def refresh(self):
        try:
            scope, project = self.scope.currentData(), self.project.text().strip()
            rows = (agent_memory.personal_cards(project, self.role.currentData()) if scope == 'personal'
                    else agent_memory.shared_cards(self.team, scope, project))
            self.render(rows)
        except Exception as exc:
            self.clear()
            self.status.setText(str(exc))

    def search(self):
        try:
            self.render(agent_memory.search(self.team, self.project.text().strip(),
                                             self.role.currentData(), self.query.text()))
        except Exception as exc:
            self.clear()
            self.status.setText(str(exc))

    def add_card(self):
        try:
            scope = self.scope.currentData()
            project = 'shared' if scope == 'team' else agent_memory.label(self.project.text())
            draft = agent_memory.template(project)
            from datetime import date
            draft["date"] = date.today().isoformat()
            dialog = QDialog(self)
            dialog.setWindowTitle(T('Добавить карточку'))
            dialog.resize(730, 560)
            layout = QVBoxLayout(dialog)
            label = QLabel(T('Не сохраняй секреты, приватный код и карьерные сведения в технической памяти.'))
            label.setWordWrap(True)
            layout.addWidget(label)
            editor = QPlainTextEdit()
            editor.setPlainText(json.dumps(draft, ensure_ascii=False, indent=2))
            layout.addWidget(editor)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            card = skill_manager.validate_memory_card(json.loads(editor.toPlainText()))
            if card["project"] != project:
                raise ValueError(T('Проект карточки не совпадает с выбранным.'))
            if scope == 'personal':
                skill_manager.import_memory_card(agent_memory.technical_role(self.role.currentData()), card)
            else:
                agent_memory.add(self.team, scope, project, card)
            self.refresh()
        except Exception as exc:
            self.status.setText(str(exc))

    def review(self, decision):
        index = self.items.currentRow()
        if not 0 <= index < len(self.rows):
            return
        r = self.rows[index]
        if QMessageBox.question(self, 'Agent Memory Manager',
                T('Подтвердить решение по выбранной карточке?')) != QMessageBox.StandardButton.Yes:
            return
        try:
            if r["scope"] == 'personal':
                skill_manager.review_memory_card(agent_memory.technical_role(self.role.currentData()), r["id"], decision)
            else:
                agent_memory.review(self.team, r["scope"], r["card"]["project"], r["id"], decision)
            self.refresh()
        except Exception as exc:
            self.status.setText(str(exc))


class ContextHandoffDialog(QDialog):
    def __init__(self, parent, profiles, team, library):
        super().__init__(parent)
        self.profiles = profiles
        self.team = team
        self.library = library
        self.setWindowTitle('Context Handoff · ' + team)
        self.resize(940, 740)
        layout = QVBoxLayout(self)
        note = QLabel(T('Адресная карточка задачи: укажи цель, источники и критерии приёмки. Не добавляй секреты. Отправка в DreamTeam выполняется вручную.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        self.recipient = QComboBox()
        for p in profiles:
            self.recipient.addItem(p.get("display_name", p["key"]), p["key"])
        layout.addWidget(self.recipient)
        self.assigned = QLabel()
        self.assigned.setWordWrap(True)
        layout.addWidget(self.assigned)
        self.draft = QPlainTextEdit()
        layout.addWidget(self.draft, 3)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        layout.addWidget(self.preview, 2)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        row = QHBoxLayout()
        for title, action in [(T('Новый шаблон'), self.reset), (T('Открыть'), self.open_card),
                              (T('Подобрать Skills'), self.select_skills),
                              (T('Подобрать знания'), self.select_memory),
                              (T('Проверить'), self.check), (T('Сохранить'), self.save),
                              (T('Копировать инструкцию'), self.copy), (T('Закрыть'), self.reject)]:
            row.addWidget(slim_btn(title, action))
        layout.addLayout(row)
        compaction_row = QHBoxLayout()
        compaction_row.addWidget(slim_btn(T('Сократить контекст'), self.compact_context))
        compaction_row.addWidget(slim_btn(T('Восстановить контекст'), self.restore_context))
        layout.addLayout(compaction_row)
        self.recipient.currentIndexChanged.connect(self.show_skills)
        self.draft.textChanged.connect(self.preview.clear)
        self.reset()

    def selected(self):
        return next(p for p in self.profiles if p["key"] == self.recipient.currentData())

    def show_skills(self, *_):
        self.assigned.setText('Skills: ' + ', '.join(self.selected()["skills"]))

    def reset(self):
        if self.draft.toPlainText() and QMessageBox.question(self, 'Context Handoff',
                T('Заменить текущий черновик шаблоном?')) != QMessageBox.StandardButton.Yes:
            return
        self.show_skills()
        self.draft.setPlainText(json.dumps(context_handoff.template(self.selected()),
                                           ensure_ascii=False, indent=2))
        self.status.clear()

    def open_card(self):
        if self.draft.toPlainText() and QMessageBox.question(self, 'Context Handoff',
                T('Заменить текущий черновик шаблоном?')) != QMessageBox.StandardButton.Yes:
            return
        path, _ = QFileDialog.getOpenFileName(self, T('Открыть'), str(core.HOME / '.local/share/ai-model-lab/task-handoffs'),
                                              'JSON (*.json)')
        if not path:
            return
        try:
            card = context_handoff.read(path, self.profiles)
            self.recipient.setCurrentIndex(self.recipient.findData(card["recipient"]))
            self.draft.setPlainText(json.dumps(card, ensure_ascii=False, indent=2))
            self.check()
        except Exception as exc:
            self.status.setText(str(exc))

    def check(self):
        try:
            result = context_handoff.render(json.loads(self.draft.toPlainText()), self.profiles)
            if result["card"]["recipient"] != self.recipient.currentData():
                raise ValueError(T('Получатель карточки не совпадает с выбранной ролью.'))
            self.preview.setPlainText(result["text"])
            self.status.setText(f"{result['utf8_bytes']} bytes · " + T('Точное число токенов неизвестно'))
            return result
        except Exception as exc:
            self.preview.clear()
            self.status.setText(str(exc))
            return None

    def compact_context(self):
        checked = self.check()
        if not checked:
            return
        try:
            card = checked["card"]
            rows = context_compaction.blocks(card["optional_context"])
            if not rows:
                raise ValueError(T('Нет необязательных блоков для архивации.'))
            dialog = QDialog(self)
            dialog.setWindowTitle('Context Compaction Engine')
            dialog.resize(880, 650)
            layout = QVBoxLayout(dialog)
            note = QLabel(T('Отметь только устаревшие или дублирующие необязательные блоки. Требования и источники не изменяются. Оригинал сохранится локально.'))
            note.setWordWrap(True)
            layout.addWidget(note)
            items = QListWidget()
            layout.addWidget(items, 2)
            text = QPlainTextEdit()
            text.setReadOnly(True)
            layout.addWidget(text, 3)
            for r in rows:
                label = f"{r['index'] + 1} · {r['bytes']} B · " + r["text"][:100].replace("\n", " ")
                if r["duplicate"]:
                    label += " · " + T('Дубликат')
                item = QListWidgetItem(label)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Unchecked)
                items.addItem(item)
            items.currentRowChanged.connect(lambda i: text.setPlainText(rows[i]["text"] if 0 <= i < len(rows) else ""))
            items.setCurrentRow(0)
            reason = QLineEdit()
            reason.setPlaceholderText(T('Причина архивации'))
            layout.addWidget(reason)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            indices = [r["index"] for i, r in enumerate(rows) if items.item(i).checkState() == Qt.CheckState.Checked]
            plan = context_compaction.plan(self.team, self.profiles, card, indices, reason.text())
            preview = QDialog(self)
            preview.setWindowTitle(T('Предпросмотр сокращённого контекста'))
            preview.resize(880, 620)
            p_layout = QVBoxLayout(preview)
            p_layout.addWidget(QLabel(f"{plan['before_bytes']} B → {plan['after_bytes']} B · " +
                                     T('Точное число токенов неизвестно')))
            p_text = QPlainTextEdit(json.dumps(plan["compacted"], ensure_ascii=False, indent=2))
            p_text.setReadOnly(True)
            p_layout.addWidget(p_text)
            p_buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            p_buttons.accepted.connect(preview.accept)
            p_buttons.rejected.connect(preview.reject)
            p_layout.addWidget(p_buttons)
            if preview.exec() != QDialog.DialogCode.Accepted:
                return
            saved = context_compaction.save(self.team, self.profiles, card, indices, reason.text())
            self.draft.setPlainText(json.dumps(saved["compacted"], ensure_ascii=False, indent=2))
            self.check()
            self.status.setText(T('Контекст сохранён в контрольной точке') + ' · ' + saved["id"])
        except Exception as exc:
            self.status.setText(str(exc))

    def restore_context(self):
        checked = self.check()
        if not checked:
            return
        try:
            card = checked["card"]
            import re
            matches = re.findall(re.escape(context_compaction.MARKER) + r"([0-9a-f]{32})\.", card["optional_context"])
            if len(matches) != 1:
                raise ValueError(T('Контрольная точка в карточке не найдена.'))
            restored = context_compaction.restore(self.team, self.profiles, card, matches[0])
            if QMessageBox.question(self, 'Context Compaction Engine', T('Восстановить исходную карточку?')) != QMessageBox.StandardButton.Yes:
                return
            self.draft.setPlainText(json.dumps(restored, ensure_ascii=False, indent=2))
            self.check()
        except Exception as exc:
            self.status.setText(str(exc))

    def select_memory(self):
        checked = self.check()
        if not checked:
            return
        try:
            profile = self.selected()
            agent_memory.technical_role(profile["key"])
            project, ok = QInputDialog.getText(self, 'Agent Memory Manager', T('Проект'))
            if not ok or not project.strip():
                return
            project = project.strip()
            card = checked["card"]
            rows = agent_memory.search(self.team, project, profile["key"], card["goal"])
            dialog = QDialog(self)
            dialog.setWindowTitle(T('Подобрать знания'))
            dialog.resize(850, 600)
            layout = QVBoxLayout(dialog)
            note = QLabel(T('Выбери только необходимые принятые записи. Источники нужно перепроверить.'))
            note.setWordWrap(True)
            layout.addWidget(note)
            items = QListWidget()
            layout.addWidget(items)
            for r in rows:
                item = QListWidgetItem(f"{r['scope']} · {r['score']} · {r['card']['summary']}")
                item.setToolTip(r["card"]["evidence"])
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Unchecked)
                items.addItem(item)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            selected = [(r["scope"], r["id"]) for i, r in enumerate(rows)
                        if items.item(i).checkState() == Qt.CheckState.Checked]
            updated = agent_memory.attach(self.team, project, profile, card, selected)
            self.draft.setPlainText(json.dumps(updated, ensure_ascii=False, indent=2))
            self.check()
        except Exception as exc:
            self.status.setText(str(exc))

    def select_skills(self):
        checked = self.check()
        if not checked:
            return
        try:
            card = checked["card"]
            profile = self.selected()
            limit, ok = QInputDialog.getInt(self, 'Dynamic Skill Selector',
                T('Максимум дополнительных рекомендуемых Skills'), 4, 0, 20, 1)
            if not ok:
                return
            result = skill_selector.recommend(profile, card, self.library, limit=limit)
            dialog = QDialog(self)
            dialog.setWindowTitle('Dynamic Skill Selector')
            dialog.resize(780, 560)
            layout = QVBoxLayout(dialog)
            note = QLabel(T('Рекомендации по теме задачи. Обязательные и выбранные вручную Skills сохраняются.'))
            note.setWordWrap(True)
            layout.addWidget(note)
            items = QListWidget()
            layout.addWidget(items)
            for row in result["candidates"]:
                label = row["name"] + f" · {row['score']}"
                if row["topics"]:
                    label += " · " + ", ".join(row["topics"])
                if not row["available"]:
                    label += " · " + T('Отсутствует')
                if row["pinned"] or row["manual"]:
                    label += " · " + T('Обязательный / ручной')
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, row["name"])
                item.setToolTip(row["description"])
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if row["name"] in result["selected"] else Qt.CheckState.Unchecked)
                if row["pinned"] or row["manual"] or not row["available"]:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
                items.addItem(item)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            names = [items.item(i).data(Qt.ItemDataRole.UserRole) for i in range(items.count())
                     if items.item(i).checkState() == Qt.CheckState.Checked]
            updated = skill_selector.apply_selection(profile, card, result, names)
            self.draft.setPlainText(json.dumps(updated, ensure_ascii=False, indent=2))
            self.check()
        except Exception as exc:
            self.status.setText(str(exc))

    def save(self):
        result = self.check()
        if result:
            try:
                path = context_handoff.save(result["card"], self.profiles)
                self.status.setText(T('Сохранено') + ' · ' + str(path))
            except Exception as exc:
                self.status.setText(str(exc))

    def copy(self):
        result = self.check()
        if result:
            QApplication.clipboard().setText(result["text"])


class TeamBuilderDialog(QDialog):
    """Native DreamTeam saved teams, ordered member list, portable bundles."""
    def reject(self):
        if self.job is None:
            super().reject()

    def closeEvent(self, event):
        if self.job is not None:
            event.ignore()
        else:
            super().closeEvent(event)

    run_job = SkillManagerDialog.run_job
    capture_result = SkillManagerDialog.capture_result
    capture_error = SkillManagerDialog.capture_error
    finish_job = SkillManagerDialog.finish_job
    confirmed = SkillManagerDialog.confirmed

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(T('Конструктор команд'))
        self.resize(980, 700)
        self.job = None
        self.after = None
        self.snapshot = None
        self.lib = {}
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText(T('Поиск команд'))
        layout.addWidget(self.search)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels([T('Название'), T('Агенты'), 'Skills', T('Отсутствует'),
                                              T('Не хватает штатных ролей')])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in range(1, 5):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.content_splitter = panel_splitter(self, 'TeamBuilderDialog', (self.table, self.preview), (240, 360))
        layout.addWidget(self.content_splitter, 1)
        self.actions = QWidget()
        buttons = QVBoxLayout(self.actions)
        for specs in [
            [(T('Обновить'), self.refresh), (T('Создать команду'), lambda: self.edit(False)),
             (T('Редактировать команду'), lambda: self.edit(True)), (T('Удалить команду'), self.delete)],
            [(T('Пресеты студии'), self.presets), (T('Экспорт команды'), self.export_team),
             (T('Импорт команды'), self.import_team), (T('Открыть DreamTeam'), self.open_hub)],
            [(T('Копировать имя команды'), self.copy_name),
             (T('Копировать команду запуска'), self.copy_launch), (T('Закрыть'), self.reject)],
            [(T('Включить карьерный аудит'), self.enable_career_audit),
             (T('Порядок работы команды'), self.copy_workflow),
             (T('Полный состав разработки'), self.full_roster)],
            [(T('Убрать дубли команд'), self.cleanup_teams)],
            [('Team Benchmark', self.open_team_benchmark), ('Context Budget Manager', self.open_context_budget),
             ('Context Handoff', self.open_context_handoff), ('Agent Memory Manager', self.open_agent_memory)],
            [('End-to-End Team Benchmark', self.open_delivery_benchmark), ('Agent Performance Analytics', self.open_agent_analytics)],
            [('DreamTeam Integration Benchmark', self.open_integration_benchmark), ('Skill Optimization Engine', self.open_skill_optimization)],
        ]:
            row = QHBoxLayout()
            for title, action in specs:
                row.addWidget(slim_btn(title, action))
            buttons.addLayout(row)
        layout.addWidget(self.actions)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.search.textChanged.connect(self.render)
        self.table.currentItemChanged.connect(lambda *_: self.details())
        QTimer.singleShot(0, self.refresh)

    def refresh(self, report=None):
        def load():
            return {"snapshot": skill_manager.team_snapshot(), "library": skill_manager.library()}
        def done(data):
            self.snapshot = data["snapshot"]
            self.lib = data["library"]
            self.installed = {e["name"] for e in self.lib["library"] if not e.get("error")}
            self.render()
            if report is not None:
                self.preview.setPlainText(json.dumps(report, ensure_ascii=False, indent=2))
        self.run_job(load, done)

    def selected(self):
        if self.snapshot is None:
            return None
        item = self.table.item(self.table.currentRow(), 0)
        name = item.text() if item else None
        return next((t for t in self.snapshot["teams"] if t["name"] == name), None)

    def render(self, *_):
        if self.snapshot is None:
            return
        previous = self.selected()
        query = self.search.text().casefold()
        self.table.setRowCount(0)
        for team in self.snapshot["teams"]:
            if query not in json.dumps(team, ensure_ascii=False).casefold():
                continue
            status = skill_manager.team_status(self.snapshot, team, self.installed)
            row = self.table.rowCount()
            self.table.insertRow(row)
            missing = len(status["missing_roles"]) + len(status["hidden_roles"]) + len(status["missing_skills"])
            for col, value in enumerate((team["name"], str(status["members"]), str(len(status["skills"])), str(missing),
                                         str(len(status["missing_roster"])) if status["career_audit_required"] else '—')):
                self.table.setItem(row, col, QTableWidgetItem(value))
            if previous and previous["name"] == team["name"]:
                self.table.selectRow(row)
        if self.table.currentRow() < 0 and self.table.rowCount():
            self.table.selectRow(0)
        self.details()

    def details(self):
        team = self.selected()
        if not team:
            self.preview.clear()
            return
        status = skill_manager.team_status(self.snapshot, team, self.installed)
        self.preview.setPlainText(team["name"] + "\n\n" + "\n".join(
            f"{i+1}. {n}" for i, n in enumerate(team["roles"])) +
            "\n\n" + json.dumps(status, ensure_ascii=False, indent=2))

    def edit(self, existing):
        if self.snapshot is None:
            return
        team = self.selected() if existing else None
        if existing and team is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(T('Редактировать команду') if existing else T('Создать команду'))
        dialog.resize(740, 560)
        layout = QVBoxLayout(dialog)
        name = QLineEdit(team["name"] if team else "")
        name.setPlaceholderText(T('Название'))
        layout.addWidget(name)
        available = QComboBox()
        for p in skill_manager.agent_profiles(self.snapshot, get_language()):
            if not p["hidden"]:
                available.addItem(p["display_name"], p["name"])
        layout.addWidget(available)
        members = QListWidget()
        for role in team["roles"] if team else []:
            members.addItem(role)
        layout.addWidget(members)
        note = QLabel(T('При сохранении команды разработки добавляются все 19 штатных ролей. Оркестратор первый; задачи распределяются по необходимости.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        def add():
            role = available.currentData()
            if role and members.count() < 200:
                members.addItem(role)
                members.setCurrentRow(members.count()-1)
        def remove():
            i = members.currentRow()
            if i >= 0:
                members.takeItem(i)
        def move(delta):
            i = members.currentRow()
            j = i + delta
            if i >= 0 and 0 <= j < members.count():
                item = members.takeItem(i)
                members.insertItem(j, item)
                members.setCurrentRow(j)
        row = QHBoxLayout()
        for title, action in [(T('Добавить'), add), (T('Удалить'), remove),
                              (T('Выше'), lambda: move(-1)), (T('Ниже'), lambda: move(1))]:
            row.addWidget(slim_btn(title, action))
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        layout.addWidget(buttons)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = [members.item(i).text() for i in range(members.count())]
        snapshot, title = self.snapshot, name.text()
        previous = team["name"] if team else None
        self.run_job(lambda: skill_manager.save_team(snapshot, title, values, previous=previous), self.refresh)

    def delete(self):
        team = self.selected()
        if team and self.confirmed(T('Удалить только пресет команды? Агенты и Skills сохранятся.') + '\n' + team["name"]):
            snapshot = self.snapshot
            self.run_job(lambda: skill_manager.delete_team(snapshot, team["name"]), self.refresh)

    def presets(self):
        if self.confirmed(T('Добавить готовые команды студии без замены существующих?')):
            self.run_job(skill_manager.install_team_presets, self.refresh)

    def copy_name(self):
        team = self.selected()
        if team:
            QApplication.clipboard().setText(team["name"])
            self.status.setText(T('Имя команды скопировано'))

    def enable_career_audit(self):
        if self.snapshot is None:
            return
        team = self.selected()
        extra = [team["name"]] if team else []
        if self.confirmed(T('Добавить HR во все распознанные команды разработки и в выбранную команду?')):
            self.run_job(lambda: skill_manager.enable_career_audit(extra), self.refresh)

    def full_roster(self):
        if self.snapshot is None:
            return
        if self.confirmed(T('Развернуть полный состав: установить штатные Skills, создать недостающие роли, назначить Skills, дополнить команды разработки и создать Studio Full? Будут настроены лимит Skills и один LLM-запрос. Старые роли, модели и пользовательские Skills сохранятся.')):
            self.run_job(skill_manager.apply_studio_profiles, self.full_roster_done)

    def cleanup_teams(self):
        if self.snapshot is None:
            return
        snapshot = self.snapshot
        try:
            plan = skill_manager.team_cleanup_plan(snapshot)
        except (ValueError, RuntimeError, KeyError) as exc:
            QMessageBox.warning(self, 'Skills', str(exc))
            return
        if not plan["remove"]:
            QMessageBox.information(self, 'Skills', T('Дублирующих штатных команд не найдено.'))
            return
        detail = T('Удалить только перечисленные старые пресеты команд? Studio Full, роли, Skills и модели сохранятся. Будет создана резервная копия списка команд.')
        detail += '\n\n' + '\n'.join(plan["remove"])
        if plan["preserved"]:
            detail += '\n\n' + T('Изменённые команды сохранятся:') + '\n' + '\n'.join(plan["preserved"])
        if self.confirmed(detail):
            self.run_job(lambda: skill_manager.cleanup_duplicate_teams(snapshot, plan, confirmed=True), self.refresh)

    def full_roster_done(self, report):
        readiness = report.get("readiness", {})
        if report.get("status") != "complete" or not readiness.get("ready"):
            QMessageBox.warning(self, 'Skills', T('Развёртывание выполнено частично. Проверь отчёт: отсутствующие роли, Skills или ограничения.'))
        else:
            QMessageBox.information(self, 'Skills', T('Studio Full готова. Выбери эту команду для новой сессии DreamTeam.'))
        self.refresh(report)

    def copy_workflow(self):
        team = self.selected()
        if team:
            text = skill_manager.workflow_text(self.snapshot, team)
            self.preview.setPlainText(text)
            QApplication.clipboard().setText(text)
            self.status.setText(T('Порядок работы скопирован'))

    def open_agent_memory(self):
        team = self.selected()
        if not team:
            return
        try:
            profiles = team_benchmark.profiles_for_team(self.snapshot, team)
            AgentMemoryManagerDialog(self, team["name"], profiles).exec()
        except (ValueError, KeyError, RuntimeError) as exc:
            QMessageBox.warning(self, 'Agent Memory Manager', str(exc))

    def open_context_handoff(self):
        team = self.selected()
        if not team:
            return
        try:
            profiles = team_benchmark.profiles_for_team(self.snapshot, team)
            ContextHandoffDialog(self, profiles, team["name"], self.lib.get("library", [])).exec()
        except (ValueError, KeyError, RuntimeError) as exc:
            QMessageBox.warning(self, 'Context Handoff', str(exc))

    def open_context_budget(self):
        team = self.selected()
        if not team:
            return
        try:
            profiles = team_benchmark.profiles_for_team(self.snapshot, team)
            ContextBudgetDialog(self, self.snapshot, team, profiles).exec()
        except (ValueError, KeyError, RuntimeError) as exc:
            QMessageBox.warning(self, 'Context Budget Manager', str(exc))

    def open_skill_optimization(self):
        team = self.selected()
        if team:
            try:
                profiles = team_benchmark.profiles_for_team(self.snapshot, team)
                SkillOptimizationDialog(self, profiles).exec()
            except (ValueError, KeyError, RuntimeError) as exc:
                QMessageBox.warning(self, 'Skill Optimization Engine', str(exc))

    def open_integration_benchmark(self):
        team = self.selected()
        if team:
            DreamTeamIntegrationDialog(self, team['name']).exec()

    def open_agent_analytics(self):
        AgentAnalyticsDialog(self).exec()

    def open_delivery_benchmark(self):
        team = self.selected()
        if not team:
            return
        try:
            profiles = team_benchmark.profiles_for_team(self.snapshot, team)
            team_delivery_benchmark.required_profiles(profiles)
            TeamDeliveryBenchmarkDialog(self, profiles, team["name"]).exec()
        except (ValueError, KeyError, RuntimeError) as exc:
            QMessageBox.warning(self, 'End-to-End Team Benchmark', str(exc))

    def open_team_benchmark(self):
        team = self.selected()
        if not team:
            return
        try:
            profiles = team_benchmark.profiles_for_team(self.snapshot, team)
        except (ValueError, KeyError, RuntimeError) as exc:
            QMessageBox.warning(self, 'Team Benchmark', str(exc))
            return
        TeamBenchmarkDialog(self, profiles, team["name"]).exec()

    def copy_launch(self):
        team = self.selected()
        if team:
            QApplication.clipboard().setText(skill_manager.career_team_launch_command(self.snapshot, team))
            self.status.setText(T('Команда запуска скопирована'))

    def open_hub(self):
        QDesktopServices.openUrl(QUrl(skill_manager.BASE))

    def export_team(self):
        team = self.selected()
        if not team:
            return
        with_files = self.confirmed(T('Включить файлы Skills? Проверь их на приватные данные. Нет — только профили и ссылки на Skills.'))
        if with_files and (self.lib.get("container") or self.lib.get("sandbox")):
            QMessageBox.warning(self, 'Teams', T('Локальная библиотека недоступна. Используй DreamTeam WebUI.'))
            return
        root = self.lib["library_dir"] if with_files else None
        path, _ = QFileDialog.getSaveFileName(self, T('Экспорт команды'), str(Path.home() / "studio.team.json"), 'Team bundle (*.json)')
        if path:
            snapshot, language = self.snapshot, get_language()
            self.run_job(lambda: skill_manager.write_team_bundle(path, skill_manager.make_team_bundle(
                snapshot, team, root=root, language=language)), lambda result: self.preview.setPlainText(result))

    def import_team(self):
        path, _ = QFileDialog.getOpenFileName(self, T('Импорт команды'), str(Path.home()), 'Team bundle (*.json)')
        if not path:
            return
        def loaded(data):
            team = data["team"]
            summary = team["name"] + "\n" + "\n".join(team["roles"])
            if self.confirmed(T('Импортировать команду и ее профили? Существующие данные не заменяются. Проверь пакет перед наймом.') + "\n\n" + summary):
                self.run_job(lambda: skill_manager.import_team_bundle(data), self.refresh)
        self.run_job(lambda: skill_manager.read_team_bundle(path), loaded)


class SettingsWheelGuard(QObject):
    """Wheel events over value editors scroll the settings page, never change values."""
    def __init__(self, scroll):
        super().__init__(scroll)
        self.scroll = scroll

    def watch(self, widget):
        widget.installEventFilter(self)
        if isinstance(widget, QComboBox) and widget.lineEdit() is not None:
            widget.lineEdit().installEventFilter(self)
        elif isinstance(widget, (QSpinBox, QDoubleSpinBox)):
            for child in widget.findChildren(QLineEdit):
                child.installEventFilter(self)
        elif isinstance(widget, QPlainTextEdit):
            widget.viewport().installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Wheel:
            # The popup's list is not watched: scrolling an explicitly opened
            # menu still works, as do typing, arrow keys and spinbox buttons.
            QApplication.sendEvent(self.scroll.viewport(), event)
            event.accept()
            return True
        return super().eventFilter(watched, event)


class ColumnFilterPopup(QDialog):
    """Small anchored, searchable checkbox list for header-column filtering."""
    def __init__(self, title, values, selected, parent=None):
        super().__init__(parent)
        self.setWindowTitle(T('Фильтр: ') + title)
        self.setWindowFlags(Qt.WindowType.Popup)
        self.setMinimumWidth(270)
        self.sort_order = None
        self.values = list(values)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.addWidget(QLabel(T('Фильтр: ') + title))
        self.search = QLineEdit()
        self.search.setPlaceholderText(T('Найти значение…'))
        layout.addWidget(self.search)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumHeight(90)
        scroll.setMaximumHeight(245)
        panel = QWidget()
        inner = QVBoxLayout(panel)
        inner.setSpacing(3)
        self.checks = {}
        for value in self.values:
            if title == '★':
                caption = T('★ В избранном') if value == '★' else T('☆ Не в избранном')
            else:
                caption = str(value)
            checkbox = QCheckBox(caption)
            checkbox.setChecked(selected is None or value in selected)
            inner.addWidget(checkbox)
            self.checks[value] = checkbox
        inner.addStretch(1)
        scroll.setWidget(panel)
        layout.addWidget(scroll)
        self.search.textChanged.connect(self.search_values)
        row = QHBoxLayout()
        row.addWidget(btn(T('Все'), lambda: self.check_all(True), slim=True))
        row.addWidget(btn(T('Ничего'), lambda: self.check_all(False), slim=True))
        layout.addLayout(row)
        row_sort = QHBoxLayout()
        row_sort.addWidget(btn(T('↑ Сортировать'), lambda: self.choose_sort(Qt.SortOrder.AscendingOrder), slim=True))
        row_sort.addWidget(btn(T('↓ Сортировать'), lambda: self.choose_sort(Qt.SortOrder.DescendingOrder), slim=True))
        layout.addLayout(row_sort)
        row_buttons = QHBoxLayout()
        row_buttons.addWidget(btn(T('Сбросить'), self.clear_filter, slim=True))
        row_buttons.addWidget(btn(T('Применить'), self.accept, primary=True, slim=True))
        layout.addLayout(row_buttons)

    def search_values(self, text):
        query = text.strip().casefold()
        for value, widget in self.checks.items():
            widget.setVisible(query in value.casefold())

    def check_all(self, checked):
        for widget in self.checks.values():
            if widget.isVisible():
                widget.setChecked(checked)

    def clear_filter(self):
        for widget in self.checks.values():
            widget.setChecked(True)
        self.accept()

    def choose_sort(self, order):
        self.sort_order = order
        self.accept()

    def selected_values(self):
        selected = {value for value, widget in self.checks.items() if widget.isChecked()}
        return None if len(selected) == len(self.values) else selected


class Window(QMainWindow):
    def __init__(self):
        startup_started = time.monotonic()
        super().__init__()
        self._gui_diagnostics = GuiDiagnostics()
        self._gui_diag_label_at = 0.0
        self._gui_load_plan = None
        self._gui_load_report = None
        self._gui_load_original = None
        core.prepare()
        self.cfg = core.config()
        self.settings_data = core.settings()
        set_language(self.settings_data.get("language", "ru"))
        self.browser_mode_controls = {sid: [] for sid in service_browser.SERVICES}
        self.jobs = []
        self._monitor_snapshot = {}
        self._monitor_background = None
        self._process_monitor = ui_monitor.MonitorChannel(ui_monitor.ProcessUsageSampler(), interval=3)
        self._process_usage = None
        self._process_usage_error = None
        self._process_sample_at = None
        self._monitor = ui_monitor.SnapshotPoller(ui_monitor.collect_runtime_snapshot)
        self._telemetry_archive = telemetry_history.Archive(core.DATA / 'telemetry' / 'history.sqlite3')
        self._history_dialog = None
        self._resource_channels = {
            'gpus': ui_monitor.MonitorChannel(self._telemetry_archive.wrap('gpus', core.all_gpu_metrics)),
            'ram': ui_monitor.MonitorChannel(self._telemetry_archive.wrap('ram', core.ram_metrics)),
            'cpu': ui_monitor.MonitorChannel(self._telemetry_archive.wrap('cpu', ui_monitor.CpuSampler()), interval=3),
        }
        self._cpu_history = deque(maxlen=60)
        self._cpu_dialog = None
        self._resource_errors = {key: T('Ожидается проверка') for key in self._resource_channels}
        self._service_monitor = ui_monitor.MonitorChannel(
            lambda: ui_monitor.collect_service_snapshot(Window.builtin_state), interval=5)
        self._service_monitor_slow = False
        self._monitor_error = None
        self._service_monitor_errors = {'builtins', 'custom'}
        self._monitor_started = None
        self._monitor_slow = False
        self._log_poller = ui_monitor.SnapshotPoller(ui_monitor.collect_log_tail)
        self._log_generation = 0
        self._log_cursor = None
        self._agent_tool_poller = ui_monitor.CachedSnapshotPoller(
            lambda: {sid: agent_tools.installed(sid) for sid in agent_tools.TOOLS}, interval=30)
        self._agent_tool_states = {}
        self._agent_tool_error = None
        self._agent_tool_signature = None
        self._model_details_cache = ModelDetailsCache()
        self._client_probe = ui_monitor.CachedSnapshotPoller(ui_monitor.collect_client_availability, interval=30)
        self._client_availability = {}
        self._client_probe_error = None
        self._client_launch_job = None
        self._auto_tune_busy = False
        self._experiment_drafts = {}
        self._experiment_save_pending = False
        self._selection_transfer_pending = False
        self._benchmark_profiles_poller = ui_monitor.CachedSnapshotPoller(
            ui_monitor.collect_benchmark_profiles, interval=10)
        self._benchmark_profiles_error = None
        self.agent_tool_busy = False
        self.proc = None
        self.benchmark_v2_buffer = ""
        self.benchmark_v2_decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.benchmark_v2_cancel_requested = False
        self.benchmark_v2_active = False
        self.model_action_busy = False
        self.model_launch_cancel = None
        self.model_launch_alias = None
        self.editor_loading = False
        self.editor_dirty = False
        self.editor_current_alias = None
        self._tree_loading = False
        self.exit_requested = False
        self.shutdown_job = None
        self.shutdown_report = None
        self.tray = None
        self.selected_log_alias = ''
        self.log_timer = QTimer(self)
        self.log_timer.timeout.connect(self.update_live_log)
        self.log_timer.start(1000)
        self.auto_timer = QTimer(self)
        self.auto_timer.setSingleShot(True)
        self.auto_timer.timeout.connect(self.auto_save_pending)
        self.last_log_path = None
        self.last_log_text = ''
        self.cache_job = None
        self.career_job = None
        self.career_report = None

        self._sidebar_preview = os.environ.get('AI_LAB_UI_PREVIEW', '1') == '1'
        self._view_preferences = QSettings('AI Model Lab Local', 'AI Model Lab UI')
        self._theme_preference = ui_theme.normalize(self._view_preferences.value(ui_theme.SETTINGS_KEY))
        self._applied_theme_preference = self._theme_preference
        global _ACTIVE_THEME
        rgb = QApplication.instance().palette().window().color().getRgb()[:3]
        _ACTIVE_THEME = ui_theme.resolve(self._theme_preference, rgb) if self._sidebar_preview else 'dark'
        self._applied_theme = _ACTIVE_THEME
        self.setWindowTitle(T('AI Model Lab — KDE · локальная лаборатория'))
        self.resize(1320, 900)
        self.setMinimumSize(980, 680)
        self.setStyleSheet(theme_css(STYLE + ('''\nQAbstractItemView { selection-color:#ffffff; selection-background-color:#2b6197; }\nQLineEdit,QTextEdit,QPlainTextEdit { selection-color:#ffffff; }\nQToolTip { background:#1a2333; color:#e9f0fb; border:1px solid #33445d; }\nQPushButton:checked { background:#2a405c; border:1px solid #62a9ff; }\nQPushButton:focus,QToolButton:focus { border:2px solid #62a9ff; }\n''' if self._sidebar_preview else '')))

        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(18, 15, 18, 15)
        layout.setSpacing(12)

        header = QHBoxLayout()
        self.header_layout = header
        titles = QVBoxLayout()
        h = QLabel('AI Model Lab')
        h.setObjectName('Header')
        titles.addWidget(h)
        t = QLabel(T('Модели · отдельные сервисы · тесты · GPU и история'))
        t.setObjectName('Subheader')
        titles.addWidget(t)
        header.addLayout(titles)
        header.addStretch()
        self.language_combo = QComboBox()
        self.language_combo.setToolTip(T('Язык интерфейса'))
        for code, display in available_languages():
            self.language_combo.addItem(display, code)
        idx = self.language_combo.findData(get_language())
        self.language_combo.setCurrentIndex(max(idx, 0))
        self.language_combo.currentIndexChanged.connect(self.switch_language)
        header.addWidget(self.language_combo)
        header.addWidget(btn(T('↻ Обновить'), self.refresh_status))
        layout.addLayout(header)

        # A fixed minimum-content width prevents four plots and per-GPU telemetry
        # from collapsing into unreadable slivers on narrow windows.
        self.metrics_scroll = QScrollArea()
        self.metrics_scroll.setWidgetResizable(True)
        self.metrics_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.metrics_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.metrics_scroll.setMinimumHeight(162)
        self.metrics_scroll.setMaximumHeight(180)
        metrics_widget = QWidget()
        metrics_widget.setMinimumWidth(1740)
        metrics = QHBoxLayout(metrics_widget)
        metrics.setContentsMargins(1, 1, 1, 1)
        metrics.setSpacing(8)
        self.graph_cpu = Sparkline('CPU', '%', 100)
        self.graph_gpu = Sparkline('GPU', '%', 100)
        self.graph_vram = Sparkline('VRAM', 'GiB', 22)
        self.graph_ram = Sparkline('RAM', 'GiB', 64)
        self.graph_speed = Sparkline(T('Скорость · история'), 'tok/s')
        self.graph_temp = Sparkline('GPU °C', '°C', 100)
        self.graph_power = Sparkline('GPU W', 'W')
        for g in (self.graph_cpu, self.graph_gpu, self.graph_vram, self.graph_ram, self.graph_temp, self.graph_power, self.graph_speed):
            metrics.addWidget(g, 1)
        self.metrics_label = QLabel(T('Нет данных GPU'))
        self.metrics_label.setWordWrap(True)
        self.metrics_label.setMinimumWidth(240)
        resource_summary = QWidget()
        summary_layout = QVBoxLayout(resource_summary)
        summary_layout.setContentsMargins(0, 0, 0, 0)
        summary_layout.addWidget(self.metrics_label, 1)
        resource_buttons = QHBoxLayout()
        resource_buttons.addWidget(btn(T('CPU · ядра'), self.show_cpu_monitor))
        resource_buttons.addWidget(btn(T('История ресурсов'), self.show_telemetry_history))
        summary_layout.addLayout(resource_buttons)
        metrics.addWidget(resource_summary, 1)
        self.metrics_scroll.setWidget(metrics_widget)
        layout.addWidget(self.metrics_scroll)

        self.tabs = QTabWidget()
        self._view_disclosures = []
        self._view_mode = ui_view_mode.normalize(self._view_preferences.value(ui_view_mode.SETTINGS_KEY))
        self.page_layout = QHBoxLayout()
        self.page_layout.setSpacing(16)
        layout.addLayout(self.page_layout, 1)
        self.page_layout.addWidget(self.tabs, 1)
        self.tab_models = self.build_models()
        self.tabs.addTab(self.tab_models, T('🧠 Модели'))
        self.tab_services = self.build_services()
        self.tabs.addTab(self.tab_services, T('⚙ Управление'))
        self.tab_tests = self.build_tests()
        self.tabs.addTab(self.tab_tests, T('🧪 Тесты'))
        self.tab_results = self.build_results()
        self.tabs.addTab(self.tab_results, T('📊 Отчёты'))
        self.tab_settings = self.build_settings()
        self.tabs.addTab(self.tab_settings, T('🔧 Настройки'))
        # Added after Settings so existing tab indexes and tray actions remain stable.
        self.tab_lab = self.build_lab()
        self.tabs.addTab(self.tab_lab, T('📈 Паспорта моделей'))
        self.tab_image_tools = self.build_image_tools()
        self.tabs.addTab(self.tab_image_tools, T('🖼 Инструменты'))
        if self._sidebar_preview:
            self.tab_overview = self.build_overview()
            self.tabs.addTab(self.tab_overview, T('Обзор'))
            self.tab_agents = self.build_agents()
            self.tabs.addTab(self.tab_agents, T('Агенты'))
            self.build_navigation_preview()
            ui_routes.navigate(self, 'overview')
            self.update_adaptive_layout()

        # Persistent build identity, visible even when the selected tab changes.
        footer = QHBoxLayout()
        self.message = QLabel(T('Готово. Все новые отчёты: ') + str(core.REPORTS))
        self.message.setObjectName('Subheader')
        footer.addWidget(self.message, 1)
        self.gui_diag_button = slim_btn(T('Диагностика GUI'), self.show_gui_diagnostics)
        self.gui_diag_button.setMinimumWidth(150)
        self.gui_diag_button.setToolTip(T('Диагностика GUI'))
        footer.addWidget(self.gui_diag_button)
        build = version_info.read_build_info()
        self.version_label = QLabel(version_info.short_label(build))
        self.version_label.setObjectName('Subheader')
        self.version_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.version_label.setToolTip(version_info.detail_label(build, T))
        footer.addWidget(self.version_label)
        layout.addLayout(footer)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_status)
        self.timer.start(3000)
        self.monitor_result_timer = QTimer(self)
        self.monitor_result_timer.timeout.connect(self.apply_monitor_snapshot)
        self.monitor_result_timer.timeout.connect(self.apply_resource_snapshots)
        self.monitor_result_timer.timeout.connect(self.apply_process_usage)
        self.monitor_result_timer.timeout.connect(self.apply_service_snapshot)
        self.monitor_result_timer.timeout.connect(self.apply_log_tail)
        self.monitor_result_timer.timeout.connect(self.apply_agent_tool_snapshot)
        self.monitor_result_timer.timeout.connect(self.apply_model_details_snapshot)
        self.monitor_result_timer.timeout.connect(self.apply_client_availability)
        self.monitor_result_timer.timeout.connect(self.apply_benchmark_profiles)
        self.monitor_result_timer.start(200)

        self.setup_tray()
        self.apply_retention_cleanup(startup=True)
        self.refresh_reports()
        self.refresh_status()
        self.cache_timer = QTimer(self)
        self.cache_timer.setInterval(60_000)
        self.cache_timer.timeout.connect(self.check_auto_cache_cleanup)
        self.cache_timer.start()
        QTimer.singleShot(100, self.check_auto_cache_cleanup)
        self.career_timer = QTimer(self)
        self.career_timer.setInterval(60_000)
        self.career_timer.timeout.connect(self.poll_career_sources)
        self.career_timer.start()
        self._gui_diagnostics.record('gui.startup', time.monotonic() - startup_started, threshold=0.5)
        self._gui_diagnostics.last_pulse = time.monotonic()
        self.gui_diag_timer = QTimer(self)
        self.gui_diag_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.gui_diag_timer.timeout.connect(self.gui_diagnostic_pulse)
        self.gui_diag_timer.start(250)
        self.gui_load_timer = QTimer(self)
        self.gui_load_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.gui_load_timer.timeout.connect(self.gui_load_step)
        self.sync_monitor_activity()


    def build_navigation_preview(self):
        """Reuse the real pages; navigation is reversible within the same window."""
        self.navigation_panel = QWidget()
        self.navigation_panel.setObjectName('NavigationPreview')
        self.navigation_panel.setMinimumWidth(184)
        self.navigation_panel.setMaximumWidth(240)
        self.navigation_panel.setStyleSheet(theme_css('''
            QWidget#NavigationPreview { background:#1a2333; border:1px solid #33445d; border-radius:10px; }
            QListWidget#RouteList { background:#1a2333; border:none; outline:0; }
            QListWidget#RouteList::item { min-height:36px; padding:4px 8px; border-radius:6px; }
            QListWidget#RouteList::item:selected { background:#2a405c; color:#ffffff; }
            QListWidget#RouteList::item:focus { border:2px solid #62a9ff; }
        '''))
        panel = QVBoxLayout(self.navigation_panel)
        panel.setContentsMargins(10, 12, 10, 12)
        panel.setSpacing(8)
        title = QLabel(T('Разделы'))
        title.setObjectName('Subheader')
        panel.addWidget(title)
        self.navigation_search = QLineEdit()
        self.navigation_search.setPlaceholderText(T('Найти раздел…'))
        self.navigation_search.setAccessibleName(T('Поиск разделов'))
        panel.addWidget(self.navigation_search)
        self.navigation_list = QListWidget()
        self.navigation_list.setObjectName('RouteList')
        self.navigation_list.setAccessibleName(T('Разделы'))
        self.navigation_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        panel.addWidget(self.navigation_list, 1)
        self.navigation_list.currentItemChanged.connect(self.navigation_selected)
        self.navigation_search.textChanged.connect(self.refresh_navigation)
        self.navigation_search.returnPressed.connect(self.activate_first_navigation_result)
        note = QLabel(T('Новая навигация · предварительная версия'))
        note.setWordWrap(True)
        note.setObjectName('Subheader')
        panel.addWidget(note)
        self.page_layout.insertWidget(0, self.navigation_panel)
        self.tabs.currentChanged.connect(self.sync_navigation)
        self.tabs.currentChanged.connect(self.update_overview_visibility)
        self.tabs.tabBar().hide()
        self.navigation_toggle = btn(T('Классическая навигация'), self.toggle_navigation_preview)
        self.header_layout.addWidget(self.navigation_toggle)
        self.view_mode_combo = QComboBox()
        self.view_mode_combo.setAccessibleName(T('Режим интерфейса'))
        self.view_mode_combo.setToolTip(T('Простой или экспертный вид. Меняются только видимые подробности.'))
        self.view_mode_combo.addItem(T('Простой режим'), ui_view_mode.SIMPLE)
        self.view_mode_combo.addItem(T('Экспертный режим'), ui_view_mode.EXPERT)
        self.view_mode_combo.setCurrentIndex(self.view_mode_combo.findData(self._view_mode))
        self.view_mode_combo.currentIndexChanged.connect(self.change_view_mode)
        self.header_layout.addWidget(self.view_mode_combo)
        ui_view_mode.apply_disclosures(self._view_mode, self._view_disclosures)
        self.navigation_shortcut = QAction(T('Поиск разделов'), self)
        self.navigation_shortcut.setShortcut('Ctrl+K')
        self.navigation_shortcut.triggered.connect(self.focus_navigation_search)
        self.addAction(self.navigation_shortcut)
        self.refresh_navigation()

    def change_view_mode(self, *_):
        mode = ui_view_mode.normalize(self.view_mode_combo.currentData())
        if mode == self._view_mode:
            return
        self._view_mode = mode
        ui_view_mode.apply_disclosures(mode, self._view_disclosures)
        self._view_preferences.setValue(ui_view_mode.SETTINGS_KEY, mode)
        self._view_preferences.sync()
        if self._view_preferences.status() != QSettings.Status.NoError:
            self.set_message(T('Не удалось сохранить режим интерфейса.'))

    def add_view_disclosure(self, layout, widget, caption):
        """Toggle visibility only; never connect a runtime setting to the view mode."""
        button = QPushButton(T(caption))
        button.setCheckable(True)
        button.setToolTip(T('Можно раскрыть независимо от общего режима интерфейса.'))
        button.toggled.connect(widget.setVisible)
        layout.addWidget(button)
        layout.addWidget(widget)
        self._view_disclosures.append(button)
        button.setChecked(ui_view_mode.expert(self._view_mode))
        widget.setVisible(button.isChecked())
        return button

    def build_overview(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)
        title = QLabel(T('Обзор'))
        title.setObjectName('Header')
        layout.addWidget(title)
        subtitle = QLabel(T('Состояние моделей, оборудования и сервисов в одном месте.'))
        subtitle.setObjectName('Subheader')
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)
        config_source = core.MODELS if core.MODELS.is_file() else core.ROOT / 'models.example.json'
        source_label = QLabel(T('Источник профилей: ') + str(config_source))
        source_label.setWordWrap(True)
        source_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        source_label.setObjectName('Subheader')
        layout.addWidget(source_label)

        cards = QGridLayout()
        cards.setSpacing(12)
        self.overview_labels = {}
        for index, (key, name) in enumerate((
                ('running', T('Готовые управляемые модели')),
                ('ram', T('Оперативная память')),
                ('gpus', T('Видеокарты и VRAM')),
                ('services', T('Основные сервисы')),
                ('cpu', T('Процессор')))):
            card = QGroupBox(name)
            body = QVBoxLayout(card)
            value = QLabel('—')
            value.setTextFormat(Qt.TextFormat.PlainText)
            value.setWordWrap(True)
            value.setAccessibleName(name)
            body.addWidget(value)
            if key == 'cpu':
                body.addWidget(btn(T('CPU · ядра'), self.show_cpu_monitor))
                body.addWidget(btn(T('История ресурсов'), self.show_telemetry_history))
            body.addStretch()
            self.overview_labels[key] = value
            cards.addWidget(card, index // 2, index % 2, 1, 2 if key == 'cpu' else 1)
        cards.setColumnStretch(0, 1)
        cards.setColumnStretch(1, 1)
        layout.addLayout(cards)

        actions = QGroupBox(T('Быстрые переходы'))
        grid = QGridLayout(actions)
        for index, (route, label) in enumerate((
                ('models', T('Выбрать модель')),
                ('agents', T('Агенты')),
                ('services', T('Сервисы')),
                ('tests', T('Провести испытание')),
                ('lab', T('Паспорта моделей')),
                ('results', T('Посмотреть отчёты')),
                ('media', T('Медиа и инструменты')))):
            action = btn(label, lambda _checked=False, key=route: ui_routes.navigate(self, key),
                         primary=route == 'models')
            action.setMinimumHeight(36)
            grid.addWidget(action, index // 2, index % 2)
        layout.addWidget(actions)
        hint = QLabel(T('Данные обновляются автоматически. Прочерк означает, что данные недоступны или устарели.'))
        hint.setObjectName('Subheader')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch()
        scroll.setWidget(page)
        return scroll

    def update_overview_visibility(self, *_):
        if not hasattr(self, 'tab_overview'):
            return
        active = self.tabs.currentWidget() is self.tab_overview
        self.metrics_scroll.setVisible(True)
        if active:
            self.render_overview()

    def render_overview(self):
        if not hasattr(self, 'tab_overview') or self.tabs.currentWidget() is not self.tab_overview:
            return
        data = ui_overview.project(
            self._monitor_snapshot, runtime_stale=bool(self._monitor_error or self._monitor_slow),
            resource_errors=self._resource_errors, service_errors=self._service_monitor_errors,
            service_stale=self._service_monitor_slow)
        running = data['running']
        model_text = '—' if running is None else str(len(running))
        if running:
            names = {p.get('id'): p.get('name') or p.get('id') for p in self.cfg.get('models', [])}
            model_text += '\n' + '\n'.join(str(names.get(alias, alias)) for alias in running[:8])
            if len(running) > 8:
                model_text += '\n…'
        ram = data['ram']
        ram_text = f'{ram[0]:.1f} / {ram[1]:.1f} GiB' if ram else '—'
        gpu_lines = []
        for gpu in data['gpus']:
            memory = gpu['memory']
            vram = f'{memory[0]/1024:.1f} / {memory[1]/1024:.1f} GiB' if memory else '—'
            util = f"{gpu['util']:.0f}%" if gpu['util'] is not None else '—'
            temp = f"{gpu['temp']:.0f} °C" if gpu['temp'] is not None else '—'
            gpu_lines.append(f"GPU {gpu['index'] if gpu['index'] is not None else '—'} · {util} · {temp}\nVRAM: {vram}")
        labels = {'running': T('Работает'), 'external': T('Внешний процесс'), 'stopped': T('Остановлен')}
        services = '\n'.join(f"{name}: {labels.get(data['services'].get(sid), '—')}"
                             for sid, name in (('webui', 'Open WebUI'), ('office', 'Agent Office'),
                                               ('dreamteam', 'DreamTeam'), ('comfy', 'ComfyUI')))
        for key, value in (('running', model_text), ('ram', ram_text),
                           ('gpus', '\n'.join(gpu_lines) or '—'), ('services', services),
                           ('cpu', cpu_summary(self._monitor_snapshot.get('cpu') if 'cpu' not in self._resource_errors else None))):
            label = self.overview_labels[key]
            if label.text() != value:
                label.setText(value)

    def focus_navigation_search(self):
        if self.navigation_panel.isHidden():
            self.toggle_navigation_preview()
        self.navigation_search.setFocus()
        self.navigation_search.selectAll()

    def toggle_navigation_preview(self):
        show_sidebar = self.navigation_panel.isHidden()
        self.navigation_panel.setVisible(show_sidebar)
        self.tabs.tabBar().setVisible(not show_sidebar)
        self.navigation_toggle.setText(T('Классическая навигация' if show_sidebar else 'Новая навигация'))
        self.update_overview_visibility()
        if show_sidebar:
            self.sync_navigation()
        self.update_adaptive_layout()

    def refresh_navigation(self, *_):
        labels = {key: T(label) for key, _, label in ui_routes.ROUTES}
        routes = ui_routes.matching_routes(self.navigation_search.text(), T)
        previous = self.navigation_list.blockSignals(True)
        try:
            self.navigation_list.clear()
            for key in routes:
                item = QListWidgetItem(labels[key])
                item.setData(Qt.ItemDataRole.UserRole, key)
                self.navigation_list.addItem(item)
        finally:
            self.navigation_list.blockSignals(previous)
        self.sync_navigation()

    def sync_navigation(self, *_):
        route = ui_routes.current_route(self)
        previous = self.navigation_list.blockSignals(True)
        try:
            self.navigation_list.setCurrentRow(-1)
            for index in range(self.navigation_list.count()):
                if self.navigation_list.item(index).data(Qt.ItemDataRole.UserRole) == route:
                    self.navigation_list.setCurrentRow(index)
                    break
        finally:
            self.navigation_list.blockSignals(previous)

    def navigation_selected(self, current, _previous):
        if current is not None:
            ui_routes.navigate(self, current.data(Qt.ItemDataRole.UserRole))

    def activate_first_navigation_result(self):
        if self.navigation_list.count():
            item = self.navigation_list.item(0)
            ui_routes.navigate(self, item.data(Qt.ItemDataRole.UserRole))
            self.navigation_list.setCurrentItem(item)
            self.navigation_list.setFocus()

    def switch_language(self, _index):
        """Persist locale and rebuild widgets. Detached model servers are unaffected."""
        language = self.language_combo.currentData()
        if not language or language == get_language():
            return
        self.finish_gui_load('language_changed', restore=False)
        if self.image_tool_running():
            QMessageBox.information(self, T('Генерация SVG'),
                                    T('Сначала дождись завершения генерации SVG или останови её.'))
            self.language_combo.blockSignals(True)
            self.language_combo.setCurrentIndex(self.language_combo.findData(get_language()))
            self.language_combo.blockSignals(False)
            return
        running_benchmark = self.proc and self.proc.state() != QProcess.ProcessState.NotRunning
        if running_benchmark or any(job.isRunning() for job in self.jobs):
            QMessageBox.information(self, T('Смена языка'),
                T('Сначала заверши текущий тест или операцию запуска/остановки.'))
            self.language_combo.blockSignals(True)
            self.language_combo.setCurrentIndex(self.language_combo.findData(get_language()))
            self.language_combo.blockSignals(False)
            return
        if self.editor_dirty and not self.confirm_discard_or_save():
            self.language_combo.blockSignals(True)
            self.language_combo.setCurrentIndex(self.language_combo.findData(get_language()))
            self.language_combo.blockSignals(False)
            return
        state = core.settings()
        state['language'] = language
        core.atomic_json(core.SETTINGS, state)
        self.settings_data = state
        set_language(language)
        old_route = ui_routes.current_route(self)
        alias = self.selected_alias()
        old_geometry = self.geometry()
        new_window = Window()
        new_window.setGeometry(old_geometry)
        if self._sidebar_preview and self.navigation_panel.isHidden():
            new_window.toggle_navigation_preview()
        if alias:
            new_window.select_tree_alias(new_window.tree, alias)
            new_window.select_tree_alias(new_window.settings_tree, alias)
        ui_routes.navigate(new_window, old_route)
        app = QApplication.instance()
        app._ai_lab_window = new_window
        new_window.show()
        self.exit_requested = True
        # Closing a Qt window normally hides it without destroying its timers.
        self._monitor.close()
        self._process_monitor.close()
        self._service_monitor.close()
        for channel in self._resource_channels.values():
            channel.close()
        self._log_poller.close()
        self._agent_tool_poller.close()
        self._model_details_cache.close()
        self._client_probe.close()
        self._benchmark_profiles_poller.close()
        for timer_name in ('timer', 'log_timer', 'monitor_result_timer', 'auto_timer', 'column_timer', 'cache_timer', 'career_timer', 'gui_diag_timer'):
            timer = getattr(self, timer_name, None)
            if timer is not None:
                timer.stop()
        self.close()
        self.deleteLater()

    def protected_log_paths(self):
        paths = []
        try:
            for state in multi.all_states().values():
                if not (state.get('managed') and state.get('alive')) and not multi.launch_reserved(state):
                    continue
                for key in ('log','engine_log'):
                    if state.get(key):
                        paths.append(state[key])
        except Exception:
            pass
        paths.extend(custom_services.active_log_paths())
        for service_name in ('office', 'comfy', 'dreamteam'):
            meta = core.verified(service_name)
            if meta and meta.get('log'):
                paths.append(meta['log'])
        return paths

    def apply_retention_cleanup(self, startup=False):
        logs_days = int(self.settings_data.get('logs_retention_days', 30) or 0)
        reports_days = int(self.settings_data.get('reports_retention_days', 90) or 0)
        stats = core.cleanup_artifacts(logs_days, reports_days, self.protected_log_paths())
        if not startup and (stats['logs_deleted'] or stats['report_dirs_deleted'] or stats['errors']):
            msg = T(f"Удалено логов: {stats['logs_deleted']}; отчётов: {stats['report_dirs_deleted']}")
            if stats['errors']:
                msg += T("\nОшибки: ") + '; '.join(stats['errors'][:4])
            QMessageBox.information(self, T('Очистка'), msg)
        return stats

    def cleanup_old_artifacts(self):
        if self.proc and self.proc.state() != QProcess.ProcessState.NotRunning:
            QMessageBox.information(self, T('Очистка'), T('Сначала останови запущенный тест, чтобы не трогать формируемый отчёт.'))
            return
        logs_days = int(self.logs_retention.value()) if hasattr(self, 'logs_retention') else int(self.settings_data.get('logs_retention_days', 30) or 0)
        reports_days = int(self.reports_retention.value()) if hasattr(self, 'reports_retention') else int(self.settings_data.get('reports_retention_days', 90) or 0)
        question = T(f'Удалить артефакты старше указанного срока?\nЛоги: {logs_days} дн.\nОтчёты: {reports_days} дн.\nЖурналы активных моделей сохранятся.')
        if QMessageBox.question(self, T('Очистка логов и отчётов'), question) != QMessageBox.StandardButton.Yes:
            return
        self.settings_data['logs_retention_days'] = logs_days
        self.settings_data['reports_retention_days'] = reports_days
        core.atomic_json(core.SETTINGS, self.settings_data)
        stats = self.apply_retention_cleanup(startup=False)
        self.refresh_reports()
        self.refresh_status()
        self.set_message(T(f"Очистка завершена: логов {stats['logs_deleted']}, отчётов {stats['report_dirs_deleted']}"))

    def clear_all_logs(self):
        if QMessageBox.question(self, T('Очистить все логи'), T('Удалить ВСЕ старые логи AI Model Lab, кроме журналов активных процессов?')) != QMessageBox.StandardButton.Yes:
            return
        stats = core.cleanup_artifacts(0, 0, [])
        protected = {str(Path(p).resolve()) for p in self.protected_log_paths() if p}
        deleted = 0
        for path in core.LOGS.glob('*.log'):
            try:
                if str(path.resolve()) in protected:
                    continue
                path.unlink(missing_ok=True)
                deleted += 1
            except OSError:
                pass
        self.set_message(T(f'Удалено логов: {deleted}'))
        QMessageBox.information(self, T('Логи'), T(f'Удалено логов: {deleted}. Журналы активных моделей сохранены.'))

    def open_storage_cleanup(self):
        """Explicit preview and confirmation; never purge user configurations."""
        if self.proc and self.proc.state() != QProcess.ProcessState.NotRunning:
            QMessageBox.information(self, T('Очистка'), T(
                'Останови активный тест. Данные ещё записываются.'))
            return
        if any(job.isRunning() for job in self.jobs):
            QMessageBox.information(self, T('Очистка'), T(
                'Дождись окончания текущих операций.'))
            return
        try:
            plan = artifact_cleanup.preview(
                core.STATE_ROOT, protected=self.protected_log_paths())
        except Exception as exc:
            QMessageBox.warning(self, T('Очистка'), str(exc))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(T('Обслуживание хранилища AI Model Lab'))
        dialog.resize(570, 380)
        layout = QVBoxLayout(dialog)
        explanation = QLabel(T(
            'Выбери, что удалить. Профили моделей, настройки, GGUF, '
            'отчёты, Pi/OpenCode и журналы активных моделей сохраняются. '
            'Резервные копии пригодятся для отката изменений — удаляй '
            'только если они больше не нужны.'))
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        categories = [
            ('cache', T('🧽 Кэш приложения'), True),
            ('logs', T('🧾 Старые журналы (неактивные)'), False),
            ('backups', T('🗂 Резервные копии приложения'), False),
        ]
        selections = {}
        for key, label, default in categories:
            info = plan['categories'][key]
            checkbox = QCheckBox(
                f"{label}: {info['count']} файлов, "
                f"{artifact_cleanup.pretty_bytes(info['bytes'])}")
            checkbox.setChecked(default and info['count'] > 0)
            checkbox.setEnabled(bool(info['count']))
            layout.addWidget(checkbox)
            selections[key] = checkbox
        layout.addStretch()
        hint = QLabel(T(
            'Установка не затрагивается. Очистка не меняет models.json, '
            'settings.json, services.json, папки data/reports или data/clients. '
            'Перед удалением повторно проверяются пути и идентификаторы файлов.'))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(T('Удалить выбранное'))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(T('Отмена'))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        chosen = [key for key, checkbox in selections.items() if checkbox.isChecked()]
        if not chosen:
            return
        chosen_plan = {
            'root': plan['root'],
            'categories': {key: plan['categories'][key] for key in chosen},
        }
        total_count = sum(v['count'] for v in chosen_plan['categories'].values())
        total_bytes = sum(v['bytes'] for v in chosen_plan['categories'].values())
        question = T(f'Удалить {total_count} файлов '
                     f'({artifact_cleanup.pretty_bytes(total_bytes)}) '
                     'в выбранных категориях?')
        if 'backups' in chosen:
            question += T(
                '\n\nВнимание: резервные копии будут удалены, '
                'восстановление прежних версий настроек и кода '
                'из этих копий станет невозможным.')
        if QMessageBox.question(
                self, T('Подтверждение удаления'), question,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return

        def finished(ok, message):
            if ok:
                try:
                    stats = json.loads(message)
                    text = '; '.join(
                        f"{label}: {stats[key]['removed']} удалено, "
                        f"{stats[key]['skipped']} пропущено"
                        for key, label, _ in categories if key in stats)
                    QMessageBox.information(self, T('Очистка завершена'), text)
                except (ValueError, KeyError, TypeError):
                    QMessageBox.information(self, T('Очистка завершена'), message)

        def clear():
            # Protected logs are re-evaluated at execution time, not only preview.
            return json.dumps(artifact_cleanup.apply(
                chosen_plan, protected=self.protected_log_paths()),
                ensure_ascii=False)
        self.async_call(T('Очистка данных приложения'), clear, after=finished)

    def refresh_cache_schedule_label(self):
        if not hasattr(self, 'cache_auto_status'):
            return
        try:
            hours = int(self.settings_data.get(cache_scheduler.INTERVAL_KEY, 0) or 0)
            self.cache_auto_status.setText(
                cache_scheduler.next_run_label(core.STATE_ROOT, hours) +
                T('\nТаймер работает только при открытом AI Model Lab (в том числе в трее).'))
        except Exception as exc:
            self.cache_auto_status.setText(T('Расписание очистки недоступно: ') + str(exc))

    def cache_cleanup_busy(self):
        """Never purge temporary app files while work/tests or models are active."""
        if self.exit_requested or self.model_action_busy:
            return True
        if self.proc and self.proc.state() != QProcess.ProcessState.NotRunning:
            return True
        if any(job.isRunning() for job in self.jobs):
            return True
        if self.shutdown_job and self.shutdown_job.isRunning():
            return True
        try:
            return bool(multi.active_instances())
        except Exception:
            return True  # Fail closed if process ownership cannot be inspected.

    def check_auto_cache_cleanup(self):
        """One lightweight check per minute; the deletion itself runs in a worker."""
        if self.cache_job is not None:
            return
        try:
            hours = cache_scheduler.validate_hours(
                int(self.settings_data.get(cache_scheduler.INTERVAL_KEY, 0) or 0))
            if hours == 0:
                self.refresh_cache_schedule_label()
                return
            state = cache_scheduler.status(core.STATE_ROOT, hours)
            if state['status'] == 'uninitialized':
                cache_scheduler.configure(core.STATE_ROOT, hours)
            elif state['status'] == 'due' and not self.cache_cleanup_busy():
                job = Worker(
                    lambda: json.dumps(cache_scheduler.run_due(
                        core.STATE_ROOT, hours), ensure_ascii=False), self)
                self.cache_job = job
                self.jobs.append(job)

                def on_done(text):
                    try:
                        report = json.loads(text)
                        if report.get('status') == 'cleaned':
                            self.set_message(T(
                                f"Автоочистка кэша: {report['count']} файлов, "
                                f"{artifact_cleanup.pretty_bytes(report['bytes'])}"))
                        elif report.get('status') == 'error':
                            self.set_message(T('Ошибка автоочистки кэша: ') +
                                             str(report.get('error', '')))
                    except (TypeError, ValueError):
                        self.set_message(T('Не удалось прочитать результат автоочистки'))
                    self.refresh_cache_schedule_label()

                def on_fail(message):
                    self.set_message(T('Ошибка автоочистки кэша: ') + message)
                    self.refresh_cache_schedule_label()

                def on_finished():
                    if job in self.jobs:
                        self.jobs.remove(job)
                    self.cache_job = None
                    self.refresh_cache_schedule_label()

                job.done.connect(on_done)
                job.failed.connect(on_fail)
                job.finished.connect(on_finished)
                job.start()
            self.refresh_cache_schedule_label()
        except Exception as exc:
            self.set_message(T('Ошибка таймера очистки: ') + str(exc))
            self.refresh_cache_schedule_label()

    def clear_all_reports(self):
        if self.proc and self.proc.state() != QProcess.ProcessState.NotRunning:
            QMessageBox.information(self, T('Очистка отчётов'), T('Сначала останови запущенный тест, чтобы не повредить формируемый отчёт.'))
            return
        if QMessageBox.question(self, T('Очистить все отчёты'), T('Удалить ВСЕ папки отчётов из AI Model Lab?')) != QMessageBox.StandardButton.Yes:
            return
        deleted = 0
        for summary in list(core.REPORTS.glob('*/summary.json')):
            try:
                import shutil
                shutil.rmtree(summary.parent)
                deleted += 1
            except OSError:
                pass
        self.refresh_reports()
        self.set_message(T(f'Удалено отчётов: {deleted}'))
        QMessageBox.information(self, T('Отчёты'), T(f'Удалено папок отчётов: {deleted}'))

    # ---------- Shared helpers ----------
    def set_message(self, text):
        self.message.setText(text)
        self.status_label.setText(text)

    def async_call(self, description, fn, after=None):
        self.set_message('⏳ ' + description)
        job = Worker(fn, self)
        self.jobs.append(job)

        def ok(text):
            self.set_message(text.split('\n')[0][:250])
            self.append_log('✅ ' + description + '\n' + text)
            if after:
                after(True, text)
            self.refresh_status()

        def fail(err):
            self.set_message(T('Ошибка: ') + err)
            self.append_log('❌ ' + description + '\n' + err)
            QMessageBox.warning(self, 'AI Model Lab', err)
            if after:
                after(False, err)

        def cleanup():
            if job in self.jobs:
                self.jobs.remove(job)

        job.done.connect(ok)
        job.failed.connect(fail)
        job.finished.connect(cleanup)
        job.start()

    def confirm_action(self, message, fn, after=None):
        if QMessageBox.question(self, T('Подтверждение'), message + T('\nАктивные тесты могут быть прерваны.')) == QMessageBox.StandardButton.Yes:
            self.async_call(message, fn, after=after)

    def selected_alias(self):
        it = self.tree.currentItem()
        return it.data(0, Qt.ItemDataRole.UserRole) if it else None

    def selected_model_profile(self):
        alias = self.selected_alias()
        return next((m for m in self.cfg.get('models', []) if m.get('id') == alias), None)

    def open_url(self, url):
        QDesktopServices.openUrl(QUrl(url))

    def show_missing_client_help(self, client):
        commands = {
            'pi': ('Pi', 'npm install -g @mariozechner/pi-coding-agent',
                   'https://www.npmjs.com/package/@mariozechner/pi-coding-agent'),
            'opencode': ('OpenCode', 'npm install -g @opencode/cli',
                         'https://opencode.ai/docs/'),
        }
        name, command, url = commands.get(client, (client, '', ''))
        msg = QMessageBox(self)
        msg.setWindowTitle(T(f'Установка {name}'))
        msg.setIcon(QMessageBox.Icon.Information)
        msg.setText(T(f'Клиент {name} не найден в PATH приложения.'))
        msg.setInformativeText(
            T(f'Установка через Node.js/npm:\n{command}\n\n'
            f'Документация: {url}\n\n'
            'Если приложение уже установлено, проверь путь к исполняемому файлу '
            'и переменную PATH среды KDE. Для запуска клиента сервер модели должен работать.')
        )
        copy_cmd = msg.addButton(T('Копировать команду'), QMessageBox.ButtonRole.ActionRole)
        docs = msg.addButton(T('Открыть документацию'), QMessageBox.ButtonRole.ActionRole)
        msg.addButton(T('Закрыть'), QMessageBox.ButtonRole.RejectRole)
        msg.exec()
        if msg.clickedButton() is copy_cmd:
            QApplication.clipboard().setText(command)
        elif msg.clickedButton() is docs:
            self.open_url(url)
        self._client_probe.invalidate()
        self._client_availability = {}
        self._client_probe_error = None
        self.update_client_hint()

    def create_browser_mode_combo(self, sid):
        """A per-service preference, shared across Models and Management tabs."""
        combo = QComboBox()
        combo.setMinimumWidth(238)
        combo.addItem(T('Во вкладке'), 'tab')
        combo.addItem(T('В отдельном окне браузера'), 'window')
        combo.addItem(T('В отдельном окне без панелей'), 'app')
        index = combo.findData(service_browser.get_mode(sid, self.settings_data))
        combo.setCurrentIndex(max(0, index))
        combo.setToolTip(T('Окно без панелей требует Chromium, Chrome, Brave, Vivaldi или Edge. Настройка сохраняется для каждого сервиса.'))
        combo.currentIndexChanged.connect(
            lambda _index, service=sid, widget=combo: self.change_browser_mode(service, widget)
        )
        self.browser_mode_controls[sid].append(combo)
        return combo

    def change_browser_mode(self, sid, source):
        mode = source.currentData()
        try:
            state = service_browser.set_mode(sid, mode)
        except Exception as exc:
            QMessageBox.warning(self, T('Настройки браузера'), str(exc))
            return
        self.settings_data = state
        for combo in self.browser_mode_controls.get(sid, []):
            if combo is source:
                continue
            combo.blockSignals(True)
            combo.setCurrentIndex(max(0, combo.findData(mode)))
            combo.blockSignals(False)

    def open_service(self, sid):
        """Open a ready service; start and wait asynchronously when stopped."""
        if sid in self.service_busy:
            return
        titles = {'webui': 'Open WebUI', 'office': 'Agent Office', 'comfy': 'ComfyUI', 'dreamteam': 'DreamTeam'}
        title = titles.get(sid, sid)
        mode = service_browser.get_mode(sid, self.settings_data)
        self.service_busy.add(sid)
        self.update_builtin_services(self._monitor_snapshot.get('builtins', {}))

        def completed(ok, url):
            self.builtin_done(sid)
            if not ok:
                return
            try:
                self.set_message(service_browser.open_browser(url.strip(), mode))
            except Exception as exc:
                QMessageBox.warning(self, T('Не удалось открыть браузер'), str(exc))

        self.async_call(T('Подготовка сервиса ') + title,
                        lambda: service_browser.ensure_ready(sid), after=completed)

    def open_webui(self):
        self.open_service('webui')

    def open_office(self):
        self.open_service('office')

    def open_dreamteam(self):
        self.open_service('dreamteam')

    def copy_selected_api(self):
        alias = self.selected_alias()
        if not alias:
            return
        try:
            info = client_launcher.effective_instance(alias)
            QApplication.clipboard().setText(info['url'])
            self.set_message(T('API скопирован: ') + info['url'])
        except Exception as exc:
            QMessageBox.warning(self, T('API модели'), str(exc))

    def open_preferred_client(self):
        if hasattr(self, 'client_combo'):
            client = self.client_combo.currentData()
            if client:
                self.open_model_client(client)

    def refresh_preferred_client_button(self):
        """Selection is editable independently of server readiness."""
        if not hasattr(self, 'client_combo'):
            return
        profile = self.selected_model_profile()
        chosen = client_launcher.preferred_client(profile)
        self.client_combo.blockSignals(True)
        idx = self.client_combo.findData(chosen)
        self.client_combo.setCurrentIndex(max(idx, 0))
        self.client_combo.blockSignals(False)
        self.update_client_hint()

    def apply_client_availability(self):
        result = self._client_probe.take()
        if result is None:
            return
        self._client_probe_error = result['error']
        self._client_availability = result['data'] if not result['error'] else {}
        self.update_client_hint()

    def update_client_hint(self):
        if not hasattr(self, 'client_hint'):
            return
        self._client_probe.request()
        client = self.client_combo.currentData()
        result = self._client_availability.get(client, {})
        installed = result.get('installed')
        error = result.get('error') or self._client_probe_error
        if installed is True:
            description = T(f'{client.capitalize()} найден. Выбор клиента сохраняется сразу и не запускает модель.')
        elif installed is False:
            description = T(f'{client.capitalize()} пока не найден. Выбор сохранится; установка — кнопка «?». ')
        else:
            description = client.capitalize() + ': ' + T('Мониторинг: ошибка обновления' if error else 'Ожидается проверка')
        if self.client_hint.text() != description:
            self.client_hint.setText(description)
        if self.client_hint.toolTip() != (error or ''):
            self.client_hint.setToolTip(error or '')

    def on_client_preference_changed(self, _index):
        """Persist just one field, without requiring a running llama-server."""
        alias = self.selected_alias()
        client = self.client_combo.currentData()
        if not alias or client not in client_launcher.CLIENTS:
            return
        profile = self.profile_lookup(alias)
        if profile is None:
            return
        previous = profile.get('preferred_client')
        try:
            updated = core.update_model_client_preference(alias, client)
            self.cfg = updated
        except Exception as exc:
            QMessageBox.warning(self, T('Не удалось сохранить клиент'), str(exc))
            self.refresh_preferred_client_button()
            return
        # Keep the open editor in sync without losing unsaved changes to other fields.
        if getattr(self, 'editor_current_alias', None) == alias and hasattr(self, 'edit_fields'):
            editor_choice = self.edit_fields.get('preferred_client')
            if editor_choice:
                editor_choice.blockSignals(True)
                idx = editor_choice.findData(client)
                editor_choice.setCurrentIndex(max(0, idx))
                editor_choice.blockSignals(False)
        self.update_client_hint()
        self.model_info.setPlainText(self.model_info.toPlainText().replace(
            T('Клиент по умолчанию: ') + str(previous or client_launcher.preferred_client({'id': alias})),
            T('Клиент по умолчанию: ') + client))
        self.set_message(T(f'{alias}: клиент по умолчанию — {client} (сохранено в models.json)'))

    def open_model_client(self, client):
        alias = self.selected_alias()
        if not alias or self._client_launch_job is not None:
            return
        self.client_open_btn.setEnabled(False)
        self.set_message(T('Подготовка запуска клиента…') + f' {client} → {alias}')
        job = Worker(lambda: json.dumps(client_launcher.open_in_terminal(client, alias),
                                       ensure_ascii=False), self)
        self._client_launch_job = job
        self.jobs.append(job)
        job.done.connect(self.client_launch_done)
        job.failed.connect(self.client_launch_failed)
        job.finished.connect(self.client_launch_finished)
        try:
            job.start()
        except Exception as exc:
            self.client_launch_finished()
            self.client_launch_failed(str(exc))

    def client_launch_done(self, text):
        result = json.loads(text)
        client = result['client']
        alias = result['alias']
        if result['status'] == 'missing':
            self.set_message(T('Клиент не найден') + ': ' + client)
            self.show_missing_client_help(client)
            return
        self.set_message(T(f"Открываю {client} → {alias} :{result['port']} · папка {result['workspace']}"))

    def client_launch_failed(self, error):
        self.set_message(T('Ошибка: ') + error)
        QMessageBox.warning(self, T('Открытие ИИ-клиента'), error)

    def client_launch_finished(self):
        job, self._client_launch_job = self._client_launch_job, None
        if job is not None:
            if job in self.jobs:
                self.jobs.remove(job)
            job.deleteLater()
        self.client_open_btn.setEnabled(True)

    def setup_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = None
            return
        icon_file = core.ROOT / 'assets' / 'ai-model-lab.svg'
        icon = QIcon(str(icon_file))
        if icon.isNull():
            icon = self.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
        self.tray = QSystemTrayIcon(icon, self)
        self.tray.setToolTip(T('AI Model Lab — локальные ИИ-серверы'))
        menu = QMenu(self)
        action_show = menu.addAction(T('Открыть AI Model Lab'))
        action_show.triggered.connect(self.show_from_tray)
        menu.addAction(T('Тесты'), lambda: self.show_tab_from_tray('tests'))
        menu.addAction(T('Управление'), lambda: self.show_tab_from_tray('services'))
        menu.addSeparator()
        quit_action = menu.addAction(T('Закрыть приложение (серверы оставить)'))
        quit_action.triggered.connect(self.quit_from_tray)
        shutdown_action = menu.addAction(T('Закрыть и остановить все управляемые AI-сервисы'))
        shutdown_action.triggered.connect(self.request_full_exit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.tray_activated)
        self.tray.show()

    def tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.show_from_tray()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_adaptive_layout()

    def update_adaptive_layout(self):
        if not getattr(self, '_sidebar_preview', False) or not hasattr(self, 'navigation_panel'):
            return
        sidebar = 0 if self.navigation_panel.isHidden() else max(184, min(240, self.navigation_panel.width())) + 16
        available = max(0, self.width() - 36 - sidebar)
        if hasattr(self, 'model_splitter'):
            compact = ui_theme.compact(available, self._model_split_compact)
            if compact != self._model_split_compact:
                split = self.model_splitter
                if compact:
                    sizes = split.sizes()
                    if all(size > 0 for size in sizes):
                        self._model_horizontal_sizes = sizes
                    split.setOrientation(Qt.Orientation.Vertical)
                    self.model_split_content.setMinimumHeight(max(610, split.minimumSizeHint().height() + 24))
                    split.setSizes([420, 420])
                else:
                    split.setOrientation(Qt.Orientation.Horizontal)
                    self.model_split_content.setMinimumHeight(610)
                    split.setSizes(self._model_horizontal_sizes)
                self._model_split_compact = compact
        if hasattr(self, 'lab_kpi_grid'):
            columns = ui_theme.columns(available, self._lab_kpi_columns)
            if columns != self._lab_kpi_columns:
                for widget in self.lab_kpi_widgets:
                    self.lab_kpi_grid.removeWidget(widget)
                for index, widget in enumerate(self.lab_kpi_widgets):
                    self.lab_kpi_grid.addWidget(widget, index // columns, index % columns)
                self._lab_kpi_columns = columns

    def showEvent(self, event):
        super().showEvent(event)
        self.sync_monitor_activity()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.sync_monitor_activity()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self.sync_monitor_activity()

    def sync_monitor_activity(self):
        if not hasattr(self, 'gui_load_timer') or self._monitor.closed:
            return
        background = not self.isVisible() or self.isMinimized()
        if background == self._monitor_background:
            return
        self._monitor_background = background
        poll_ms, results_ms = ui_monitor.monitor_intervals(background)
        self.timer.setInterval(poll_ms)
        self.monitor_result_timer.setInterval(results_ms)
        if background:
            self.finish_gui_load('window_unavailable', restore=False)
            self.log_timer.stop()
            self.gui_diag_timer.stop()
        else:
            # Hidden time must not be interpreted as an event-loop stall.
            self._gui_diagnostics.last_pulse = time.monotonic()
            self.gui_diag_timer.start(250)
            self.log_timer.start(1000)
            self.render_selected_model()
            self.refresh_status()
            self.update_live_log()

    def show_from_tray(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def show_tab_from_tray(self, route):
        self.show_from_tray()
        ui_routes.navigate(self, route)
        if route == 'tests':
            self.show_test_page(ui_test_view.active_page(
                bool(self.proc and self.proc.state() != QProcess.ProcessState.NotRunning),
                self.benchmark_v2_active))

    def quit_from_tray(self):
        if self.proc and self.proc.state() != QProcess.ProcessState.NotRunning:
            QMessageBox.information(self, T('Активный тест'), T('Сначала останови тест, чтобы не потерять отчёт.'))
            self.show_tab_from_tray('tests')
            return
        self.exit_requested = True
        self.close()

    def request_full_exit(self):
        """User-confirmed full exit, never kill arbitrary third-party processes."""
        if self.shutdown_job and self.shutdown_job.isRunning():
            return
        if any(job.isRunning() for job in self.jobs):
            if self.model_launch_cancel is not None:
                self.cancel_model_launch()
                return
            QMessageBox.information(self, T('Идёт операция'),
                                    T('Дождись завершения запуска или остановки сервера.'))
            return
        if self.proc and self.proc.state() != QProcess.ProcessState.NotRunning:
            QMessageBox.information(self, T('Активный тест'),
                                    T('Сначала останови активное испытание.'))
            self.show_tab_from_tray('tests')
            return
        if self.image_tool_running():
            QMessageBox.information(self, T('Генерация SVG'), T('Сначала дождись завершения генерации SVG или останови её.'))
            self.tabs.setCurrentWidget(self.tab_image_tools)
            return
        if self.editor_dirty and not self.confirm_discard_or_save():
            return
        detail = T('Остановить все управляемые модели llama.cpp, Open WebUI, Agent Office, DreamTeam, ComfyUI и пользовательские сервисы, затем закрыть AI Model Lab?')
        warning = T('Сторонние процессы, внешние серверы, отдельные сессии Pi и OpenCode останутся работать.')
        if QMessageBox.question(self, T('Полный выход'), detail + '\n\n' + warning) != QMessageBox.StandardButton.Yes:
            return
        self.shutdown_report = None
        self.set_message(T('Остановка управляемых AI-сервисов…'))
        job = Worker(lambda: json.dumps(shutdown_manager.stop_all_managed(), ensure_ascii=False), self)
        self.shutdown_job = job
        job.done.connect(self.on_shutdown_result)
        job.failed.connect(self.on_shutdown_failed)
        job.finished.connect(self.on_shutdown_finished)
        job.start()

    def on_shutdown_result(self, json_text):
        try:
            self.shutdown_report = json.loads(json_text)
        except ValueError as exc:
            self.shutdown_report = {'success': False, 'failed': [str(exc)], 'external': []}

    def on_shutdown_failed(self, message):
        self.shutdown_report = {'success': False, 'failed': [message], 'external': []}

    def on_shutdown_finished(self):
        report = self.shutdown_report or {'success': False, 'failed': ['Нет результата завершения'], 'external': []}
        self.shutdown_job = None
        if not report.get('success'):
            errors = '\n'.join(report.get('failed', [])) or T('Не все процессы остановлены.')
            dialog = QMessageBox(self)
            dialog.setWindowTitle(T('Неполное завершение'))
            dialog.setIcon(QMessageBox.Icon.Warning)
            dialog.setText(T('Не все сервисы удалось остановить. Что сделать?'))
            dialog.setInformativeText(errors)
            gui_only = dialog.addButton(
                T('Закрыть только интерфейс (сервисы оставить)'),
                QMessageBox.ButtonRole.AcceptRole)
            inspect = dialog.addButton(T('Оставить окно открытым'),
                                       QMessageBox.ButtonRole.RejectRole)
            dialog.setDefaultButton(inspect)
            dialog.exec()
            if dialog.clickedButton() == gui_only:
                # Do not repeat termination or touch unowned processes.
                # closeEvent still checks active tests/unsaved edits.
                self.exit_requested = True
                self.close()
                return
            self.set_message(T('Остановка завершилась с ошибками — проверь сервисы.'))
            self.refresh_status()
            return
        external = report.get('external', [])
        if external:
            QMessageBox.information(self, T('Полный выход'),
                T('Управляемые процессы остановлены. Неуправляемые экземпляры оставлены работать:') +
                '\n\n' + '\n'.join(external))
        self.exit_requested = True
        self.close()

    def choose_log(self):
        aliases = self._monitor_snapshot.get("states", {})
        return self.selected_alias() or next(iter(aliases), None)

    def open_full_log(self):
        self.show_log_dialog(self.choose_log())

    def show_log_dialog(self, alias):
        if not alias:
            QMessageBox.information(self, T('Логи'), T('Для выбранной модели журнала пока нет.'))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(T(f'Журнал {alias}'))
        dialog.resize(950, 680)
        layout = QVBoxLayout(dialog)
        path_label = QLabel(T('Ожидается проверка'))
        path_label.setWordWrap(True)
        layout.addWidget(path_label)
        status_label = QLabel(T('Ожидается проверка'))
        status_label.setWordWrap(True)
        layout.addWidget(status_label)
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        layout.addWidget(view, 1)
        row = QHBoxLayout()
        path = None
        cursor = None
        truncated = False
        state = self._monitor_snapshot.get('states', {}).get(alias)
        state = dict(state) if state is not None else None
        poller = ui_monitor.SnapshotPoller(ui_monitor.collect_full_log)
        external = btn(T('Открыть файл внешним редактором'),
                       lambda: self.open_url(Path(path).as_uri()) if path else None)
        external.setEnabled(False)
        row.addWidget(external)
        wrap = QCheckBox(T('Перенос строк'))
        wrap.toggled.connect(lambda checked: view.setLineWrapMode(
            QPlainTextEdit.LineWrapMode.WidgetWidth if checked else QPlainTextEdit.LineWrapMode.NoWrap))
        row.addWidget(wrap)
        row.addWidget(btn(T('Закрыть'), dialog.accept))
        layout.addLayout(row)

        def request_log():
            if dialog.isVisible() and not dialog.isMinimized():
                poller.request(alias, state, path, cursor)

        def apply_log():
            nonlocal path, cursor, truncated, state
            if not dialog.isVisible() or dialog.isMinimized():
                return
            result = poller.take()
            if result is None:
                return
            if result['error']:
                status_label.setText(T('Мониторинг: ошибка обновления'))
                status_label.setToolTip(result['error'])
                return
            data = result['data']
            status_label.setToolTip('')
            if data['tail'] is None:
                if path is None:
                    # The initial cached state may predate the current launch.
                    state = None
                status_label.setText(T('Для выбранной модели журнала пока нет.'))
                external.setEnabled(False)
                return
            started = time.monotonic()
            path = data['path']
            tail = data['tail']
            path_label.setText(path)
            external.setEnabled(True)
            cursor = tail['cursor']
            bar = view.verticalScrollBar()
            position = bar.value()
            horizontal = view.horizontalScrollBar().value()
            follow = tail['reset'] or position == bar.maximum()
            if tail['reset']:
                view.clear()
                truncated = tail['start'] > 0
            if tail['text']:
                editor = QTextCursor(view.document())
                editor.movePosition(QTextCursor.MoveOperation.End)
                editor.insertText(tail['text'])
                document = view.document()
                excess = document.characterCount() - 1 - ui_monitor.FULL_LOG_LIMIT
                if excess > 0:
                    before = document.blockCount()
                    editor.setPosition(0)
                    # Trim in batches, avoiding a full-document replacement.
                    cut = min(document.characterCount() - 1, excess + ui_monitor.FULL_LOG_CHUNK)
                    char = document.characterAt(cut)
                    if isinstance(char, str) and len(char) == 1 and 0xDC00 <= ord(char) <= 0xDFFF:
                        cut += 1
                    editor.setPosition(cut, QTextCursor.MoveMode.KeepAnchor)
                    editor.removeSelectedText()
                    position = max(0, position - (before - document.blockCount()))
                    truncated = True
                if follow:
                    view.moveCursor(QTextCursor.MoveOperation.End)
                else:
                    bar.setValue(position)
                    view.horizontalScrollBar().setValue(horizontal)
            message = T('Показан ограниченный хвост журнала. Полный файл доступен во внешнем редакторе.') if truncated else ''
            if tail['remaining']:
                message = (message + ' · ' if message else '') + T('Чтение журнала…')
            status_label.setText(message)
            if tail['remaining']:
                request_log()
            self._gui_diagnostics.record('gui.log.full', time.monotonic() - started)

        timer = QTimer(dialog)
        timer.timeout.connect(request_log)
        timer.start(1500)
        result_timer = QTimer(dialog)
        result_timer.timeout.connect(apply_log)
        result_timer.start(100)
        poller.request(alias, state, path, cursor)
        try:
            dialog.exec()
        finally:
            timer.stop()
            result_timer.stop()
            poller.close()

    # ---------- Models tab ----------
    def build_models(self):
        w = QScrollArea()
        w.setWidgetResizable(True)
        content = QWidget()
        content.setMinimumHeight(610)
        l = QVBoxLayout(content)
        split = QSplitter(Qt.Orientation.Horizontal)
        if self._sidebar_preview:
            self.model_splitter = split
            self.model_split_content = content
            self._model_split_compact = False
            self._model_horizontal_sizes = [680, 510]
        l.addWidget(split, 1)
        w.setWidget(content)
        left_wrap = QWidget(); left_layout = QVBoxLayout(left_wrap)
        left_layout.setContentsMargins(0, 0, 0, 0); left_layout.setSpacing(6)
        self._model_expert = not self._sidebar_preview
        self._model_view_changing = False
        self._model_hidden_widths = {}
        self.tree = ModelFolderTree(); self.tree.setColumnCount(8)
        self.tree.setHeaderLabels(['★', T('Модель'), T('Статус'), T('Контекст'),
                                   'GPU', T('Порт'), 'PID', T('Назначение')])
        self.tree.setRootIsDecorated(True)
        self.tree.setToolTip(T('Заголовок — фильтр и сортировка. ПКМ — действия. Перетащи модель на папку.'))
        self.tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setAllColumnsShowFocus(True)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.tree.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tree.header().setStretchLastSection(False)
        widths = self.settings_data.get('ui_columns', [])
        # Migrate pre-favorites seven-column widths without misplacing them.
        if len(widths) == 7:
            widths = [60] + widths
        if len(widths) != 8:
            widths = [60, 255, 155, 100, 200, 85, 90, 390]
        self.tree.header().setMinimumSectionSize(60)
        for i, width in enumerate(widths):
            self.tree.header().setSectionResizeMode(i, QHeaderView.ResizeMode.Interactive)
            self.tree.setColumnWidth(i, max(60, int(width)))
        self.tree.header().setSectionsMovable(False)
        self.tree.header().sectionResized.connect(self.defer_column_save)
        self.tree.itemDoubleClicked.connect(self.open_selected_in_editor)
        self.tree.currentItemChanged.connect(self.on_model_selected)
        self.tree.setUniformRowHeights(True)
        self.tree.setMinimumHeight(240)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.model_tree_context_menu)
        self.tree.modelDropped.connect(self.on_model_folder_dropped)
        self.tree.favoriteDropped.connect(self.mark_model_favorite)
        self.tree.setDragEnabled(True)
        self.tree.setAcceptDrops(True)
        self.tree.viewport().setAcceptDrops(True)
        self.tree.setDropIndicatorShown(True)
        self.tree.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.tree.header().sectionClicked.connect(self.open_model_column_filter)
        self.column_filters = {}
        self._model_row_cache = {}
        self.column_sort = (0, Qt.SortOrder.AscendingOrder)
        self.folder_expansion = {}
        model_list_pane = QWidget()
        list_layout = QVBoxLayout(model_list_pane)
        list_layout.setContentsMargins(0, 0, 0, 0)
        list_layout.addWidget(self.tree, 4)
        actions = QGridLayout()
        actions.setHorizontalSpacing(5)
        actions.setVerticalSpacing(5)
        controls = [
            (T('＋ Добавить'), self.add_model),
            (T('⧉ Клонировать'), self.clone_selected_model),
            (T('－ Удалить'), self.delete_selected_model),
            (T('✎ Изменить'), self.open_selected_in_editor),
            (T('🔎 Найти GGUF / STRATA'), self.import_local_models),
            (T('🛠 Профили'), self.maintain_model_profiles),
            (T('Импорт из каталогов…'), lambda: self.scan_custom_roots(False)),
            (T('Проверить каталоги…'), lambda: self.scan_custom_roots(True)),
            (T('Добавить профиль Ultra'), self.install_ultra_from_gui),
        ]
        if self._sidebar_preview:
            toolbar = QHBoxLayout()
            toolbar.addWidget(btn(T('Добавить модель'), self.add_model))
            toolbar.addWidget(btn(T('Найти модели'), self.import_local_models))
            more = QToolButton()
            more.setText(T('Действия с моделями'))
            more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            menu = QMenu(more)
            for caption, handler in controls:
                menu.addAction(caption, lambda _checked=False, fn=handler: fn())
            menu.addSeparator()
            menu.addAction(T('📁 Создать папку'), self.create_model_folder)
            more.setMenu(menu)
            toolbar.addWidget(more)
            list_layout.addLayout(toolbar)
            self.model_expert_toggle = QPushButton(T('Расширенный вид'))
            self.model_expert_toggle.setCheckable(True)
            self.model_expert_toggle.setToolTip(T('Показать технические колонки, журнал и полную информацию'))
            self.model_expert_toggle.toggled.connect(self.set_model_expert_view)
            list_layout.addWidget(self.model_expert_toggle)
            self._view_disclosures.append(self.model_expert_toggle)
            self.model_filters_hint = QLabel('')
            self.model_filters_hint.setWordWrap(True)
            list_layout.addWidget(self.model_filters_hint)
        else:
            for n, (title, handler) in enumerate(controls):
                action = slim_btn(title, handler, primary=(n == 0), danger=(n == 2))
                action.setMinimumWidth(0)
                actions.addWidget(action, n // 3, n % 3)
            list_layout.addLayout(actions)
        self.status_label = QLabel(T('Статус: ожидание')); self.status_label.setObjectName('Subheader')
        self.status_label.setWordWrap(True); list_layout.addWidget(self.status_label)
        logs_group = QGroupBox(T('Живой журнал выбранной модели')); logs_layout = QVBoxLayout(logs_group)
        self.live_logs = QPlainTextEdit(); self.live_logs.setReadOnly(True)
        self.live_logs.setMaximumBlockCount(1000); self.live_logs.setMinimumHeight(140)
        logs_layout.addWidget(self.live_logs)
        log_buttons = QHBoxLayout()
        log_buttons.addWidget(btn(T('Открыть полный лог'), self.open_full_log))
        log_buttons.addWidget(btn(T('Показать последнюю запись'), self.reset_log_view))
        logs_layout.addLayout(log_buttons)
        self.model_logs_splitter = panel_splitter(left_wrap, 'ModelListLogs', (model_list_pane, logs_group), (420, 220))
        left_layout.addWidget(self.model_logs_splitter, 1)
        self.model_logs_group = logs_group
        split.addWidget(left_wrap)
        right = QWidget(); r = QVBoxLayout(right)
        box = QGroupBox(T('Выбранная модель')); f = QVBoxLayout(box)
        if self._sidebar_preview:
            self.model_summary_name = QLabel('—')
            self.model_summary_name.setObjectName('Header')
            self.model_summary_name.setTextFormat(Qt.TextFormat.PlainText)
            self.model_summary_name.setWordWrap(True)
            f.addWidget(self.model_summary_name)
            self.model_summary_status = QLabel('—')
            self.model_summary_status.setWordWrap(True)
            f.addWidget(self.model_summary_status)
            self.model_summary_purpose = QLabel('')
            self.model_summary_purpose.setTextFormat(Qt.TextFormat.PlainText)
            self.model_summary_purpose.setWordWrap(True)
            f.addWidget(self.model_summary_purpose)
            self.model_summary_details = QLabel('—')
            self.model_summary_details.setTextFormat(Qt.TextFormat.PlainText)
            self.model_summary_details.setWordWrap(True)
            self.model_summary_details.setObjectName('Subheader')
            f.addWidget(self.model_summary_details)
        self.model_info = QPlainTextEdit(); self.model_info.setReadOnly(True)
        self.model_info.setMinimumHeight(210)
        f.addWidget(self.model_info, 1)
        self.strata_metrics_label=QLabel('')
        self.strata_metrics_label.setWordWrap(True)
        f.addWidget(self.strata_metrics_label)
        self.model_action_btn = QPushButton(T('● Статус модели'))
        self.model_action_btn.clicked.connect(self.model_action)
        f.addWidget(self.model_action_btn)
        client_row = QHBoxLayout()
        self.client_open_btn = btn(T('⌘ Открыть в'), self.open_preferred_client, primary=True)
        self.client_open_btn.setToolTip(T('Запустить выбранный клиент для работающей модели'))
        client_row.addWidget(self.client_open_btn, 1)
        self.client_combo = QComboBox()
        self.client_combo.addItem('Pi', 'pi')
        self.client_combo.addItem('OpenCode', 'opencode')
        self.client_combo.setMinimumWidth(125)
        self.client_combo.setToolTip(T('Предпочитаемый клиент: выбор сохраняется даже если модель остановлена'))
        self.client_combo.currentIndexChanged.connect(self.on_client_preference_changed)
        client_row.addWidget(self.client_combo, 1)
        self.client_install_btn = btn('?', lambda: self.show_missing_client_help(self.client_combo.currentData()))
        self.client_install_btn.setToolTip(T('Инструкция по установке выбранного клиента'))
        self.client_install_btn.setFixedWidth(34)
        client_row.addWidget(self.client_install_btn)
        f.addLayout(client_row)
        self.client_hint = QLabel(T('Выбор клиента сохраняется независимо от состояния модели'))
        self.client_hint.setWordWrap(True)
        self.client_hint.setStyleSheet(theme_css('color:#a1b4cf;font-size:11px;'))
        f.addWidget(self.client_hint)
        self.model_network_btn = slim_btn(T('🌐 Клиент: интернет разрешён'),
                                          self.toggle_selected_client_network)
        self.model_network_btn.setToolTip(T(
            'Для новых запусков Pi/OpenCode через AI Model Lab. '
            'Офлайн использует bubblewrap и Unix-мост к локальной модели. '
            'Не ограничивает llama-server, уже открытые сессии, WebUI '
            'и сторонние программы.'))
        f.addWidget(self.model_network_btn)
        self.auto_tune_button = btn(T('AutoTune — подобрать параметры'), self.open_auto_tune)
        f.addWidget(self.auto_tune_button)
        f.addWidget(btn(T('✎ Редактировать параметры'), self.open_selected_in_editor))
        for sid, caption, action in (
            ('webui', T('🌐 Открыть WebUI'), self.open_webui),
            ('office', T('🏢 Открыть Agent Office'), self.open_office),
        ):
            line = QHBoxLayout()
            line.addWidget(btn(caption, action), 2)
            line.addWidget(self.create_browser_mode_combo(sid), 1)
            f.addLayout(line)
        r.addWidget(box)
        hint = QLabel(T('Каждая модель: свой порт и GPU. Двойной щелчок → редактор.\nШирина колонок сохраняется автоматически.'))
        hint.setWordWrap(True); r.addWidget(hint)
        split.addWidget(right)
        split.setChildrenCollapsible(False)
        left_wrap.setMinimumWidth(405)
        right.setMinimumWidth(330)
        split.setSizes([680, 510])
        self.column_timer = QTimer(self); self.column_timer.setSingleShot(True)
        self.column_timer.timeout.connect(self.persist_columns)
        if self._sidebar_preview:
            self.set_model_expert_view(False)
        self.populate_model_tree()
        first = self.first_visible_model_item()
        if first is not None:
            self.tree.setCurrentItem(first)
        return w

    def defer_column_save(self, *args):
        if hasattr(self, 'column_timer') and not self._tree_loading and not self._model_view_changing:
            self.column_timer.start(700)

    def persist_columns(self):
        settings = core.settings()
        settings['ui_columns'] = [self._model_hidden_widths.get(i, self.tree.columnWidth(i))
                                  for i in range(self.tree.columnCount())]
        core.atomic_json(core.SETTINGS, settings)
        self.settings_data = settings

    def save_model_folder_change(self, updated, *, preferred_alias=None):
        """Only profile metadata changes; preserve GGUF, running services and backups."""
        if core.config() != self.cfg:
            raise RuntimeError(T('models.json изменён извне; открой приложение заново.'))
        if updated == self.cfg:
            return
        model_catalog.save_config(core.MODELS, updated)
        self.cfg = updated
        self.populate_settings_tree()
        self.populate_model_tree()
        if preferred_alias:
            self.select_tree_alias(self.tree, preferred_alias)
        self.apply_model_filters()

    def selected_folder_name(self):
        item = self.tree.currentItem()
        if item is None:
            return None
        root = item if item.parent() is None else item.parent()
        return root.data(0, FOLDER_ROLE)

    def create_model_folder(self):
        if self.editor_dirty and not self.confirm_discard_or_save():
            return
        name, ok = QInputDialog.getText(
            self, T('Новая виртуальная папка'), T('Название папки:'))
        if not ok:
            return
        try:
            updated = model_folders.create_folder(self.cfg, name)
            self.save_model_folder_change(updated)
        except Exception as exc:
            QMessageBox.warning(self, T('Создание папки'), str(exc))

    def rename_model_folder(self, folder=None):
        old = folder if isinstance(folder, str) else self.selected_folder_name()
        if old in (None, model_folders.ALL_FOLDERS, model_folders.UNFILED, FAVORITES_FOLDER):
            return
        if self.editor_dirty and not self.confirm_discard_or_save():
            return
        new_name, ok = QInputDialog.getText(
            self, T('Переименовать папку'), T('Новое название:'), text=old)
        if not ok:
            return
        try:
            updated = model_folders.rename_folder(self.cfg, old, new_name)
            self.save_model_folder_change(updated)
        except Exception as exc:
            QMessageBox.warning(self, T('Переименование папки'), str(exc))

    def delete_model_folder(self, folder=None):
        old = folder if isinstance(folder, str) else self.selected_folder_name()
        if old in (None, model_folders.ALL_FOLDERS, model_folders.UNFILED, FAVORITES_FOLDER):
            return
        if self.editor_dirty and not self.confirm_discard_or_save():
            return
        count = model_folders.folder_counts(self.cfg).get(old, 0)
        answer = QMessageBox.question(
            self, T('Удаление папки'),
            T(f'Удалить виртуальную папку «{old}»?\n'
              f'{count} моделей перейдут в «Без папки».\n'
              'Сами профили и GGUF на диске не удаляются.'),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.save_model_folder_change(model_folders.delete_folder(self.cfg, old))
        except Exception as exc:
            QMessageBox.warning(self, T('Удаление папки'), str(exc))

    def assign_model_folder(self, alias, folder):
        if self.editor_dirty and not self.confirm_discard_or_save():
            return
        try:
            updated = model_folders.move_model(self.cfg, alias, folder)
            self.save_model_folder_change(updated, preferred_alias=alias)
        except Exception as exc:
            QMessageBox.warning(self, T('Перемещение модели'), str(exc))

    def on_model_folder_dropped(self, alias, folder):
        self.assign_model_folder(alias, folder)

    def move_selected_model_folder(self):
        alias = self.selected_alias()
        if not alias:
            return
        folders = [model_folders.UNFILED] + model_folders.list_folders(self.cfg)
        labels = [T('Без папки')] + folders[1:]
        current = model_folders.effective_folder(
            self.selected_model_profile(), self.cfg)
        index = folders.index(current) if current in folders else 0
        chosen, ok = QInputDialog.getItem(
            self, T('Переместить модель'), T('Папка:'), labels, index, False)
        if ok:
            self.assign_model_folder(alias, folders[labels.index(chosen)])

    def mark_model_favorite(self, alias):
        """Dropping a model onto Favorites is idempotent."""
        p = self.profile_lookup(alias) or {}
        if not p.get('favorite'):
            self.toggle_model_favorite(alias)

    def toggle_model_favorite(self, alias):
        if self.editor_dirty and not self.confirm_discard_or_save():
            return
        try:
            updated = json.loads(json.dumps(self.cfg))
            p = next((p for p in updated['models'] if p.get('id') == alias), None)
            if p is None:
                raise ValueError(T('Не найден профиль модели'))
            p['favorite'] = not bool(p.get('favorite', False))
            self.save_model_folder_change(updated, preferred_alias=alias)
        except Exception as exc:
            QMessageBox.warning(self, T('Избранное'), str(exc))

    def model_tree_context_menu(self, point):
        """Context options depend on clicked folder or model; no extra toolbar."""
        item = self.tree.itemAt(point)
        menu = QMenu(self.tree)
        if item is None:
            menu.addAction(T('📁 Создать папку'), self.create_model_folder)
        elif item.parent() is None:
            folder = item.data(0, FOLDER_ROLE)
            menu.addAction(T('📁 Создать папку'), self.create_model_folder)
            if folder not in (model_folders.UNFILED, FAVORITES_FOLDER):
                menu.addSeparator()
                menu.addAction(T('✎ Переименовать папку'),
                               lambda checked=False, f=folder: self.rename_model_folder(f))
                menu.addAction(T('－ Удалить папку'),
                               lambda checked=False, f=folder: self.delete_model_folder(f))
            menu.addSeparator()
            menu.addAction(
                T('Свернуть папку') if item.isExpanded() else T('Развернуть папку'),
                lambda: item.setExpanded(not item.isExpanded()))
        else:
            self.tree.setCurrentItem(item)
            alias = item.data(0, Qt.ItemDataRole.UserRole)
            profile = self.profile_lookup(alias) or {}
            marked = bool(profile.get('favorite'))
            menu.addAction(
                T('☆ Убрать из избранного') if marked else T('★ В избранное'),
                lambda checked=False, a=alias: self.toggle_model_favorite(a))
            submenu = menu.addMenu(T('📁 Переместить в папку'))
            for folder in [model_folders.UNFILED] + model_folders.list_folders(self.cfg):
                title = T('Без папки') if folder == model_folders.UNFILED else folder
                submenu.addAction(
                    title,
                    lambda checked=False, a=alias, f=folder: self.assign_model_folder(a, f))
            menu.addAction(T('📁 Создать папку'), self.create_model_folder)
            menu.addSeparator()
            menu.addAction(T('✎ Изменить'), self.open_selected_in_editor)
            menu.addAction(T('⧉ Клонировать'), self.clone_selected_model)
            menu.addAction(T('－ Удалить'), self.delete_selected_model)
        menu.exec(self.tree.viewport().mapToGlobal(point))

    def iter_model_items(self):
        """Yield only real model rows; never try to inspect a virtual folder."""
        for i in range(self.tree.topLevelItemCount()):
            folder_item = self.tree.topLevelItem(i)
            for j in range(folder_item.childCount()):
                yield folder_item.child(j)

    def first_visible_model_item(self):
        return next((item for item in self.iter_model_items()
                     if not item.isHidden() and not item.parent().isHidden()), None)

    def apply_model_filters(self, *_):
        if not hasattr(self, 'tree') or not hasattr(self, 'column_filters'):
            return
        shown = 0
        active = bool(self.column_filters)
        for i in range(self.tree.topLevelItemCount()):
            group = self.tree.topLevelItem(i)
            count = 0
            for j in range(group.childCount()):
                model = group.child(j)
                visible = all(
                    model.text(column) in accepted
                    for column, accepted in self.column_filters.items())
                if model.isHidden() == visible:
                    model.setHidden(not visible)
                count += int(visible)
            hidden = active and count == 0
            if group.isHidden() != hidden:
                group.setHidden(hidden)
            shown += count
        if hasattr(self, 'status_label'):
            # Status label is owned by the existing runtime; do not overwrite it.
            tooltip = T(f'Видимых моделей: {shown} / {len(self.cfg.get("models", []))}')
            if self.tree.toolTip() != tooltip:
                self.tree.setToolTip(tooltip)
        current = self.tree.currentItem()
        if current is None or current.isHidden() or (current.parent() and current.parent().isHidden()):
            first = self.first_visible_model_item()
            if first:
                self.tree.setCurrentItem(first)

    def set_model_expert_view(self, expert):
        self._model_expert = expert
        if not hasattr(self, 'model_expert_toggle'):
            return
        self.model_info.setVisible(expert)
        self.strata_metrics_label.setVisible(expert)
        self.model_logs_group.setVisible(expert)
        self.update_model_view_columns()
        self.refresh_model_action_button()
        if expert:
            self.update_live_log()

    def update_model_view_columns(self):
        if not hasattr(self, 'model_expert_toggle'):
            return
        hidden = ui_model_view.hidden_columns(self._model_expert, self.column_filters, self.column_sort[0])
        self._model_view_changing = True
        try:
            for column in ui_model_view.TECHNICAL_COLUMNS:
                if column in hidden and not self.tree.isColumnHidden(column):
                    self._model_hidden_widths[column] = self.tree.columnWidth(column)
                    self.tree.setColumnHidden(column, True)
                elif column not in hidden and self.tree.isColumnHidden(column):
                    self.tree.setColumnHidden(column, False)
                    width = self._model_hidden_widths.pop(column, None)
                    if width:
                        self.tree.setColumnWidth(column, width)
        finally:
            self._model_view_changing = False
        count = len(self.column_filters)
        self.model_filters_hint.setText(
            T('Активных фильтров: {count}').format(count=count) if count else '')
        self.model_filters_hint.setVisible(bool(count))

    def render_model_summary(self, profile):
        if not hasattr(self, 'model_summary_name'):
            return
        state = self._monitor_snapshot.get('states', {}).get(profile.get('id')) if profile else None
        status = ui_model_view.model_status(profile, state, bool(self._monitor_error or self._monitor_slow))
        labels = {
            'no_selection': T('Выбери модель внутри папки.'),
            'unknown': T('Ожидается проверка'),
            'running': T('Модель готова'),
            'starting': T('Модель загружается'),
            'error': T('Ошибка модели'),
            'external': T('Порт занят внешним процессом'),
            'port_conflict': T('Конфликт портов'),
            'invalid_profile': T('Некорректный профиль'),
            'stopped': T('Остановлена'),
            'unstarted': T('Не запущена'),
        }
        values = (str(profile.get('name') or profile.get('id') or '—') if profile else '—',
                  labels[status], T(str(profile.get('purpose') or '')) if profile else '')
        for label, value in zip((self.model_summary_name, self.model_summary_status,
                                 self.model_summary_purpose), values):
            if label.text() != value:
                label.setText(value)

    def open_model_column_filter(self, column):
        """Header click opens searchable, multi-select filter + explicit sort."""
        if not 0 <= column < self.tree.columnCount():
            return
        values = sorted({item.text(column) for item in self.iter_model_items()},
                        key=lambda text: text.casefold())
        headers = ['★', T('Модель'), T('Статус'), T('Контекст'), 'GPU',
                   T('Порт'), 'PID', T('Назначение')]
        popup = ColumnFilterPopup(headers[column], values,
                                  self.column_filters.get(column), self)
        from_pos = self.tree.header().sectionViewportPosition(column)
        popup.move(self.tree.header().mapToGlobal(
            QPoint(max(0, from_pos), self.tree.header().height())))
        if popup.exec() != QDialog.DialogCode.Accepted:
            return
        selection = popup.selected_values()
        if selection is None:
            self.column_filters.pop(column, None)
        else:
            self.column_filters[column] = selection
        if popup.sort_order is not None:
            self.column_sort = (column, popup.sort_order)
            self.tree.sortItems(column, popup.sort_order)
        for idx, title in enumerate(headers):
            self.tree.headerItem().setText(
                idx, title + (' ●' if idx in self.column_filters else ' ▾'))
        self.update_model_view_columns()
        self.apply_model_filters()

    def populate_model_tree(self):
        """Show favorites first, with no duplicate model rows.

        The actual virtual folder stays on the profile. Unfavoriting returns
        the model to that folder without touching weights or runtime state.
        """
        selected = self.selected_alias() if self.tree.topLevelItemCount() else None
        expanded = {}
        for i in range(self.tree.topLevelItemCount()):
            folder_item = self.tree.topLevelItem(i)
            expanded[folder_item.data(0, FOLDER_ROLE)] = folder_item.isExpanded()
        self._tree_loading = True
        self.tree.setSortingEnabled(False)
        self._model_row_cache.clear()
        self.tree.clear()
        favorites = [p for p in self.cfg.get('models', [])
                     if p.get('favorite')]
        regular = [p for p in self.cfg.get('models', [])
                   if not p.get('favorite')]
        grouped = {}
        for p in regular:
            group = model_folders.effective_folder(p, self.cfg)
            grouped.setdefault(group, []).append(p)
        folders = model_folders.list_folders(self.cfg)
        if grouped.get(model_folders.UNFILED):
            folders.append(model_folders.UNFILED)
        ordered = ([(FAVORITES_FOLDER, favorites)] if favorites else []) + [
            (folder, grouped.get(folder, [])) for folder in folders
        ]
        for folder, profiles in ordered:
            if folder == FAVORITES_FOLDER:
                label = T('Избранное')
            elif folder == model_folders.UNFILED:
                label = T('Без папки')
            else:
                label = folder
            root = ModelTreeItem(['', f'📁 {label} ({len(profiles)})',
                                  '', '', '', '', '', ''])
            root.setData(0, FOLDER_ROLE, folder)
            root.setFlags((root.flags() | Qt.ItemFlag.ItemIsDropEnabled)
                          & ~Qt.ItemFlag.ItemIsDragEnabled)
            root.setForeground(1, QBrush(QColor(
                theme_color('#ffd478' if folder == FAVORITES_FOLDER else '#9ac9ff'))))
            self.tree.addTopLevelItem(root)
            for profile in profiles:
                context = int(profile.get('context', 32768) or 32768)
                favorite = bool(profile.get('favorite'))
                actual_folder = model_folders.effective_folder(profile, self.cfg)
                item = ModelTreeItem(['★' if favorite else '',
                                      profile.get('name', profile['id']),
                                      '—', f'{context // 1024}K',
                                      '—', '—', '—', T(profile.get('purpose', '—'))])
                item.setData(0, Qt.ItemDataRole.UserRole, profile['id'])
                item.setData(3, Qt.ItemDataRole.UserRole, context)
                item.setFlags((item.flags() | Qt.ItemFlag.ItemIsDragEnabled)
                              & ~Qt.ItemFlag.ItemIsDropEnabled)
                if favorite:
                    item.setForeground(0, QBrush(QColor(theme_color('#ffd478'))))
                    item.setTextAlignment(0, Qt.AlignmentFlag.AlignCenter)
                item.setToolTip(1, T('Папка: ') + (
                    T('Без папки') if actual_folder == model_folders.UNFILED
                    else actual_folder))
                root.addChild(item)
            root.setExpanded(expanded.get(folder, True))
        self._tree_loading = False
        if selected:
            self.select_tree_alias(self.tree, selected)
        self.update_model_status_cells(force=True)
        if hasattr(self, 'bench_v2_models'):
            self._benchmark_profiles_poller.invalidate()
            self.render_benchmark_profiles(ui_monitor.benchmark_profile_rows(self.cfg.get('models', [])))
            self.refresh_benchmark_v2_profiles()

    def update_model_status_cells(self, *, force=False):
        palette = {
            'running': (T('● Запущена'), '#63d6ac'),
            'starting': (T('● Загрузка'), '#ffc578'),
            'error': (T('● Ошибка'), '#e58f9b'),
            'external': (T('● Порт занят'), '#ffc578'),
            'port_conflict': (T('● Порт занят'), '#ffc578'),
            'invalid_profile': (T('⚠ Исправить ID'), '#e58f9b'),
            'stopped': (T('● Остановлена'), '#a1b4cf'),
            'unstarted': (T('○ Не запущена'), '#91a4bc'),
        }
        states = self._monitor_snapshot.get("states", {})
        profiles = ui_monitor.model_profile_index(self.cfg.get('models', []))
        previous = self._model_row_cache
        current = {}
        sort_column, order = self.column_sort
        resort = refilter = force
        # Only mutate cells with changed display values or numeric sort keys.
        for item in self.iter_model_items():
            alias = item.data(0, Qt.ItemDataRole.UserRole)
            profile = profiles.get(alias, {})
            state = states.get(alias, {})
            try:
                multi.validate_alias(alias)
                status, color = palette.get(state.get('state'), (T('Ожидается проверка'), '#91a4bc'))
            except (ValueError, TypeError):
                status, color = palette['invalid_profile']
            cells = ui_monitor.model_row_cells(
                profile, state, status, color, auto=T('авто'), gpu_label=T('GPU: '),
                actual_port_label=T('Фактический порт процесса'), profile_port_label=T('Порт профиля'))
            current[alias] = cells
            old = {} if force else previous.get(alias, {})
            changed, sort_changed, filter_changed = ui_monitor.model_row_changes(
                old, cells, sort_column, self.column_filters)
            resort |= sort_changed
            refilter |= filter_changed
            for column in changed:
                text, foreground, tooltip, number = cells[column]
                before = old.get(column)
                if before is None or before[0] != text:
                    item.setText(column, text)
                if before is None or before[1] != foreground:
                    item.setForeground(column, QBrush(QColor(theme_color(foreground))))
                if tooltip is not None and (before is None or before[2] != tooltip):
                    item.setToolTip(column, tooltip)
                if number is not None and (before is None or before[3] != number):
                    item.setData(column, Qt.ItemDataRole.UserRole, number)
        self._model_row_cache = current
        if resort:
            self.tree.sortItems(sort_column, order)
        # Moving root items during sorting can reset their hidden flags.
        if refilter or (resort and self.column_filters):
            self.apply_model_filters()

    def on_model_selected(self, *_):
        self.render_selected_model()
        self.reset_log_view()
        self.refresh_model_action_button()
        self.refresh_preferred_client_button()
        self.refresh_client_network_button()
        self.update_strata_metrics()

    def apply_model_details_snapshot(self):
        visible = self._monitor_background is not True
        if self._model_details_cache.poll(request=visible) and visible:
            self._gui_diagnostics.measure('gui.models.details', self.render_selected_model)

    def render_selected_model(self):
        p = self.selected_model_profile()
        self.render_model_summary(p)
        cache = self._model_details_cache
        if not p:
            cache.select(None, None)
            if hasattr(self, 'model_summary_details'):
                self.model_summary_details.setText('—')
            if hasattr(self, 'model_info'):
                content = T('Выбери модель внутри папки.')
                if self.model_info.toPlainText() != content:
                    self.model_info.setPlainText(content)
            return
        # Include the entire saved profile and relevant settings. Copy via
        # JSON to keep mutable GUI configuration out of the worker.
        key = json.dumps([p, self.cfg.get('model_root'),
                          self.settings_data.get('backends'),
                          self.settings_data.get('server_bin')], sort_keys=True)
        if key != cache.key:
            cache.select(key, json.loads(key)[0])
        else:
            cache.request()
        path = str(p.get('path') or p.get('match') or '—')
        presence = T('Ожидается проверка')
        state = self._monitor_snapshot.get("states", {}).get(p['id'], {})
        details = cache.data or {}
        backend = details.get('backend') or {}
        backend_label = state.get('backend_name') or backend.get('name')
        backend_id = state.get('backend_id') or backend.get('id')
        server_bin = state.get('backend_bin') or backend.get('server_bin')
        backend_line = f"Backend: {backend_label or '—'} ({backend_id or '—'})\n"
        backend_line += f"Server: {server_bin or '—'}\n"
        kv_display = str(p.get('cache_type_k','q8_0')) + ' / ' + str(p.get('cache_type_v','q8_0'))
        if details:
            path = details['path']
            presence = T(details['presence'])
        if backend.get('kind') in ('strata', 'strata-cli'):
            kv_display = T('Из конфигурации STRATA')
        if backend.get('kind') == 'strata-cli':
            runtime_label = state.get('strata_profile') or p.get('strata_profile') or (
                T('Нативный launch') if p.get('strata_launch') else 'auto-discovery')
            backend_line += f"STRATA runtime profile: {runtime_label}\n"
            launch = details.get('launch')
            if launch:
                kv_display = launch['kv'].upper() + ' (' + T('профиль') + ')'
                backend_line += f"STRATA: {launch['family']} / {launch['model']} · effort={launch['effort']} · KV={launch['kv']} · PLE={launch['ple']}\n"
                backend_line += f"MTP={launch['mtp']} · Vision={launch['vision']} · Loop={launch['loop']} · Reserve={launch['vram_reserve']} MiB\n"
        error = cache.error or details.get('backend_error')
        if error:
            backend_line += T('Ошибка backend: ') + error + '\n'
            if cache.error:
                presence = T('Мониторинг: ошибка обновления')
        if hasattr(self, 'model_summary_details'):
            context = p.get('context')
            context_text = str(context) if type(context) is int and context > 0 else '—'
            summary = T('Контекст (настроенный)') + ': ' + context_text + ' · ' + presence
            if error:
                summary += '\n' + T('Ошибка backend: ') + str(error)
            if self.model_summary_details.text() != summary:
                self.model_summary_details.setText(summary)
        purpose_display = T(p.get('purpose', '—'))
        content = T(f"{p['name']}\n\nНазначение: {purpose_display}\n"
            f"Alias: {p['id']}\nКлиент по умолчанию: {client_launcher.preferred_client(p)}\n{backend_line}Контекст: {int(p['context']):,} токенов\n"
            f"GPU: {p.get('gpu') or 'автоматически'} · порт API: {p.get('port', 8080)}\n"
            f"Статус: {state.get('state')}\n"
            f"KV: {kv_display}\n\n"
            f"{presence}\n{path}")
        if self.model_info.toPlainText() != content:
            scroll = self.model_info.verticalScrollBar()
            position = scroll.value()
            self.model_info.setPlainText(content)
            scroll.setValue(position)

    def update_strata_metrics(self):
        if not hasattr(self,'strata_metrics_label'):
            return
        alias=self.selected_alias()
        state=self._monitor_snapshot.get("states", {}).get(alias, {})
        if state.get('backend_kind')!='strata-cli':
            self.strata_metrics_label.setText('')
            return
        if not state.get('managed') or not state.get('alive'):
            self.strata_metrics_label.setText(str(state.get('error') or ''))
            return
        m=self._monitor_snapshot.get("telemetry", {}).get(alias)
        if not m:
            self.strata_metrics_label.setText('')
            return
        ram='—' if m['ram_mib'] is None else f"{m['ram_mib']:.0f} MiB RSS"
        vram='—' if m['vram_mib'] is None else f"{m['vram_mib']:.0f} MiB"
        self.strata_metrics_label.setText(
            f"STRATA · PID {state.get('pid') or '—'} · host {state.get('host_pid') or '—'}\n"
            f"RAM {ram} · VRAM {vram} · GPU {m['gpu'] or '—'} · :{state.get('port')}")

    def refresh_client_network_button(self):
        if not hasattr(self, 'model_network_btn'):
            return
        profile = self.selected_model_profile()
        self.model_network_btn.setEnabled(bool(profile))
        if not profile:
            self.model_network_btn.setText(T('🌐 Клиент: модель не выбрана'))
            return
        try:
            disabled = offline_client.mode(profile) == 'offline'
        except ValueError:
            self.model_network_btn.setText(T('⚠ Некорректная настройка сети'))
            self.model_network_btn.setEnabled(False)
            return
        self.model_network_btn.setText(
            T('🔒 Клиент: интернет выключен') if disabled else
            T('🌐 Клиент: интернет разрешён'))

    def toggle_selected_client_network(self):
        profile = self.selected_model_profile()
        if not profile:
            return
        if self.editor_dirty and not self.confirm_discard_or_save():
            return
        disable = offline_client.mode(profile) == 'online'
        if disable:
            description = T(
                'Новые сессии Pi/OpenCode для этой модели будут запускаться '
                'в Linux network namespace (bubblewrap) без внешнего TCP/IP. '
                'Локальный API будет доступен через Unix-сокет. '
                'Если sandbox недоступен, запуск клиента отменяется.\n\n'
                'Уже запущенные сессии, llama-server и сторонние программы '
                'НЕ ограничиваются. Нужен установленный пакет bubblewrap.\n\n'
                'Включить офлайн-режим клиента?')
        else:
            description = T('Разрешить новые сессии Pi/OpenCode с обычным '
                            'сетевым доступом системы для выбранной модели?')
        if QMessageBox.question(
                self, T('Доступ к интернету клиента'), description,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        try:
            if core.config() != self.cfg:
                raise RuntimeError(T('models.json изменился снаружи. Перезапусти приложение.'))
            updated = json.loads(json.dumps(self.cfg))
            p = next(p for p in updated['models'] if p['id'] == profile['id'])
            p['client_network'] = 'offline' if disable else 'online'
            backup = model_catalog.save_config(core.MODELS, updated)
            self.cfg = updated
            self.refresh_client_network_button()
            self.set_message(T('Режим сети клиента сохранён. Backup: ') + str(backup))
        except Exception as exc:
            QMessageBox.warning(self, T('Настройки интернета клиента'), str(exc))

    def refresh_model_action_button(self):
        if self.model_action_busy and self.model_launch_cancel is not None:
            pending = self.model_launch_cancel.is_set()
            label = T('Отмена запуска запрошена…') if pending else T('Отменить запуск STRATA')
            self.model_action_btn.setText(label + ' · ' + self.model_launch_alias)
            self.model_action_btn.setStyleSheet(theme_css('background:#63333b;border:1px solid #ae5364;font-weight:700;'))
            self.model_action_btn.setEnabled(not pending)
            return
        selected = self.selected_alias()
        if not selected:
            self.model_action_btn.setText(T('Выберите модель'))
            self.model_action_btn.setStyleSheet('')
            self.model_action_btn.setEnabled(False)
            return
        self.model_action_btn.setEnabled(True)
        state = self._monitor_snapshot.get("states", {}).get(selected, {})
        status = state.get('state')
        if self.model_action_busy:
            text, style = T('⏳ Выполняется операция…'), 'background:#675225;border:1px solid #d0a13c;'
            self.model_action_btn.setEnabled(False)
        elif not status or self._monitor_error or self._monitor_slow or status == 'invalid_profile':
            text, style = T('Ожидается проверка'), 'background:#202736;'
            self.model_action_btn.setEnabled(False)
        elif status == 'running':
            text, style = (T('🟢 Запущена — остановить эту модель') if self._model_expert else T('Остановить модель')), 'background:#255b47;border:1px solid #56b790;'
        elif status == 'starting' and state.get('launch_pending'):
            text, style = T('🟡 STRATA загружается — ожидается подтверждение runtime'), 'background:#5a4a20;border:1px solid #d6b15b;'
            self.model_action_btn.setEnabled(False)
        elif status == 'starting':
            text, style = T('🟡 Модель загружается — остановить'), 'background:#5a4a20;border:1px solid #d6b15b;'
        elif status in ('external','port_conflict'):
            owner = state.get('other_alias') or T('другим сервером')
            text, style = T(f'🟠 Порт занят ({owner}) — настроить'), 'background:#5a3f20;border:1px solid #d18d4b;'
        elif status == 'error' and multi.launch_reserved(state):
            text, style = T('🔴 Запуск не подтверждён — резерв сохранён'), 'background:#63333b;border:1px solid #ae5364;'
            self.model_action_btn.setEnabled(False)
        elif status == 'error' and state.get('managed') and state.get('alive'):
            text, style = T('🔴 Ошибка проверки — остановить свой runtime'), 'background:#63333b;border:1px solid #ae5364;'
        elif status == 'error':
            text, style = T('🔴 Ошибка — попробовать запустить снова'), 'background:#63333b;border:1px solid #ae5364;'
        else:
            p = self.selected_model_profile()
            text, style = (T(f"⚪ Запустить на GPU {p.get('gpu') or 'авто'} · :{p.get('port',8080)}") if self._model_expert else T('Запустить модель')), 'background:#245e9a;border:1px solid #438de1;'
        self.model_action_btn.setText(text)
        self.model_action_btn.setStyleSheet(theme_css(style + 'font-weight:700;'))

    def cancel_model_launch(self):
        if self.model_launch_cancel is None:
            return False
        if not self.model_launch_cancel.is_set():
            if QMessageBox.question(self, T('Отменить запуск STRATA'),
                                    T('Прервать текущий запуск STRATA? Отмена CLI не гарантирует остановку уже созданного runtime.')) != QMessageBox.StandardButton.Yes:
                return False
            if self.model_launch_cancel is not None:
                self.model_launch_cancel.set()
                self.refresh_model_action_button()
        return True

    def model_action(self):
        if self.model_action_busy:
            self.cancel_model_launch()
            return
        selected = self.selected_alias()
        if not selected: return
        displayed = self._monitor_snapshot.get("states", {}).get(selected, {})
        if not displayed or self._monitor_slow or self._monitor_error:
            self.refresh_status()
            return
        self.model_action_busy = True
        self.refresh_model_action_button()
        self.async_call(T('Проверка состояния модели'), lambda: json.dumps(multi.inspect(selected), ensure_ascii=False),
                        after=lambda ok, text: self.model_action_checked(selected, displayed, ok, text))

    def model_action_checked(self, selected, displayed, ok, text):
        self.model_action_busy = False
        if not ok:
            self.refresh_model_action_button()
            return
        state = json.loads(text)
        self._monitor_snapshot.setdefault("states", {})[selected] = state
        self.refresh_model_action_button()
        # A stale button must not turn a requested stop into a new launch.
        keys = ("state", "managed", "alive", "launch_pending", "launch_unconfirmed",
                "local_launch_pending", "pid", "owner_id", "instance_id", "started_at")
        if selected != self.selected_alias() or any(state.get(k) != displayed.get(k) for k in keys):
            self.set_message(T('Состояние модели изменилось; повтори действие.'))
            return
        if state.get('state') in ('running', 'starting', 'error') and state.get('managed') and state.get('alive'):
            self.confirm_action(T(f'Остановить только {selected}?'), lambda: multi.stop(selected), after=self.finish_model_action)
        elif state.get('state') in ('external','port_conflict'):
            QMessageBox.information(self, T('Порт занят'), T(f"На порту {state.get('port')} работает другая модель или сервер. Откроется редактор — укажи свободный порт."))
            self.open_selected_in_editor()
        elif state.get('state') in ('unstarted', 'stopped', 'error') and not multi.launch_reserved(state):
            profile = self.selected_model_profile() or {}
            # Only the native launch path implements cooperative cancellation.
            try:
                native = (profile.get("strata_launch") is not None
                          and backend_manager.resolve(profile=profile).get("kind") == "strata-cli")
            except Exception:
                native = False
            event = threading.Event() if native else None
            self.model_launch_cancel = event
            self.model_launch_alias = selected if event is not None else None
            self.model_action_busy = True
            self.refresh_model_action_button()
            self.async_call(T('Загрузка ') + selected, lambda: multi.launch(selected, cancel_event=event),
                            after=self.finish_model_action)

    def finish_model_action(self, ok, text):
        self.model_action_busy = False
        self.model_launch_cancel = None
        self.model_launch_alias = None
        self.refresh_status()

    def reset_log_view(self):
        self.selected_log_alias = self.selected_alias() or ''
        self._log_generation += 1
        self._log_cursor = None
        self.live_logs.clear()
        self.live_logs.setToolTip('')
        self.update_live_log()

    def clone_selected_model(self):
        alias = self.selected_alias()
        if not alias:
            return
        self.select_tree_alias(self.settings_tree, alias)
        self.clone_model()

    def delete_selected_model(self):
        alias = self.selected_alias()
        if not alias:
            return
        self.select_tree_alias(self.settings_tree, alias)
        self.delete_model()

    def build_services(self):
        w = QScrollArea()
        w.setWidgetResizable(True)
        content = QWidget()
        content.setMinimumHeight(640 if not self._sidebar_preview else 0)
        l = QVBoxLayout(content)
        w.setWidget(content)
        if self._sidebar_preview:
            heading = QLabel(T('Управление сервисами'))
            heading.setObjectName('Header')
            l.addWidget(heading)
            runtime_box = QGroupBox(T('Активные экземпляры моделей'))
            runtime_layout = QVBoxLayout(runtime_box)
            self.service_runtime_summary = QLabel(T('Ожидается проверка'))
            self.service_runtime_summary.setWordWrap(True)
            runtime_layout.addWidget(self.service_runtime_summary)
            l.addWidget(runtime_box)
        else:
            runtime_layout = l
        label = QLabel(T('Все llama.cpp запускаются независимо по портам/GPU. Остановка одного не затрагивает другие серверы.'))
        label.setWordWrap(True); runtime_layout.addWidget(label)
        self.instances_table = QTableWidget(0, 6)
        self.instances_table.setHorizontalHeaderLabels([T('Модель'), 'GPU', T('Порт'), T('Статус'), 'PID', T('Время работы')])
        self.instances_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.instances_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.instances_table.setMinimumHeight(190)
        self.instances_table.setMaximumHeight(270)
        self.instances_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.instances_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.instances_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self.no_instances = QLabel(T('Нет активных экземпляров моделей' if self._sidebar_preview else 'Нет активных экземпляров llama.cpp'))
        self.no_instances.setObjectName('Subheader')
        if self._sidebar_preview:
            self.no_instances.hide()
        runtime_layout.addWidget(self.no_instances)
        runtime_layout.addWidget(self.instances_table)
        row = QHBoxLayout()
        row.addWidget(btn(T('📄 Лог выбранного'), self.open_selected_instance_log))
        self.instance_stop_button = btn(T('⏹ Остановить выбранный экземпляр'), self.stop_selected_instance, danger=True)
        row.addWidget(self.instance_stop_button)
        row.addWidget(btn(T('⏹ Остановить все llama.cpp'), self.stop_all_llama, danger=True))
        runtime_layout.addLayout(row)
        if self._sidebar_preview:
            self.instance_stop_button.setEnabled(False)
            self.instances_table.itemSelectionChanged.connect(self.update_service_runtime_summary)
        self.service_labels = {}
        self.service_buttons = {}
        self.service_open_buttons = {}
        self.service_busy = set()
        self.custom_busy = set()
        self.builtin_services = [
            ('webui', 'Open WebUI · :3000', core.webui_start, core.webui_stop, self.open_webui),
            ('office', 'Agent Office', core.office_start, lambda: core.stop('office'), self.open_office),
            ('dreamteam', 'DreamTeam · :8765', core.dreamteam_start, lambda: core.stop('dreamteam'), self.open_dreamteam),
            ('comfy', 'ComfyUI · :8188', core.comfy_start, lambda: core.stop('comfy'), lambda: self.open_service('comfy')),
        ]
        if self._sidebar_preview:
            services_box = QGroupBox(T('Встроенные приложения'))
            services_layout = QVBoxLayout(services_box)
            self.service_counts_label = QLabel(T('Ожидается проверка'))
            self.service_counts_label.setWordWrap(True)
            services_layout.addWidget(self.service_counts_label)
            l.addWidget(services_box)
        else:
            services_layout = l
        for sid, name, _start, _stop, open_action in self.builtin_services:
            group = QGroupBox(name)
            item = QHBoxLayout(group)
            lab = QLabel(T('Проверяется…'))
            self.service_labels[sid] = lab
            item.addWidget(lab, 1)
            toggle = btn(T('▶ Запустить'), lambda _checked=False, sid=sid: self.toggle_builtin_service(sid), primary=True)
            self.service_buttons[sid] = toggle
            toggle.setEnabled(False)
            item.addWidget(toggle)
            open_button = btn(T('Открыть'), open_action)
            self.service_open_buttons[sid] = open_button
            item.addWidget(open_button)
            item.addWidget(self.create_browser_mode_combo(sid))
            services_layout.addWidget(group)

        if self._sidebar_preview:
            diagnostics = QGroupBox(T('Диагностика и обслуживание'))
            diagnostics_layout = QVBoxLayout(diagnostics)
        else:
            diagnostics_layout = l
        diagnostics_layout.addWidget(btn(T('Диагностика Runtime Recovery'), self.open_runtime_recovery))
        diagnostics_layout.addWidget(btn(T('Проверка изоляции процессов'), self.open_runtime_isolation))
        if self._sidebar_preview:
            diagnostics_layout.addWidget(btn(T('Управление агентами и Skills'),
                            lambda: ui_routes.navigate(self, 'agents')))
            diagnostics_layout.addWidget(btn(T('Медиа и инструменты'), lambda: ui_routes.navigate(self, 'media')))
        else:
            l.addWidget(btn(T('Управление Pi Office Bridge'), self.manage_pi_bridge))
            l.addWidget(self.build_agent_tools())

        custom_box = QGroupBox(T('Пользовательские AI-сервисы'))
        custom_layout = QVBoxLayout(custom_box)
        note = QLabel(T('Добавляй свои фоновые приложения: команда запуска, рабочая папка и адрес проверки готовности. Запуск без shell; остановка только подтверждённого PID.'))
        note.setWordWrap(True)
        custom_layout.addWidget(note)
        self.custom_services_table = QTableWidget(0, 5)
        self.custom_services_table.setHorizontalHeaderLabels([T('Сервис'), T('Статус'), 'PID', T('Управление'), T('Открыть')])
        self.custom_services_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.custom_services_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.custom_services_table.setMinimumHeight(150)
        self.custom_services_table.setMaximumHeight(340)
        self.custom_services_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.custom_services_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.custom_services_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.custom_services_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.custom_services_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        custom_layout.addWidget(self.custom_services_table)
        controls = QHBoxLayout()
        controls.addWidget(slim_btn(T('＋ Добавить сервис'), self.add_custom_service, primary=True))
        controls.addWidget(slim_btn(T('✎ Изменить сервис'), self.edit_custom_service))
        controls.addWidget(slim_btn(T('－ Удалить сервис'), self.delete_custom_service, danger=True))
        controls.addStretch()
        custom_layout.addLayout(controls)
        l.addWidget(custom_box)
        if self._sidebar_preview:
            self.add_view_disclosure(l, diagnostics, 'Диагностика и обслуживание')
        l.addWidget(btn(T('⏹ Остановить ВСЕ управляемые AI-сервисы'), self.stop_all, danger=True))
        self.refresh_custom_services()
        return w

    def open_runtime_isolation(self):
        def show_report(ok, message):
            if not ok:
                return
            report = json.loads(message)
            dialog = QDialog(self)
            dialog.setWindowTitle(T('Проверка изоляции процессов'))
            dialog.resize(620, 430)
            layout = QVBoxLayout(dialog)
            note = QLabel(T('Экспериментальная проверка cgroups v2. Штатный запуск моделей и сервисов не изменён.'))
            note.setWordWrap(True)
            layout.addWidget(note)
            labels = {'cgroup_v2': 'cgroups v2', 'systemd_run': 'systemd-run',
                      'systemctl': 'systemctl', 'user_manager': T('Пользовательский менеджер systemd'),
                      'ready_for_probe': T('Готовность к проверке'),
                      'same_cgroup': T('Потомок остался в cgroup'),
                      'different_session': T('Потомок создал новую сессию'),
                      'populated': T('Cgroup содержит процессы'),
                      'launcher_exited': T('Родитель потомка завершился'),
                      'descendant_alive': T('Отделившийся потомок оставался жив'),
                      'scope_identity_verified': T('Cgroup и systemd unit совпадают')}
            for key, label in labels.items():
                if key in report:
                    layout.addWidget(QLabel(label + ': ' + (T('Да') if report[key] else T('Нет'))))
            statuses = {'not_run': T('Не запускалась'), 'passed': T('Пройдена'),
                        'failed': T('Не пройдена'), 'unavailable': T('Недоступна'),
                        'unconfirmed': T('Не подтверждена')}
            layout.addWidget(QLabel(T('Пробный запуск') + ': ' +
                                    statuses.get(report['scope_probe'], report['scope_probe'])))
            if report.get('unit'):
                layout.addWidget(QLabel(report['unit']))
            chosen = []
            def run_probe():
                chosen.append(True)
                dialog.accept()
            probe = btn(T('Проверить отдельный scope'), run_probe)
            probe.setEnabled(bool(report.get('ready_for_probe')))
            layout.addWidget(probe)
            layout.addWidget(btn(T('Закрыть'), dialog.accept))
            dialog.exec()
            if chosen and QMessageBox.question(self, T('Подтверждение'),
                    T('Запустить краткую проверку с тремя тестовыми Python-процессами? Модели и сервисы не затрагиваются.')) == QMessageBox.StandardButton.Yes:
                self.async_call(T('Проверка отдельного scope'), lambda: json.dumps(
                    runtime_isolation.smoke_probe(confirmed=True), ensure_ascii=False), after=show_report)
        self.async_call(T('Проверка изоляции процессов'), lambda: json.dumps(
            runtime_isolation.capability(), ensure_ascii=False), after=show_report)

    def open_runtime_recovery(self):
        def loaded(ok, message):
            if not ok:
                return
            rows = json.loads(message)
            dialog = QDialog(self)
            dialog.setWindowTitle(T('Диагностика Runtime Recovery'))
            dialog.resize(780, 480)
            layout = QVBoxLayout(dialog)
            note = QLabel(T('Диагностика не меняет процессы. Восстановление записи или снятие резерва требует проверки и подтверждения.'))
            note.setWordWrap(True)
            layout.addWidget(note)
            table = QTableWidget(len(rows), 7)
            table.setHorizontalHeaderLabels([T('Тип'), 'ID', T('Статус'), 'PID', T('Оставшиеся PID'), T('Состояние scope'), T('Ошибка')])
            labels = {'owned': T('Владение подтверждено'), 'stopped': T('Остановлен'),
                      'not_verified': T('Владение не подтверждено'),
                      'launch_unconfirmed': T('Неподтверждённый запуск'),
                      'unconfirmed': T('Состояние runtime неизвестно'),
                      'record_error': T('Ошибка runtime-записи'),
                      'session_remaining': T('Остались процессы сессии'),
                      'scope_pending': T('Резерв scope сохранён'),
                      'scope_recorded': T('Scope записан')}
            phase_labels = {'prepared': T('До отправки запуска'), 'dispatching': T('Запуск отправляется'),
                            'checkpointed': T('Checkpoint сохранён'), 'recorded': T('Runtime записан'),
                            'unknown': T('Не подтверждена')}
            scope_labels = {'populated': T('Cgroup содержит процессы'),
                            'empty': T('Cgroup пуста'),
                            'previous_boot': T('Предыдущая загрузка ОС'),
                            'unconfirmed': T('Не подтверждена')}
            stop_labels = {'dispatching': T('Остановка отправляется'),
                           'requested': T('Остановка запрошена'),
                           'unconfirmed': T('Остановка не подтверждена')}
            kinds = {'model': T('Модель'), 'service': T('Сервис'), 'custom': T('Пользовательский сервис')}
            for index, row in enumerate(rows):
                values = [kinds.get(row['kind'], row['kind']), row['id'],
                          labels.get(row['state'], row['state']), row.get('pid', ''),
                          ', '.join(map(str, row.get('remaining_pids', []))),
                          ' / '.join(filter(None, (phase_labels.get(row.get('scope_phase'), ''),
                                                    scope_labels.get(row.get('scope_state'), ''),
                                                    stop_labels.get(row.get('scope_stop'), '')))),
                          row.get('error', '')]
                for column, value in enumerate(values):
                    table.setItem(index, column, QTableWidgetItem(str(value)))
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
            layout.addWidget(table)
            if not rows:
                layout.addWidget(QLabel(T('Сохранённых runtime-записей нет.')))
            selected = []
            def recoverable(index):
                return index >= 0 and (rows[index]['state'] == 'launch_unconfirmed'
                                       or rows[index].get('can_cancel_prepared') is True
                                       or rows[index].get('can_record_scope') is True
                                       or rows[index]['state'] == 'scope_recorded'
                                       or (rows[index]['state'] == 'scope_pending'
                                           and rows[index].get('scope_phase') == 'checkpointed'))
            def choose():
                index = table.currentRow()
                if not recoverable(index):
                    return
                selected.append(rows[index])
                dialog.accept()
            action = btn(T('Проверить возможность восстановления'), choose)
            action.setEnabled(False)
            table.itemSelectionChanged.connect(lambda: action.setEnabled(
                recoverable(table.currentRow())))
            layout.addWidget(action)
            if any(row['state'] in ('scope_pending', 'scope_recorded') for row in rows):
                scope_note = QLabel(T('Записанный scope можно остановить после проверки; резерв снимается отдельно после подтверждения завершения.'))
                scope_note.setWordWrap(True)
                layout.addWidget(scope_note)
            layout.addWidget(btn(T('Закрыть'), dialog.accept))
            dialog.exec()
            if selected:
                row = selected[0]
                self.plan_runtime_recovery(row['kind'], row['id'])
        self.async_call(T('Диагностика Runtime Recovery'),
                        lambda: json.dumps(runtime_recovery.inventory(), ensure_ascii=False), after=loaded)

    def plan_runtime_recovery(self, kind, ident):
        def planned(ok, message):
            if not ok:
                return
            plan = json.loads(message)
            labels = {'restore_record': T('Восстановить подтверждённую runtime-запись'),
                      'release_reservation': T('Снять резерв завершённого запуска'),
                      'cancel_prepared_scope': T('Отменить неотправленный запуск scope'),
                      'record_scope': T('Сохранить подтверждённую запись scope'),
                      'release_finished_scope': T('Снять резерв завершённого scope'),
                      'stop_scope': T('Остановить дерево процессов scope')}
            detail = labels[plan['action']] + '\n' + ident
            if 'pid' in plan:
                detail += ' / PID ' + str(plan['pid'])
            if plan['action'] == 'stop_scope':
                detail += '\n\n' + T('Будет отправлен запрос остановки всех процессов проверенного scope без принудительного SIGKILL. Резерв останется до подтверждения завершения. Продолжить?')
            else:
                detail += '\n\n' + T('Процессы не запускаются и не останавливаются. Применить проверенный план?')
            if QMessageBox.question(self, T('Диагностика Runtime Recovery'), detail) != QMessageBox.StandardButton.Yes:
                return
            def applied(success, _message):
                if success:
                    self.open_runtime_recovery()
            self.async_call(T('Восстановление runtime'), lambda: json.dumps(
                runtime_recovery.resolve(kind, ident, plan['revision'], plan['action'], confirmed=True),
                ensure_ascii=False), after=applied)
        self.async_call(T('Проверить возможность восстановления'), lambda: json.dumps(
            runtime_recovery.resolution_plan(kind, ident), ensure_ascii=False), after=planned)

    def manage_pi_bridge(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('Pi Office Bridge')
        dialog.resize(660, 360)
        layout = QVBoxLayout(dialog)
        note = QLabel(T('Глобальная ссылка Pi Office Bridge. Установка и удаление не меняют настройки Pi. Перезапусти Pi после изменения.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        status = QPlainTextEdit()
        status.setReadOnly(True)
        layout.addWidget(status)
        def refresh():
            try:
                target = pi_bridge_manager.extension_target()
                source = pi_bridge_manager.bridge_file()
                owned = pi_bridge_manager.is_bridge_installed()
                state = (T('Установлен') if owned else
                         T('Чужое расширение: не изменяется') if target.exists() or target.is_symlink()
                         else T('Не установлен'))
                status.setPlainText(state + '\n' + str(source) + '\n' + str(target))
            except (OSError, ValueError, RuntimeError) as exc:
                status.setPlainText(str(exc))
        def change(install):
            question = (T('Установить глобальную ссылку Pi Office Bridge?') if install else
                        T('Удалить только собственную ссылку Pi Office Bridge?'))
            if QMessageBox.question(dialog, 'Pi Office Bridge', question) != QMessageBox.StandardButton.Yes:
                return
            try:
                if install:
                    pi_bridge_manager.install_global()
                else:
                    pi_bridge_manager.uninstall_global()
                refresh()
            except (OSError, ValueError, RuntimeError) as exc:
                QMessageBox.warning(dialog, 'Pi Office Bridge', str(exc))
                refresh()
        row = QHBoxLayout()
        row.addWidget(slim_btn(T('Обновить'), refresh))
        row.addWidget(slim_btn(T('Установить'), lambda: change(True)))
        row.addWidget(slim_btn(T('Удалить'), lambda: change(False)))
        row.addWidget(slim_btn(T('Закрыть'), dialog.accept))
        layout.addLayout(row)
        refresh()
        dialog.exec()

    def build_agents(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)
        heading = QLabel(T('Агенты'))
        heading.setObjectName('Header')
        layout.addWidget(heading)
        note = QLabel(T('Настройте команду, навыки, ресурсы и внешние интеграции.'))
        note.setWordWrap(True)
        note.setObjectName('Subheader')
        layout.addWidget(note)
        layout.addWidget(self.build_team_overview())
        grid = QGridLayout()
        grid.setSpacing(12)
        for index, (title, entries) in enumerate(ui_agent_view.GROUPS):
            group = QGroupBox(T(title))
            body = QVBoxLayout(group)
            if any(handler == 'open_agent_catalog' for _, handler in entries):
                description = QLabel(T('Создание и редактирование агентов — в каталоге. Состав команды — в конструкторе.'))
                description.setWordWrap(True)
                description.setObjectName('Subheader')
                body.addWidget(description)
            for caption, handler in entries:
                action = btn(T(caption), getattr(self, handler),
                             primary=handler == 'open_team_builder')
                action.setMinimumHeight(36)
                body.addWidget(action)
            body.addStretch()
            grid.addWidget(group, index // 2, index % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)
        self.add_view_disclosure(layout, self.build_agent_tools(), 'Инструменты агентов')
        layout.addStretch()
        scroll.setWidget(page)
        return scroll

    def build_team_overview(self):
        group = QGroupBox(T('Состав сохранённой команды'))
        layout = QVBoxLayout(group)
        self.team_overview_data = None
        self.team_overview_job = None
        self.team_overview_discard = False
        row = QHBoxLayout()
        self.team_overview_combo = QComboBox()
        self.team_overview_combo.setAccessibleName(T('Сохранённая команда'))
        self.team_overview_combo.setEnabled(False)
        self.team_overview_combo.currentIndexChanged.connect(self.render_team_overview)
        row.addWidget(self.team_overview_combo, 1)
        self.team_overview_refresh = btn(T('Загрузить состав'), self.refresh_team_overview)
        row.addWidget(self.team_overview_refresh)
        layout.addLayout(row)
        self.team_overview_status = QLabel(T('Загрузите сохранённые команды из локального DreamTeam.'))
        self.team_overview_status.setTextFormat(Qt.TextFormat.PlainText)
        self.team_overview_status.setWordWrap(True)
        layout.addWidget(self.team_overview_status)
        self.team_overview_table = QTableWidget(0, 5)
        self.team_overview_table.setHorizontalHeaderLabels([
            '#', T('Агент'), T('Назначенная модель'), 'Skills', T('Состояние конфигурации')])
        self.team_overview_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.team_overview_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.team_overview_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.team_overview_table.setSortingEnabled(False)
        header = self.team_overview_table.horizontalHeader()
        for column in (0, 3, 4):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        for column in (1, 2):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        self.team_overview_table.setMinimumHeight(220)
        self.team_overview_table.setMaximumHeight(380)
        layout.addWidget(self.team_overview_table)
        self.team_overview_skills = QPlainTextEdit()
        self.team_overview_skills.setReadOnly(True)
        self.team_overview_skills.setPlaceholderText(T('Выберите агента, чтобы увидеть его Skills.'))
        self.team_overview_skills.setMaximumHeight(100)
        layout.addWidget(self.team_overview_skills)
        self.team_overview_table.itemSelectionChanged.connect(self.render_team_overview_skills)
        return group

    def refresh_team_overview(self):
        if self.team_overview_job is not None:
            return
        previous = self.team_overview_combo.currentText()
        self.team_overview_discard = False
        self.team_overview_data = None
        self.team_overview_combo.clear()
        self.team_overview_combo.setEnabled(False)
        self.team_overview_table.setRowCount(0)
        self.team_overview_skills.clear()
        self.team_overview_status.setText(T('Чтение сохранённой конфигурации…'))
        self.team_overview_refresh.setEnabled(False)
        language = get_language()
        job = Worker(lambda: json.dumps(ui_team_view.collect(language), ensure_ascii=False), self)
        self.team_overview_job = job
        self.jobs.append(job)

        def loaded(text):
            if self.team_overview_discard:
                return
            try:
                self.team_overview_data = json.loads(text)
                teams = self.team_overview_data['teams']
                self.team_overview_combo.blockSignals(True)
                try:
                    for index, team in enumerate(teams):
                        self.team_overview_combo.addItem(team['name'], index)
                    found = self.team_overview_combo.findText(previous)
                    self.team_overview_combo.setCurrentIndex(max(0, found) if teams else -1)
                finally:
                    self.team_overview_combo.blockSignals(False)
                self.team_overview_combo.setEnabled(bool(teams))
                self.team_overview_status.setText(
                    T('Снимок конфигурации: ') + time.strftime('%H:%M:%S') if teams
                    else T('Сохранённых команд нет. Создайте команду в конструкторе.'))
                self.render_team_overview()
            except (ValueError, KeyError, TypeError) as exc:
                failed(str(exc))

        def failed(message):
            if self.team_overview_discard:
                return
            self.team_overview_data = None
            self.team_overview_combo.clear()
            self.team_overview_combo.setEnabled(False)
            self.team_overview_table.setRowCount(0)
            self.team_overview_skills.clear()
            self.team_overview_status.setText(T('Не удалось прочитать команды. Проверьте локальный DreamTeam.'))
            self.team_overview_status.setToolTip(message[:500])

        def finished():
            if job in self.jobs:
                self.jobs.remove(job)
            self.team_overview_job = None
            self.team_overview_refresh.setEnabled(True)
            self.team_overview_refresh.setText(T('Обновить состав'))
            job.deleteLater()

        self.team_overview_status.setToolTip('')
        job.done.connect(loaded)
        job.failed.connect(failed)
        job.finished.connect(finished)
        job.start()

    def selected_team_overview(self):
        index = self.team_overview_combo.currentData()
        teams = (self.team_overview_data or {}).get('teams', [])
        return teams[index] if type(index) is int and 0 <= index < len(teams) else None

    def render_team_overview(self, *_):
        if not hasattr(self, 'team_overview_table'):
            return
        team = self.selected_team_overview()
        members = team['members'] if team else []
        labels = {'configured': T('В каталоге'), 'missing': T('Роль отсутствует'),
                  'hidden': T('Роль скрыта')}
        self.team_overview_table.setRowCount(len(members))
        for index, member in enumerate(members):
            model = (member['model'] or T('По умолчанию')) if member['resolved'] else '—'
            missing = member['missing_skills']
            skills = ('—' if not member['resolved'] else
                      str(len(member['skills'])) + (' · ' + T('Не проверено') if missing is None
                      else (' · ' + T('Недоступно: ') + str(len(missing)) if missing else '')))
            for column, value in enumerate((str(index + 1), member['name'], model,
                                           skills, labels[member['status']])):
                item = QTableWidgetItem(str(value))
                item.setToolTip(str(value))
                self.team_overview_table.setItem(index, column, item)
        if members:
            self.team_overview_table.selectRow(0)
        self.render_team_overview_skills()

    def render_team_overview_skills(self):
        team = self.selected_team_overview()
        index = self.team_overview_table.currentRow()
        if not team or not 0 <= index < len(team['members']):
            self.team_overview_skills.clear()
            return
        member = team['members'][index]
        missing = member['missing_skills']
        if not member['resolved']:
            self.team_overview_skills.setPlainText(T('Роль недоступна в каталоге.'))
            return
        lines = [member['name']]
        if missing is None:
            lines.append(T('Библиотека Skills не проверена.'))
        lines.extend(name + (' · ' + T('Недоступен') if missing is not None and name in missing else '')
                     for name in member['skills'])
        if not member['skills']:
            lines.append(T('Skills не назначены.'))
        self.team_overview_skills.setPlainText('\n'.join(lines))

    def invalidate_team_overview(self):
        if not hasattr(self, 'team_overview_combo'):
            return
        if self.team_overview_job is not None:
            self.team_overview_discard = True
        if self.team_overview_data is not None or self.team_overview_discard:
            self.team_overview_data = None
            self.team_overview_combo.clear()
            self.team_overview_combo.setEnabled(False)
            self.team_overview_table.setRowCount(0)
            self.team_overview_skills.clear()
            self.team_overview_status.setText(T('Конфигурация могла измениться. Обновите состав.'))

    def build_agent_tools(self):
        group = QGroupBox(T('Инструменты агентов'))
        layout = QVBoxLayout(group)
        if self._sidebar_preview:
            self.agent_tools_summary = QLabel(T('Ожидается проверка'))
            self.agent_tools_summary.setWordWrap(True)
            self.agent_tools_summary.setObjectName('Subheader')
            layout.addWidget(self.agent_tools_summary)
        self.agent_tool_status = {}
        self.agent_tool_install_buttons = {}
        self.agent_tool_version_buttons = {}
        for sid, name in agent_tools.TOOLS.items():
            row = QHBoxLayout()
            row.addWidget(QLabel(name))
            status = QLabel('')
            self.agent_tool_status[sid] = status
            row.addWidget(status, 1)
            install_button = slim_btn(T('Установить'), lambda _checked=False, s=sid: self.install_agent_tool(s))
            self.agent_tool_install_buttons[sid] = install_button
            row.addWidget(install_button)
            version_button = slim_btn(T('Проверить версию'), lambda _checked=False, s=sid: self.run_agent_tool(s, 'version'))
            self.agent_tool_version_buttons[sid] = version_button
            row.addWidget(version_button)
            layout.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(btn(T('Сканировать папку навыка'), lambda: self.scan_agent_skill(False)))
        row.addWidget(btn(T('Сканировать файл навыка'), lambda: self.scan_agent_skill(True)))
        layout.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(btn(T('OCR: проверить LLM'), lambda: self.run_ocr(False)))
        row.addWidget(btn(T('OCR: ревью Git diff'), lambda: self.run_ocr(True)))
        layout.addLayout(row)
        if not self._sidebar_preview:
            layout.addWidget(btn(T('Конструктор команд'), self.open_team_builder, primary=True))
            layout.addWidget(btn(T('Каталог агентов'), self.open_agent_catalog, primary=True))
            layout.addWidget(btn(T('Agent Dashboard'), self.open_agent_dashboard))
            layout.addWidget(btn('VRAM/RAM Scheduler', self.open_resource_scheduler))
            layout.addWidget(btn(T('Переключение моделей'), self.open_model_switch))
            layout.addWidget(btn(T('Career Dashboard'), self.open_career_dashboard))
            layout.addWidget(btn(T('Однопоточный режим DreamTeam'), self.sequential_agents))
            layout.addWidget(btn(T('Лимит Skills команды'), self.skill_capacity))
            layout.addWidget(btn(T('Автосбор карьерного опыта'), self.configure_career_sources))
            layout.addWidget(btn(T('Управление библиотекой Skills'), self.open_skill_manager, primary=True))
        layout.addWidget(btn(T('Обновить состояние инструментов'),
                             lambda: self.refresh_agent_tools(invalidate=True)))
        self.refresh_agent_tools()
        return group

    def open_team_builder(self):
        TeamBuilderDialog(self).exec()
        self.invalidate_team_overview()

    def open_agent_catalog(self):
        AgentCatalogDialog(self).exec()
        self.invalidate_team_overview()

    def open_agent_dashboard(self):
        AgentDashboardDialog(self).exec()

    def open_resource_scheduler(self):
        ResourceSchedulerDialog(self).exec()
        self.refresh_agent_tools(invalidate=True)

    def open_model_switch(self):
        ModelSwitchDialog(self).exec()
        self.refresh_agent_tools(invalidate=True)

    def open_career_dashboard(self):
        CareerDashboardDialog(self).exec()

    def skill_capacity(self):
        def done(ok, text):
            if not ok:
                return
            try:
                plan = json.loads(text)
                message = T('Текущий лимит: ') + str(plan["current"]) + "\n" + T('Нужно для состава: ') + str(plan["required"])
            except Exception as exc:
                QMessageBox.warning(self, 'Skills', str(exc))
                return
            message += "\n" + T('Рекомендуемый лимит: ') + str(plan["target"])
            if plan["target"] == plan["current"]:
                QMessageBox.information(self, 'Skills', message)
                return
            if QMessageBox.question(self, 'Skills', message + "\n" + T('Увеличить лимит Skills с сохранением остальных настроек?')) == QMessageBox.StandardButton.Yes:
                self.async_call('Skills', lambda: json.dumps(skill_manager.ensure_skill_capacity(plan), ensure_ascii=False))
        self.async_call('Skills', lambda: json.dumps(skill_manager.skill_capacity_status(), ensure_ascii=False), after=done)

    def sequential_agents(self):
        def loaded(value):
            message = T('Текущий лимит LLM-запросов: ') + str(value)
            if value == 1:
                QMessageBox.information(self, 'DreamTeam', message + "\n" + T('Однопоточный режим уже установлен.'))
                return
            if QMessageBox.question(self, 'DreamTeam', message + "\n" +
                    T('Установить глобальный лимит 1? Настройки отдельной сессии могут отличаться.')) == QMessageBox.StandardButton.Yes:
                self.async_call('DreamTeam', lambda: json.dumps(skill_manager.set_sequential_execution(value),
                                ensure_ascii=False))
        def done(ok, text):
            if ok:
                try:
                    loaded(int(text))
                except Exception as exc:
                    QMessageBox.warning(self, 'DreamTeam', str(exc))
        self.async_call('DreamTeam', lambda: str(skill_manager.execution_settings()), after=done)

    def configure_career_sources(self):
        if self.career_job is not None:
            QMessageBox.information(self, 'HR', T('Дождись завершения текущего сбора карточек.'))
            return
        self.career_timer.stop()
        try:
            dialog = QDialog(self)
            dialog.setWindowTitle(T('Автосбор карьерного опыта'))
            dialog.resize(780, 580)
            layout = QVBoxLayout(dialog)
            note = QLabel(T('Только разрешенные папки .scratch/ai-model-lab-career. Сбор раз в минуту в очередь приёмки; память HR не меняется.'))
            note.setWordWrap(True)
            layout.addWidget(note)
            table = QListWidget()
            layout.addWidget(table)
            preview = QPlainTextEdit()
            preview.setReadOnly(True)
            layout.addWidget(preview)
            def refresh():
                table.clear()
                for row in skill_manager.career_sources():
                    item = QListWidgetItem(row["path"])
                    item.setData(Qt.ItemDataRole.UserRole, row["id"])
                    table.addItem(item)
                preview.setPlainText(json.dumps(self.career_report or {}, ensure_ascii=False, indent=2))
            def add():
                path = QFileDialog.getExistingDirectory(dialog, T('Добавить папку карьерного аудита'), str(Path.home()))
                if not path:
                    return
                if QMessageBox.question(dialog, 'HR', T('Разрешить постоянный локальный сбор JSON в очередь приёмки? Не помещай туда секреты и код. Никаких сетевых запросов.') + "\n\n" + path) != QMessageBox.StandardButton.Yes:
                    return
                try:
                    skill_manager.add_career_source(path)
                    refresh()
                except Exception as exc:
                    QMessageBox.warning(dialog, 'HR', str(exc))
            def remove():
                item = table.currentItem()
                if item and QMessageBox.question(dialog, 'HR', T('Отключить источник? Уже собранный опыт сохранится.')) == QMessageBox.StandardButton.Yes:
                    try:
                        skill_manager.remove_career_source(item.data(Qt.ItemDataRole.UserRole))
                        refresh()
                    except Exception as exc:
                        QMessageBox.warning(dialog, 'HR', str(exc))
            row = QHBoxLayout()
            row.addWidget(slim_btn(T('Добавить папку карьерного аудита'), add))
            row.addWidget(slim_btn(T('Отключить источник'), remove))
            row.addWidget(slim_btn(T('Собрать сейчас'), dialog.accept))
            row.addWidget(slim_btn(T('Закрыть'), dialog.reject))
            layout.addLayout(row)
            refresh()
            collect_now = dialog.exec() == QDialog.DialogCode.Accepted
        except Exception as exc:
            QMessageBox.warning(self, 'HR', str(exc))
            collect_now = False
        finally:
            self.career_timer.start()
        if collect_now:
            self.poll_career_sources()

    def poll_career_sources(self):
        if self.career_job is not None or self.exit_requested or (
                self.shutdown_job is not None and self.shutdown_job.isRunning()):
            return
        try:
            if not skill_manager.career_sources():
                return
        except Exception as exc:
            self.career_report = {"errors": [str(exc)]}
            return
        job = Worker(lambda: json.dumps(skill_manager.collect_career_sources(), ensure_ascii=False), self)
        self.career_job = job
        self.jobs.append(job)
        def done(text):
            self.career_report = json.loads(text)
            if self.career_report["new"]:
                self.set_message(T('Ожидают карьерной приёмки: ') + str(self.career_report["new"]))
        def failed(message):
            self.career_report = {"errors": [message]}
        def finished():
            if job in self.jobs:
                self.jobs.remove(job)
            self.career_job = None
            job.deleteLater()
        job.done.connect(done)
        job.failed.connect(failed)
        job.finished.connect(finished)
        job.start()

    def open_skill_manager(self):
        SkillManagerDialog(self).exec()
        self.invalidate_team_overview()

    def refresh_agent_tools(self, *, invalidate=False):
        if invalidate:
            self._agent_tool_poller.invalidate()
            self._agent_tool_states = {}
            self._agent_tool_error = None
        if not self.agent_tool_busy:
            self._agent_tool_poller.request()
        self.render_agent_tools()

    def apply_agent_tool_snapshot(self):
        result = self._agent_tool_poller.take()
        if result is None or self.agent_tool_busy:
            return
        self._agent_tool_error = result["error"]
        self._agent_tool_states = result["data"] if not result["error"] else {}
        self.render_agent_tools()

    def render_agent_tools(self):
        states = self._agent_tool_states
        busy = self.agent_tool_busy
        signature = (tuple(sorted(states.items())), busy, self._agent_tool_error)
        if signature == self._agent_tool_signature:
            return
        self._agent_tool_signature = signature
        if hasattr(self, 'agent_tools_summary'):
            installed, missing, unknown = ui_agent_view.tool_counts(
                agent_tools.TOOLS, states, unavailable=bool(busy or self._agent_tool_error))
            self.agent_tools_summary.setText(
                T('Установлено: {installed} · Не установлено: {missing} · Не проверено: {unknown}').format(
                    installed=installed, missing=missing, unknown=unknown))
        for sid, label in getattr(self, 'agent_tool_status', {}).items():
            installed = states.get(sid)
            if installed is None:
                status = T('Мониторинг: ошибка обновления') if self._agent_tool_error else T('Ожидается проверка')
            else:
                status = T('Установлен') if installed else T('Не установлен')
            label.setText(status)
            label.setToolTip(self._agent_tool_error or '')
            self.agent_tool_install_buttons[sid].setVisible(installed is not True)
            self.agent_tool_install_buttons[sid].setEnabled(installed is False and not busy)
            self.agent_tool_version_buttons[sid].setVisible(installed is True)
            self.agent_tool_version_buttons[sid].setEnabled(installed is True and not busy)

    def install_agent_tool(self, sid):
        if self.agent_tool_busy or self._agent_tool_states.get(sid) is not False:
            return
        # agent_tools.install re-checks the executable inside the Worker.
        if QMessageBox.question(self, agent_tools.TOOLS[sid], T('Скачать и установить инструмент в домашний каталог? Требуется интернет.')) != QMessageBox.StandardButton.Yes:
            return
        self.run_agent_tool(sid, 'install')

    def run_agent_tool(self, sid, action):
        if getattr(self, 'agent_tool_busy', False):
            return
        fn = agent_tools.install if action == 'install' else agent_tools.version
        self.agent_tool_job(agent_tools.TOOLS[sid], lambda: fn(sid))

    def agent_tool_job(self, title, fn):
        if getattr(self, 'agent_tool_busy', False):
            return
        self.agent_tool_busy = True
        self._agent_tool_poller.invalidate()
        self.render_agent_tools()
        def finished(ok, msg):
            self.agent_tool_busy = False
            self.refresh_agent_tools(invalidate=True)
            if ok:
                QMessageBox.information(self, title, msg)
        self.async_call(title, fn, after=finished)

    def scan_agent_skill(self, file_mode):
        if file_mode:
            target, _ = QFileDialog.getOpenFileName(self, 'NVIDIA SkillSpector', str(Path.home()))
        else:
            target = QFileDialog.getExistingDirectory(self, 'NVIDIA SkillSpector', str(Path.home()))
        if not target:
            return
        if QMessageBox.question(self, 'NVIDIA SkillSpector', T('Статическая проверка без LLM. Возможны сетевые запросы к OSV.dev. Продолжить?') + '\n' + target) != QMessageBox.StandardButton.Yes:
            return
        self.agent_tool_job('NVIDIA SkillSpector', lambda: agent_tools.scan(target))

    def run_ocr(self, review):
        aliases = list(multi.active_instances())
        if not aliases:
            QMessageBox.warning(self, 'Open Code Review', T('Сначала запусти локальную модель.'))
            return
        alias, ok = QInputDialog.getItem(self, 'Open Code Review', T('Локальная модель'), aliases, 0, False)
        if not ok:
            return
        directory = None
        if review:
            directory = QFileDialog.getExistingDirectory(self, 'Open Code Review', str(Path.home()))
            if not directory:
                return
            if QMessageBox.question(self, 'Open Code Review', T('Передать Git diff выбранной локальной модели? CLI не является песочницей ОС.') + '\n' + directory) != QMessageBox.StandardButton.Yes:
                return
        self.agent_tool_job('Open Code Review', lambda: agent_tools.review(alias, directory))

    @staticmethod
    def builtin_state(sid, snapshot=None):
        snapshot = snapshot if snapshot is not None else core.get_status()
        if sid == 'webui':
            # A listening :3000 is not proof that AI Lab owns it.
            if core.verified('webui'):
                return 'running'
            try:
                service = core.settings().get('webui_service', 'open-webui.service')
                result = subprocess.run(['systemctl', '--user', 'is-active', service],
                                        text=True, capture_output=True, timeout=1.3)
                if result.returncode == 0 and result.stdout.strip() == 'active':
                    return 'running'
            except (OSError, subprocess.TimeoutExpired):
                pass
            return 'external' if snapshot.get('webui') else 'stopped'
        if sid == 'office':
            if core.verified('office'):
                return 'running'
            legacy = core.HOME / '.local/state/agent-office.pid'
            try:
                pid = int(legacy.read_text().strip())
                if pid > 1 and 'run.py' in core.cmdline(pid) and Path(f'/proc/{pid}/cwd').resolve() == core.office_path().resolve():
                    return 'external'
            except (OSError, ValueError):
                pass
            return 'stopped'
        if sid == 'dreamteam':
            if core.verified('dreamteam'):
                return 'running'
            return 'external' if core.port_open(8765) else 'stopped'
        if sid == 'comfy':
            if core.verified('comfy'):
                return 'running'
            return 'external' if snapshot.get('comfy') else 'stopped'
        return 'stopped'

    def service_snapshot_stale(self, section):
        return self._service_monitor_slow or section in self._service_monitor_errors

    def update_builtin_services(self, snapshot):
        if hasattr(self, 'service_counts_label'):
            counts = ui_service_view.service_counts(self.service_labels, snapshot, self.service_busy,
                                                   self.service_snapshot_stale('builtins'))
            summary = T('Работают: {running} · Остановлены: {stopped} · Внешние: {external} · Операция: {busy} · Неизвестно: {unknown}').format(**counts)
            if self.service_counts_label.text() != summary:
                self.service_counts_label.setText(summary)
        if hasattr(self, 'media_comfy_status'):
            state = ui_service_view.service_display_state('comfy', snapshot, self.service_busy,
                                                          self.service_snapshot_stale('builtins'))
            text = {'running': T('Работает'), 'stopped': T('Остановлен'),
                    'external': T('Внешний процесс'), 'busy': T('⏳ Выполняется…'),
                    'unknown': T('Ожидается проверка')}[state]
            if self.media_comfy_status.text() != text:
                self.media_comfy_status.setText(text)
            self.media_comfy_open.setEnabled(state != 'busy')
        for sid, lab in self.service_labels.items():
            button = self.service_buttons[sid]
            if sid in self.service_busy:
                label, caption, color, enabled = T('⏳ Выполняется…'), T('⏳ Выполняется…'), '#ffc578', False
            else:
                state = snapshot.get(sid)
                if state not in ('running', 'stopped', 'external') or self.service_snapshot_stale('builtins'):
                    label, caption, color, enabled = T('Ожидается проверка'), T('Ожидается проверка'), '#91a4bc', False
                elif state == 'running':
                    label, caption, color, enabled = T('● Работает'), T('■ Остановить'), '#63d6ac', True
                elif state == 'external':
                    label, caption, color, enabled = T('● Внешний процесс'), T('Запущено извне'), '#ffc578', False
                else:
                    label, caption, color, enabled = T('○ Остановлен'), T('▶ Запустить'), '#a1b4cf', True
            lab.setText(label)
            lab.setStyleSheet('color:' + theme_color(color) + ';')
            button.setText(caption)
            button.setEnabled(enabled)
            if hasattr(self, 'service_open_buttons'):
                self.service_open_buttons[sid].setEnabled(sid not in self.service_busy)
            button.setStyleSheet(theme_css('background:#63333b;border:1px solid #ae5364;' if 'Остановить' in caption or 'Stop' in caption else ''))

    def toggle_builtin_service(self, sid):
        if sid in self.service_busy:
            return
        entry = next((v for v in self.builtin_services if v[0] == sid), None)
        if not entry:
            return
        _, name, start, stop, _ = entry
        displayed = self._monitor_snapshot.get('builtins', {}).get(sid)
        if self.service_snapshot_stale('builtins') or displayed not in ('running', 'stopped'):
            self.refresh_status()
            return
        if displayed == 'running' and QMessageBox.question(self, T('Подтверждение'), T(f'Остановить {name}?')) != QMessageBox.StandardButton.Yes:
            return
        self.service_busy.add(sid)
        self.update_builtin_services(self._monitor_snapshot.get('builtins', {}))
        changed = T('Состояние сервиса изменилось; повтори действие.')
        self.async_call(T(('Остановка ' if displayed == 'running' else 'Запуск ')) + name,
                        lambda: ui_monitor.checked_service_action(
                            displayed, lambda: self.builtin_state(sid), start, stop,
                            changed_message=changed),
                        after=lambda ok, msg: self.builtin_done(sid))

    def builtin_done(self, sid):
        self.service_busy.discard(sid)
        self._monitor_snapshot.get('builtins', {}).pop(sid, None)
        self.invalidate_service_snapshot('builtins')
        self.refresh_status()

    def selected_custom_service(self):
        row = self.custom_services_table.currentRow()
        it = self.custom_services_table.item(row, 0) if row >= 0 else None
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def refresh_custom_services(self):
        if not hasattr(self, 'custom_services_table'):
            return
        selected = self.selected_custom_service()
        profiles = self._monitor_snapshot.get("custom_profiles", [])
        statuses = self._monitor_snapshot.get("custom", {})
        stale = self.service_snapshot_stale('custom')
        signature = (tuple((p['id'], p['name'], p.get('open_url'),
                            ui_monitor.custom_service_identity(statuses.get(p['id'], {})))
                           for p in profiles), tuple(sorted(self.custom_busy)), stale)
        if signature == getattr(self, '_custom_table_signature', None):
            return
        self._custom_table_signature = signature
        self.custom_services_table.setRowCount(len(profiles))
        for row, p in enumerate(profiles):
            status = statuses.get(p['id'], {})
            state = status.get('state')
            label = {
                'running': T('● Работает'), 'starting': T('● Загружается'),
                'error': T('● Ошибка'), 'stopped': T('○ Остановлен'),
            }.get(state, T('Ожидается проверка'))
            if stale:
                label = T('Ожидается проверка')
            for column, value in enumerate((p['name'], label, status.get('pid') if status.get('managed') else '—')):
                item = cell(value)
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, p['id'])
                self.custom_services_table.setItem(row, column, item)
            action = btn(T('■ Остановить') if status.get('managed') else T('▶ Запустить'),
                         lambda _checked=False, sid=p['id']: self.toggle_custom_service(sid))
            action.setEnabled(not stale and ui_monitor.service_intent(status, custom=True) is not None
                              and p['id'] not in self.custom_busy)
            if p['id'] in self.custom_busy:
                action.setText(T('⏳ Выполняется…'))
            self.custom_services_table.setCellWidget(row, 3, action)
            open_btn = btn(T('Открыть'), lambda _checked=False, url=p.get('open_url', ''): self.open_url(url))
            open_btn.setEnabled(bool(p.get('open_url')))
            self.custom_services_table.setCellWidget(row, 4, open_btn)
            if p['id'] == selected:
                self.custom_services_table.selectRow(row)

    def toggle_custom_service(self, sid):
        if sid in self.custom_busy:
            return
        displayed = dict(self._monitor_snapshot.get('custom', {}).get(sid, {}))
        intent = ui_monitor.service_intent(displayed, custom=True)
        if self.service_snapshot_stale('custom') or intent is None:
            self.refresh_status()
            return
        if intent == 'stop' and QMessageBox.question(self, T('Подтверждение'), T(f'Остановить сервис {sid}?')) != QMessageBox.StandardButton.Yes:
            return
        self.custom_busy.add(sid)
        self.refresh_custom_services()
        changed = T('Состояние сервиса изменилось; повтори действие.')
        self.async_call(T(('Остановка сервиса ' if intent == 'stop' else 'Запуск сервиса ')) + sid,
                        lambda: ui_monitor.checked_service_action(
                            displayed, lambda: custom_services.inspect(sid),
                            lambda: custom_services.start(sid), lambda: custom_services.stop(sid),
                            custom=True, changed_message=changed),
                        after=lambda ok, msg: self.custom_service_done(sid))

    def custom_service_done(self, sid):
        self.custom_busy.discard(sid)
        self._monitor_snapshot.get('custom', {}).pop(sid, None)
        self.invalidate_service_snapshot('custom')
        self.refresh_status()

    def edit_service_dialog(self, original=None):
        p = original or {'id': '', 'name': '', 'command': [], 'cwd': '', 'health_url': '', 'open_url': ''}
        dialog = QDialog(self)
        dialog.setWindowTitle(T('Настройка AI-сервиса'))
        dialog.resize(660, 340)
        form = QFormLayout(dialog)
        fields = {}
        for key, title in [('id', 'ID / alias'), ('name', T('Название')), ('command', T('Команда запуска (аргументы)')),
                           ('cwd', T('Рабочий каталог')), ('health_url', T('URL проверки готовности (localhost)')),
                           ('open_url', T('URL для открытия'))]:
            val = ' '.join(__import__('shlex').quote(arg) for arg in p.get('command', [])) if key == 'command' else p.get(key, '')
            widget = QLineEdit(str(val or ''))
            if key == 'id' and original:
                widget.setReadOnly(True)
            if key == 'command':
                widget.setPlaceholderText('python3 -u main.py --port 8090')
            if key == 'health_url':
                widget.setPlaceholderText('http://127.0.0.1:8090/health')
            if key == 'open_url':
                widget.setPlaceholderText('http://127.0.0.1:8090')
            form.addRow(title, widget)
            fields[key] = widget
        explanation = QLabel(T('Команда запускается напрямую, без shell. Указывай только доверенные локальные программы. Запуск с правами пользователя.'))
        explanation.setWordWrap(True)
        form.addRow(explanation)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        form.addRow(buttons)
        buttons.rejected.connect(dialog.reject)
        def save():
            try:
                data = custom_services.validate({k: widget.text().strip() for k, widget in fields.items()})
                profiles = custom_services.list_profiles()
                if original:
                    profiles = [data if item['id'] == original['id'] else item for item in profiles]
                else:
                    profiles.append(data)
                custom_services.save_profiles(profiles)
                dialog.accept()
            except Exception as exc:
                QMessageBox.warning(dialog, T('Ошибка настройки'), str(exc))
        buttons.accepted.connect(save)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.invalidate_service_snapshot('custom')
            self.set_message(T('Профиль сервиса сохранён'))

    def add_custom_service(self):
        self.edit_service_dialog()

    def edit_custom_service(self):
        ident = self.selected_custom_service()
        if ident in self.custom_busy:
            return
        p = custom_services.profile_of(ident) if ident else None
        if p:
            self.edit_service_dialog(p)

    def delete_custom_service(self):
        ident = self.selected_custom_service()
        if not ident or ident in self.custom_busy:
            return
        if custom_services.inspect(ident)['managed']:
            QMessageBox.information(self, T('Сервис работает'), T('Сначала останови сервис, затем удаляй профиль.'))
            return
        if QMessageBox.question(self, T('Удаление'), T(f'Удалить профиль сервиса {ident}? Файлы приложения не удаляются.')) != QMessageBox.StandardButton.Yes:
            return
        profiles = [p for p in custom_services.list_profiles() if p['id'] != ident]
        custom_services.save_profiles(profiles)
        self.invalidate_service_snapshot('custom')

    def update_instances_table(self):
        table = self.instances_table
        previous = table.item(table.currentRow(), 0)
        selected_alias = previous.text() if previous else None
        rows = ui_monitor.instance_table_rows(
            self._monitor_snapshot.get("states", {}), self.cfg.get('models', []), auto=T('авто'))
        if table.rowCount() != len(rows):
            table.setRowCount(len(rows))
        if self.no_instances.isHidden() != bool(rows):
            self.no_instances.setHidden(bool(rows))
        selected_row = None
        for i, fields in enumerate(rows):
            for j, value in enumerate(fields):
                item = table.item(i, j)
                if item is None:
                    table.setItem(i, j, cell(value))
                elif item.text() != value:
                    item.setText(value)
            if fields[0] == selected_alias:
                selected_row = i
        # A removed/reordered row must not silently select a different runtime.
        if selected_alias is not None:
            if selected_row is None:
                table.clearSelection()
                table.setCurrentCell(-1, -1)
            elif table.currentRow() != selected_row:
                table.selectRow(selected_row)
        self.update_service_runtime_summary()

    def update_service_runtime_summary(self, *_):
        if not hasattr(self, 'service_runtime_summary'):
            return
        counts = ui_service_view.runtime_summary(self._monitor_snapshot.get('states'),
                                                bool(self._monitor_error or self._monitor_slow))
        if counts is None:
            text = T('Состояние экземпляров не подтверждено. Показанные строки могут быть устаревшими.')
        else:
            text = T('Активные процессы: {active} · Готовы: {ready} · Загружаются: {starting}').format(**counts)
        if self.service_runtime_summary.text() != text:
            self.service_runtime_summary.setText(text)
        self.no_instances.setVisible(counts is not None and counts['active'] == 0)
        selected = self.instances_table.currentRow() >= 0 and bool(self.instances_table.selectedItems())
        self.instance_stop_button.setEnabled(counts is not None and selected)

    def open_selected_instance_log(self):
        row = self.instances_table.currentRow()
        item = self.instances_table.item(row, 0) if row >= 0 else None
        if not item:
            return
        self.show_log_dialog(item.text())

    def stop_selected_instance(self):
        if self._sidebar_preview and (self._monitor_error or self._monitor_slow or 'states' not in self._monitor_snapshot):
            self.refresh_status()
            return
        row = self.instances_table.currentRow()
        item = self.instances_table.item(row, 0) if row >= 0 else None
        if not item: return
        alias = item.text()
        self.confirm_action(T(f'Остановить только {alias}?'), lambda: multi.stop(alias))

    def stop_all_llama(self):
        self.confirm_action(T('Остановить все llama-server, запущенные AI Lab?'), multi.stop_all)

    def stop_all(self):
        def work():
            messages = [multi.stop_all(), core.stop('office'), core.stop('comfy'), core.stop('dreamteam'), core.webui_stop()]
            for profile in custom_services.list_profiles():
                if custom_services.inspect(profile['id']).get('managed'):
                    messages.append(custom_services.stop(profile['id']))
            return '\n'.join(messages)
        self.confirm_action(T('Остановить ВСЕ управляемые AI-сервисы?'), work)

    # ---------- Tests tab ----------
    def build_tests(self):
        w = QScrollArea()
        w.setWidgetResizable(True)
        content = QWidget()
        content.setMinimumHeight(1120 if not self._sidebar_preview else 0)
        l = QVBoxLayout(content)
        w.setWidget(content)
        if self._sidebar_preview:
            workspace = QWidget()
            outer = QVBoxLayout(workspace)
            heading = QLabel(T('Лаборатория испытаний'))
            heading.setObjectName('Header')
            outer.addWidget(heading)
            self.test_workspace = QTabWidget()
            outer.addWidget(self.test_workspace, 1)
            self.test_prepare_page = w
            self.test_workspace.addTab(w, T('Подготовка Benchmark v2'))
            self.test_progress_page = QScrollArea()
            self.test_progress_page.setWidgetResizable(True)
            progress_content = QWidget()
            progress_layout = QVBoxLayout(progress_content)
            self.test_progress_page.setWidget(progress_content)
            self.test_workspace.addTab(self.test_progress_page, T('Ход испытания'))
            self.test_classic_page = QScrollArea()
            self.test_classic_page.setWidgetResizable(True)
            classic_content = QWidget()
            classic_layout = QVBoxLayout(classic_content)
            self.test_classic_page.setWidget(classic_content)
            self.test_workspace.addTab(self.test_classic_page, T('Одиночные тесты'))

        # Benchmark v2: sequential, multi-profile test run with structured progress.
        v2 = QGroupBox(T('Benchmark v2 — последовательное сравнение одной, нескольких или всех моделей'))
        v2_layout = QVBoxLayout(v2)
        intro = QLabel(T('Отметь одну или несколько моделей. Бенчмарк сам запустит остановленные профили, проверит их по очереди и остановит только серверы, которые запустил сам. Уже работающие модели останутся запущенными.'))
        intro.setWordWrap(True)
        v2_layout.addWidget(intro)
        self.bench_v2_models = QListWidget()
        self.bench_v2_models.setMinimumHeight(120)
        self.bench_v2_models.setMaximumHeight(190)
        self.bench_v2_models.setToolTip(T('Можно отметить одну модель, несколько или выбрать все.'))
        v2_layout.addWidget(self.bench_v2_models)

        select_row = QHBoxLayout()
        select_row.addWidget(btn(T('Выбрать все модели'), self.select_all_benchmark_v2, slim=True))
        select_row.addWidget(btn(T('Снять все отметки'), self.clear_benchmark_v2_selection, slim=True))
        select_row.addStretch()
        if self._sidebar_preview:
            self.bench_v2_selection_count = QLabel('')
            self.bench_v2_selection_count.setObjectName('Subheader')
            select_row.addWidget(self.bench_v2_selection_count)
            self.bench_v2_models.itemChanged.connect(self.update_benchmark_selection_count)
        v2_layout.addLayout(select_row)
        self.experiment_group = QGroupBox(T('Экспериментальные параметры модели'))
        layout = QVBoxLayout(self.experiment_group)
        note = QLabel(T('Выбери строку модели выше. Пустое поле наследует сохранённый профиль. Изменения действуют только в Benchmark v2 до явного сохранения.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        self.experiment_label = QLabel('')
        self.experiment_label.setWordWrap(True)
        layout.addWidget(self.experiment_label)
        grid = QGridLayout()
        self.experiment_fields = {}
        self.experiment_field_labels = {}
        for index, (key, title, hint) in enumerate((
                ('context', T('Контекст (токены)'), '4096–524288'),
                ('ngl', 'GPU layers', '0–999'),
                ('parallel', T('Параллельные слоты'), '1–64'),
                ('batch', 'Batch', '1–65536'),
                ('ubatch', 'Micro batch', '1–65536'),
                ('n_cpu_moe', 'CPU MoE layers', '0–999'),
                ('cache_type_k', 'KV K', 'f16 / q8_0 / q4_0'),
                ('cache_type_v', 'KV V', 'f16 / q8_0 / q4_0'),
                ('no_kv_offload', 'No KV offload', 'true / false'),
                ('placement_gpus', T('GPU UUID (эксперимент)'), 'GPU-…,GPU-…'),
                ('placement_split_mode', 'Split mode', 'layer / row'),
                ('placement_tensor_split', 'Tensor split', '2,1'),
                ('strata_kv', 'STRATA KV', 'fp16 / int8 / q4_0 / k8v4'),
                ('strata_ple', 'STRATA PLE', 'q4 / q8'),
                ('strata_mtp', 'STRATA MTP', 'off / on / auto'),
                ('strata_effort', 'STRATA Effort', 'off / low / high / xhigh'),
                ('strata_vision', 'STRATA Vision', 'off / on / gpu / cpu'),
                ('strata_loop', 'STRATA Loop', 'off / on'),
                ('strata_vram_reserve', T('Резерв VRAM, MiB'), '0–65536'),
                ('strata_deterministic', 'Deterministic', 'true / false'))):
            field = QLineEdit()
            field.setPlaceholderText(hint)
            field.setAccessibleName(title)
            field.textEdited.connect(lambda value, k=key: self.edit_benchmark_experiment(k, value))
            self.experiment_fields[key] = field
            label = QLabel(title)
            self.experiment_field_labels[key] = label
            grid.addWidget(label, index // 3 * 2, index % 3)
            grid.addWidget(field, index // 3 * 2 + 1, index % 3)
        layout.addLayout(grid)
        self.experiment_placement_button = btn(T('Выбрать GPU для эксперимента'), self.open_experiment_placement)
        self.experiment_placement_button.setEnabled(False)
        layout.addWidget(self.experiment_placement_button)
        buttons = QHBoxLayout()
        self.experiment_auto_tune_button = btn(T('AutoTune — подобрать параметры'), self.open_experiment_auto_tune)
        buttons.addWidget(self.experiment_auto_tune_button)
        self.experiment_clear_button = btn(T('Очистить настройки'), self.clear_benchmark_experiment)
        self.experiment_clear_button.setToolTip(T('Вернуть сохранённые значения модели'))
        self.experiment_save_button = btn(T('Сохранить модель'), self.save_benchmark_experiment, primary=True)
        buttons.addWidget(self.experiment_clear_button)
        buttons.addWidget(self.experiment_save_button)
        self.experiment_clear_button.setEnabled(False)
        self.experiment_save_button.setEnabled(False)
        layout.addLayout(buttons)
        variants = QHBoxLayout()
        self.experiment_variant_save = btn(T('Сохранить вариант'), self.save_experiment_variant)
        self.experiment_variant_save.setToolTip(T('Сохранить черновик отдельно от основного профиля'))
        self.experiment_variant_save.setEnabled(False)
        variants.addWidget(self.experiment_variant_save)
        variants.addWidget(btn(T('Загрузить вариант'), self.load_experiment_variant))
        variants.addWidget(btn(T('Удалить вариант'), self.delete_experiment_variant))
        layout.addLayout(variants)
        layout.addWidget(btn(T('Очередь экспериментов'), self.open_experiment_queue))
        v2_layout.addWidget(self.experiment_group)
        self.bench_v2_models.currentItemChanged.connect(self.show_benchmark_experiment)
        self.experiment_group.setEnabled(False)

        timeout_grid = QGridLayout()
        timeout_grid.addWidget(QLabel(T('Общий бюджет на профиль, с')), 0, 0)
        self.bench_v2_profile_budget = QSpinBox()
        self.bench_v2_profile_budget.setRange(180, 3600)
        self.bench_v2_profile_budget.setValue(int(self.settings_data.get('benchmark_v2_profile_budget', 600)))
        timeout_grid.addWidget(self.bench_v2_profile_budget, 0, 1)
        timeout_grid.addWidget(QLabel(T('Обычный запрос, с')), 0, 2)
        self.bench_v2_request_timeout = QSpinBox()
        self.bench_v2_request_timeout.setRange(10, 600)
        self.bench_v2_request_timeout.setValue(int(self.settings_data.get('benchmark_v2_request_timeout', 60)))
        timeout_grid.addWidget(self.bench_v2_request_timeout, 0, 3)
        timeout_grid.addWidget(QLabel(T('Kotlin + DI, генерация, с')), 1, 0)
        self.bench_v2_di_timeout = QSpinBox()
        self.bench_v2_di_timeout.setRange(30, 1200)
        self.bench_v2_di_timeout.setValue(int(self.settings_data.get('benchmark_v2_di_timeout', 240)))
        timeout_grid.addWidget(self.bench_v2_di_timeout, 1, 1)
        timeout_grid.addWidget(QLabel(T('Контекстный запрос, с')), 1, 2)
        self.bench_v2_context_timeout = QSpinBox()
        self.bench_v2_context_timeout.setRange(10, 600)
        self.bench_v2_context_timeout.setValue(int(self.settings_data.get('benchmark_v2_context_timeout', 120)))
        timeout_grid.addWidget(self.bench_v2_context_timeout, 1, 3)
        timeout_grid.addWidget(QLabel(T('Tool Calling, один вызов, с')), 2, 0)
        self.bench_v2_tool_timeout = QSpinBox()
        self.bench_v2_tool_timeout.setRange(10, 600)
        self.bench_v2_tool_timeout.setValue(int(self.settings_data.get('benchmark_v2_tool_timeout', 90)))
        timeout_grid.addWidget(self.bench_v2_tool_timeout, 2, 1)
        if self._sidebar_preview:
            timeout_details = QWidget()
            timeout_details.setLayout(timeout_grid)
            self.add_view_disclosure(v2_layout, timeout_details, 'Таймауты и бюджет (используются при запуске)')
        else:
            v2_layout.addLayout(timeout_grid)

        advanced = QGroupBox(T('Расширенные параметры Benchmark v2'))
        advanced.setCheckable(True)
        advanced.setChecked(False)
        advanced_layout = QVBoxLayout(advanced)
        advanced_fields = QWidget()
        form_advanced = QFormLayout(advanced_fields)
        self.bench_v2_advanced = {}
        for key, label, default, low, high in (
                ('startup_timeout', T('Ожидание запуска модели, с'), 180, 10, 3600),
                ('speed_timeout', T('Таймаут теста скорости, с'), 90, 10, 3600),
                ('compile_timeout', T('Таймаут компиляции, с'), 120, 10, 3600),
                ('speed_tokens', T('Токены теста скорости'), 128, 32, 2048),
                ('speed_repeats', T('Повторы теста скорости'), 2, 1, 5),
                ('di_tokens', T('Токены генерации Kotlin + DI'), 2400, 128, 8192)):
            spin = QSpinBox()
            spin.setRange(low, high)
            spin.setValue(int(self.settings_data.get('benchmark_v2_' + key, default)))
            self.bench_v2_advanced[key] = spin
            form_advanced.addRow(label, spin)
        interval = QDoubleSpinBox()
        interval.setRange(0.25, 10.0)
        interval.setDecimals(2)
        interval.setSingleStep(0.25)
        interval.setValue(float(self.settings_data.get('benchmark_v2_sample_interval', 1.0)))
        self.bench_v2_advanced['sample_interval'] = interval
        form_advanced.addRow(T('Интервал телеметрии, с'), interval)
        advanced_fields.setVisible(False)
        advanced.toggled.connect(advanced_fields.setVisible)
        advanced_layout.addWidget(advanced_fields)
        if self._sidebar_preview:
            advanced.setToolTip(T('Если группа выключена, запуск использует стандартные расширенные параметры.'))
        v2_layout.addWidget(advanced)
        self.bench_v2_advanced_group = advanced

        long_row = QHBoxLayout()
        long_row.addWidget(QLabel(T('Длинный контекст · Kotlin')))
        self.bench_v2_long_context = QComboBox()
        for label, value in ((T('Не проверять'), 0), ('32K', 32768), ('64K', 65536), ('96K', 98304), ('128K', 131072)):
            self.bench_v2_long_context.addItem(label, value)
        saved_long = self.bench_v2_long_context.findData(self.settings_data.get('benchmark_v2_long_context_max', 0))
        self.bench_v2_long_context.setCurrentIndex(max(0, saved_long))
        self.bench_v2_long_context.setToolTip(T('Проверяет все уровни до выбранного, с резервом 2048 токенов и измерением фактических токенов API. Учитывай общий бюджет профиля.'))
        long_row.addWidget(self.bench_v2_long_context, 1)
        v2_layout.addLayout(long_row)

        self.bench_v2_allow_network = QCheckBox(T('Разрешить Gradle загружать зависимости из сети'))
        self.bench_v2_allow_network.setChecked(bool(self.settings_data.get('benchmark_v2_allow_network', False)))
        v2_layout.addWidget(self.bench_v2_allow_network)
        self.bench_v2_run_code = QCheckBox(T('Разрешить Runtime-запуск сгенерированного Kotlin-кода в bubblewrap'))
        self.bench_v2_run_code.setChecked(bool(self.settings_data.get('benchmark_v2_run_code', False)))
        v2_layout.addWidget(self.bench_v2_run_code)

        v2_buttons = QHBoxLayout()
        self.bench_v2_run_btn = btn(T('▶ Запустить Benchmark v2'), self.launch_benchmark_v2, True)
        self.bench_v2_cancel_btn = btn(T('⏹ Остановить Benchmark v2'), self.cancel_benchmark_v2, False, True)
        self.bench_v2_cancel_btn.setEnabled(False)
        v2_buttons.addWidget(self.bench_v2_run_btn)
        if self._sidebar_preview:
            v2_buttons.addWidget(btn(T('Ход испытания'), lambda: self.show_test_page('progress')))
        else:
            v2_buttons.addWidget(self.bench_v2_cancel_btn)
        v2_buttons.addWidget(btn(T('📁 Папка отчётов'), lambda: self.open_url(core.REPORTS.as_uri())))
        v2_layout.addLayout(v2_buttons)
        if self._sidebar_preview:
            progress_box = QGroupBox(T('Benchmark v2 — выполнение'))
            run_layout = QVBoxLayout(progress_box)
            run_actions = QHBoxLayout()
            run_actions.addWidget(self.bench_v2_cancel_btn)
            run_actions.addWidget(btn(T('К подготовке'), lambda: self.show_test_page('prepare')))
            run_actions.addWidget(btn(T('Паспорта моделей'), lambda: ui_routes.navigate(self, 'lab')))
            run_actions.addWidget(btn(T('Отчёты'), lambda: ui_routes.navigate(self, 'results')))
            run_layout.addLayout(run_actions)
            progress_layout.addWidget(progress_box, 1)
        else:
            run_layout = v2_layout

        self.bench_v2_progress = QProgressBar()
        self.bench_v2_progress.setRange(0, 100)
        self.bench_v2_progress.setValue(0)
        self.bench_v2_progress.setFormat(T('Общий прогресс: ') + '%p%')
        run_layout.addWidget(self.bench_v2_progress)
        self.bench_v2_models_progress = QProgressBar()
        self.bench_v2_models_progress.setRange(0, 100)
        self.bench_v2_models_progress.setValue(0)
        self.bench_v2_models_progress.setFormat(T('Общий прогресс моделей: ') + '%p%')
        run_layout.addWidget(self.bench_v2_models_progress)
        self.bench_v2_model_progress = QProgressBar()
        self.bench_v2_model_progress.setRange(0, 100)
        self.bench_v2_model_progress.setValue(0)
        self.bench_v2_model_progress.setFormat(T('Текущая модель: ') + '%p%')
        run_layout.addWidget(self.bench_v2_model_progress)
        self.bench_v2_stage_progress = QProgressBar()
        self.bench_v2_stage_progress.setRange(0, 100)
        self.bench_v2_stage_progress.setValue(0)
        self.bench_v2_stage_progress.setFormat(T('Текущий этап: ') + '%p%')
        run_layout.addWidget(self.bench_v2_stage_progress)
        self.bench_v2_live_details = QLabel(T('Модель, этап, затраченное время и ETA появятся здесь.'))
        self.bench_v2_live_details.setWordWrap(True)
        self.bench_v2_live_details.setObjectName('Subheader')
        run_layout.addWidget(self.bench_v2_live_details)
        self.bench_v2_status = QLabel(T('Ожидание'))
        self.bench_v2_status.setWordWrap(True)
        self.bench_v2_status.setObjectName('Subheader')
        run_layout.addWidget(self.bench_v2_status)
        self.bench_v2_output = QPlainTextEdit()
        self.bench_v2_output.setReadOnly(True)
        self.bench_v2_output.setMaximumBlockCount(3000)
        if not self._sidebar_preview:
            self.bench_v2_output.setMaximumHeight(190)
        else:
            self.bench_v2_output.setMinimumHeight(190)
        self.bench_v2_output.setPlaceholderText(T('Здесь появятся результаты этапов. Текущий процесс и процент обновляются отдельно, без новых строк в журнале.'))
        run_layout.addWidget(self.bench_v2_output)
        l.addWidget(v2)

        # Preserve the original single-instance tests for focused/manual checks.
        single_layout = classic_layout if self._sidebar_preview else l
        options = QGroupBox(T('Классические одиночные тесты (для уже запущенной модели)'))
        form = QGridLayout(options)
        form.addWidget(QLabel(T('Испытание')), 0, 0)
        self.test_kind = QComboBox()
        for key, name in [
            ('speed', T('Скорость API — до 256 токенов')), ('speed512', T('Скорость API — до 512 токенов')),
            ('qa', T('Логика / арифметика (3 задачи)')), ('context8', T('Длинный контекст (около 8K)')),
            ('context32', T('Длинный контекст (около 32K)')), ('p1', 'Android LP-P1: STB UI → VOD'),
            ('p2', T('Android LP-P2: выбор плеера'))
        ]:
            self.test_kind.addItem(name, key)
        form.addWidget(self.test_kind, 0, 1, 1, 3)
        form.addWidget(QLabel(T('Экземпляр модели')), 1, 0)
        self.test_instance = QComboBox()
        form.addWidget(self.test_instance, 1, 1, 1, 3)
        form.addWidget(QLabel(T('Android-проект')), 2, 0)
        self.project = QLineEdit(self.settings_data.get('android_project', ''))
        form.addWidget(self.project, 2, 1, 1, 2)
        form.addWidget(btn(T('Обзор'), self.browse_project), 2, 3)
        form.addWidget(QLabel(T('Лимит времени, с')), 3, 0)
        self.timeout = QSpinBox()
        self.timeout.setRange(30, 7200)
        self.timeout.setValue(int(self.settings_data.get('benchmark_timeout', 1800)))
        form.addWidget(self.timeout, 3, 1)
        form.addWidget(QLabel(T('Лимит инструментов Pi')), 3, 2)
        self.budget = QSpinBox()
        self.budget.setRange(1, 200)
        self.budget.setValue(int(self.settings_data.get('tool_budget', 24)))
        form.addWidget(self.budget, 3, 3)
        self.test_output_tokens = QSpinBox()
        self.test_output_tokens.setRange(32, 2048)
        self.test_target_tokens = QSpinBox()
        self.test_target_tokens.setRange(1024, 262144)
        self.test_target_tokens.setSingleStep(1024)
        form.addWidget(QLabel(T('Токены ответа (скорость)')), 4, 0)
        form.addWidget(self.test_output_tokens, 4, 1)
        form.addWidget(QLabel(T('Целевой контекст (приблизительно)')), 4, 2)
        form.addWidget(self.test_target_tokens, 4, 3)
        self.test_kind.currentIndexChanged.connect(self.reset_test_token_preset)
        self.reset_test_token_preset()
        row = QHBoxLayout()
        self.run_btn = btn(T('▶ Запустить испытание'), self.launch_test, True)
        row.addWidget(self.run_btn)
        self.cancel_btn = btn(T('⏹ Прервать испытание'), self.cancel_test, False, True)
        self.cancel_btn.setEnabled(False)
        row.addWidget(self.cancel_btn)
        row.addWidget(btn(T('📁 Папка отчётов'), lambda: self.open_url(core.REPORTS.as_uri())))
        single_layout.addWidget(options)
        single_layout.addLayout(row)
        warn = QLabel(T('⚠ Android: Pi получает только инструменты чтения, но это НЕ файловая песочница. Не запускай на секретных репозиториях без отдельной изоляции.'))
        warn.setWordWrap(True)
        single_layout.addWidget(warn)
        self.test_output = QTextEdit()
        self.test_output.setReadOnly(True)
        self.test_output.setPlaceholderText(T('Здесь будет вывод теста, результаты записываются в папку data/reports/'))
        single_layout.addWidget(self.test_output, 1)
        self.render_benchmark_profiles(ui_monitor.benchmark_profile_rows(self.cfg.get('models', [])))
        self.refresh_benchmark_v2_profiles()
        return workspace if self._sidebar_preview else w

    def show_test_page(self, page):
        if not hasattr(self, 'test_workspace'):
            return
        attribute = ui_test_view.PAGE_ATTRIBUTES.get(page)
        widget = getattr(self, attribute, None) if attribute else None
        if widget is not None:
            self.test_workspace.setCurrentWidget(widget)

    def experiment_model_item(self, alias):
        for index in range(self.bench_v2_models.count()):
            item = self.bench_v2_models.item(index)
            if item.data(Qt.ItemDataRole.UserRole) == alias:
                return item
        return None

    def import_experiment_draft(self, alias, draft, *, mark_for_run=True):
        """Explicit restore to the test editor, without touching models.json."""
        if self.experiment_busy() or self._experiment_save_pending or self._selection_transfer_pending:
            QMessageBox.warning(self, 'Benchmark v2', T('Сначала заверши текущую операцию.'))
            return False
        if self.editor_dirty:
            QMessageBox.warning(self, 'Benchmark v2', T('Сначала сохрани или отмени изменения в основном редакторе.'))
            return False
        profile = self.profile_lookup(alias)
        if not profile or draft['base'] != experiments.fingerprint(profile):
            QMessageBox.warning(self, 'Benchmark v2', T('Исходный профиль изменился — очисти черновик.'))
            return False
        if self.experiment_model_item(alias) is None:
            QMessageBox.warning(self, 'Benchmark v2', T('Модель отсутствует в списке тестов.'))
            return False
        existing = json.loads(json.dumps(self._experiment_drafts.get(alias)))
        if existing and existing != draft:
            if QMessageBox.question(self, 'Benchmark v2',
                    T('Заменить текущий экспериментальный черновик? Основной профиль не изменится.')) != QMessageBox.StandardButton.Yes:
                return False
        # Recheck after the nested confirmation event loop.
        profile = self.profile_lookup(alias)
        item = self.experiment_model_item(alias)
        if (not profile or draft['base'] != experiments.fingerprint(profile) or item is None
                or self._experiment_drafts.get(alias) != existing
                or self.experiment_busy() or self._experiment_save_pending or self._selection_transfer_pending
                or (not mark_for_run and self.benchmark_experiment_alias() != alias)):
            QMessageBox.warning(self, 'Benchmark v2', T('Состояние изменилось. Повтори перенос.'))
            return False
        self._experiment_drafts[alias] = draft
        if mark_for_run:
            self.bench_v2_models.setCurrentItem(item)
            item.setCheckState(Qt.CheckState.Checked)
            self.tabs.setCurrentWidget(self.tab_tests)
            self.show_test_page('prepare')
        self.show_benchmark_experiment()
        self.set_message(T('Параметры перенесены в тесты. Основной профиль не изменён.'))
        return True

    def restore_lab_experiment(self):
        records = self.selected_lab_records()
        if len(records) != 1:
            QMessageBox.information(self, 'Benchmark v2', T('Выбери одну запись экспериментального теста.'))
            return
        record = records[0]
        alias = record.get('alias')
        try:
            draft = experiments.draft_from_report(self.profile_lookup(alias), record)
            self.import_experiment_draft(alias, draft)
        except (ValueError, TypeError, KeyError) as exc:
            QMessageBox.warning(self, 'Benchmark v2', str(exc))

    def benchmark_experiment_alias(self):
        item = self.bench_v2_models.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def show_benchmark_experiment(self, *_):
        alias = self.benchmark_experiment_alias()
        profile = self.profile_lookup(alias) if alias else None
        if not profile:
            self.experiment_group.setEnabled(False)
            self.experiment_label.setText(T('Выбери модель'))
            self.experiment_label.setToolTip('')
            self.experiment_clear_button.setEnabled(False)
            self.experiment_save_button.setEnabled(False)
            self.experiment_variant_save.setEnabled(False)
            self.experiment_placement_button.setEnabled(False)
            for field in self.experiment_fields.values():
                field.clear()
            return
        draft = self._experiment_drafts.get(alias)
        values = draft['fields'] if draft else experiments.field_values(profile)
        visible = set(experiments.fields_for(profile))
        placement_visible = set(experiments.PLACEMENT_FIELDS) <= visible
        self.experiment_placement_button.setVisible(placement_visible)
        self.experiment_placement_button.setEnabled(placement_visible and not self.experiment_busy()
            and not self._experiment_save_pending and not getattr(self, '_placement_picker_pending', False))
        for key, field in self.experiment_fields.items():
            field.setVisible(key in visible)
            self.experiment_field_labels[key].setVisible(key in visible)
        self.experiment_group.setEnabled(not self.benchmark_v2_active and not self._experiment_save_pending)
        self.update_experiment_feedback(alias, profile, draft)
        for key, field in self.experiment_fields.items():
            value = values.get(key, '')
            if field.text() != value:
                field.setText(value)

    def update_experiment_feedback(self, alias, profile, draft):
        status, count, reason = experiments.inspect_draft(profile, draft)
        guard = (draft.get('selection_guard') if isinstance(draft, dict)
                 and isinstance(draft.get('selection_guard'), dict) else None)
        if guard and status == 'modified':
            try:
                changes = experiments.parse_fields(profile, draft['fields'])
                candidate = experiments.apply(profile, changes) if changes else copy.deepcopy(profile)
                if experiments.fingerprint(candidate) != guard.get('candidate_fingerprint'):
                    status = 'invalid'
                    reason = T('Рекомендованная конфигурация изменена. Верни параметры или повтори эксперимент.')
            except (ValueError, TypeError, KeyError) as exc:
                status, reason = 'invalid', str(exc)
        labels = {
            'saved': T('Настройки сохранённой модели'),
            'modified': T('Изменено параметров: {count}').format(count=count),
            'stale': T('Исходный профиль изменился — очисти черновик.'),
            'invalid': T('Проверь экспериментальные параметры'),
        }
        message = labels[status] + (' · ' + reason if reason else '')
        if guard and status == 'modified':
            changes = experiments.parse_fields(profile, draft['fields'])
            candidate = experiments.apply(profile, changes) if changes else copy.deepcopy(profile)
            context = candidate.get('context')
            if type(guard.get('context_tier')) is not int or guard['context_tier'] < context:
                message += ' · ' + T('Контекст не подтверждён EXP-09')
        explicit = bool(draft and any(draft.get('fields', {}).get(key, '').strip()
                                     for key in experiments.PLACEMENT_FIELDS))
        if explicit:
            message += ' · ' + T('GPU split: только вариант эксперимента, не сохранение модели')
        self.experiment_label.setText(str(profile.get('name') or alias) + ' · ' + message)
        self.experiment_label.setToolTip(reason)
        self.experiment_clear_button.setEnabled(draft is not None)
        self.experiment_save_button.setEnabled(status == 'modified' and not explicit and not self._experiment_save_pending)
        self.experiment_variant_save.setEnabled(status == 'modified' and not self._experiment_save_pending)

    def open_experiment_placement(self):
        alias = self.benchmark_experiment_alias()
        profile = self.profile_lookup(alias) if alias else None
        if (not profile or self.experiment_busy() or self._experiment_save_pending
                or self._selection_transfer_pending or getattr(self, '_placement_picker_pending', False)):
            return
        original = copy.deepcopy(self._experiment_drafts.get(alias))
        snapshot = copy.deepcopy(profile)
        base = experiments.fingerprint(snapshot)
        if original is not None and (original.get('base') != base or original.get('selection_guard')):
            QMessageBox.warning(self, 'GPU split', T('Сначала очисти устаревший или защищённый черновик.'))
            return
        self._placement_picker_pending = True
        self.experiment_placement_button.setEnabled(False)

        def load():
            if backend_manager.resolve(profile=snapshot)['kind'] != 'llama':
                raise ValueError('GPU split is currently supported only for llama.cpp experiments')
            inventory = gpu_telemetry.inventory_snapshot()
            rows = experiments.placement_picker_rows(inventory, multi.gpu_inventory() if inventory else [])
            return json.dumps(rows, ensure_ascii=False)

        def still_current():
            current = self.profile_lookup(alias)
            return (current is not None and experiments.fingerprint(current) == base
                    and self.benchmark_experiment_alias() == alias
                    and self._experiment_drafts.get(alias) == original
                    and not self.experiment_busy() and not self._experiment_save_pending
                    and not self._selection_transfer_pending)

        def loaded(success, payload):
            try:
                if not success or not still_current():
                    return
                values = original['fields'] if original else experiments.field_values(snapshot)
                dialog = PlacementPickerDialog(self, json.loads(payload), values)
                if dialog.exec() != QDialog.DialogCode.Accepted or dialog.selection is None:
                    return
                if not still_current():
                    raise ValueError(T('Состояние изменилось. Повтори выбор GPU.'))
                updated = experiments.placement_picker_draft(snapshot, original, dialog.selection)
                self._experiment_drafts[alias] = updated
            except (ValueError, TypeError, KeyError) as exc:
                QMessageBox.warning(self, 'GPU split', str(exc))
            finally:
                self._placement_picker_pending = False
                self.show_benchmark_experiment()

        self.async_call(T('Чтение списка GPU'), load, loaded)

    def edit_benchmark_experiment(self, key, value):
        alias = self.benchmark_experiment_alias()
        profile = self.profile_lookup(alias) if alias else None
        if not profile:
            return
        draft = self._experiment_drafts.setdefault(alias, {
            'base': experiments.fingerprint(profile),
            'fields': experiments.field_values(profile)})
        draft['fields'][key] = value
        self.update_experiment_feedback(alias, profile, draft)

    def clear_benchmark_experiment(self):
        if self._experiment_save_pending:
            return
        self._experiment_drafts.pop(self.benchmark_experiment_alias(), None)
        self.show_benchmark_experiment()

    def experiment_busy(self):
        return self.benchmark_v2_active or bool(
            self.proc and self.proc.state() != QProcess.ProcessState.NotRunning)

    def save_experiment_variant(self):
        if self.experiment_busy() or self._experiment_save_pending:
            return
        alias = self.benchmark_experiment_alias()
        if not alias:
            return
        try:
            entry = self.benchmark_experiment_entries([alias]).get(alias)
            if not entry:
                return
            original = json.loads(json.dumps(self._experiment_drafts.get(alias)))
            name, ok = QInputDialog.getText(self, T('Сохранить вариант'), T('Название эксперимента'))
            if not ok:
                return
            profile = self.profile_lookup(alias)
            if (not profile or experiments.fingerprint(profile) != entry['base']
                    or original != self._experiment_drafts.get(alias)
                    or self.benchmark_experiment_alias() != alias or self.experiment_busy()):
                raise ValueError(T('Состояние изменилось. Повтори сохранение.'))
            experiment_library.save(core.DATA / 'experiment-variants.json', alias, name.strip(), entry)
            self.set_message(T('Вариант сохранён. Основной профиль не изменён.'))
        except (OSError, ValueError, TypeError, KeyError) as exc:
            QMessageBox.warning(self, 'Benchmark v2', str(exc))

    def choose_experiment_variant(self, title):
        alias = self.benchmark_experiment_alias()
        profile = self.profile_lookup(alias) if alias else None
        if not profile or self.experiment_busy():
            return None
        records = experiment_library.list_records(core.DATA / 'experiment-variants.json', alias)
        if not records:
            QMessageBox.information(self, title, T('Нет сохранённых вариантов для этой модели.'))
            return None
        base = experiments.fingerprint(profile)
        labels = [str(i + 1) + '. ' + r['name'] +
                  (' · ' + T('Устаревший профиль') if r['base'] != base else '')
                  for i, r in enumerate(records)]
        label, ok = QInputDialog.getItem(self, title, T('Выбери вариант'), labels, 0, False)
        if not ok or self.benchmark_experiment_alias() != alias or self.experiment_busy():
            return None
        return records[labels.index(label)]

    def load_experiment_variant(self):
        try:
            record = self.choose_experiment_variant(T('Загрузить вариант'))
            if record is None:
                return
            alias = record['alias']
            draft = experiments.draft_from_candidate(self.profile_lookup(alias), alias,
                                                       record['base'], record['changes'])
            self.import_experiment_draft(alias, draft, mark_for_run=False)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            QMessageBox.warning(self, 'Benchmark v2', str(exc))

    def delete_experiment_variant(self):
        try:
            record = self.choose_experiment_variant(T('Удалить вариант'))
            if record is None:
                return
            if QMessageBox.question(self, T('Удалить вариант'),
                    record['name'] + '\n' + T('Удалить только сохранённый вариант?')) != QMessageBox.StandardButton.Yes:
                return
            if self.experiment_busy() or self.benchmark_experiment_alias() != record['alias']:
                return
            experiment_library.delete(core.DATA / 'experiment-variants.json', record)
            self.set_message(T('Вариант удалён. Основной профиль не изменён.'))
        except (OSError, ValueError, TypeError, KeyError) as exc:
            QMessageBox.warning(self, 'Benchmark v2', str(exc))

    def benchmark_experiment_entries(self, aliases):
        entries = {}
        for alias in aliases:
            draft = self._experiment_drafts.get(alias)
            if not draft:
                continue
            profile = self.profile_lookup(alias)
            if not profile or draft['base'] != experiments.fingerprint(profile):
                raise ValueError(T('Исходный профиль изменился — очисти черновик.') + ': ' + alias)
            changes = experiments.parse_fields(profile, draft['fields'])
            if changes:
                kind = backend_manager.resolve(profile=profile)['kind']
                if kind != 'llama' and not (kind == 'strata-cli' and experiments.native(profile)):
                    raise ValueError(T('Эксперименты поддерживают llama.cpp и нативный STRATA launch.'))
                experiments.apply(profile, changes)
                entries[alias] = {'base': draft['base'], 'changes': changes}
        return entries

    def _commit_benchmark_experiment(self, alias, entry, original_draft):
        current = self.profile_lookup(alias)
        if (self.editor_dirty or not current or experiments.fingerprint(current) != entry['base']
                or self._experiment_drafts.get(alias) != original_draft
                or self.benchmark_v2_active
                or (self.proc and self.proc.state() != QProcess.ProcessState.NotRunning)):
            raise ValueError(T('Состояние изменилось. Повтори сохранение.'))
        updated = experiments.apply(current, entry['changes']) if entry['changes'] else copy.deepcopy(current)
        if experiments.placement_requested(updated):
            raise ValueError(T('GPU split доступен только в экспериментах.'))
        guard = original_draft.get('selection_guard') if isinstance(original_draft, dict) else None
        if guard and experiments.fingerprint(updated) != guard.get('candidate_fingerprint'):
            raise ValueError(T('Рекомендованная конфигурация изменена. Повтори эксперимент.'))
        data = {**self.cfg, 'models': [updated if p.get('id') == alias else p
                                      for p in self.cfg.get('models', [])]}
        self.save_model_folder_change(data)
        self._experiment_drafts.pop(alias, None)
        self.show_benchmark_experiment()
        self.set_message(T('✓ Профиль сохранён в models.json'))

    def save_benchmark_experiment(self):
        if self.experiment_busy() or self._experiment_save_pending:
            return
        if self.editor_dirty:
            QMessageBox.warning(self, 'Benchmark v2', T('Сначала сохрани или отмени изменения в основном редакторе.'))
            return
        alias = self.benchmark_experiment_alias()
        if not alias:
            return
        try:
            entry = self.benchmark_experiment_entries([alias]).get(alias)
            if not entry:
                self.clear_benchmark_experiment()
                return
            profile = self.profile_lookup(alias)
            original_draft = copy.deepcopy(self._experiment_drafts.get(alias))
            updated = experiments.apply(profile, entry['changes']) if entry['changes'] else copy.deepcopy(profile)
            if experiments.placement_requested(updated):
                raise ValueError(T('GPU split доступен только в экспериментах.'))
            guard = original_draft.get('selection_guard') if isinstance(original_draft, dict) else None
            diff = '\n'.join(f"{key}: {experiments.display(experiments.field_value(profile, key)) or '—'} → {value}"
                             for key, value in entry['changes'].items())
            if guard:
                if experiments.fingerprint(updated) != guard.get('candidate_fingerprint'):
                    raise ValueError(T('Рекомендованная конфигурация изменена. Верни параметры или повтори эксперимент.'))
                self._experiment_save_pending = True
                self.show_benchmark_experiment()
                profile_snapshot = copy.deepcopy(profile)
                draft_snapshot = copy.deepcopy(original_draft)

                def read_preflight():
                    snapshot = experiments.gpu_resource_snapshot(guard.get('gpu_uuid'))
                    return json.dumps(experiments.selection_resource_preflight(
                        profile_snapshot, draft_snapshot, snapshot), ensure_ascii=False)

                def first_check(success, payload):
                    if not success:
                        self._experiment_save_pending = False
                        self.show_benchmark_experiment()
                        return
                    try:
                        check = json.loads(payload)
                        if check.get('status') != 'ready':
                            raise ValueError(T('Недостаточно VRAM или невозможно подтвердить устройство: ') +
                                             ', '.join(check.get('reasons') or []))
                        context_note = (T('Контекст подтверждён тестом EXP-09 до ') +
                                        str(check['context_tier']) + T(' токенов.'))
                        if check.get('context_status') != 'verified':
                            context_note = T('Контекст не подтверждён тестом EXP-09. Перед сохранением требуется отдельное подтверждение.')
                        message = (str(alias) + '\n\n' + (diff or T('Рекомендация совпадает с сохранённым профилем.')) +
                                   '\n\n' + T('Свободно сейчас: ') + str(check['current_free_mib']) + ' MiB' +
                                   '\n' + T('Прогнозируемый запас после запуска: ') +
                                   str(check['projected_headroom_mib']) + ' MiB' +
                                   '\n' + T('Обязательный резерв: ') + str(check['reserve_mib']) + ' MiB' +
                                   '\n' + context_note +
                                   '\n\n' + T('Основной профиль будет изменён только после подтверждения. Сервер автоматически не перезапускается.'))
                        if QMessageBox.question(self, T('Сохранить модель'), message) != QMessageBox.StandardButton.Yes:
                            self._experiment_save_pending = False
                            self.show_benchmark_experiment()
                            return

                        def read_final_preflight():
                            snapshot = experiments.gpu_resource_snapshot(guard.get('gpu_uuid'))
                            return json.dumps(experiments.selection_resource_preflight(
                                profile_snapshot, draft_snapshot, snapshot), ensure_ascii=False)

                        def final_check(final_success, final_payload):
                            try:
                                if not final_success:
                                    return
                                final = json.loads(final_payload)
                                if final.get('status') != 'ready':
                                    raise ValueError(T('Повторная проверка ресурсов не пройдена: ') +
                                                     ', '.join(final.get('reasons') or []))
                                self._commit_benchmark_experiment(alias, entry, original_draft)
                            except Exception as exc:
                                QMessageBox.warning(self, 'Benchmark v2', str(exc))
                            finally:
                                self._experiment_save_pending = False
                                self.show_benchmark_experiment()

                        self.async_call(T('Повторная проверка VRAM перед сохранением'),
                                        read_final_preflight, final_check)
                    except Exception as exc:
                        self._experiment_save_pending = False
                        self.show_benchmark_experiment()
                        QMessageBox.warning(self, 'Benchmark v2', str(exc))

                self.async_call(T('Проверка VRAM перед сохранением'), read_preflight, first_check)
                return
            message = (str(alias) + '\n\n' + diff + '\n\n' +
                       T('Изменить основной профиль? Будет создана резервная копия. Работающий сервер не перезапускается.'))
            if QMessageBox.question(self, T('Сохранить модель'), message) != QMessageBox.StandardButton.Yes:
                return
            self._commit_benchmark_experiment(alias, entry, original_draft)
        except Exception as exc:
            self._experiment_save_pending = False
            self.show_benchmark_experiment()
            QMessageBox.warning(self, 'Benchmark v2', str(exc))

    def refresh_benchmark_v2_profiles(self):
        if hasattr(self, 'bench_v2_models'):
            self._benchmark_profiles_poller.request()

    def apply_benchmark_profiles(self):
        result = self._benchmark_profiles_poller.take()
        if result is None:
            return
        self._benchmark_profiles_error = result['error']
        self._gui_diagnostics.record('worker.benchmark.profiles', result['elapsed'], threshold=3)
        if result['error']:
            # Retain the last valid rows and checked aliases.
            self.bench_v2_models.setToolTip(T('Мониторинг: ошибка обновления') + '\n' + result['error'])
            return
        self.bench_v2_models.setToolTip(T('Можно отметить одну модель, несколько или выбрать все.'))
        self._gui_diagnostics.measure('gui.tests.profiles', self.render_benchmark_profiles, result['data'])

    def render_benchmark_profiles(self, rows):
        if rows == getattr(self, '_benchmark_v2_profile_signature', None):
            self.show_benchmark_experiment()
            return
        widget = self.bench_v2_models
        previous = {}
        for index in range(widget.count()):
            item = widget.item(index)
            previous[item.data(Qt.ItemDataRole.UserRole)] = item.checkState()
        current = widget.currentItem()
        current_alias = current.data(Qt.ItemDataRole.UserRole) if current else None
        position = widget.verticalScrollBar().value()
        prior_block = widget.blockSignals(True)
        widget.clear()
        for alias, label in rows:
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, alias)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(previous.get(alias, Qt.CheckState.Unchecked))
            widget.addItem(item)
            if alias == current_alias:
                widget.setCurrentItem(item)
        if not rows:
            empty = QListWidgetItem(T('Профили моделей не найдены'))
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            widget.addItem(empty)
        widget.verticalScrollBar().setValue(position)
        self._benchmark_v2_profile_signature = rows
        if rows and widget.currentItem() is None:
            widget.setCurrentRow(0)
        widget.blockSignals(prior_block)
        self.update_benchmark_selection_count()
        self.show_benchmark_experiment()

    def selected_benchmark_aliases(self):
        return ui_test_view.selected_aliases(
            (item.data(Qt.ItemDataRole.UserRole), item.checkState() == Qt.CheckState.Checked)
            for item in (self.bench_v2_models.item(i) for i in range(self.bench_v2_models.count())))

    def update_benchmark_selection_count(self, *_):
        if hasattr(self, 'bench_v2_selection_count'):
            self.bench_v2_selection_count.setText(T('Отмечено для запуска: {count}').format(
                count=len(self.selected_benchmark_aliases())))

    def set_benchmark_selection(self, state):
        widget = self.bench_v2_models
        previous = widget.blockSignals(True)
        try:
            for index in range(widget.count()):
                item = widget.item(index)
                if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                    item.setCheckState(state)
        finally:
            widget.blockSignals(previous)
        self.update_benchmark_selection_count()

    def select_all_benchmark_v2(self):
        self.set_benchmark_selection(Qt.CheckState.Checked)

    def clear_benchmark_v2_selection(self):
        self.set_benchmark_selection(Qt.CheckState.Unchecked)

    def open_experiment_queue(self, *, alias=None, candidates=None):
        if self.experiment_busy():
            return
        alias = alias or self.benchmark_experiment_alias()
        profile = self.profile_lookup(alias) if alias else None
        if not profile:
            return
        try:
            base = experiments.fingerprint(profile)
            if candidates is None:
                candidates = [{'name': 'Baseline', 'base': base, 'changes': {}}]
                draft = self.benchmark_experiment_entries([alias]).get(alias)
                if draft:
                    candidates.append({'name': 'Current draft', **draft})
                for record in experiment_library.list_records(core.DATA / 'experiment-variants.json', alias):
                    candidates.append({k: record[k] for k in ('name', 'base', 'changes')})
            dialog = QDialog(self)
            dialog.setWindowTitle(T('Очередь экспериментов') + ' · ' + alias)
            dialog.resize(640, 440)
            layout = QVBoxLayout(dialog)
            note = QLabel(T('Выбери 2–12 различных конфигураций. Все пройдут одинаковые тесты последовательно. Основная модель не изменится.'))
            note.setWordWrap(True)
            layout.addWidget(note)
            listing = QListWidget()
            layout.addWidget(listing, 1)
            usable = []
            signatures = set()
            names = set()
            for entry in candidates:
                label = entry['name'] + ' · ' + (', '.join(f'{k}={v}' for k, v in entry['changes'].items()) or T('Сохранённый профиль'))
                item = QListWidgetItem(label)
                listing.addItem(item)
                try:
                    if entry['base'] != base:
                        raise ValueError(T('Устаревший профиль'))
                    candidate = experiments.apply(profile, entry['changes']) if entry['changes'] else profile
                    signature = experiments.fingerprint(experiments.field_values(candidate))
                    if signature in signatures or entry['name'].casefold() in names:
                        raise ValueError(T('Повтор конфигурации или имени'))
                    signatures.add(signature)
                    names.add(entry['name'].casefold())
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(Qt.CheckState.Checked if len(usable) < experiments.MAX_QUEUE else Qt.CheckState.Unchecked)
                    usable.append((item, entry))
                except (ValueError, TypeError, KeyError) as exc:
                    item.setText(label + ' · ' + str(exc))
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
            repeat_row = QHBoxLayout()
            repeat_row.addWidget(QLabel(T('Полных прогонов каждого варианта')))
            repeats = QSpinBox()
            repeats.setRange(1, 5)
            repeats.setValue(3)
            repeat_row.addWidget(repeats)
            repeat_row.addStretch()
            layout.addLayout(repeat_row)
            reserve_row = QHBoxLayout()
            reserve_row.addWidget(QLabel(T('Запас свободной VRAM после теста')))
            reserve = QSpinBox()
            reserve.setRange(256, 65536)
            reserve.setSingleStep(256)
            reserve.setValue(1024)
            reserve.setSuffix(' MiB')
            reserve_row.addWidget(reserve)
            reserve_row.addStretch()
            layout.addLayout(reserve_row)
            repeat_info = QLabel()
            repeat_info.setWordWrap(True)
            def update_repeat_info(*_):
                count = sum(item.checkState() == Qt.CheckState.Checked for item, _ in usable)
                repeat_info.setText(T('Всего запусков: ') + str(count * repeats.value()) +
                                    '. ' + T('Каждый прогон получает отдельный бюджет. Порядок вариантов меняется между раундами.'))
            repeats.valueChanged.connect(update_repeat_info)
            listing.itemChanged.connect(update_repeat_info)
            update_repeat_info()
            layout.addWidget(repeat_info)
            controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            controls.accepted.connect(dialog.accept)
            controls.rejected.connect(dialog.reject)
            layout.addWidget(controls)
            if dialog.exec() != QDialog.DialogCode.Accepted or self.experiment_busy():
                return
            entries = [entry for item, entry in usable if item.checkState() == Qt.CheckState.Checked]
            current = self.profile_lookup(alias)
            experiments.prepare_queue(current, entries)
            self.launch_benchmark_v2(queue=(alias, entries, repeats.value(), reserve.value()))
        except (OSError, ValueError, TypeError, KeyError) as exc:
            QMessageBox.warning(self, 'Benchmark v2', str(exc))

    def launch_benchmark_v2(self, *, queue=None):
        if self.proc and self.proc.state() != QProcess.ProcessState.NotRunning:
            return
        if self._benchmark_profiles_error:
            QMessageBox.warning(self, T('Benchmark v2'),
                                T('Мониторинг: ошибка обновления') + '\n' + self._benchmark_profiles_error)
            self._benchmark_profiles_poller.invalidate()
            self.refresh_benchmark_v2_profiles()
            return
        selected = [queue[0]] if queue is not None else self.selected_benchmark_aliases()
        if not selected:
            QMessageBox.warning(self, T('Benchmark v2'), T('Отметь хотя бы одну модель для испытания.'))
            return
        try:
            entries = {} if queue is not None else self.benchmark_experiment_entries(selected)
            if queue is not None:
                experiments.prepare_queue(self.profile_lookup(queue[0]), queue[1])
                queue_repeats = int(queue[2]) if len(queue) > 2 else 1
                queue_reserve = int(queue[3]) if len(queue) > 3 else 1024
                if not 256 <= queue_reserve <= 65536:
                    raise ValueError('VRAM reserve must be 256–65536 MiB')
                if not 1 <= queue_repeats <= 5:
                    raise ValueError('Queue repeats must be 1–5')
                encoded_queue = json.dumps(queue[1], ensure_ascii=True, separators=(',', ':'))
                if len(encoded_queue) > 65536:
                    raise ValueError('Experiment queue too large')
            native_run = any(backend_manager.resolve(profile=self.profile_lookup(alias))['kind'] == 'strata-cli'
                             for alias in selected)
            encoded_experiments = json.dumps(entries, ensure_ascii=True, separators=(',', ':'))
            if len(encoded_experiments) > 65536:
                raise ValueError('Experiment data too large')
        except Exception as exc:
            QMessageBox.warning(self, 'Benchmark v2', str(exc))
            return
        script = core.ROOT / 'benchmark_v2.py'
        if not script.is_file():
            QMessageBox.warning(self, T('Benchmark v2'), T('Не найден benchmark_v2.py. Обнови программу из ветки feature/benchmark-v2.'))
            return
        allow_network = self.bench_v2_allow_network.isChecked()
        run_generated_code = self.bench_v2_run_code.isChecked()
        long_context_max = int(self.bench_v2_long_context.currentData() or 0)
        details = [
            T(f'Будет проверено моделей: {len(selected)}. Испытания выполняются последовательно.'),
            T('Уже работающие серверы останутся запущенными; будут остановлены только серверы, запущенные самим Benchmark v2.'),
        ]
        if queue is not None:
            details.append(T('Очередь вариантов: ') + str(len(queue[1])) + '\n' + '\n'.join(x['name'] for x in queue[1]))
            details.append(T('Полных прогонов каждого варианта') + f': {queue_repeats}. ' +
                           T('Всего запусков: ') + str(len(queue[1]) * queue_repeats))
            details.append(T('Запас свободной VRAM после теста') + f': {queue_reserve} MiB. ' +
                           T('Рекомендация требует минимум двух полных раундов.'))
            details.append(T('Останови все управляемые модели. Занятый порт или неподтверждённая остановка прервут очередь.'))
        if long_context_max:
            details.append(T('Длинный контекст · Kotlin') + f': {long_context_max // 1024}K. ' +
                           T('Проверяются все уровни до выбранного. При нехватке бюджета этапы будут пропущены.'))
        if native_run:
            details.append(T('STRATA: перед тестом останови управляемые модели. При неподтверждённом завершении проверь Runtime Recovery.'))
        if entries:
            details.append(T('Экспериментальные параметры применяются только к новому серверу. Останови основной экземпляр, если его порт занят. Основные профили не изменятся.') + '\n' + ', '.join(entries))
        if allow_network:
            details.append(T('Gradle сможет загружать плагины и зависимости из сети.'))
        else:
            details.append(T('Gradle будет работать offline; если зависимости не закэшированы, компиляция получит статус DEPENDENCY_UNAVAILABLE.'))
        if run_generated_code:
            details.append(T('Сгенерированный Kotlin будет запущен только через bubblewrap без сети.'))
        if QMessageBox.question(self, T('Запуск Benchmark v2'), '\n\n'.join(details)) != QMessageBox.StandardButton.Yes:
            return

        settings = core.settings() or {}
        settings.update({
            'benchmark_v2_profile_budget': self.bench_v2_profile_budget.value(),
            'benchmark_v2_request_timeout': self.bench_v2_request_timeout.value(),
            'benchmark_v2_di_timeout': self.bench_v2_di_timeout.value(),
            'benchmark_v2_context_timeout': self.bench_v2_context_timeout.value(),
            'benchmark_v2_tool_timeout': self.bench_v2_tool_timeout.value(),
            'benchmark_v2_allow_network': allow_network,
            'benchmark_v2_run_code': run_generated_code,
            'benchmark_v2_long_context_max': long_context_max,
        })
        # Collapsing advanced fields restores the historical default behavior.
        advanced_defaults = {'startup_timeout': 180,
                             'speed_timeout': max(90, self.bench_v2_request_timeout.value()),
                             'compile_timeout': 120, 'speed_tokens': 128,
                             'speed_repeats': 2, 'di_tokens': 2400, 'sample_interval': 1.0}
        advanced_values = ({key: field.value() for key, field in self.bench_v2_advanced.items()}
                           if self.bench_v2_advanced_group.isChecked() else advanced_defaults)
        settings.update({'benchmark_v2_' + key: value for key, value in advanced_values.items()})
        core.atomic_json(core.SETTINGS, settings)
        self.settings_data = settings

        args = []
        for alias in selected:
            args.extend(['--profile', alias])
        if queue is not None:
            args.extend(['--experiment-queue', encoded_queue, '--queue-repeats', str(queue_repeats),
                         '--queue-vram-reserve', str(queue_reserve)])
        elif entries:
            args.extend(['--experimental-overrides', encoded_experiments])
        args += [
            '--profile-budget', str(self.bench_v2_profile_budget.value()),
            '--request-timeout', str(self.bench_v2_request_timeout.value()),
            '--context-timeout', str(self.bench_v2_context_timeout.value()),
            '--long-context-max', str(long_context_max),
            '--di-timeout', str(self.bench_v2_di_timeout.value()),
            '--tool-timeout', str(self.bench_v2_tool_timeout.value()),
        ]
        for key, value in advanced_values.items():
            args.extend(['--' + key.replace('_', '-'), str(value)])
        if allow_network:
            args.append('--allow-network-deps')
        if run_generated_code:
            args.append('--run-generated-code')

        self.benchmark_v2_buffer = ''
        self.benchmark_v2_decoder = codecs.getincrementaldecoder('utf-8')('replace')
        self.benchmark_v2_cancel_requested = False
        self.benchmark_v2_native_run = native_run or queue is not None
        self.benchmark_queue_position = None
        self.bench_v2_progress.setValue(0)
        self.bench_v2_models_progress.setValue(0)
        self.bench_v2_model_progress.setValue(0)
        self.bench_v2_stage_progress.setValue(0)
        self.bench_v2_live_details.setText(T('Подготовка Benchmark v2…'))
        self.bench_v2_status.setText(T('Подготовка Benchmark v2…'))
        self.bench_v2_output.clear()
        self.bench_v2_output.appendPlainText(T(f'Выбрано моделей: {len(selected)}'))
        self.show_test_page('progress')
        self.proc = QProcess(self)
        self.proc.setWorkingDirectory(str(core.ROOT))
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self.benchmark_v2_pipe)
        self.proc.finished.connect(self.benchmark_v2_finished)
        self.proc.start(sys.executable, [str(script), *args])
        if not self.proc.waitForStarted(2500):
            self.bench_v2_output.appendPlainText(T('Не удалось запустить Benchmark v2 runner.'))
            self.bench_v2_status.setText(T('Ошибка запуска'))
            self.proc = None
            return
        self.benchmark_v2_active = True
        self.experiment_group.setEnabled(False)
        self.bench_v2_run_btn.setEnabled(False)
        self.bench_v2_cancel_btn.setEnabled(True)
        self.run_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)
        ui_routes.navigate(self, 'tests')

    def benchmark_v2_pipe(self):
        if not self.proc:
            return
        raw = self.benchmark_v2_decoder.decode(bytes(self.proc.readAllStandardOutput()))
        self.benchmark_v2_buffer += raw
        while '\n' in self.benchmark_v2_buffer:
            line, self.benchmark_v2_buffer = self.benchmark_v2_buffer.split('\n', 1)
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                self.bench_v2_output.appendPlainText(line)
                continue
            kind = event.get('event')
            if kind == 'queue_item':
                label = str(event['name']) + f" · {T('Раунд')} {event.get('round', 1)}/{event.get('repeats', 1)}"
                self.benchmark_queue_position = (int(event['index']), int(event['total']), label)
                self.bench_v2_output.appendPlainText(T('Очередь вариантов: ') + f"{event['index']}/{event['total']} · {event['name']}")
            elif kind == 'progress':
                percent = max(0, min(100, int(event.get('percent', 0))))
                queue_position = getattr(self, 'benchmark_queue_position', None)
                if queue_position:
                    qindex, qtotal, _ = queue_position
                    percent = int(((qindex - 1) * 100 + percent) / max(1, qtotal))
                self.bench_v2_progress.setValue(percent)
                model_total = max(1, int(event.get('model_total') or event.get('models_total') or 1))
                model_index = max(0, int(event.get('model_index') or 0))
                model_done = max(0, int(event.get('models_done') or 0))
                stage_done = max(0, int(event.get('model_stage_done') or 0))
                stage_total = max(1, int(event.get('model_stage_total') or 1))
                if queue_position:
                    self.bench_v2_models_progress.setValue(int((qindex - 1 + min(1, model_done)) * 100 / max(1, qtotal)))
                else:
                    self.bench_v2_models_progress.setValue(
                        max(0, min(100, int(model_done * 100 / model_total))))
                model_percent = int(event.get('model_percent', stage_done * 100 / stage_total))
                if not event.get('model') and model_done > 0:
                    model_percent = 100
                self.bench_v2_model_progress.setValue(max(0, min(100, model_percent)))
                self.bench_v2_stage_progress.setValue(
                    max(0, min(100, int(event.get('stage_percent', 0)))))
                elapsed = self._lab_number(event.get('elapsed_s'), 0)
                model_elapsed = self._lab_number(event.get('model_elapsed_s'), 0)
                eta = self._lab_number(event.get('eta_s'), 0)
                model_eta = self._lab_number(event.get('model_eta_s'), 0)
                stage = str(event.get('stage') or '—')
                model = str(event.get('model') or '')
                eta_source = str(event.get('eta_source') or 'approximate')
                eta_source_label = {
                    'history': T('по истории'),
                    'current_run': T('по текущему запуску'),
                    'approximate': T('приблизительно'),
                }.get(eta_source, T('приблизительно'))
                if model:
                    details = (
                        f"{T('Модель')} {model_index}/{model_total} · {model} · "
                        f"{T('Этап')}: {stage} ({stage_done}/{stage_total}) · "
                        f"{T('Время модели')}: {model_elapsed} с · "
                    )
                else:
                    details = f"{T('Завершено моделей')}: {model_done}/{model_total} · "
                if queue_position:
                    details = f"{qindex}/{qtotal} · {queue_position[2]} · " + details
                self.bench_v2_live_details.setText(
                    details + f"{T('Затрачено')}: {elapsed} с · ETA: {eta} с ({eta_source_label}) · ETA модели: {model_eta} с"
                )
                self.bench_v2_status.setText(str(event.get('message') or T('Выполняется Benchmark v2…')))
            elif kind == 'log':
                prefix = '⚠ ' if event.get('level') == 'warning' else ('✖ ' if event.get('level') == 'error' else '· ')
                self.bench_v2_output.appendPlainText(prefix + str(event.get('message') or ''))
            elif kind == 'model_result':
                self.bench_v2_output.appendPlainText(
                    f"✓ {event.get('name') or event.get('alias')} — {event.get('status')}")
            elif kind == 'summary':
                self.bench_v2_output.appendPlainText(
                    T('Отчёт: ') + str(event.get('report_dir') or '—') +
                    f" · {event.get('processed')}/{event.get('selected')}")

    def benchmark_v2_finished(self, exit_code, exit_status):
        self.benchmark_v2_pipe()
        self.benchmark_v2_buffer += self.benchmark_v2_decoder.decode(b'', final=True)
        if self.benchmark_v2_buffer.strip():
            self.bench_v2_output.appendPlainText(self.benchmark_v2_buffer.strip())
        self.benchmark_v2_buffer = ''
        self.benchmark_v2_active = False
        self.show_benchmark_experiment()
        self.bench_v2_run_btn.setEnabled(True)
        self.bench_v2_cancel_btn.setEnabled(False)
        self.run_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        if self.benchmark_v2_cancel_requested or exit_code == 130:
            self.bench_v2_status.setText(T('Benchmark v2 остановлен'))
        elif exit_code == 0:
            self.bench_v2_progress.setValue(100)
            self.bench_v2_models_progress.setValue(100)
            self.bench_v2_model_progress.setValue(100)
            self.bench_v2_stage_progress.setValue(100)
            self.bench_v2_status.setText(T('Benchmark v2 завершён'))
        else:
            self.bench_v2_status.setText(T(f'Benchmark v2 завершился с кодом {exit_code}'))
        self.bench_v2_output.appendPlainText(T(f'Процесс завершился: exit={exit_code}'))
        self.refresh_reports()

    def cancel_benchmark_v2(self):
        if self.proc and self.proc.state() != QProcess.ProcessState.NotRunning:
            if QMessageBox.question(self, T('Остановить Benchmark v2?'),
                                    T('Текущая модель будет остановлена только если её сервер запущен самим бенчмарком. Уже работавшие до теста серверы останутся запущенными.')) == QMessageBox.StandardButton.Yes:
                self.benchmark_v2_cancel_requested = True
                self.bench_v2_status.setText(T('Отмена… завершаем текущий этап и очищаем процесс'))
                self.proc.terminate()
                # A native runtime or queue needs the runner alive for cleanup and final reports.
                if not getattr(self, 'benchmark_v2_native_run', False):
                    QTimer.singleShot(10000, self.force_cancel_benchmark_v2)

    def force_cancel_benchmark_v2(self):
        if (not getattr(self, 'benchmark_v2_native_run', False) and self.proc
                and self.proc.state() != QProcess.ProcessState.NotRunning):
            self.proc.kill()

    def browse_project(self):
        chosen = QFileDialog.getExistingDirectory(self, T('Выбрать Android-проект'), self.project.text() or str(Path.home()))
        if chosen:
            self.project.setText(chosen)

    def refresh_test_instances(self):
        states = ui_monitor.active_states(self._monitor_snapshot.get("states", {}))
        signature = tuple((alias, state.get('gpu'), state.get('port')) for alias, state in states.items()
                          if state.get('state') == 'running')
        if signature == getattr(self, '_test_instances_signature', None):
            return
        self._test_instances_signature = signature
        previous = self.test_instance.currentData() if self.test_instance.count() else None
        self.test_instance.clear()
        for alias, state in states.items():
            if state.get('state') == 'running':
                self.test_instance.addItem(T(f"{alias} · GPU {state.get('gpu') or 'авто'} · :{state.get('port')}"), (alias, state['port']))
        if previous:
            for i in range(self.test_instance.count()):
                if self.test_instance.itemData(i) == previous:
                    self.test_instance.setCurrentIndex(i)
                    break

    def reset_test_token_preset(self, *_):
        kind = self.test_kind.currentData()
        self.test_output_tokens.setValue(512 if kind == 'speed512' else 256)
        self.test_target_tokens.setValue(32768 if kind == 'context32' else 8192)
        self.test_output_tokens.setEnabled(bool(kind and kind.startswith('speed')))
        self.test_target_tokens.setEnabled(bool(kind and kind.startswith('context')))

    def launch_test(self):
        if self.proc and self.proc.state() != QProcess.ProcessState.NotRunning:
            return
        selection = self.test_instance.currentData()
        alias, port = selection if selection else (None, None)
        if not alias:
            QMessageBox.warning(self, T('Нет модели'), T('Сначала запусти llama-server с нужной моделью.'))
            return
        kind = self.test_kind.currentData()
        actual = 'speed' if kind.startswith('speed') else ('context' if kind.startswith('context') else kind)
        if actual in ('p1', 'p2'):
            try:
                if port != 8080:
                    raise RuntimeError(T('Android Pi local-lab сейчас настроен на порт 8080. API-тесты доступны на любом порту, Android — только на 8080 до изменения Pi provider.'))
                core.preflight_android()
            except Exception as exc:
                QMessageBox.warning(self, T('Проверка контекста'), str(exc))
                return
            if not Path(self.project.text()).is_dir():
                QMessageBox.warning(self, T('Android-проект'), T('Выбери существующий каталог.'))
                return
            if QMessageBox.question(self, T('Доступ Pi'), T('Испытание читает Android-проект через Pi read/grep/find/ls.\nЭто НЕ ОС-песочница. Продолжить?')) != QMessageBox.StandardButton.Yes:
                return
        profile = self.profile_lookup(alias) or {}
        args = [
            str(core.ROOT / 'bench.py'), '--kind', actual, '--model', alias, '--port', str(port), '--gpu', str(profile.get('gpu','')), '--timeout', str(self.timeout.value()),
            '--budget', str(self.budget.value()), '--project', self.project.text(),
            '--output-tokens', str(self.test_output_tokens.value()),
            '--target-tokens', str(self.test_target_tokens.value())
        ]
        self.test_output.append(T('▶ Тест ') + kind + ' · ' + alias)
        self.proc = QProcess(self)
        self.proc.setWorkingDirectory(str(core.ROOT))
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self.test_pipe)
        self.proc.finished.connect(self.test_finished)
        self.proc.start(sys.executable, args)
        if not self.proc.waitForStarted(2500):
            self.test_output.append(T('Не удалось запустить benchmark runner.'))
            return
        self.run_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.show_test_page('classic')
        ui_routes.navigate(self, 'tests')

    def test_pipe(self):
        if self.proc:
            raw = bytes(self.proc.readAllStandardOutput()).decode('utf-8', 'replace')
            self.test_output.moveCursor(QTextCursor.MoveOperation.End)
            self.test_output.insertPlainText(raw)
            self.test_output.ensureCursorVisible()

    def test_finished(self, exit_code, exit_status):
        self.test_pipe()
        self.run_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        self.test_output.append(T(f'\nПроцесс завершился: exit={exit_code}'))
        self.refresh_reports()

    def cancel_test(self):
        if self.proc and self.proc.state() != QProcess.ProcessState.NotRunning:
            if QMessageBox.question(self, T('Прервать тест'), T('Прервать текущий эксперимент? Успевшие записаться события сохранятся.')) == QMessageBox.StandardButton.Yes:
                self.proc.terminate()

    # ---------- Reports tab ----------
    def build_results(self):
        w = QScrollArea()
        w.setWidgetResizable(True)
        content = QWidget()
        content.setMinimumHeight(560)
        l = QVBoxLayout(content)
        w.setWidget(content)
        row = QHBoxLayout()
        row.addWidget(btn(T('↻ Обновить отчёты'), self.refresh_reports))
        row.addWidget(btn(T('🔎 Сравнить два выбранных'), self.compare_reports))
        row.addWidget(slim_btn(T('🧹 Очистить старые'), self.cleanup_old_artifacts))
        row.addWidget(slim_btn(T('🗑 Очистить все отчёты'), self.clear_all_reports, danger=True))
        row.addStretch()
        l.addLayout(row)
        self.reports = QTableWidget(0, 6)
        self.reports.setHorizontalHeaderLabels([T('Дата/папка'), T('Модель'), T('Тест'), T('Статус'), T('Время, с'), 'VRAM, MiB'])
        self.reports.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.reports.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.reports.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.reports.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        reports_pane = QWidget()
        reports_layout = QVBoxLayout(reports_pane)
        reports_layout.setContentsMargins(0, 0, 0, 0)
        reports_layout.addWidget(self.reports, 1)
        row2 = QHBoxLayout()
        row2.addWidget(btn(T('Показать отчёт'), self.show_readable_report))
        row2.addWidget(btn(T('Показать summary.json'), self.show_report))
        row2.addWidget(btn(T('Открыть папку отчёта'), self.open_report_dir))
        row2.addWidget(btn(T('Ресурсы за время отчёта'), self.show_report_telemetry))
        self.restore_recommendation_button = btn(T('Перенести рекомендацию в тесты'), self.restore_queue_recommendation)
        self.restore_recommendation_button.setEnabled(False)
        row2.addWidget(self.restore_recommendation_button)
        row2.addStretch()
        self.reports.itemSelectionChanged.connect(self.update_report_actions)
        reports_layout.addLayout(row2)
        placement_row = QHBoxLayout()
        self.recheck_placement_button = btn(T('Перепроверить VRAM по GPU'), self.recheck_queue_placement)
        self.recheck_placement_button.setEnabled(False)
        placement_row.addWidget(self.recheck_placement_button)
        placement_row.addStretch()
        reports_layout.addLayout(placement_row)
        self.report_text = QTextEdit()
        self.report_text.setReadOnly(True)
        self.report_text.setMinimumHeight(130)
        self.reports_splitter = panel_splitter(content, 'Reports', (reports_pane, self.report_text), (300, 300))
        l.addWidget(self.reports_splitter, 1)
        return w

    def selected_reports(self):
        indices = sorted({index.row() for index in self.reports.selectedIndexes()})
        files = []
        for i in indices:
            item = self.reports.item(i, 0)
            if item:
                files.append(Path(item.data(Qt.ItemDataRole.UserRole)))
        return files

    def update_report_actions(self):
        if not hasattr(self, 'restore_recommendation_button'):
            return
        files = self.selected_reports()
        is_queue = (len(files) == 1 and files[0].name == 'summary.json'
                    and files[0].parent.name.startswith('experiment_queue_'))
        available = (is_queue and not self._selection_transfer_pending
                     and not self._experiment_save_pending and not self.experiment_busy())
        self.restore_recommendation_button.setEnabled(available)
        if hasattr(self, 'recheck_placement_button'):
            self.recheck_placement_button.setEnabled(available)

    def refresh_reports(self):
        if not hasattr(self, 'reports'):
            return
        roots = sorted(core.REPORTS.glob('*/summary.json'), key=lambda p: p.stat().st_mtime, reverse=True)[:100]
        self.reports.setRowCount(len(roots))
        if hasattr(self, 'graph_speed'):
            self.graph_speed.samples.clear()
            for path in reversed(roots):
                historical = core.load_json(path, {}) or {}
                if historical.get('kind') != 'speed':
                    continue
                cases = (historical.get('result') or {}).get('cases') or []
                if cases and isinstance(cases[0].get('tokens_per_wall_s'), (int, float)):
                    self.graph_speed.add(cases[0]['tokens_per_wall_s'])
        for i, path in enumerate(roots):
            info = core.load_json(path, {}) or {}
            result = info.get('result') or {}
            hw = info.get('hardware') or {}
            if info.get('benchmark') == 'AI Model Lab Benchmark v2':
                models = info.get('models') or []
                peaks = [model_dashboard.extract_metrics({'summary': m}).get('vram_peak_mib')
                         for m in models if isinstance(m, dict)]
                peaks = [p for p in peaks if p is not None]
                values = [path.parent.name, f"{info.get('processed_profiles', len(models))}/{info.get('selected_profiles', len(models))}",
                          'Benchmark v2', model_dashboard.status_ru(info.get('status')),
                          model_dashboard._elapsed(info.get('started_at'), info.get('finished_at')),
                          max(peaks) if peaks else None]
            elif info.get('kind') == 'experiment_queue':
                items = info.get('items') or []
                values = [path.parent.name, info.get('alias'), T('Очередь экспериментов'),
                          f"{info.get('status')} · {sum(x.get('status') == 'completed' for x in items)}/{len(items)}",
                          model_dashboard._elapsed(info.get('started_at'), info.get('finished_at')), None]
            else:
                values = [path.parent.name, info.get('model'), info.get('kind'), result.get('status'), info.get('elapsed_s'), (hw.get('vram_mib') or {}).get('max')]
            for j, value in enumerate(values):
                self.reports.setItem(i, j, cell(value))
            self.reports.item(i, 0).setData(Qt.ItemDataRole.UserRole, str(path))
        self.refresh_lab_dashboard()
        self.update_report_actions()

    def recheck_queue_placement(self):
        files = self.selected_reports()
        if (len(files) != 1 or self._selection_transfer_pending or self._experiment_save_pending
                or self.experiment_busy()):
            return
        selected = files[0]
        self._selection_transfer_pending = True
        self.update_report_actions()

        def load():
            profiles = (core.config() or {}).get('models', [])
            result = experiments.load_queue_placement(selected, core.REPORTS, profiles)
            return json.dumps(result, ensure_ascii=False)

        def loaded(success, payload):
            self._selection_transfer_pending = False
            self.update_report_actions()
            if not success or self.selected_reports() != [selected]:
                return
            try:
                result = json.loads(payload)
                placement = result['placement']
                lines = [T('Повторная проверка наблюдаемой VRAM по GPU'),
                         T('Модель: ') + result['alias'],
                         T('Резерв на GPU, MiB: ') + str(placement['reserve_mib']),
                         T('Оценка не гарантирует запуск: пиковая VRAM при загрузке не проверена.'),
                         T('Профили и исходный отчёт не изменены.'), '']
                titles = {
                    'observed_demand_fits': T('Наблюдаемое требование помещается'),
                    'insufficient_vram': T('Недостаточно VRAM'),
                    'insufficient_evidence': T('Недостаточно данных'),
                    'excluded_quality': T('Не прошёл проверку качества'),
                }
                lines.append(T('Итог: ') + (T('Оценка выполнена') if placement['status'] == 'assessed'
                                            else T('Недостаточно данных')))
                for name, row in placement['variants'].items():
                    lines.extend(['', name + ': ' + titles.get(row['status'], row['status'])])
                    if row.get('reason'):
                        lines.append(row['reason'])
                    for uuid, device in row.get('devices', {}).items():
                        fits = device['fits']
                        state = T('да') if fits is True else T('нет') if fits is False else '—'
                        lines.append(f"{uuid}: {device['current_used_mib']} + {device['required_delta_mib']} MiB; "
                                     + T('прогноз пика: ') + str(device['projected_peak_mib'])
                                     + T('; запас: ') + str(device['headroom_mib'])
                                     + T('; помещается: ') + state)
                self.report_text.setPlainText('\n'.join(lines))
            except (KeyError, TypeError, ValueError) as exc:
                QMessageBox.warning(self, 'Benchmark v2', str(exc))

        self.async_call(T('Повторная проверка VRAM'), load, loaded)

    def restore_queue_recommendation(self):
        files = self.selected_reports()
        if len(files) != 1 or self.experiment_busy() or self.editor_dirty:
            QMessageBox.information(self, T('Benchmark v2'),
                T('Выбери одну завершённую очередь и сохрани или отмени изменения основного редактора.'))
            return
        if self._selection_transfer_pending or self._experiment_save_pending:
            return
        report_path = str(files[0])
        self._selection_transfer_pending = True
        self.update_report_actions()

        def load():
            profiles = (core.config() or {}).get('models', [])
            result = experiments.load_queue_recommendation(report_path, core.REPORTS, profiles)
            return json.dumps(result, ensure_ascii=False)

        def loaded(success, payload):
            self._selection_transfer_pending = False
            self.update_report_actions()
            if not success:
                return
            try:
                result = json.loads(payload)
                alias, draft = result['alias'], result['draft']
                profile = self.profile_lookup(alias)
                if not profile or draft.get('base') != experiments.fingerprint(profile):
                    raise ValueError(T('Сохранённый профиль изменился после проверки. Обнови данные и повтори перенос.'))
                check = result['preflight']
                guard = draft['selection_guard']
                if check.get('status') == 'ready':
                    resource_note = (T('Текущий прогнозируемый запас VRAM: ') +
                                     str(check['projected_headroom_mib']) + ' MiB; резерв: ' +
                                     str(check['reserve_mib']) + ' MiB.')
                else:
                    resource_note = (T('Сейчас ресурсная проверка не пройдена: ') +
                                     ', '.join(check.get('reasons') or []) +
                                     '. ' + T('Черновик можно перенести, но сохранение будет заблокировано до повторной успешной проверки.'))
                if check.get('context_status') == 'verified':
                    context_note = (T('Контекст подтверждён EXP-09: ') + str(check['context_tier']) +
                                    T(' токенов; фактический вход: ') +
                                    str(check.get('verified_context_tokens') or '—') + T(' токенов.'))
                else:
                    context_note = T('Контекст не подтверждён EXP-09; перед сохранением будет показано предупреждение.')
                message = (T('Модель: ') + alias + '\n' + T('Рекомендованный вариант: ') +
                           guard['candidate'] + '\n' + T('Контекст: ') + str(guard['configured_context']) +
                           '\n' + resource_note + '\n' + context_note +
                           '\n\n' + T('Перенести параметры в экспериментальные настройки? Основной профиль не изменится.'))
                if QMessageBox.question(self, T('Перенести рекомендацию'), message) == QMessageBox.StandardButton.Yes:
                    self.import_experiment_draft(alias, draft)
            except Exception as exc:
                QMessageBox.warning(self, 'Benchmark v2', str(exc))

        self.async_call(T('Проверка рекомендации и ресурсов'), load, loaded)

    def show_readable_report(self):
        files = self.selected_reports()
        if not files:
            return
        path = files[0]
        markdown = path.with_suffix('.md')
        try:
            if markdown.is_file():
                self.report_text.setMarkdown(markdown.read_text(encoding='utf-8'))
            else:
                info = core.load_json(path, {}) or {}
                if info.get('benchmark') == 'AI Model Lab Benchmark v2':
                    self.report_text.setMarkdown(model_dashboard.render_run_report(info))
                else:
                    self.report_text.setPlainText(path.read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            self.report_text.setPlainText(str(exc))

    def show_report(self):
        files = self.selected_reports()
        if not files:
            return
        self.report_text.setPlainText(files[0].read_text(encoding='utf-8'))

    def open_report_dir(self):
        files = self.selected_reports()
        if files:
            self.open_url(files[0].parent.as_uri())

    def compare_reports(self):
        files = self.selected_reports()
        if len(files) != 2:
            QMessageBox.information(self, T('Сравнение'), T('Выбери ровно два отчёта (Ctrl + щелчок).'))
            return
        a, b = (core.load_json(p, {}) for p in files)
        if any(x.get('benchmark') == 'AI Model Lab Benchmark v2' for x in (a,b)):
            self.report_text.setPlainText(T('Для сравнения отдельных профилей Benchmark v2 выбери две записи во вкладке «Паспорта моделей».'))
            return
        ra = a.get('result', {})
        rb = b.get('result', {})
        equal = ra.get('prompt_sha256') and ra.get('prompt_sha256') == rb.get('prompt_sha256')
        kind_ok = a.get('kind') == b.get('kind')
        self.report_text.setPlainText(
            T('СРАВНЕНИЕ\n\n') + '\n'.join(f"{k}: {a.get(k)} | {b.get(k)}" for k in ('model', 'kind', 'elapsed_s')) +
            T(f"\n\nStatus: {ra.get('status')} | {rb.get('status')}\n"
            f"VRAM peak: {(a.get('hardware', {}).get('vram_mib') or {}).get('max')} | {(b.get('hardware', {}).get('vram_mib') or {}).get('max')} MiB\n"
            f"Энергия: {a.get('hardware', {}).get('gpu_energy_wh_estimate')} | {b.get('hardware', {}).get('gpu_energy_wh_estimate')} Wh\n"
            f"\nСопоставимость по SHA256: {'ДА' if equal else 'НЕТ'}; тип задания: {'одинаковый' if kind_ok else 'РАЗНЫЙ'}\n"
            'Разная версия промпта или разные условия не дают сравнивать качество напрямую.')
        )


    # ---------- Local image tools ----------
    def build_image_tools(self):
        config = image_tools.load_config()
        w = QScrollArea()
        w.setWidgetResizable(True)
        content = QWidget()
        content.setMinimumHeight(900 if not self._sidebar_preview else 0)
        layout = QVBoxLayout(content)
        w.setWidget(content)
        if self._sidebar_preview:
            heading = QLabel(T('Медиа и генерация'))
            heading.setObjectName('Header')
            layout.addWidget(heading)
            comfy = QGroupBox('ComfyUI')
            comfy_layout = QVBoxLayout(comfy)
            self.media_comfy_status = QLabel(T('Ожидается проверка'))
            comfy_layout.addWidget(self.media_comfy_status)
            explanation = QLabel(T('Генерация изображений и 3D через внешний интерфейс ComfyUI. Открытие при необходимости запустит сервис.'))
            explanation.setWordWrap(True)
            comfy_layout.addWidget(explanation)
            comfy_row = QHBoxLayout()
            self.media_comfy_open = btn(T('Запустить или открыть ComfyUI'), lambda: self.open_service('comfy'))
            comfy_row.addWidget(self.media_comfy_open)
            comfy_row.addWidget(btn(T('Управление сервисами'), lambda: ui_routes.navigate(self, 'services')))
            comfy_layout.addLayout(comfy_row)
            layout.addWidget(comfy)

        intro = QLabel(T('Экспериментальные локальные инструменты обработки изображений. Модели и веса не входят в AI Model Lab.'))
        intro.setWordWrap(True)
        intro.setObjectName('Subheader')
        layout.addWidget(intro)

        group = QGroupBox(T('Unlimited-SVG — изображение → редактируемый SVG'))
        form = QFormLayout(group)

        self.svg_cli_edit = QLineEdit(str(config.get('cli', '')))
        self.svg_model_edit = QLineEdit(str(config.get('model', '')))
        self.svg_mmproj_edit = QLineEdit(str(config.get('mmproj', '')))
        self.svg_image_edit = QLineEdit(str(config.get('last_image', '')))
        self.svg_output_edit = QLineEdit(str(config.get('last_output', '')))
        last_output = Path(str(config.get('last_output', '')).strip()).expanduser()
        self.svg_output_path = last_output if last_output.is_file() else None

        def path_row(edit, callback):
            row = QHBoxLayout()
            row.addWidget(edit, 1)
            row.addWidget(slim_btn(T('Обзор'), callback))
            return row

        form.addRow(T('Исполняемый файл llama-mtmd-cli'), path_row(
            self.svg_cli_edit, self.browse_svg_cli))
        form.addRow(T('Модель GGUF'), path_row(
            self.svg_model_edit, self.browse_svg_model))
        form.addRow(T('Vision projector (mmproj)'), path_row(
            self.svg_mmproj_edit, self.browse_svg_mmproj))
        form.addRow(T('Входное изображение'), path_row(
            self.svg_image_edit, self.browse_svg_image))
        form.addRow(T('Файл результата SVG'), path_row(
            self.svg_output_edit, self.browse_svg_output))

        self.svg_prompt_edit = QPlainTextEdit()
        self.svg_prompt_edit.setPlainText(str(config.get('prompt', 'SVG:')))
        self.svg_prompt_edit.setMaximumHeight(78)
        form.addRow(T('Промпт'), self.svg_prompt_edit)
        layout.addWidget(group)

        params = QGroupBox(T('Параметры генерации'))
        grid = QGridLayout(params)
        self.svg_tokens_spin = QSpinBox()
        self.svg_tokens_spin.setRange(128, 100000)
        self.svg_tokens_spin.setValue(int(config.get('max_tokens', 30000)))
        self.svg_context_spin = QSpinBox()
        self.svg_context_spin.setRange(2048, 262144)
        self.svg_context_spin.setSingleStep(1024)
        self.svg_context_spin.setValue(int(config.get('context', 32768)))
        self.svg_ngl_spin = QSpinBox()
        self.svg_ngl_spin.setRange(0, 999)
        self.svg_ngl_spin.setValue(int(config.get('gpu_layers', 99)))
        self.svg_temp_spin = QDoubleSpinBox()
        self.svg_temp_spin.setRange(0.0, 2.0)
        self.svg_temp_spin.setDecimals(2)
        self.svg_temp_spin.setSingleStep(0.05)
        self.svg_temp_spin.setValue(float(config.get('temperature', 0.0)))

        grid.addWidget(QLabel(T('Максимум токенов')), 0, 0)
        grid.addWidget(self.svg_tokens_spin, 0, 1)
        grid.addWidget(QLabel(T('Контекст')), 0, 2)
        grid.addWidget(self.svg_context_spin, 0, 3)
        grid.addWidget(QLabel(T('GPU layers')), 1, 0)
        grid.addWidget(self.svg_ngl_spin, 1, 1)
        grid.addWidget(QLabel(T('Temperature')), 1, 2)
        grid.addWidget(self.svg_temp_spin, 1, 3)

        self.svg_flash_checkbox = QCheckBox(T('Flash Attention'))
        self.svg_flash_checkbox.setChecked(bool(config.get('flash_attn', True)))
        self.svg_cpu_mmproj_checkbox = QCheckBox(T('Оставить mmproj на CPU (экономия VRAM)'))
        self.svg_cpu_mmproj_checkbox.setChecked(bool(config.get('keep_mmproj_on_cpu', True)))
        grid.addWidget(self.svg_flash_checkbox, 2, 0, 1, 2)
        grid.addWidget(self.svg_cpu_mmproj_checkbox, 2, 2, 1, 2)
        if self._sidebar_preview:
            self.add_view_disclosure(layout, params, 'Технические параметры генерации')
        else:
            layout.addWidget(params)

        warning = QLabel(T('Модель может искажать текст, цифры и мелкие подписи. SVG диаграмм и схем обязательно проверяй вручную.'))
        warning.setWordWrap(True)
        warning.setStyleSheet(theme_css('color:#ffc578;'))
        layout.addWidget(warning)

        self.svg_status_label = QLabel(T('Готово к запуску. Проверь пути к модели и mmproj.'))
        self.svg_status_label.setObjectName('Subheader')
        layout.addWidget(self.svg_status_label)
        self.svg_progress = QProgressBar()
        self.svg_progress.setRange(0, 0)
        self.svg_progress.setTextVisible(False)
        self.svg_progress.setVisible(False)
        layout.addWidget(self.svg_progress)

        actions = QHBoxLayout()
        self.svg_generate_button = btn(T('▶ Сгенерировать SVG'), self.start_svg_generation, primary=True)
        self.svg_cancel_button = btn(T('⏹ Отменить'), self.cancel_svg_generation, danger=True)
        self.svg_cancel_button.setEnabled(False)
        self.svg_open_button = btn(T('Открыть результат'), self.open_svg_result)
        self.svg_open_button.setEnabled(self.svg_output_path is not None)
        actions.addWidget(self.svg_generate_button)
        actions.addWidget(self.svg_cancel_button)
        actions.addWidget(self.svg_open_button)
        actions.addStretch()
        layout.addLayout(actions)

        log_group = QGroupBox(T('Журнал выполнения'))
        log_layout = QVBoxLayout(log_group)
        self.svg_log = QPlainTextEdit()
        self.svg_log.setReadOnly(True)
        self.svg_log.document().setMaximumBlockCount(2500)
        self.svg_log.setMinimumHeight(180)
        self.svg_log.setMaximumHeight(300)
        log_layout.addWidget(self.svg_log)
        layout.addWidget(log_group)
        layout.addStretch()

        self.svg_output_buffer = bytearray()
        self.image_tool_process = QProcess(self)
        self.image_tool_process.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        self.image_tool_process.readyReadStandardOutput.connect(self.read_svg_stdout)
        self.image_tool_process.readyReadStandardError.connect(self.read_svg_stderr)
        self.image_tool_process.finished.connect(self.image_tool_finished)
        self.image_tool_process.errorOccurred.connect(self.image_tool_error)
        return w

    def image_tool_running(self):
        process = getattr(self, 'image_tool_process', None)
        return bool(process and process.state() != QProcess.ProcessState.NotRunning)

    def browse_svg_cli(self):
        path, _ = QFileDialog.getOpenFileName(
            self, T('Выбери исполняемый файл llama-mtmd-cli'),
            str(Path(self.svg_cli_edit.text()).expanduser().parent),
            T('Исполняемые файлы (*)'))
        if path:
            self.svg_cli_edit.setText(path)

    def browse_svg_model(self):
        path, _ = QFileDialog.getOpenFileName(
            self, T('Выбери модель Unlimited-SVG'),
            str(Path(self.svg_model_edit.text()).expanduser().parent),
            T('Модели GGUF (*.gguf);;Все файлы (*)'))
        if path:
            self.svg_model_edit.setText(path)

    def browse_svg_mmproj(self):
        path, _ = QFileDialog.getOpenFileName(
            self, T('Выбери vision projector'),
            str(Path(self.svg_mmproj_edit.text()).expanduser().parent),
            T('Модели GGUF (*.gguf);;Все файлы (*)'))
        if path:
            self.svg_mmproj_edit.setText(path)

    def browse_svg_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, T('Выбери изображение'), str(Path.home()),
            T('Изображения (*.png *.jpg *.jpeg *.webp);;Все файлы (*)'))
        if path:
            self.svg_image_edit.setText(path)

    def browse_svg_output(self):
        path, _ = QFileDialog.getSaveFileName(
            self, T('Выбери файл для сохранения SVG'),
            str(Path(self.svg_output_edit.text()).expanduser()),
            T('Файл SVG (*.svg)'))
        if path:
            target = Path(path)
            if target.suffix.lower() != '.svg':
                target = target.with_suffix('.svg')
            self.svg_output_edit.setText(str(target))

    def start_svg_generation(self):
        if self.image_tool_running():
            return
        config = {
            'cli': self.svg_cli_edit.text().strip(),
            'model': self.svg_model_edit.text().strip(),
            'mmproj': self.svg_mmproj_edit.text().strip(),
            'context': self.svg_context_spin.value(),
            'max_tokens': self.svg_tokens_spin.value(),
            'gpu_layers': self.svg_ngl_spin.value(),
            'temperature': self.svg_temp_spin.value(),
            'flash_attn': self.svg_flash_checkbox.isChecked(),
            'keep_mmproj_on_cpu': self.svg_cpu_mmproj_checkbox.isChecked(),
            'prompt': self.svg_prompt_edit.toPlainText(),
            'last_image': self.svg_image_edit.text().strip(),
            'last_output': self.svg_output_edit.text().strip(),
        }
        image_path = config['last_image']
        output_path = Path(config['last_output']).expanduser()
        try:
            active_models = multi.active_instances()
        except Exception:
            active_models = {}
        if active_models:
            names = ', '.join(str(alias) for alias in active_models)
            answer = QMessageBox.question(
                self, T('Активные модели'),
                T('Другие модели llama.cpp уже занимают память GPU. Продолжить генерацию Unlimited-SVG?')
                + '\n' + names)
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            command = image_tools.build_command(config, image_path)
            backend = backend_manager.resolve("upstream")
            child_environment = backend_manager.build_environment(backend)
            if output_path.suffix.lower() != '.svg':
                raise ValueError('Укажи выходной файл с расширением .svg')
            if not output_path.parent.is_dir():
                raise FileNotFoundError(f'Каталог результата не существует: {output_path.parent}')
            if output_path.exists():
                answer = QMessageBox.question(
                    self, T('Подтверждение'),
                    T('Файл результата уже существует. Перезаписать?'))
                if answer != QMessageBox.StandardButton.Yes:
                    return
            image_tools.save_config(config)
        except Exception as exc:
            QMessageBox.warning(self, T('Unlimited-SVG'), str(exc))
            return

        self.svg_output_buffer = bytearray()
        self.svg_cancelled = False
        self.svg_output_path = output_path
        self.svg_log.clear()
        self.svg_log.appendPlainText('Запуск Unlimited-SVG')
        self.svg_log.appendPlainText('Изображение: ' + str(Path(image_path).expanduser()))
        self.svg_log.appendPlainText('Модель: ' + config['model'])
        self.svg_status_label.setText(T('Генерация выполняется…'))
        self.svg_generate_button.setEnabled(False)
        self.svg_cancel_button.setEnabled(True)
        self.svg_open_button.setEnabled(False)
        self.svg_progress.setVisible(True)
        self.set_message(T('Генерация Unlimited-SVG…'))
        self.image_tool_process.setWorkingDirectory(str(Path.home()))
        process_environment = QProcessEnvironment()
        for key, value in child_environment.items():
            process_environment.insert(str(key), str(value))
        self.image_tool_process.setProcessEnvironment(process_environment)
        self.image_tool_process.start(command[0], command[1:])

    def read_svg_stdout(self):
        if not hasattr(self, 'image_tool_process'):
            return
        data = bytes(self.image_tool_process.readAllStandardOutput())
        if not data:
            return
        if len(self.svg_output_buffer) + len(data) > 50 * 1024 * 1024:
            self.svg_log.appendPlainText(T('Ответ превысил лимит 50 MiB; генерация остановлена.'))
            self.svg_cancelled = True
            self.image_tool_process.kill()
            return
        self.svg_output_buffer.extend(data)

    def read_svg_stderr(self):
        if not hasattr(self, 'image_tool_process'):
            return
        data = bytes(self.image_tool_process.readAllStandardError())
        if data:
            text = data.decode('utf-8', errors='replace').strip()
            if text:
                self.svg_log.appendPlainText(text)

    def image_tool_error(self, error):
        message = self.image_tool_process.errorString()
        self.svg_log.appendPlainText('QProcess: ' + message)
        if error == QProcess.ProcessError.FailedToStart:
            self.svg_status_label.setText(T('Не удалось запустить генерацию'))
            self.svg_generate_button.setEnabled(True)
            self.svg_cancel_button.setEnabled(False)
            self.svg_progress.setVisible(False)
            self.set_message(T('Ошибка запуска Unlimited-SVG'))

    def image_tool_finished(self, exit_code, exit_status):
        self.read_svg_stdout()
        self.read_svg_stderr()
        self.svg_generate_button.setEnabled(True)
        self.svg_cancel_button.setEnabled(False)
        self.svg_progress.setVisible(False)
        if getattr(self, 'svg_cancelled', False):
            self.svg_status_label.setText(T('Запрошена остановка…'))
            return
        if exit_code != 0 or exit_status != QProcess.ExitStatus.NormalExit:
            self.svg_status_label.setText(T('Генерация завершилась с кодом ') + str(exit_code))
            self.set_message(T('Ошибка генерации Unlimited-SVG'))
            self.svg_log.appendPlainText('Process exit code: ' + str(exit_code))
            return
        raw = bytes(self.svg_output_buffer)
        try:
            saved = image_tools.save_svg(self.svg_output_path, raw)
        except Exception as exc:
            raw_path = self.svg_output_path.with_suffix('.raw.txt')
            try:
                raw_path.write_bytes(raw)
                detail = T('Сырой ответ сохранён: ') + str(raw_path)
            except OSError:
                detail = ''
            self.svg_status_label.setText(T('Вывод модели не содержит корректный SVG. ') + detail)
            self.svg_log.appendPlainText(str(exc))
            self.set_message(T('SVG не прошёл проверку XML'))
            return
        self.svg_status_label.setText(T('SVG сохранён: ') + str(saved))
        self.svg_open_button.setEnabled(True)
        self.svg_log.appendPlainText(
            T('Генерация SVG завершена.') + f" ({saved.stat().st_size} bytes)")
        self.set_message(T('SVG сохранён: ') + str(saved))

    def cancel_svg_generation(self):
        if self.image_tool_running():
            self.svg_status_label.setText(T('Запрошена остановка…'))
            self.svg_cancel_button.setEnabled(False)
            self.svg_cancelled = True
            self.image_tool_process.terminate()
            QTimer.singleShot(2000, lambda: self.image_tool_process.kill() if self.image_tool_running() and self.svg_cancelled else None)

    def open_svg_result(self):
        path = self.svg_output_path
        if not path or not path.is_file():
            QMessageBox.warning(self, T('Unlimited-SVG'), T('Файл результата не найден.'))
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            QMessageBox.warning(self, T('Unlimited-SVG'), T('Не удалось открыть файл SVG.'))

    # ---------- Model passports / visual benchmark history ----------
    def build_lab(self):
        w = QScrollArea()
        w.setWidgetResizable(True)
        content = QWidget()
        content.setMinimumHeight(1050)
        layout = QVBoxLayout(content)
        w.setWidget(content)

        intro = QLabel(T('Паспорта моделей: фактические результаты Benchmark v2, история испытаний и телеметрия GPU/RAM. Непроверенные показатели не подменяются оценками.'))
        intro.setWordWrap(True)
        intro.setObjectName('Subheader')
        layout.addWidget(intro)

        controls = QHBoxLayout()
        controls.addWidget(QLabel(T('Профиль модели')))
        self.lab_model_combo = QComboBox()
        self.lab_model_combo.setMinimumWidth(320)
        self.lab_model_combo.currentIndexChanged.connect(self.refresh_lab_dashboard)
        controls.addWidget(self.lab_model_combo, 1)
        controls.addWidget(btn(T('↻ Обновить паспорта'), self.refresh_lab_dashboard))
        controls.addWidget(btn(T('📁 Папка отчётов'), lambda: self.open_url(core.REPORTS.as_uri())))
        layout.addLayout(controls)

        cards = QGridLayout()
        cards.setHorizontalSpacing(8)
        cards.setVerticalSpacing(8)
        self.lab_kpi_labels = {}
        if self._sidebar_preview:
            self.lab_kpi_grid = cards
            self.lab_kpi_widgets = []
            self._lab_kpi_columns = 4
        card_specs = [
            ('generation', T('Генерация'), 'tok/s'),
            ('prompt', T('Обработка промпта'), 'tok/s'),
            ('vram', T('Пиковая VRAM'), 'GiB'),
            ('ram', T('Пиковая RAM'), 'GiB'),
            ('power', T('Средняя мощность GPU'), 'W'),
            ('temperature', T('Максимальная температура'), '°C'),
            ('context', T('Проверенный контекст'), T('токенов')),
            ('mtp', T('MTP acceptance'), '%'),
        ]
        for index, (key, title, unit) in enumerate(card_specs):
            card = QGroupBox(title)
            card_layout = QVBoxLayout(card)
            value = QLabel('—')
            value.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            value.setStyleSheet(theme_css('font-size:22px;font-weight:700;color:#e9f0fb;'))
            sub = QLabel(unit)
            sub.setObjectName('Subheader')
            card_layout.addWidget(value)
            card_layout.addWidget(sub)
            self.lab_kpi_labels[key] = value
            cards.addWidget(card, index // 4, index % 4)
            if self._sidebar_preview:
                self.lab_kpi_widgets.append(card)
        layout.addLayout(cards)

        middle = QHBoxLayout()
        profile_box = QGroupBox(T('Конфигурация и вычислительный backend'))
        profile_layout = QVBoxLayout(profile_box)
        self.lab_profile_info = QPlainTextEdit()
        self.lab_profile_info.setReadOnly(True)
        self.lab_profile_info.setMinimumHeight(185)
        self.lab_profile_info.setMaximumHeight(230)
        profile_layout.addWidget(self.lab_profile_info)
        if self._sidebar_preview:
            profile_container = QWidget()
            profile_container_layout = QVBoxLayout(profile_container)
            profile_container_layout.setContentsMargins(0, 0, 0, 0)
            self.add_view_disclosure(profile_container_layout, profile_box, 'Конфигурация и backend')
            profile_container_layout.addStretch()
            middle.addWidget(profile_container, 1)
        else:
            middle.addWidget(profile_box, 1)

        chart_box = QGroupBox(T('Телеметрия выбранного испытания'))
        chart_layout = QVBoxLayout(chart_box)
        chart_controls = QHBoxLayout()
        chart_controls.addWidget(QLabel(T('Показатель')))
        self.lab_metric_combo = QComboBox()
        for key, label in (
            ('gpu_percent', T('Загрузка GPU')),
            ('vram_mib', T('VRAM')),
            ('ram_gib', T('RAM')),
            ('power_w', T('Мощность')),
            ('temperature_c', T('Температура')),
        ):
            self.lab_metric_combo.addItem(label, key)
        self.lab_metric_combo.currentIndexChanged.connect(self.update_lab_plot_metric)
        chart_controls.addWidget(self.lab_metric_combo, 1)
        chart_layout.addLayout(chart_controls)
        self.lab_chart = TelemetryPlot()
        chart_layout.addWidget(self.lab_chart, 1)
        middle.addWidget(chart_box, 2)
        layout.addLayout(middle)

        history_box = QGroupBox(T('История испытаний'))
        history_layout = QVBoxLayout(history_box)
        self.lab_history = QTableWidget(0, 9)
        self.lab_history.setHorizontalHeaderLabels([
            T('Дата'), T('Модель'), T('Тест'), T('Статус'), T('Генерация, tok/s'),
            T('Prompt, tok/s'), T('VRAM, GiB'), T('RAM, GiB'), T('Время, с')
        ])
        self.lab_history.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.lab_history.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.lab_history.setSortingEnabled(False)
        self.lab_history.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.lab_history.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for column in range(2, 9):
            self.lab_history.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.lab_history.setMinimumHeight(230)
        self.lab_history.itemSelectionChanged.connect(self.update_lab_selection)
        history_layout.addWidget(self.lab_history)
        history_actions = QHBoxLayout()
        history_actions.addWidget(btn(T('⇄ Сравнить две записи'), self.compare_lab_records))
        history_actions.addWidget(btn(T('Повторить эксперимент'), self.restore_lab_experiment))
        history_actions.addWidget(btn(T('Открыть папку выбранного отчёта'), self.open_lab_report))
        history_actions.addStretch()
        history_layout.addLayout(history_actions)
        if self._sidebar_preview:
            hint = QLabel(T('Выберите две записи через Ctrl для сравнения. Сначала качество, затем наблюдаемые ресурсы и скорость.'))
            hint.setWordWrap(True)
            history_layout.addWidget(hint)
            history_layout.addWidget(self.build_lab_comparison_view())
        self.lab_detail = QPlainTextEdit()
        self.lab_detail.setReadOnly(True)
        self.lab_detail.setMinimumHeight(100)
        self.lab_detail.setMaximumHeight(175)
        history_layout.addWidget(self.lab_detail)
        layout.addWidget(history_box)
        return w

    @staticmethod
    def _lab_number(value, decimals=1):
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return '—'
        return f'{value:.{decimals}f}'

    @staticmethod
    def _lab_time(value):
        if not value:
            return '—'
        try:
            from datetime import datetime
            return datetime.fromisoformat(str(value).replace('Z', '+00:00')).astimezone().strftime('%d.%m.%Y %H:%M')
        except (ValueError, TypeError, OverflowError):
            return str(value)[:19]

    def selected_lab_records(self):
        if not hasattr(self, 'lab_history'):
            return []
        rows = sorted({index.row() for index in self.lab_history.selectedIndexes()})
        records = []
        for row in rows:
            item = self.lab_history.item(row, 0)
            record = item.data(Qt.ItemDataRole.UserRole) if item else None
            if isinstance(record, dict):
                records.append(record)
        return records

    def refresh_lab_dashboard(self, *_):
        if not hasattr(self, 'lab_model_combo'):
            return
        profiles = [
            item for item in (core.config() or {}).get('models', [])
            if isinstance(item, dict) and item.get('id')
        ]
        signature = tuple((p.get('id'), p.get('name'), p.get('context'), p.get('backend'))
                          for p in profiles)
        if signature != getattr(self, '_lab_profile_signature', None):
            previous = self.lab_model_combo.currentData()
            self.lab_model_combo.blockSignals(True)
            self.lab_model_combo.clear()
            self.lab_model_combo.addItem(T('Все модели'), '__all__')
            for profile in profiles:
                self.lab_model_combo.addItem(
                    f"{profile.get('name') or profile['id']} · {profile['id']}",
                    str(profile['id']),
                )
            preferred = previous if previous and previous != '__all__' else self.selected_alias()
            if not preferred and profiles:
                preferred = str(profiles[0]['id'])
            index = self.lab_model_combo.findData(preferred) if preferred else 0
            self.lab_model_combo.setCurrentIndex(max(0, index))
            self.lab_model_combo.blockSignals(False)
            self._lab_profile_signature = signature

        self.lab_records = model_dashboard.load_records(core.REPORTS)
        selected_alias = self.lab_model_combo.currentData() or '__all__'
        visible = self.lab_records if selected_alias == '__all__' else [
            record for record in self.lab_records if record.get('alias') == selected_alias
        ]

        self.lab_history.blockSignals(True)
        self.lab_history.clearSelection()
        self.lab_history.setRowCount(len(visible))
        for row, record in enumerate(visible):
            metrics = model_dashboard.extract_metrics(record)
            vram = metrics.get('vram_peak_mib')
            values = [
                self._lab_time(record.get('timestamp')),
                record.get('name') or record.get('alias'),
                record.get('kind'),
                record.get('status'),
                self._lab_number(metrics.get('generation_tps')),
                self._lab_number(metrics.get('prompt_tps')),
                self._lab_number(vram / 1024 if isinstance(vram, (int, float)) else None),
                self._lab_number(metrics.get('ram_peak_gib')),
                self._lab_number(record.get('elapsed_s')),
            ]
            for column, value in enumerate(values):
                item = cell(value)
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, record)
                if column == 3:
                    suites = (record.get('summary') or {}).get('suites') or {}
                    suite_states = {
                        str(value.get('status', '')).upper()
                        for value in suites.values() if isinstance(value, dict)
                    }
                    has_suite_failure = bool(suite_states & {
                        'FAIL', 'FAILED', 'ERROR', 'TIMEOUT', 'CANCELLED',
                        'COMPILE_FAILED', 'REVIEW_REQUIRED'
                    })
                    if record.get('status') in ('completed_with_errors', 'partial') or has_suite_failure:
                        color = COLORS['warn']
                    elif record.get('status') in ('completed', 'PASS'):
                        color = COLORS['good']
                    else:
                        color = COLORS['bad']
                    item.setForeground(QBrush(QColor(theme_color(color))))
                self.lab_history.setItem(row, column, item)
        self.lab_history.blockSignals(False)
        self.clear_lab_comparison_view()

        if visible:
            self.render_lab_passport(str(selected_alias), visible[0])
        else:
            self.render_lab_passport(str(selected_alias), None)

    def render_lab_passport(self, alias, record):
        summary = (record.get('summary') or {}) if record else {}
        run_profile = summary.get('profile') if isinstance(summary.get('profile'), dict) else None
        current_profile = self.profile_lookup(alias) if alias and alias != '__all__' else None
        profile = run_profile or current_profile
        backend_info = summary.get('backend') if isinstance(summary.get('backend'), dict) else {}
        metrics = model_dashboard.extract_metrics(record) if record else {}

        def set_card(key, value):
            self.lab_kpi_labels[key].setText(value)

        set_card('generation', self._lab_number(metrics.get('generation_tps')))
        set_card('prompt', self._lab_number(metrics.get('prompt_tps')))
        vram = metrics.get('vram_peak_mib')
        set_card('vram', self._lab_number(vram / 1024 if isinstance(vram, (int, float)) else None))
        set_card('ram', self._lab_number(metrics.get('ram_peak_gib')))
        set_card('power', self._lab_number(metrics.get('power_avg_w')))
        set_card('temperature', self._lab_number(metrics.get('temperature_peak_c')))
        context = metrics.get('verified_context_tokens')
        set_card('context', f'{int(context):,}'.replace(',', ' ') if isinstance(context, (int, float)) else '—')
        rate = metrics.get('mtp_acceptance_rate')
        draft = metrics.get('mtp_draft_tokens')
        accepted = metrics.get('mtp_accepted_tokens')
        if rate is not None:
            set_card('mtp', f'{rate * 100:.1f}%')
        elif draft is not None or accepted is not None:
            set_card('mtp', f'{self._lab_number(accepted, 0)}/{self._lab_number(draft, 0)}')
        else:
            set_card('mtp', T('Нет данных'))

        lines = []
        if profile:
            try:
                resolved_backend = backend_manager.resolve(profile=profile)
            except Exception:
                resolved_backend = None
            backend_name = backend_info.get('name') or (
                resolved_backend.get('name') if resolved_backend else '—')
            backend_id = backend_info.get('id') or (
                resolved_backend.get('id') if resolved_backend else profile.get('backend', 'upstream'))
            server_bin = backend_info.get('server_bin') or (
                resolved_backend.get('server_bin') if resolved_backend else '—')
            snapshot_label = T('Снимок конфигурации запуска') if run_profile else T('Текущая конфигурация профиля')
            lines.extend([
                snapshot_label,
                f"{T('Модель')}: {(record or {}).get('name') or profile.get('name') or (current_profile or {}).get('name') or alias} · {(record or {}).get('alias') or alias}",
                f"GGUF: {profile.get('path') or profile.get('match') or '—'}",
                f"Backend: {backend_name} ({backend_id})",
                f"llama-server: {server_bin}",
                f"GPU: {profile.get('gpu') or T('авто')} · {T('Контекст')}: {profile.get('context', '—')}",
                f"ngl={profile.get('ngl', 'default')} · CPU MoE={profile.get('n_cpu_moe', 'default')}",
                f"Batch/UBatch={profile.get('batch', 'default')}/{profile.get('ubatch', 'default')} · Parallel={profile.get('parallel', 'default')}",
                f"Flash Attention={'ON' if profile.get('flash_attn', True) else 'OFF'} · KV в RAM={'да' if profile.get('no_kv_offload', False) else 'нет'}",
                f"KV Cache K/V={profile.get('cache_type_k', 'default')}/{profile.get('cache_type_v', 'default')} · Jinja={'ON' if profile.get('jinja', True) else 'OFF'}",
                f"Reasoning off={'да' if profile.get('reasoning_off', False) else 'нет'} · Thinking off={'да' if profile.get('thinking_off', False) else 'нет'}",
                f"MMProj: {profile.get('mmproj') or '—'} · image_min_tokens={profile.get('image_min_tokens', 'default')}",
                f"Sampling: {profile.get('sampling') or 'default'}",
            ])
            mtp_sources = list(backend_info.get('mtp_configuration_sources') or [])
            if not mtp_sources:
                extra = (current_profile or {}).get('extra_args') or []
                extra_text = extra if isinstance(extra, str) else ' '.join(str(value) for value in extra)
                if 'draft-mtp' in str(extra_text).lower():
                    mtp_sources.append('--spec-type draft-mtp')
                try:
                    current_backend = backend_manager.resolve(profile=current_profile or profile)
                    backend_env = current_backend.get('env', {})
                except Exception:
                    backend_env = {}
                if str(backend_env.get('BONSAI_SPECULATIVE', '')).strip().lower() in ('1', 'true', 'yes', 'on'):
                    mtp_sources.append('BONSAI_SPECULATIVE')
                if 'draft-mtp' in str(backend_env.get('LLAMA_ARG_SPEC_TYPE', '')).lower():
                    mtp_sources.append('LLAMA_ARG_SPEC_TYPE=draft-mtp')
            lines.append(T('MTP-конфигурация: ') + (', '.join(mtp_sources) if mtp_sources else T('не указана в профиле/backend')))
        else:
            lines.append(T('Все модели') if alias == '__all__' else T('Профиль не найден в models.json'))

        if record:
            if summary.get('experiment'):
                lines.append(T('Экспериментальный снимок, не текущий профиль.'))
            lines.extend([
                '',
                T('Последнее испытание: ') + self._lab_time(record.get('timestamp')),
                T('Статус: ') + str(record.get('status')),
                T('Backend version: ') + str(backend_info.get('version') or T('не зафиксирована в этом отчёте')),
                T('Отчёт: ') + str(record.get('report_dir') or '—'),
            ])
            suites = summary.get('suites') or {}
            if suites:
                lines.append(T('Этапы: ') + ' · '.join(
                    f"{name}={item.get('status', '—')}"
                    for name, item in suites.items() if isinstance(item, dict)
                ))
            mtp_info = summary.get('mtp') or {}
            request_mtp = mtp_info.get('request_timings') or {}
            if request_mtp.get('available'):
                lines.append(
                    T('MTP по Speed timings: ') +
                    f"{request_mtp.get('accepted_tokens')} / {request_mtp.get('draft_tokens')} · " +
                    (f"{request_mtp.get('acceptance_rate') * 100:.1f}%" if request_mtp.get('acceptance_rate') is not None else '—')
                )
            server_mtp = mtp_info.get('server_metrics_delta') or {}
            if server_mtp.get('available'):
                lines.append(
                    T('MTP по счётчикам сервера: ') +
                    f"{server_mtp.get('accepted_tokens')} / {server_mtp.get('draft_tokens')} · " +
                    (f"{server_mtp.get('acceptance_rate') * 100:.1f}%" if server_mtp.get('acceptance_rate') is not None else '—') +
                    (f" · шагов проверки: {server_mtp.get('drafts')}" if server_mtp.get('drafts') is not None else '')
                )
        else:
            lines.extend(['', T('Для этого профиля пока нет сохранённых испытаний.')])
        self.lab_profile_info.setPlainText('\n'.join(lines))
        self.lab_selected_record = record
        samples = model_dashboard.load_telemetry(record.get('telemetry_path')) if record else []
        self.lab_chart.set_samples(samples, self.lab_metric_combo.currentData())

        if record:
            self.lab_detail.setPlainText(
                T('Выбран отчёт: ') + str(record.get('summary_path')) +
                T('\n\nМетрики берутся только из сохранённой телеметрии и JSON-отчёта. Отсутствующее значение означает, что источник его не предоставил; это не нулевой результат.')
            )
        else:
            self.lab_detail.setPlainText(T('После первого Benchmark v2 здесь появятся фактические показатели, графики и история.'))

    def update_lab_plot_metric(self, *_):
        record = self.lab_selected_record if isinstance(getattr(self, 'lab_selected_record', None), dict) else None
        selected = self.selected_lab_records()
        if selected:
            record = selected[0]
        samples = model_dashboard.load_telemetry(record.get('telemetry_path')) if record else []
        self.lab_chart.set_samples(samples, self.lab_metric_combo.currentData())

    def build_lab_comparison_view(self):
        self.lab_comparison_box = QGroupBox(T('Сравнение двух испытаний'))
        layout = QVBoxLayout(self.lab_comparison_box)
        self.lab_compare_names = QLabel('')
        self.lab_compare_names.setTextFormat(Qt.TextFormat.PlainText)
        self.lab_compare_names.setWordWrap(True)
        layout.addWidget(self.lab_compare_names)
        self.lab_compare_verdict = QLabel('')
        self.lab_compare_verdict.setTextFormat(Qt.TextFormat.PlainText)
        self.lab_compare_verdict.setWordWrap(True)
        self.lab_compare_verdict.setObjectName('Subheader')
        layout.addWidget(self.lab_compare_verdict)
        self.lab_compare_quality = QTableWidget(0, 3)
        self.lab_compare_quality.setHorizontalHeaderLabels([T('Проверка качества'), 'A', 'B'])
        self.lab_compare_metrics = QTableWidget(0, 4)
        self.lab_compare_metrics.setHorizontalHeaderLabels([T('Наблюдаемый показатель'), 'A', 'B', 'B − A'])
        for table in (self.lab_compare_quality, self.lab_compare_metrics):
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
            table.setSortingEnabled(False)
            table.verticalHeader().hide()
            header = table.horizontalHeader()
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            for column in range(1, table.columnCount()):
                header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
            table.setMinimumHeight(215 if table is self.lab_compare_quality else 270)
            layout.addWidget(table)
        hint = QLabel(T('Разность B − A — наблюдение, не рейтинг. MTP: разность в процентных пунктах. Подробности конфигурации ниже.'))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.lab_comparison_box.hide()
        return self.lab_comparison_box

    def clear_lab_comparison_view(self):
        if hasattr(self, 'lab_comparison_box'):
            self.lab_comparison_box.hide()
            self.lab_compare_quality.setRowCount(0)
            self.lab_compare_metrics.setRowCount(0)
            self.lab_compare_names.clear()
            self.lab_compare_verdict.clear()

    def render_lab_comparison_view(self, first, second, quality, a, b, verdict, reasons):
        if not hasattr(self, 'lab_comparison_box'):
            return
        names = []
        for label, record in (('A', first), ('B', second)):
            names.append(f"{label}: {record.get('name') or record.get('alias')} · "
                         f"{self._lab_time(record.get('timestamp'))} · {record.get('kind')}")
        self.lab_compare_names.setText('\n'.join(names))
        self.lab_compare_verdict.setText('\n'.join([verdict, *reasons]))
        rows = []
        for key, left, right in quality['rows']:
            values = []
            for record, status in ((first, left), (second, right)):
                state, score = ui_compare_view.quality_cell(record, key, status)
                name = T(model_dashboard.STATUS_TITLES.get(state, state))
                values.append(name + (' · ' + score if score is not None else ''))
            rows.append((T(model_dashboard.STAGE_TITLES.get(key, key)), *values))
        for table, data in ((self.lab_compare_quality, rows),
                            (self.lab_compare_metrics, ui_compare_view.metric_rows(a, b))):
            table.setRowCount(len(data))
            for row, values in enumerate(data):
                for column, value in enumerate(values):
                    item = QTableWidgetItem(T(value) if column == 0 else value)
                    item.setToolTip(item.text())
                    table.setItem(row, column, item)
        self.lab_comparison_box.show()

    def update_lab_selection(self):
        selected = self.selected_lab_records()
        if len(selected) != 2:
            self.clear_lab_comparison_view()
        if len(selected) == 1:
            record = selected[0]
            self.render_lab_passport(str(record.get('alias') or '__all__'), record)
        elif len(selected) == 2:
            self.compare_lab_records()
        elif self._sidebar_preview:
            self.lab_detail.setPlainText(T('Выберите две записи для сравнения.') if selected else '')

    def compare_lab_records(self):
        selected = self.selected_lab_records()
        if len(selected) != 2:
            QMessageBox.information(self, T('Сравнение'), T('Выбери ровно две записи истории (Ctrl + щелчок).'))
            return
        first, second = sorted(selected, key=lambda item: str(item.get('timestamp') or ''))
        a = model_dashboard.extract_metrics(first)
        b = model_dashboard.extract_metrics(second)
        lines = [
            T('СРАВНЕНИЕ ЗАПИСЕЙ'),
            f"A: {first.get('name') or first.get('alias')} · {first.get('kind')} · {self._lab_time(first.get('timestamp'))}",
            f"B: {second.get('name') or second.get('alias')} · {second.get('kind')} · {self._lab_time(second.get('timestamp'))}",
            T('Тип испытания совпадает: ') + ('да' if first.get('kind') == second.get('kind') else 'НЕТ — результаты не полностью сопоставимы'),
            '',
        ]
        quality = experiment_comparison.compare(first, second)
        verdicts = {
            'not_comparable': T('Недостаточно сопоставимых данных для вывода о качестве'),
            'tradeoff': T('Компромисс: разные сильные стороны, победитель не определён'),
            'a_quality': T('A лучше по измеренным проверкам качества'),
            'b_quality': T('B лучше по измеренным проверкам качества'),
            'equal_quality': T('Равенство по измеренным проверкам качества'),
        }
        reasons = {
            'different_kind': T('Нужны два отчёта Benchmark v2'),
            'different_model': T('Разные модели'),
            'incomplete_run': T('Испытание не завершено'),
            'reused_runtime': T('Использован существующий сервер'),
            'missing_conditions': T('Нет снимка условий теста'),
            'different_conditions': T('Различаются условия теста'),
            'missing_profile': T('Нет идентификатора весов'),
            'different_profile': T('Различаются веса или базовые параметры'),
            'missing_backend': T('Версия backend не подтверждена'),
            'different_backend': T('Различаются backend'),
            'incomplete_quality': T('Не завершены или несопоставимы проверки качества'),
        }
        verdict = verdicts[quality['verdict']]
        reason_lines = ['• ' + reasons[reason] for reason in quality['reasons']]
        self.render_lab_comparison_view(first, second, quality, a, b, verdict, reason_lines)
        lines.append(verdict)
        lines.extend(reason_lines)
        lines.extend(f"{key}: {left or '—'} → {right or '—'}"
                     for key, left, right in quality['rows'])
        lines.extend(['', T('Ресурсы и скорость (наблюдения, не оценка качества)')])
        comparisons = [
            ('generation_tps', T('Генерация, tok/s')),
            ('prompt_tps', T('Обработка промпта, tok/s')),
            ('vram_peak_mib', T('Пиковая VRAM, MiB')),
            ('ram_peak_gib', T('Пиковая RAM, GiB')),
            ('power_avg_w', T('Средняя мощность, W')),
            ('temperature_peak_c', T('Максимальная температура, °C')),
            ('verified_context_tokens', T('Проверенный контекст, токенов')),
            ('mtp_acceptance_rate', T('MTP acceptance')),
        ]
        for key, label in comparisons:
            left, right = a.get(key), b.get(key)
            if isinstance(left, (int, float)) and isinstance(right, (int, float)):
                delta = right - left
                percent = (delta / abs(left) * 100) if left else None
                suffix = f" ({percent:+.1f}%)" if percent is not None else ''
                lines.append(f"{label}: {left:.3f} → {right:.3f} ({delta:+.3f}){suffix}")
            else:
                lines.append(f"{label}: {self._lab_number(left)} → {self._lab_number(right)}")
        first_summary = first.get('summary') or {}
        second_summary = second.get('summary') or {}
        first_profile = first_summary.get('profile') if isinstance(first_summary.get('profile'), dict) else None
        second_profile = second_summary.get('profile') if isinstance(second_summary.get('profile'), dict) else None
        lines.extend(['', T('Изменения конфигурации') + ':'])
        if first_profile is not None and second_profile is not None:
            config_keys = (
                'context', 'gpu', 'backend', 'ngl', 'n_cpu_moe', 'parallel', 'batch',
                'ubatch', 'flash_attn', 'no_kv_offload', 'cache_type_k', 'cache_type_v',
                'jinja', 'reasoning_off', 'thinking_off', 'mmproj', 'image_min_tokens', 'sampling',
                *experiments.PLACEMENT_FIELDS,
            )
            changes = []
            for key in config_keys:
                left, right = first_profile.get(key), second_profile.get(key)
                if left != right:
                    changes.append(f"{key}: {left if left is not None else '—'} → {right if right is not None else '—'}")
            first_backend = first_summary.get('backend') or {}
            second_backend = second_summary.get('backend') or {}
            for key in ('id', 'server_bin', 'version', 'mtp_configuration_sources'):
                left, right = first_backend.get(key), second_backend.get(key)
                if left != right:
                    changes.append(f"backend.{key}: {left if left is not None else '—'} → {right if right is not None else '—'}")
            lines.extend(changes or [T('Конфигурация не изменилась по сохранённым полям.')])
        else:
            lines.append(T('Снимки конфигурации недоступны для одной или обеих записей.'))
        lines.extend([
            '',
            T('Сравнение показывает разницу сохранённых измерений. Для строгого вывода проверь одинаковый тип теста, промпт, бюджет, backend и настройки профиля.')
        ])
        self.lab_detail.setPlainText('\n'.join(lines))

    def open_lab_report(self):
        selected = self.selected_lab_records()
        record = selected[0] if selected else getattr(self, 'lab_selected_record', None)
        if not isinstance(record, dict) or not record.get('report_dir'):
            return
        path = Path(record['report_dir'])
        if path.is_dir():
            self.open_url(path.as_uri())

    # ---------- Settings tab ----------
    # ---------- Profile editor ----------
    def profile_lookup(self, alias):
        return next((p for p in self.cfg.get('models',[]) if p.get('id') == alias), None)

    def change_theme_preference(self, *_):
        mode = ui_theme.normalize(self.theme_combo.currentData())
        self._view_preferences.setValue(ui_theme.SETTINGS_KEY, mode)
        self._view_preferences.sync()
        if self._view_preferences.status() != QSettings.Status.NoError:
            self.theme_status.setText(T('Не удалось сохранить тему интерфейса.'))
            return
        self._theme_preference = mode
        self.theme_status.setText(T('Тема будет применена при следующем запуске.')
                                  if mode != self._applied_theme_preference else T('Тема уже применена.'))

    def build_settings(self):
        w = QScrollArea()
        w.setWidgetResizable(True)
        content = QWidget()
        l = QVBoxLayout(content)
        w.setWidget(content)
        self.settings_scroll = w
        self.settings_wheel_guard = SettingsWheelGuard(w)
        if self._sidebar_preview:
            appearance = QGroupBox(T('Внешний вид'))
            appearance_layout = QFormLayout(appearance)
            self.theme_combo = QComboBox()
            for mode, label in (('system', 'Системная тема'), ('dark', 'Тёмная тема'), ('light', 'Светлая тема')):
                self.theme_combo.addItem(T(label), mode)
            self.theme_combo.setCurrentIndex(self.theme_combo.findData(self._theme_preference))
            self.theme_status = QLabel(T('Тема уже применена.'))
            self.theme_status.setWordWrap(True)
            appearance_layout.addRow(T('Цветовая тема'), self.theme_combo)
            appearance_layout.addRow(self.theme_status)
            self.theme_combo.currentIndexChanged.connect(self.change_theme_preference)
            l.addWidget(appearance)

        common = QGroupBox(T('Общие настройки программы и хранение данных'))
        grid = QGridLayout(common)
        self.set_inputs = {}
        common_fields = [
            ('android_project',T('Каталог Android-проекта')),('office_dir',T('Каталог Agent Office')),
            ('office_url','URL Agent Office'),('comfy_dir',T('Каталог ComfyUI')),
            ('webui_service',T('Служба WebUI')),('gpu_index',T('GPU для графика nvidia-smi')),
            ('client_workspace',T('Рабочая папка OpenCode / Pi'))
        ]
        for row, (key, label) in enumerate(common_fields):
            grid.addWidget(QLabel(label), row, 0)
            inp = QLineEdit(str(self.settings_data.get(key) or (str(Path.home()) if key == 'client_workspace' else '')))
            self.set_inputs[key] = inp
            if key == 'client_workspace':
                grid.addWidget(inp, row, 1, 1, 2)
                grid.addWidget(slim_btn(T('Обзор…'), self.browse_client_workspace), row, 3)
            else:
                grid.addWidget(inp, row, 1, 1, 3)

        retain_row = len(common_fields)
        grid.addWidget(QLabel(T('Хранить логи, дней (0 = без удаления)')), retain_row, 0)
        self.logs_retention = QSpinBox(); self.logs_retention.setRange(0, 3650)
        self.logs_retention.setValue(int(self.settings_data.get('logs_retention_days', 30)))
        grid.addWidget(self.logs_retention, retain_row, 1)
        grid.addWidget(QLabel(T('Хранить отчёты, дней (0 = без удаления)')), retain_row, 2)
        self.reports_retention = QSpinBox(); self.reports_retention.setRange(0, 3650)
        self.reports_retention.setValue(int(self.settings_data.get('reports_retention_days', 90)))
        grid.addWidget(self.reports_retention, retain_row, 3)

        cleanup_row = retain_row + 1
        grid.addWidget(slim_btn(T('🧹 Очистить старые логи и отчёты'), self.cleanup_old_artifacts), cleanup_row, 0)
        grid.addWidget(slim_btn(T('🧾 Очистить все логи'), self.clear_all_logs, danger=True), cleanup_row, 1)
        grid.addWidget(slim_btn(T('📊 Очистить все отчёты'), self.clear_all_reports, danger=True), cleanup_row, 2)
        grid.addWidget(slim_btn(T('💾 Сохранить настройки программы'), self.save_all_settings, primary=True), cleanup_row, 3)
        grid.addWidget(
            slim_btn(T('🧹 Кэш / логи / резервные копии'), self.open_storage_cleanup),
            cleanup_row + 1, 0, 1, 4)

        auto_row = cleanup_row + 2
        self.cache_auto_enabled = QCheckBox(T('Автоматически очищать кэш каждые'))
        interval = int(self.settings_data.get(cache_scheduler.INTERVAL_KEY, 0) or 0)
        if not 0 <= interval <= cache_scheduler.MAX_HOURS:
            interval = 0
        self.cache_auto_enabled.setChecked(interval > 0)
        self.cache_auto_hours = QSpinBox()
        self.cache_auto_hours.setRange(cache_scheduler.MIN_HOURS,
                                       cache_scheduler.MAX_HOURS)
        self.cache_auto_hours.setValue(interval or 24)
        self.cache_auto_hours.setSuffix(T(' ч'))
        self.cache_auto_hours.setEnabled(interval > 0)
        self.cache_auto_enabled.toggled.connect(self.cache_auto_hours.setEnabled)
        grid.addWidget(self.cache_auto_enabled, auto_row, 0, 1, 2)
        grid.addWidget(self.cache_auto_hours, auto_row, 2)
        grid.addWidget(QLabel(T('Сохрани настройки для применения')), auto_row, 3)
        self.cache_auto_status = QLabel(T(
            'Очистка работает при открытом приложении, включая трей; '
            'после закрытия — при следующем запуске.'))
        self.cache_auto_status.setWordWrap(True)
        self.cache_auto_status.setObjectName('Subheader')
        grid.addWidget(self.cache_auto_status, auto_row + 1, 0, 1, 4)
        l.addWidget(common)

        backend_box = QGroupBox(T('Вычислительные backend'))
        backend_layout = QVBoxLayout(backend_box)
        self.backend_summary = QLabel()
        self.backend_summary.setWordWrap(True)
        backend_layout.addWidget(self.backend_summary)
        backend_actions = QHBoxLayout()
        backend_actions.addWidget(slim_btn(T('Управлять backend…'), self.manage_backends, primary=True))
        backend_actions.addWidget(slim_btn(T('↻ Обновить список backend'), self.refresh_backend_summary))
        backend_actions.addStretch(1)
        backend_layout.addLayout(backend_actions)
        l.addWidget(backend_box)
        self.refresh_backend_summary()

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.setMinimumHeight(500)
        self.editor_split = split
        l.addWidget(split, 1)

        left = QWidget(); lv = QVBoxLayout(left)
        self.settings_tree = QTreeWidget(); self.settings_tree.setColumnCount(2)
        self.settings_tree.setHeaderLabels(['ID',T('Название')])
        self.settings_tree.itemSelectionChanged.connect(self.load_selected_editor_model)
        lv.addWidget(self.settings_tree, 1)
        controls = QHBoxLayout()
        controls.setSpacing(6)
        controls.addWidget(slim_btn(T('＋ Добавить'), self.add_model, primary=True))
        controls.addWidget(slim_btn(T('⧉ Клонировать'), self.clone_model))
        controls.addWidget(slim_btn(T('－ Удалить'), self.delete_model, danger=True))
        controls.addStretch()
        lv.addLayout(controls)
        split.addWidget(left)

        right = QWidget(); rv = QVBoxLayout(right)
        self.editor_tabs = QTabWidget(); self.edit_fields = {}
        self.build_model_editor_form()
        rv.addWidget(self.editor_tabs, 1)
        sr = QHBoxLayout()
        self.autosave_checkbox = QCheckBox(T('Автосохранение профиля'))
        self.autosave_checkbox.setChecked(bool(self.settings_data.get('autosave_profiles', False)))
        self.autosave_checkbox.stateChanged.connect(self.toggle_autosave)
        sr.addWidget(self.autosave_checkbox)
        sr.addWidget(btn(T('💾 Сохранить профиль'), self.save_current_model, True))
        rv.addLayout(sr)
        self.editor_hint = QLabel(T('Изменения профиля не сохранены'))
        self.editor_hint.setObjectName('Subheader'); rv.addWidget(self.editor_hint)
        split.addWidget(right); split.setSizes([360, 840])
        note = QLabel(T('Сохранение не переписывает ~/.pi/agent/models.json. Для Android Pi проверь отдельно contextWindow, maxTokens и API-адрес. Очистка логов не удаляет журналы активных процессов.'))
        note.setWordWrap(True); l.addWidget(note)
        for widget in (*content.findChildren(QSpinBox), *content.findChildren(QDoubleSpinBox),
                       *content.findChildren(QComboBox)):
            self.settings_wheel_guard.watch(widget)
        self.settings_wheel_guard.watch(self.edit_fields['purpose'])
        self.populate_settings_tree()
        if self.settings_tree.topLevelItemCount():
            self.settings_tree.setCurrentItem(self.settings_tree.topLevelItem(0))
        return w

    def refresh_backend_summary(self):
        if not hasattr(self, 'backend_summary'):
            return
        try:
            items = backend_manager.list_backends()
            lines = [
                f"{item['id']} · {item['name']} · {item['server_bin']}"
                for item in items
            ]
            self.backend_summary.setText('\n'.join(lines))
        except Exception as exc:
            self.backend_summary.setText(T('Ошибка конфигурации backend: ') + str(exc))

    def populate_backend_choices(self, selected=None):
        picker = self.edit_fields.get('backend')
        if picker is None:
            return
        if selected is None:
            selected = picker.currentData() or backend_manager.DEFAULT_BACKEND_ID
        blocked = picker.blockSignals(True)
        try:
            picker.clear()
            try:
                items = backend_manager.list_backends()
            except Exception as exc:
                picker.addItem(T('Ошибка конфигурации backend: ') + str(exc), backend_manager.DEFAULT_BACKEND_ID)
                return
            for item in items:
                picker.addItem(f"{item['name']} ({item['id']})", item['id'])
            if selected and picker.findData(selected) < 0:
                picker.addItem(T('⚠ Backend не найден: ') + str(selected), selected)
            index = picker.findData(selected)
            picker.setCurrentIndex(index if index >= 0 else 0)
        finally:
            picker.blockSignals(blocked)
        if hasattr(self, 'editor_strata_note') and not self.editor_loading:
            self.update_editor_backend_ui()

    def manage_backends(self):
        dialog = QDialog(self)
        dialog.setWindowTitle(T('Управление вычислительными backend'))
        dialog.resize(1050, 520)
        layout = QVBoxLayout(dialog)
        note = QLabel(T(
            'Каждый backend запускается в собственном окружении. Каталог бинарника '
            'автоматически добавляется первым в LD_LIBRARY_PATH; дополнительные '
            'каталоги задаются отдельно. Унаследованные LD_*/DYLD_* переменные не используются.'
        ))
        note.setWordWrap(True)
        layout.addWidget(note)

        table = QTableWidget(0, 4)
        table.setHorizontalHeaderLabels([
            'ID', T('Название'), T('llama-server'), T('Доп. каталогов библиотек')
        ])
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(table, 1)

        def reload_table(select_id=None):
            try:
                items = backend_manager.list_backends()
            except Exception as exc:
                QMessageBox.warning(dialog, T('Backend Manager'), str(exc))
                return
            table.setRowCount(0)
            for item in items:
                row = table.rowCount()
                table.insertRow(row)
                id_cell = QTableWidgetItem(item['id'])
                id_cell.setData(Qt.ItemDataRole.UserRole, item['id'])
                table.setItem(row, 0, id_cell)
                table.setItem(row, 1, QTableWidgetItem(item['name']))
                table.setItem(row, 2, QTableWidgetItem(item['server_bin']))
                table.setItem(row, 3, QTableWidgetItem(str(len(item['library_dirs']))))
                if item['id'] == select_id:
                    table.selectRow(row)
            if table.rowCount() and table.currentRow() < 0:
                table.selectRow(0)

        def selected_id():
            row = table.currentRow()
            if row < 0 or table.item(row, 0) is None:
                return None
            return table.item(row, 0).data(Qt.ItemDataRole.UserRole)

        def edit_backend(backend_id=None):
            try:
                current = backend_manager.registry()
            except Exception as exc:
                QMessageBox.warning(dialog, T('Backend Manager'), str(exc))
                return
            if backend_id is None:
                backend_id, ok = QInputDialog.getText(
                    dialog, T('Добавить backend'), T('ID backend (латиница, цифры, . _ -):')
                )
                if not ok:
                    return
                backend_id = backend_id.strip()
                if backend_id in current:
                    QMessageBox.warning(dialog, T('Backend Manager'), T('Такой ID backend уже существует.'))
                    return
                initial = {
                    'id': backend_id,
                    'name': backend_id,
                    'server_bin': '',
                    'library_dirs': [],
                    'env': {},
                }
            else:
                initial = current.get(backend_id)
                if initial is None:
                    return

            editor = QDialog(dialog)
            editor.setWindowTitle(T('Настройка backend: ') + backend_id)
            editor.resize(760, 520)
            form = QFormLayout(editor)
            id_label = QLabel(backend_id)
            form.addRow(T('ID backend'), id_label)

            name_edit = QLineEdit(initial.get('name', backend_id))
            form.addRow(T('Название'), name_edit)

            kind_edit = QComboBox()
            kind_edit.addItem("llama.cpp", "llama")
            kind_edit.addItem("STRATA legacy server.py", "strata")
            kind_edit.addItem("STRATA CLI (runtime manager)", "strata-cli")
            kind_edit.setCurrentIndex(max(0, kind_edit.findData(initial.get("kind", "llama"))))
            kind_edit.setEnabled(backend_id not in (
                backend_manager.DEFAULT_BACKEND_ID, backend_manager.STRATA_CLI_BACKEND_ID
            ))
            form.addRow("Backend type", kind_edit)
            script_edit = QLineEdit(initial.get("server_script", ""))
            script_edit.setPlaceholderText("~/AI/Strata/terminal/serve/server.py")
            form.addRow("STRATA server.py (legacy mode)", script_edit)
            def update_backend_fields(_index=None):
                script_edit.setEnabled(kind_edit.currentData() == "strata")
            kind_edit.currentIndexChanged.connect(update_backend_fields)
            update_backend_fields()

            binary_row = QHBoxLayout()
            binary_edit = QLineEdit(initial.get('server_bin', ''))
            browse_binary = slim_btn(T('Выбрать…'), lambda: None)
            def choose_binary():
                selected, _ = QFileDialog.getOpenFileName(
                    editor, T('Выбрать llama-server'), binary_edit.text() or str(Path.home())
                )
                if selected:
                    binary_edit.setText(selected)
            browse_binary.clicked.connect(choose_binary)
            binary_row.addWidget(binary_edit, 1)
            binary_row.addWidget(browse_binary)
            form.addRow('Исполняемый файл (llama-server / STRATA CLI / Python)', binary_row)

            library_edit = QPlainTextEdit('\n'.join(initial.get('library_dirs', [])))
            library_edit.setPlaceholderText('/path/to/cuda-runtime/lib\n/path/to/cublas/lib')
            library_edit.setMaximumHeight(115)
            form.addRow(T('Дополнительные каталоги библиотек (по одному пути на строку)'), library_edit)

            env_edit = QPlainTextEdit(json.dumps(initial.get('env', {}), ensure_ascii=False, indent=2))
            env_edit.setPlaceholderText('{"CUDA_HOME": "/opt/cuda"}')
            env_edit.setMaximumHeight(130)
            form.addRow(T('Переменные окружения backend (JSON)'), env_edit)

            buttons = QDialogButtonBox(
                QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
            )
            buttons.accepted.connect(editor.accept)
            buttons.rejected.connect(editor.reject)
            form.addRow(buttons)
            if editor.exec() != QDialog.DialogCode.Accepted:
                return

            try:
                env_data = json.loads(env_edit.toPlainText() or '{}')
                updated = backend_manager.registry()
                updated[backend_id] = {
                    'name': name_edit.text().strip(),
                    'kind': kind_edit.currentData(),
                    'server_script': script_edit.text().strip(),
                    'server_bin': binary_edit.text().strip(),
                    'library_dirs': [
                        line.strip() for line in library_edit.toPlainText().splitlines()
                        if line.strip()
                    ],
                    'env': env_data,
                }
                backend_manager.save_registry(updated)
                self.settings_data = core.settings()
                self.populate_backend_choices()
                self.refresh_backend_summary()
                reload_table(backend_id)
            except Exception as exc:
                QMessageBox.warning(editor, T('Ошибка backend'), str(exc))

        def remove_backend():
            backend_id = selected_id()
            if not backend_id:
                return
            if backend_id in (backend_manager.DEFAULT_BACKEND_ID, backend_manager.STRATA_CLI_BACKEND_ID):
                QMessageBox.information(dialog, T('Backend Manager'), T('Upstream и STRATA CLI — встроенные backend, их нельзя удалить.'))
                return
            used = [
                profile.get('id', '?') for profile in self.cfg.get('models', [])
                if (profile.get('backend') or backend_manager.DEFAULT_BACKEND_ID) == backend_id
            ]
            running = [
                alias for alias, state in multi.active_instances().items()
                if state.get('backend_id') == backend_id
            ]
            if used or running:
                details = []
                if used:
                    details.append(T('Профили: ') + ', '.join(used))
                if running:
                    details.append(T('Работающие модели: ') + ', '.join(running))
                QMessageBox.warning(
                    dialog, T('Backend используется'),
                    T('Нельзя удалить backend, пока на него ссылаются профили или процессы.') +
                    '\n' + '\n'.join(details)
                )
                return
            answer = QMessageBox.question(
                dialog, T('Удаление backend'),
                T(f'Удалить backend {backend_id}? Настройки профилей и файлы моделей не изменятся.')
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            try:
                updated = backend_manager.registry()
                updated.pop(backend_id, None)
                backend_manager.save_registry(updated)
                self.settings_data = core.settings()
                self.populate_backend_choices()
                self.refresh_backend_summary()
                reload_table()
            except Exception as exc:
                QMessageBox.warning(dialog, T('Ошибка backend'), str(exc))

        def probe_backend():
            backend_id = selected_id()
            if not backend_id:
                return
            def run_probe():
                result = backend_manager.probe(backend_id)
                caps = ', '.join(key for key, enabled in result['capabilities'].items() if enabled) or T('не обнаружены')
                devices = '\n'.join(result['devices']) or T('Устройства не обнаружены')
                return (
                    f"{result['name']}\n{result['version']}\n"
                    f"CUDA: {'да' if result['cuda_detected'] else 'нет / не определено'}\n"
                    f"{T('Возможности')}: {caps}\n\n{devices}"
                )
            self.async_call(
                T('Проверка backend: ') + backend_id,
                run_probe,
                after=lambda ok, result: QMessageBox.information(dialog, T('Результат проверки backend'), result) if ok else None
            )

        actions = QHBoxLayout()
        actions.addWidget(slim_btn(T('＋ Добавить backend'), lambda: edit_backend()))
        actions.addWidget(slim_btn(T('Редактировать'), lambda: edit_backend(selected_id()) if selected_id() else None))
        actions.addWidget(slim_btn(T('Удалить'), remove_backend, danger=True))
        actions.addWidget(slim_btn(T('Проверить backend'), probe_backend, primary=True))
        actions.addStretch(1)
        actions.addWidget(btn(T('Закрыть'), dialog.accept))
        layout.addLayout(actions)
        reload_table()
        dialog.exec()

    def editor_scroll_tab(self, name, widget):
        # One outer QScrollArea in Settings owns vertical scrolling.
        # Plain pages let their layouts contribute the real minimum height.
        widget.layout().setFormAlignment(Qt.AlignmentFlag.AlignTop)
        self.editor_tabs.addTab(widget, name)

    def editor_backend_kind(self):
        try:
            return backend_manager.resolve(backend_id=self.edit_fields['backend'].currentData())['kind']
        except Exception:
            return 'unknown'

    def update_editor_backend_ui(self, *_):
        ef = self.edit_fields
        kind = self.editor_backend_kind()
        llama = kind == 'llama'
        cli = kind == 'strata-cli'
        native = cli and ef['strata_mode'].currentData() == 'native'
        saved = cli and not native
        for index, visible in enumerate((True, cli, llama, llama, llama)):
            self.editor_tabs.setTabVisible(index, visible)
        for key, visible in {
            'path': llama or cli, 'match': llama, 'extra_args': llama,
            'strata_config': kind == 'strata', 'strata_profile': saved,
            'parallel': llama or native, 'gpu': llama or native or kind == 'strata',
        }.items():
            self.editor_basic_form.setRowVisible(ef[key], visible)
        for key in ('family', 'data_dir', *backend_manager.STRATA_LAUNCH_CHOICES,
                    'vram_reserve', 'deterministic'):
            self.editor_strata_form.setRowVisible(ef['strata_'+key], native)
        self.editor_strata_form.setRowVisible(self.strata_ultra_btn, native)
        self.editor_strata_note.setText(T(
            'Context, Parallel, порт и индекс GPU задаются в общих полях. MEMLOCK: штатное поведение STRATA.'
            if native else 'Параметры готового runtime задаются в STRATA; здесь укажи файл модели, context, порт и при необходимости ID runtime.'))
        self.editor_gpu_label.setText(T('GPU (UUID или индекс)' if llama else 'GPU (индекс)'))
        ef['gpu'].setToolTip(T('Для двух одинаковых GPU рекомендуется полный NVIDIA UUID. Также допустим индекс 0, 1…'
                               if llama else 'STRATA использует числовой индекс GPU (0, 1…) или автоматический выбор.'))
        if getattr(self, '_editor_gpu_kind', None) != kind:
            self.populate_gpu_choices(self.editor_gpu_value())
        self.editor_tabs.updateGeometry()
        self.editor_split.updateGeometry()

    def on_editor_backend_changed(self, *_):
        if not self.editor_loading:
            self.update_editor_backend_ui()

    def build_model_editor_form(self):
        ef=self.edit_fields
        def text(key): ef[key]=QLineEdit(); return ef[key]
        def spin(key,lo,hi,default):
            ef[key]=QSpinBox(); ef[key].setRange(lo,hi); ef[key].setValue(default); return ef[key]
        def dbl(key,lo,hi,default):
            ef[key]=QDoubleSpinBox(); ef[key].setDecimals(3); ef[key].setRange(lo,hi); ef[key].setValue(default); return ef[key]
        def check(key,label): ef[key]=QCheckBox(label); return ef[key]
        def combo(key,items): ef[key]=QComboBox(); ef[key].addItems(items); return ef[key]

        basic=QWidget(); f=QFormLayout(basic)
        self.editor_basic_form = f
        f.addRow('ID / alias',text('id')); f.addRow(T('Название'),text('name'))
        ef['preferred_client'] = QComboBox()
        ef['preferred_client'].addItem(T('Pi — легковесный агент'), 'pi')
        ef['preferred_client'].addItem(T('OpenCode — агент разработки'), 'opencode')
        f.addRow(T('Клиент по умолчанию'), ef['preferred_client'])
        ef['purpose']=QPlainTextEdit(); ef['purpose'].setFixedHeight(64); f.addRow(T('Назначение'),ef['purpose'])
        f.addRow(T('Контекст (токены)'),spin('context',4096,524288,32768))
        f.addRow(T('Порт API'),spin('port',1024,65535,8080))
        f.addRow(T('Параллельные слоты'),spin('parallel',1,64,1))
        ef['backend'] = QComboBox()
        self.populate_backend_choices()
        ef['backend'].setToolTip(T('Выбор движка для этого профиля. Показываются только применимые настройки.'))
        f.addRow(T('Вычислительный backend'), ef['backend'])
        ef['gpu'] = QComboBox()
        ef['gpu'].setEditable(True)
        ef['gpu'].setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        ef['gpu'].setToolTip(T('Для двух одинаковых GPU рекомендуется полный NVIDIA UUID. Также допустим индекс 0, 1…'))
        self.populate_gpu_choices()
        self.editor_gpu_label = QLabel(T('GPU (UUID или индекс)'))
        f.addRow(self.editor_gpu_label, ef['gpu'])
        self.gpu_info=QLabel()
        self.gpu_info.setWordWrap(True)
        self.gpu_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.gpu_info.setText('\n'.join(multi.available_gpu_ids()) or T('GPU не обнаружены через nvidia-smi'))
        self.gpu_info.setToolTip(T('Фактические индексы, имена, UUID и VRAM из nvidia-smi'))
        f.addRow(T('Найденные GPU'),self.gpu_info)
        f.addRow('', btn(T('↻ Обновить список GPU'), self.refresh_gpu_inventory))
        f.addRow(T('Путь к модели (GGUF / STRATA)'),text('path'))
        f.addRow(T('Шаблон GGUF'),text('match'))
        f.addRow('Legacy STRATA config (JSON)', text('strata_config'))
        ef['strata_config'].setToolTip('Только для старого STRATA server.py backend.')
        f.addRow('STRATA runtime profile (optional)', text('strata_profile'))
        ef['strata_profile'].setToolTip('Оставь пустым для автоматического поиска уже сохранённого STRATA launch-профиля по пути модели, context и порту.')
        f.addRow(T('Доп. аргументы llama.cpp'),text('extra_args'))
        self.editor_scroll_tab(T('Основные'),basic)

        native=QWidget(); sf=QFormLayout(native)
        self.editor_strata_form = sf
        ef['strata_mode'] = QComboBox()
        ef['strata_mode'].addItem(T('Готовый runtime (совместимость)'), 'saved')
        ef['strata_mode'].addItem(T('Нативный launch из профиля'), 'native')
        sf.addRow(T('Режим STRATA CLI'), ef['strata_mode'])
        sf.addRow('Family', text('strata_family'))
        sf.addRow(T('Каталог данных STRATA'), text('strata_data_dir'))
        sf.addRow(T('API model ID (необязательно)'), text('strata_api_model'))
        for key, choices in backend_manager.STRATA_LAUNCH_CHOICES.items():
            sf.addRow(key.upper(), combo('strata_' + key, list(choices)))
        sf.addRow('VRAM reserve (MiB)', spin('strata_vram_reserve',0,65536,2048))
        sf.addRow('', check('strata_deterministic','Deterministic'))
        self.editor_strata_note=QLabel()
        self.editor_strata_note.setWordWrap(True); sf.addRow(self.editor_strata_note)
        self.strata_ultra_btn = btn(T('Ultra Quality — применить параметры'), self.apply_strata_ultra_editor)
        sf.addRow('', self.strata_ultra_btn)
        self.editor_scroll_tab('STRATA',native)

        sampling=QWidget(); f=QFormLayout(sampling)
        for key,label,lo,hi,default in [
            ('temp','Temperature',0,5,.7),('top_p','Top P',0,1,.8),('min_p','Min P',0,1,0),
            ('repeat_penalty','Repeat penalty',.5,5,1)]: f.addRow(label,dbl(key,lo,hi,default))
        f.addRow('Top K',spin('top_k',0,1000,20))
        self.editor_scroll_tab('Sampling',sampling)

        memory=QWidget(); f=QFormLayout(memory)
        f.addRow('GPU layers (-ngl)',spin('ngl',0,999,99))
        f.addRow('CPU MoE layers',spin('n_cpu_moe',0,128,0))
        f.addRow('Batch (-b)',spin('batch',1,65536,1024))
        f.addRow('Micro batch (-ub)',spin('ubatch',1,65536,256))
        f.addRow('',check('flash_attn','Flash Attention (-fa on)'))
        f.addRow('',check('no_kv_offload',T('KV cache в RAM (--no-kv-offload)')))
        cache_options=['q8_0','f16','q4_0','q4_1','q5_0','q5_1','iq4_nl']
        f.addRow('KV K',combo('cache_type_k',cache_options))
        f.addRow('KV V',combo('cache_type_v',cache_options))
        self.editor_scroll_tab(T('Память / KV'),memory)

        multi_tab=QWidget(); f=QFormLayout(multi_tab)
        f.addRow('MMProj GGUF',text('mmproj'))
        f.addRow('Image min tokens',spin('image_min_tokens',0,65535,0))
        f.addRow('',check('thinking_off',T('Отключить thinking (если поддерживается)')))
        f.addRow('',check('jinja',T('Использовать --jinja')))
        f.addRow('',check('reasoning_off',T('Использовать --reasoning off')))
        self.editor_scroll_tab(T('Мультимодальность'),multi_tab)

        for widget in ef.values():
            if isinstance(widget,(QLineEdit, QPlainTextEdit)):
                widget.textChanged.connect(self.mark_editor_dirty)
            elif isinstance(widget,(QSpinBox,QDoubleSpinBox)):
                widget.valueChanged.connect(self.mark_editor_dirty)
            elif isinstance(widget,QComboBox):
                widget.currentIndexChanged.connect(self.mark_editor_dirty)
                if widget.isEditable():
                    widget.editTextChanged.connect(self.mark_editor_dirty)
            elif isinstance(widget,QCheckBox):
                widget.stateChanged.connect(self.mark_editor_dirty)
        ef['backend'].currentIndexChanged.connect(self.on_editor_backend_changed)
        ef['strata_mode'].currentIndexChanged.connect(self.on_editor_backend_changed)
        self.update_editor_backend_ui()

    def apply_strata_ultra_editor(self):
        ef=self.edit_fields
        profile=backend_manager.ultra_profile()
        if not self.editor_current_alias:
            return
        self.populate_backend_choices(backend_manager.STRATA_CLI_BACKEND_ID)
        ef['strata_mode'].setCurrentIndex(ef['strata_mode'].findData('native'))
        ef['path'].setText(profile['path'])
        ef['context'].setValue(profile['context'])
        ef['parallel'].setValue(1)
        self.set_editor_gpu('')
        ef['preferred_client'].setCurrentIndex(ef['preferred_client'].findData('opencode'))
        ef['strata_profile'].clear()
        ef['strata_api_model'].clear()
        # Preserve alias and assigned port to avoid collisions when applying to a clone.
        self.set_strata_editor_values(profile['strata_launch'])
        self.update_editor_backend_ui()
        self.mark_editor_dirty()

    def set_strata_editor_values(self, values):
        ef=self.edit_fields
        cfg={**backend_manager.STRATA_ULTRA, **(values or {})}
        for key in ('family','data_dir'):
            ef['strata_'+key].setText(str(cfg[key]))
        for key in backend_manager.STRATA_LAUNCH_CHOICES:
            widget=ef['strata_'+key]
            idx=widget.findText(str(cfg[key]))
            widget.setCurrentIndex(idx if idx >= 0 else 0)
        ef['strata_vram_reserve'].setValue(int(cfg['vram_reserve']))
        ef['strata_deterministic'].setChecked(bool(cfg['deterministic']))

    def populate_gpu_choices(self, selected=''):
        picker = self.edit_fields['gpu']
        kind = self.editor_backend_kind()
        self._editor_gpu_kind = kind
        llama = kind == 'llama'
        blocked = picker.blockSignals(True)
        try:
            picker.clear()
            picker.addItem(T('Авто (llama.cpp выберет GPU)' if llama else 'Авто (STRATA выберет GPU)'), '')
            for entry in multi.gpu_inventory():
                idx, name, uuid, memory = entry['index'], entry['name'], entry['uuid'], entry['memory']
                if llama:
                    picker.addItem(f"GPU {idx}: {name} ({memory}) · {uuid}", uuid)
                    picker.setItemData(picker.count() - 1, T('Назначить только этот GPU по UUID'), Qt.ItemDataRole.ToolTipRole)
                picker.addItem(f"GPU {idx}: {name} ({memory})", str(idx))
            self.set_editor_gpu(selected)
        finally:
            picker.blockSignals(blocked)

    def set_editor_gpu(self, selected):
        picker = self.edit_fields['gpu']
        index = picker.findData(selected)
        if index >= 0:
            picker.setCurrentIndex(index)
            if picker.isEditable():
                picker.setEditText(picker.itemText(index))
        else:
            # Preserve unrecognized values for inspection/validation, never
            # silently redirect an existing profile to a different GPU.
            picker.setEditText(selected)

    def refresh_gpu_inventory(self):
        self.populate_gpu_choices(self.editor_gpu_value())
        self.gpu_info.setText('\n'.join(multi.available_gpu_ids()) or T('GPU не обнаружены через nvidia-smi'))

    def editor_gpu_value(self):
        picker = self.edit_fields['gpu']
        index = picker.currentIndex()
        if index >= 0 and picker.currentText() == picker.itemText(index):
            return str(picker.itemData(index) or '')
        return picker.currentText().strip()

    def populate_settings_tree(self):
        self.settings_tree.clear()
        for p in self.cfg.get('models',[]):
            it=QTreeWidgetItem([p['id'],p.get('name',p['id'])]); it.setData(0,Qt.ItemDataRole.UserRole,p['id'])
            self.settings_tree.addTopLevelItem(it)
        self.settings_tree.header().setSectionResizeMode(0,QHeaderView.ResizeMode.ResizeToContents)
        self.settings_tree.header().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)

    def load_selected_editor_model(self):
        if self.editor_loading: return
        items=self.settings_tree.selectedItems()
        if not items: return
        alias=items[0].data(0,Qt.ItemDataRole.UserRole)
        if self.editor_dirty and self.editor_current_alias and alias!=self.editor_current_alias:
            if not self.confirm_discard_or_save():
                self.editor_loading=True
                self.select_tree_alias(self.settings_tree,self.editor_current_alias)
                self.editor_loading=False
                return
        profile=self.profile_lookup(alias)
        if not profile: return
        self.editor_loading=True
        try:
            ef=self.edit_fields
            def set_line(k,value): ef[k].setText(str(value or ''))
            for k in ('id','name','path','match','mmproj','strata_config','strata_profile'):
                set_line(k,profile.get(k,''))
            current_gpu = str(profile.get('gpu') or '')
            ef['purpose'].setPlainText(profile.get('purpose',''))
            self.populate_backend_choices(str(profile.get('backend') or backend_manager.DEFAULT_BACKEND_ID))
            preferred = client_launcher.preferred_client(profile)
            choice = ef['preferred_client'].findData(preferred)
            ef['preferred_client'].setCurrentIndex(max(choice, 0))
            for key,default in [('context',32768),('port',8080),('ngl',99),('n_cpu_moe',0),('parallel',1),
                                ('batch',1024),('ubatch',256),('image_min_tokens',0)]:
                ef[key].setValue(int(profile.get(key,default) or default) if key not in ('n_cpu_moe','image_min_tokens') else int(profile.get(key,0) or 0))
            sampling=profile.get('sampling',{}) or {}
            for key,default in [('temp',.7),('top_p',.8),('top_k',20),('min_p',0),('repeat_penalty',1)]:
                ef[key].setValue(sampling.get(key,default))
            for key,default in [('flash_attn',True),('no_kv_offload',True),('thinking_off',False),('jinja',True),('reasoning_off',True)]:
                ef[key].setChecked(bool(profile.get(key,default)))
            for key in ('cache_type_k','cache_type_v'):
                idx=ef[key].findText(profile.get(key,'q8_0'))
                ef[key].setCurrentIndex(idx if idx>=0 else 0)
            native=profile.get('strata_launch')
            ef['strata_mode'].setCurrentIndex(ef['strata_mode'].findData('native' if isinstance(native,dict) else 'saved'))
            self.set_strata_editor_values(native if isinstance(native,dict) else None)
            self.update_editor_backend_ui()
            self.set_editor_gpu(current_gpu)
            set_line('strata_api_model',profile.get('strata_api_model',''))
            extra=profile.get('extra_args',[])
            set_line('extra_args', extra if isinstance(extra,str) else ' '.join(extra))
            self.editor_current_alias=alias
            self.editor_dirty=False
            self.editor_hint.setText(T('Профиль загружен · настройки сохранены только после кнопки'))
        finally:
            self.editor_loading=False

    def mark_editor_dirty(self,*_):
        if self.editor_loading or not self.editor_current_alias: return
        self.editor_dirty=True
        self.editor_hint.setText(T('● Есть несохранённые изменения'))
        if self.autosave_checkbox.isChecked(): self.auto_timer.start(800)

    def toggle_autosave(self,*_):
        settings=core.settings(); settings['autosave_profiles']=self.autosave_checkbox.isChecked()
        core.atomic_json(core.SETTINGS,settings); self.settings_data=settings
        if self.autosave_checkbox.isChecked() and self.editor_dirty: self.auto_timer.start(800)

    def auto_save_pending(self):
        if self.editor_dirty and self.autosave_checkbox.isChecked(): self.save_current_model(silent=True)

    def confirm_discard_or_save(self):
        dialog=QMessageBox(self)
        dialog.setWindowTitle(T('Несохранённый профиль'))
        dialog.setText(T('Сохранить изменения перед переключением модели?'))
        yes=dialog.addButton(T('Сохранить'),QMessageBox.ButtonRole.AcceptRole)
        no=dialog.addButton(T('Не сохранять'),QMessageBox.ButtonRole.DestructiveRole)
        cancel=dialog.addButton(T('Отмена'),QMessageBox.ButtonRole.RejectRole)
        dialog.exec()
        if dialog.clickedButton()==yes: return self.save_current_model(silent=True)
        if dialog.clickedButton()==no: self.editor_dirty=False;return True
        return False

    def collect_editor_model(self):
        ef=self.edit_fields
        alias=multi.validate_alias(ef['id'].text().strip())
        original=self.profile_lookup(self.editor_current_alias) or {}
        profile=dict(original)
        backend_id = str(ef['backend'].currentData() or backend_manager.DEFAULT_BACKEND_ID)
        selected_backend = backend_manager.resolve(backend_id=backend_id)
        kind = selected_backend['kind']
        native = kind == 'strata-cli' and ef['strata_mode'].currentData() == 'native'
        fields = ['name', 'purpose']
        if kind == 'llama':
            fields += ['path', 'match', 'mmproj', 'extra_args']
        elif kind == 'strata':
            fields += ['strata_config']
        elif kind == 'strata-cli':
            fields += ['path']
            if not native:
                fields += ['strata_profile']
        for k in fields:
            value=ef[k].toPlainText().strip() if k=='purpose' else ef[k].text().strip()
            profile[k]=value
        profile['gpu'] = '' if kind == 'strata-cli' and not native else self.editor_gpu_value()
        profile['backend'] = backend_id
        profile['id']=alias
        profile['preferred_client'] = str(ef['preferred_client'].currentData())
        if profile['preferred_client'] not in client_launcher.CLIENTS:
            raise ValueError(T('Неподдерживаемый агентный клиент'))
        for k in ('context','port'):
            profile[k]=int(ef[k].value())
        if kind == 'llama' or native:
            profile['parallel']=int(ef['parallel'].value())
        if kind == 'llama':
            for k in ('ngl','n_cpu_moe','batch','ubatch','image_min_tokens'):
                profile[k]=int(ef[k].value())
            for k in ('flash_attn','no_kv_offload','thinking_off','jinja','reasoning_off'):
                profile[k]=ef[k].isChecked()
            for k in ('cache_type_k','cache_type_v'): profile[k]=ef[k].currentText()
            profile['sampling']={k:ef[k].value() for k in ('temp','top_p','top_k','min_p','repeat_penalty')}
        # Validate, but don't require file existence during editing/import.
        multi.port_of(profile); multi.gpu_of(profile)
        if selected_backend.get('kind') == 'strata':
            if not profile['strata_config']:
                raise ValueError('Legacy STRATA config (JSON) is required')
            if profile['gpu'] and not profile['gpu'].isdigit():
                raise ValueError(T('STRATA: выбери числовой индекс GPU, не UUID'))
        elif selected_backend.get('kind') == 'strata-cli':
            if not profile['path']:
                raise ValueError(T('Для STRATA CLI укажи путь к уже установленной модели .strata'))
            profile['strata_api_model']=ef['strata_api_model'].text().strip()
            if native:
                profile['strata_profile'] = ''
                profile['strata_launch']={
                    'family': ef['strata_family'].text().strip(),
                    'data_dir': ef['strata_data_dir'].text().strip(),
                    **{key: ef['strata_'+key].currentText() for key in backend_manager.STRATA_LAUNCH_CHOICES},
                    'vram_reserve': ef['strata_vram_reserve'].value(),
                    'deterministic': ef['strata_deterministic'].isChecked(),
                }
                backend_manager.strata_launch_settings(profile)
                if profile['gpu'] and not profile['gpu'].isdigit():
                    raise ValueError(T('STRATA: выбери числовой индекс GPU, не UUID'))
                if not backend_manager.strata_native_file(profile['path']):
                    raise ValueError(T('STRATA: нужен основной файл .strata, не PLE/MTP/Vision'))
            else:
                profile.pop('strata_launch',None)
        elif not profile['path'] and not profile['match']:
            raise ValueError(T('Укажи путь к GGUF или шаблон для поиска'))
        if selected_backend.get('kind') == 'llama' and profile['ubatch']>profile['batch']:
            raise ValueError(T('Micro batch не может быть больше batch'))
        return profile

    def persist_profiles(self, updated):
        """Never overwrite a newer on-disk profile catalogue with a stale GUI copy."""
        try:
            with resource_scheduler._admission_lock():
                if core.config() != self.cfg:
                    raise RuntimeError(T('models.json изменён извне; открой приложение заново.'))
                model_catalog.save_config(core.MODELS, updated)
            self.cfg = updated
            return True
        except Exception as exc:
            QMessageBox.warning(self, T('Ошибка профиля'), str(exc))
            return False

    def save_current_model(self, silent=False):
        alias=self.editor_current_alias
        if not alias: return False
        try:
            updated=self.collect_editor_model()
            if updated['id']!=alias and multi.inspect(alias).get('managed'):
                raise ValueError(T('Нельзя менять alias работающей модели — сначала останови её'))
            if any(p['id']==updated['id'] and p['id']!=alias for p in self.cfg.get('models',[])):
                raise ValueError(T('Этот ID уже используется'))
            new_models=[updated if p['id']==alias else p for p in self.cfg.get('models',[])]
            if not any(p.get('id') == alias for p in self.cfg.get('models', [])):
                raise ValueError(T('Исходный профиль не найден'))
            obj={**self.cfg,'models':new_models}
            if not self.persist_profiles(obj):
                return False
            self.editor_dirty=False;self.editor_current_alias=updated['id']
            self.populate_settings_tree();self.populate_model_tree()
            self.select_alias_in_trees(updated['id'])
            self.editor_hint.setText(T('✓ Профиль сохранён в models.json'))
            if not silent: QMessageBox.information(self,T('Профиль'),T('Изменения сохранены. Для уже запущенной модели применятся после перезапуска.'))
            return True
        except Exception as exc:
            QMessageBox.warning(self,T('Ошибка профиля'),str(exc))
            return False

    def scan_custom_roots(self, maintenance):
        """Choose multiple existing roots for a single scan; do not persist them."""
        dialog = QDialog(self)
        dialog.setWindowTitle(T('Каталоги сканирования'))
        dialog.resize(760, 420)
        layout = QVBoxLayout(dialog)
        note = QLabel(T('Выбранные каталоги заменяют стандартные только для этой проверки. При ограниченном сканировании удаление отсутствующих профилей недоступно.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        items = QListWidget()
        layout.addWidget(items)
        def add():
            path = QFileDialog.getExistingDirectory(dialog, T('Добавить каталог'), str(core.HOME))
            if path:
                canonical = str(Path(path).resolve())
                if canonical not in [items.item(i).text() for i in range(items.count())]:
                    items.addItem(canonical)
        def remove():
            if items.currentRow() >= 0:
                items.takeItem(items.currentRow())
        row = QHBoxLayout()
        row.addWidget(slim_btn(T('Добавить каталог'), add))
        row.addWidget(slim_btn(T('Удалить из списка'), remove))
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        roots = [items.item(i).text() for i in range(items.count())]
        if not roots or any(not Path(p).is_dir() for p in roots):
            QMessageBox.warning(self, T('Каталоги сканирования'), T('Выбери хотя бы один доступный каталог.'))
            return
        if maintenance:
            self.maintain_model_profiles(roots=roots)
        else:
            self.import_local_models(roots=roots)

    def install_ultra_from_gui(self):
        if self.editor_dirty and not self.confirm_discard_or_save():
            return
        if QMessageBox.question(self, 'STRATA', T('Добавить или обновить стандартный профиль Ultra? Пользовательские настройки сохраняются; модель не запускается.')) != QMessageBox.StandardButton.Yes:
            return
        try:
            with resource_scheduler._admission_lock():
                if core.verified('llama') or any(s.get('alive') or s.get('launch_pending') or
                        s.get('launch_unconfirmed') or s.get('validation_pending') or s.get('state') == 'starting'
                        for s in multi.all_states().values()):
                    raise RuntimeError(T('Сначала останови управляемые модели.'))
                result = backend_manager.install_ultra_profile()
            self.cfg = core.config()
            self.editor_dirty = False
            self.editor_current_alias = None
            self.populate_settings_tree()
            self.populate_model_tree()
            QMessageBox.information(self, 'STRATA', result)
        except Exception as exc:
            QMessageBox.warning(self, 'STRATA', str(exc))

    def maintain_model_profiles(self, *, roots=None):
        """Preview every edit and removal; never modify GGUF files."""
        if self.editor_dirty and not self.confirm_discard_or_save():
            return
        try:
            states = multi.all_states()
            active = [alias for alias, state in states.items()
                      if state.get('managed') and state.get('alive')]
            if active:
                QMessageBox.warning(
                    self, T('Обслуживание профилей'),
                    T('Для безопасного изменения каталога сначала останови '
                      'управляемые модели:\n') + '\n'.join(active))
                return
            # Re-read from disk instead of a possibly stale GUI cache.
            actual = core.config()
            plan = model_maintenance.plan_maintenance(actual, roots=roots)
        except Exception as exc:
            QMessageBox.warning(self, T('Анализ профилей'), str(exc))
            return
        changed = plan['changes']
        suggestions = plan['suggested']
        duplicate = [x for x in suggestions if x['type'] == 'duplicate']
        missing = [x for x in suggestions if x['type'] == 'missing']
        if not changed and not suggestions:
            QMessageBox.information(self, T('Анализ профилей'),
                                    T('Изменений не требуется.') + '\n' +
                                    '\n'.join(plan['warnings'][:10]))
            return
        report_lines = [
            f"GGUF: {plan['found_files']}",
            f"Изменить профилей: {len(changed)}",
            f"Убрать дублирующих профилей: {len(duplicate)}",
            f"Отсутствующих GGUF (только предложение): {len(missing)}",
            "",
        ]
        for item in changed:
            after = item['after']
            report_lines.append(
                f"✎ {item['id']}\n"
                f"    {after.get('name')} — {after.get('purpose')}\n"
                f"    context={after.get('context')} "
                f"ngl={after.get('ngl')} GPU={after.get('gpu') or 'auto'}"
            )
        for item in suggestions:
            report_lines.append(f"⚠ {item['id']}: {item['reason']}")
        for warning in plan['warnings']:
            report_lines.append(f"! {warning}")
        dialog = QDialog(self)
        dialog.setWindowTitle(T('Проверить изменения профилей'))
        dialog.resize(850, 620)
        layout = QVBoxLayout(dialog)
        label = QLabel(T(
            'Изменяются только настройки профилей (models.json). '
            'Файлы GGUF не удаляются, модели не запускаются. '
            'Отсутствующие модели по умолчанию сохраняются.'
        ))
        label.setWordWrap(True)
        layout.addWidget(label)
        preview = QPlainTextEdit()
        preview.setReadOnly(True)
        preview.setPlainText('\n'.join(report_lines))
        layout.addWidget(preview, 1)
        duplicate_box = QCheckBox(T(
            'Удалить только полностью совпадающие профили (файлы не затрагивать)'
        ))
        duplicate_box.setEnabled(bool(duplicate))
        duplicate_box.setChecked(False)
        layout.addWidget(duplicate_box)
        missing_box = QCheckBox(T(
            'Также удалить профили с отсутствующим GGUF (файлы моделей не затрагивать)'
        ))
        missing_box.setEnabled(bool(missing) and roots is None)
        if roots is not None:
            missing_box.setToolTip(T('При ограниченном сканировании удаление отсутствующих профилей недоступно.'))
        missing_box.setChecked(False)
        layout.addWidget(missing_box)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(T('Применить'))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(T('Отмена'))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            # Recheck lifecycle and config under the cooperating admission lock.
            with resource_scheduler._admission_lock():
                if core.verified('llama') or any(s.get('alive') or s.get('launch_pending') or
                        s.get('launch_unconfirmed') or s.get('validation_pending') or s.get('state') == 'starting'
                        for s in multi.all_states().values()):
                    raise RuntimeError(T('Сначала останови управляемые модели.'))
                if core.config() != actual:
                    raise RuntimeError(T('models.json изменён после анализа; запусти проверку снова.'))
                data = model_maintenance.apply_selection(
                    plan, remove_missing=roots is None and missing_box.isChecked(),
                    remove_duplicates=duplicate_box.isChecked())
                if data == actual:
                    return
                backup = model_catalog.save_config(core.MODELS, data)
            self.cfg = data
            self.editor_loading = False
            self.editor_dirty = False
            self.editor_current_alias = None
            self.populate_settings_tree()
            self.populate_model_tree()
            self.set_message(T('Профили обновлены, резервная копия: ') + str(backup))
            QMessageBox.information(
                self, T('Профили обновлены'),
                T('Настройки сохранены. Для новых профилей проверь фактическое '
                  'потребление памяти и успешность запуска CUDA.'))
        except Exception as exc:
            QMessageBox.warning(self, T('Обновление профилей'), str(exc))

    def import_local_models(self, *, roots=None):
        """Preview and import local model folders without touching GGUF."""
        if self.editor_dirty and not self.confirm_discard_or_save():
            return
        try:
            actual = core.config()
            plan = model_catalog.plan_import(actual, roots=roots)
        except Exception as exc:
            QMessageBox.warning(self, T('Поиск GGUF / STRATA'), str(exc))
            return
        if not plan['found']:
            QMessageBox.information(
                self, T('Поиск GGUF / STRATA'),
                T('GGUF / STRATA не обнаружены. Проверь, что диски смонтированы и каталоги доступны.') +
                ('\n' + '\n'.join(plan['missing_roots']) if plan['missing_roots'] else ''))
            return
        new = plan['added']
        if not new:
            QMessageBox.information(
                self, T('Поиск GGUF / STRATA'),
                T(f"Найдено {plan['found']} моделей. Новых профилей нет, ничего не изменено."))
            return
        preview = '\n'.join('• ' + p['name'] + f" (порт {p['port']})" for p in new[:14])
        if len(new) > 14:
            preview += f"\n… и ещё {len(new) - 14}"
        if plan['warnings']:
            preview += '\n\n' + T('Требует проверки:') + '\n' + '\n'.join(plan['warnings'][:5])
        if plan['missing_roots']:
            preview += '\n\n' + T('Каталоги не доступны:') + '\n' + '\n'.join(plan['missing_roots'])
        answer = QMessageBox.question(
            self, T('Импорт локальных GGUF / STRATA'),
            T(f"Обнаружено моделей: {plan['found']}\nУже учтено: {len(plan['existing'])}\n"
              f"Новых профилей: {len(new)}\n\n")
            + preview + '\n\n' +
            T('Существующие профили сохраняются. Файлы моделей не изменяются.\n'
              'Новые модели не запускаются автоматически.\n\nДобавить профили?'),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            with resource_scheduler._admission_lock():
                if core.config() != actual:
                    raise RuntimeError(T('models.json изменён после анализа; запусти проверку снова.'))
                backup = model_catalog.save_config(core.MODELS, plan['config'])
            self.cfg = plan['config']
            self.editor_dirty = False
            self.editor_current_alias = None
            self.populate_settings_tree()
            self.populate_model_tree()
            self.set_message(T(f'Добавлено {len(new)} профилей; резервная копия: {backup or "не нужна"}'))
            QMessageBox.information(
                self, T('Импорт GGUF / STRATA'),
                T(f'Добавлено {len(new)} профилей. Для запуска проверь контекст, GPU и mmproj.'))
        except Exception as exc:
            QMessageBox.warning(self, T('Ошибка сохранения моделей'), str(exc))

    def next_port(self):
        used={int(p.get('port',8080)) for p in self.cfg.get('models',[])}
        for port in range(8081,8400):
            if port not in used and not core.port_open(port): return port
        raise RuntimeError(T('Нет свободного порта для нового профиля'))

    def unique_alias(self,base):
        ids={p['id'] for p in self.cfg.get('models',[])}
        name=base;idx=2
        while name in ids:
            name=f'{base}-{idx}';idx+=1
        return name

    def add_model(self):
        if self.editor_dirty and not self.confirm_discard_or_save(): return
        alias=self.unique_alias('new-model')
        profile={'id':alias,'name':T('Новая модель'),'purpose':T('Укажи назначение'),'context':32768,
                 'port':self.next_port(),'gpu':'','path':'','match':'*.gguf',
                 'preferred_client':'pi',
                 'sampling':{'temp':.7,'top_p':.8,'top_k':20,'min_p':0,'repeat_penalty':1}}
        updated = {**self.cfg, 'models': [*self.cfg['models'], profile]}
        if not self.persist_profiles(updated):
            return
        self.populate_settings_tree();self.populate_model_tree()
        self.select_alias_in_trees(alias)
        ui_routes.navigate(self, 'settings')

    def clone_model(self):
        if self.editor_dirty and not self.confirm_discard_or_save(): return
        items=self.settings_tree.selectedItems()
        if not items:return
        original=self.profile_lookup(items[0].data(0,Qt.ItemDataRole.UserRole))
        if not original:return
        clone=json.loads(json.dumps(original))
        clone['id']=self.unique_alias(original['id']+'-copy')
        clone['name']=original.get('name',original['id'])+T(' (копия)')
        clone['port']=self.next_port()
        updated = {**self.cfg, 'models': [*self.cfg['models'], clone]}
        if not self.persist_profiles(updated):
            return
        self.populate_settings_tree();self.populate_model_tree()
        self.select_alias_in_trees(clone['id'])
        ui_routes.navigate(self, 'settings')
        QMessageBox.information(self,T('Копия модели'),T(f"Создан {clone['id']} на порту {clone['port']}.\nПроверь GPU: сейчас он скопирован из исходного профиля."))

    def delete_model(self):
        items=self.settings_tree.selectedItems()
        if not items:return
        alias=items[0].data(0,Qt.ItemDataRole.UserRole)
        def actual_delete():
            updated = {**self.cfg, 'models': [p for p in self.cfg.get('models', []) if p.get('id') != alias]}
            if not self.persist_profiles(updated):
                return
            self.editor_dirty=False;self.editor_current_alias=None
            self.populate_settings_tree();self.populate_model_tree()
            if self.settings_tree.topLevelItemCount():
                self.settings_tree.setCurrentItem(self.settings_tree.topLevelItem(0))
        state=multi.inspect(alias)
        if state.get('managed') and state.get('alive'):
            answer=QMessageBox.question(self,T('Удаление работающей модели'),
                T(f'Модель {alias} работает. Сначала остановить её, затем удалить профиль?\nРаботающие другие модели не пострадают.'))
            if answer==QMessageBox.StandardButton.Yes:
                self.async_call(T('Остановка перед удалением ')+alias,
                                lambda:multi.stop(alias),
                                after=lambda ok,txt:actual_delete() if ok and not multi.inspect(alias).get('alive') else None)
            return
        if QMessageBox.question(self,T('Удаление'),T(f'Удалить профиль {alias}? GGUF-файл останется на диске.'))==QMessageBox.StandardButton.Yes:
            actual_delete()

    def select_tree_alias(self, tree, alias):
        for i in range(tree.topLevelItemCount()):
            root = tree.topLevelItem(i)
            if root.data(0, Qt.ItemDataRole.UserRole) == alias:
                tree.setCurrentItem(root)
                tree.scrollToItem(root)
                return
            for j in range(root.childCount()):
                child = root.child(j)
                if child.data(0, Qt.ItemDataRole.UserRole) == alias:
                    root.setExpanded(True)
                    tree.setCurrentItem(child)
                    tree.scrollToItem(child)
                    return

    def select_alias_in_trees(self,alias):
        self.select_tree_alias(self.tree,alias)
        self.select_tree_alias(self.settings_tree,alias)

    def open_auto_tune(self):
        self.open_auto_tune_for(self.selected_alias())

    def open_experiment_auto_tune(self):
        self.open_auto_tune_for(self.benchmark_experiment_alias())

    def store_auto_tune_candidate(self, alias, result, original):
        """Populate a test draft automatically without changing selection or launch state."""
        if result.get('status') != 'candidate' or not result.get('changes'):
            return T('AutoTune: требуется ручная проверка, черновик не изменён.')
        if self.benchmark_v2_active or (self.proc and self.proc.state() != QProcess.ProcessState.NotRunning):
            return T('AutoTune: активный тест, черновик не изменён.')
        try:
            draft = experiments.draft_from_candidate(self.profile_lookup(alias), result['alias'],
                                                      result['base'], result['changes'])
        except (ValueError, TypeError, KeyError) as exc:
            return T('AutoTune: черновик не изменён.') + '\n' + str(exc)
        current = self._experiment_drafts.get(alias)
        decision = experiments.automatic_draft_decision(current, draft, original)
        if decision == 'conflict':
            return T('AutoTune: черновик изменился во время расчёта. Ручные изменения сохранены.')
        if decision == 'confirm':
            if QMessageBox.question(self, 'AutoTune',
                    T('Заменить текущий экспериментальный черновик? Основной профиль не изменится.')) != QMessageBox.StandardButton.Yes:
                return T('AutoTune: существующий черновик сохранён.')
            profile = self.profile_lookup(alias)
            if (not profile or experiments.fingerprint(profile) != draft['base']
                    or self._experiment_drafts.get(alias) != original
                    or self.benchmark_v2_active
                    or (self.proc and self.proc.state() != QProcess.ProcessState.NotRunning)):
                return T('AutoTune: черновик не изменён.')
        if decision != 'unchanged':
            self._experiment_drafts[alias] = draft
        if self.benchmark_experiment_alias() == alias:
            self.show_benchmark_experiment()
        return T('AutoTune: параметры автоматически подставлены в тесты. Основной профиль не изменён.')

    def open_auto_tune_for(self, alias):
        if not alias or self._auto_tune_busy:
            return
        if self.benchmark_v2_active or (self.proc and self.proc.state() != QProcess.ProcessState.NotRunning):
            QMessageBox.warning(self, 'AutoTune', T('Сначала заверши текущий тест.'))
            return
        profile = self.profile_lookup(alias)
        if not profile:
            return
        try:
            native = backend_manager.resolve(profile=profile)['kind'] == 'strata-cli'
            maximum = min(524288 if native else 32768, int(profile['context']))
            if maximum < 4096:
                raise ValueError('Invalid saved context')
        except (KeyError, TypeError, ValueError):
            QMessageBox.warning(self, 'AutoTune', T('Проверь контекст сохранённого профиля.'))
            return
        context, ok = QInputDialog.getInt(self, 'AutoTune', T('Контекст для пробной конфигурации'),
                                         maximum if native else min(8192, maximum), 4096, maximum, 1024)
        if not ok:
            return
        reserve, ok = QInputDialog.getInt(self, 'AutoTune', T('Резерв свободной VRAM, MiB'),
                                         2048, 1024, 16384, 256)
        if not ok:
            return
        original_draft = json.loads(json.dumps(self._experiment_drafts.get(alias)))
        self._auto_tune_busy = True
        self.auto_tune_button.setEnabled(False)
        self.experiment_auto_tune_button.setEnabled(False)

        def completed(ok, message):
            # Keep the operation single-flight through any confirmation dialog.
            try:
                if not ok:
                    return
                result = json.loads(message)
                if result.get('status') == 'strata_plan':
                    transfer_status = T('STRATA: проверены планы запуска. Основной профиль и черновик не изменены.')
                else:
                    transfer_status = self.store_auto_tune_candidate(alias, result, original_draft)
                self.set_message(transfer_status)
                self.show_auto_tune_report(alias, result, transfer_status)
            finally:
                self._auto_tune_busy = False
                self.auto_tune_button.setEnabled(True)
                self.experiment_auto_tune_button.setEnabled(True)

        try:
            self.async_call('AutoTune · ' + alias,
                            lambda: json.dumps(auto_tune.recommend(alias, context=context, reserve_mib=reserve),
                                               ensure_ascii=False), after=completed)
        except Exception as exc:
            self._auto_tune_busy = False
            self.auto_tune_button.setEnabled(True)
            self.experiment_auto_tune_button.setEnabled(True)
            QMessageBox.warning(self, 'AutoTune', str(exc))

    def show_auto_tune_report(self, alias, result, transfer_status):
        dialog = QDialog(self)
        dialog.setWindowTitle('AutoTune · ' + alias)
        dialog.resize(720, 500)
        layout = QVBoxLayout(dialog)
        note = QLabel(T('Расчётный вариант, не проверенный запуском. Профиль не изменён. Для подтверждения нужны локальные испытания RAM, VRAM и качества.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        status = QLabel(transfer_status)
        status.setWordWrap(True)
        layout.addWidget(status)
        if result.get('status') == 'strata_plan':
            rows = result['candidates']
            table = QTableWidget(len(rows), 7)
            table.setHorizontalHeaderLabels([T('Вариант'), T('Контекст'), 'KV', 'PLE', 'MTP', T('Резерв MiB'), T('План')])
            for row, candidate in enumerate(rows):
                values = (candidate['name'], candidate['context'], candidate['kv'], candidate['ple'],
                          candidate['mtp'], candidate['vram_reserve'],
                          T('Подтверждён') if candidate['status'] == 'plan_confirmed' else T('Отклонён'))
                for col, value in enumerate(values):
                    item = cell(value)
                    if candidate.get('error'):
                        item.setToolTip(candidate['error'])
                    table.setItem(row, col, item)
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            layout.addWidget(table)
            table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            def transfer():
                index = table.currentRow()
                if index < 0 or rows[index]['status'] != 'plan_confirmed':
                    QMessageBox.warning(dialog, 'AutoTune', T('Выбери подтверждённый вариант.'))
                    return
                try:
                    profile = self.profile_lookup(alias)
                    if not profile or experiments.fingerprint(profile) != result['base']:
                        raise ValueError(T('Исходный профиль изменился. Повтори AutoTune.'))
                    changes = experiments.changes_between(profile, rows[index]['profile'])
                    if not changes:
                        QMessageBox.information(dialog, 'AutoTune', T('Вариант совпадает с сохранённым профилем.'))
                        return
                    draft = experiments.draft_from_candidate(profile, alias, result['base'], changes)
                    if self.import_experiment_draft(alias, draft):
                        dialog.accept()
                except (ValueError, TypeError, KeyError) as exc:
                    QMessageBox.warning(dialog, 'AutoTune', str(exc))
            layout.addWidget(btn(T('Использовать выбранный вариант в тестах'), transfer))
            def queue_plans():
                try:
                    profile = self.profile_lookup(alias)
                    if not profile or experiments.fingerprint(profile) != result['base']:
                        raise ValueError(T('Исходный профиль изменился. Повтори AutoTune.'))
                    entries = [{'name': row['name'], 'base': result['base'],
                                'changes': experiments.changes_between(profile, row['profile'])}
                               for row in rows if row['status'] == 'plan_confirmed']
                    dialog.accept()
                    self.open_experiment_queue(alias=alias, candidates=entries)
                except (ValueError, TypeError, KeyError) as exc:
                    QMessageBox.warning(dialog, 'AutoTune', str(exc))
            layout.addWidget(btn(T('Испытать подтверждённые варианты'), queue_plans))
            warning = QLabel(T('План не подтверждает фактическую скорость, качество и использование VRAM.'))
            warning.setWordWrap(True)
            layout.addWidget(warning)
        elif result['changes'] is None:
            warning = QLabel(T('Движок вернул дополнительные параметры размещения. Требуется ручная проверка; частичный перенос запрещён.'))
            warning.setWordWrap(True)
            layout.addWidget(warning)
        else:
            table = QTableWidget(len(result['changes']), 3)
            table.setHorizontalHeaderLabels([T('Параметр'), T('Текущий'), T('Предложение')])
            for row, (key, value) in enumerate(result['changes'].items()):
                for col, item in enumerate((key, result['current'].get(key), value)):
                    table.setItem(row, col, cell(item))
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            layout.addWidget(table)
        output = QPlainTextEdit(json.dumps(result, ensure_ascii=False, indent=2))
        output.setReadOnly(True)
        layout.addWidget(output, 1)
        row = QHBoxLayout()
        row.addWidget(btn(T('Копировать отчёт'), lambda: QApplication.clipboard().setText(output.toPlainText())))
        row.addWidget(btn(T('Закрыть'), dialog.accept))
        layout.addLayout(row)
        dialog.exec()

    def open_selected_in_editor(self,*_):
        alias=self.selected_alias()
        if not alias:return
        ui_routes.navigate(self, 'settings')
        self.select_tree_alias(self.settings_tree,alias)
        self.editor_tabs.setCurrentIndex(0)
        QTimer.singleShot(0, lambda: self.settings_scroll.verticalScrollBar().setValue(self.editor_split.y()))

    def browse_client_workspace(self):
        current = self.set_inputs['client_workspace'].text().strip() or str(Path.home())
        chosen = QFileDialog.getExistingDirectory(self, T('Рабочая папка клиентов OpenCode и Pi'), current)
        if chosen:
            self.set_inputs['client_workspace'].setText(chosen)

    def save_all_settings(self):
        data = core.settings()
        data.update({k: w.text().strip() for k, w in self.set_inputs.items()})
        if hasattr(self, 'logs_retention'):
            data['logs_retention_days'] = int(self.logs_retention.value())
        if hasattr(self, 'reports_retention'):
            data['reports_retention_days'] = int(self.reports_retention.value())
        old_interval = int(data.get(cache_scheduler.INTERVAL_KEY, 0) or 0)
        if hasattr(self, 'cache_auto_enabled'):
            hours = int(self.cache_auto_hours.value()) if self.cache_auto_enabled.isChecked() else 0
            data[cache_scheduler.INTERVAL_KEY] = cache_scheduler.validate_hours(hours)
        core.atomic_json(core.SETTINGS, data)
        self.settings_data = data
        try:
            cache_scheduler.configure(core.STATE_ROOT, int(data.get(cache_scheduler.INTERVAL_KEY, 0)),
                                     reset=(old_interval != data.get(cache_scheduler.INTERVAL_KEY, 0)))
        except Exception as exc:
            QMessageBox.warning(self, T('Расписание автоочистки'),
                                T('Настройки сохранены, но не удалось записать расписание: ') + str(exc))
        self.refresh_cache_schedule_label()
        self.apply_retention_cleanup(startup=True)
        self.refresh_reports()
        QMessageBox.information(self, T('Настройки'), T('Настройки программы сохранены. Профили сохраняются отдельно.'))

    # ---------- Status and logs ----------
    def gui_diagnostic_pulse(self):
        delay = self._gui_diagnostics.pulse()
        now = time.monotonic()
        if now - self._gui_diag_label_at >= 1:
            self._gui_diag_label_at = now
            plan = self._gui_load_plan
            label = (f'GUI: {plan.completed}/{plan.total}' if plan else f'GUI: {delay:.0f} ms')
            if self.gui_diag_button.text() != label:
                self.gui_diag_button.setText(label)

    def eventFilter(self, watched, event):
        if getattr(self, '_gui_load_plan', None) is not None and event.type() in (
                QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress, QEvent.Type.Wheel,
                QEvent.Type.TouchBegin):
            self.finish_gui_load('user_input', restore=False)
        return super().eventFilter(watched, event)

    def start_gui_load(self):
        if self._gui_load_plan is not None:
            return
        item = self.tree.currentItem()
        key = (item.data(0, Qt.ItemDataRole.UserRole), item.data(0, FOLDER_ROLE)) if item else None
        self._gui_load_original = (ui_routes.current_route(self), key,
                                   self.tree.verticalScrollBar().value(),
                                   self.tree.horizontalScrollBar().value())
        self._gui_load_plan = GuiLoadPlan(cycles=10)
        self._gui_load_report = None
        self._gui_diagnostics.capture = GuiDiagnostics(sample_limit=512, event_limit=200)
        QApplication.instance().installEventFilter(self)
        self.gui_load_timer.start(500)

    def gui_load_step(self):
        plan = self._gui_load_plan
        if plan is None:
            return
        if not self.isVisible() or self.isMinimized() or QApplication.activeModalWidget() is not None:
            self.finish_gui_load('window_unavailable', restore=False)
            return
        action = plan.next_action
        if action is None:
            self.finish_gui_load('completed')
            return

        def perform():
            if action == 'models':
                self.tabs.setCurrentWidget(self.tab_models)
            elif action == 'services':
                self.tabs.setCurrentWidget(self.tab_services)
            elif action == 'tests':
                self.tabs.setCurrentWidget(self.tab_tests)
            elif action == 'select':
                items = [item for item in self.iter_model_items()
                         if not item.isHidden() and not item.parent().isHidden()
                         and item.parent().isExpanded()]
                if len(items) < 2:
                    return False
                current = self.tree.currentItem()
                index = items.index(current) if current in items else -1
                self.tree.setCurrentItem(items[(index + 1) % len(items)])
            elif action == 'refresh':
                return self.refresh_status()
            return True

        try:
            executed = self._gui_diagnostics.measure('load.' + action, perform)
            if self._gui_load_plan is plan:
                plan.complete(action, executed=executed)
        except Exception as exc:
            self.finish_gui_load('error', restore=False, error=type(exc).__name__)

    def finish_gui_load(self, reason, *, restore=True, error=None):
        plan = self._gui_load_plan
        if plan is None:
            return
        self.gui_load_timer.stop()
        QApplication.instance().removeEventFilter(self)
        self._gui_load_plan = None
        capture = self._gui_diagnostics.capture
        self._gui_diagnostics.capture = None
        self._gui_load_report = dict(scenario=plan.summary(), reason=reason,
                                     diagnostics=capture.snapshot(), error=error,
                                     process_usage=self.process_usage_report())
        original, self._gui_load_original = self._gui_load_original, None
        if restore and original is not None:
            tab, key, vertical, horizontal = original
            if key is not None:
                items = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
                items.extend(self.iter_model_items())
                for item in items:
                    if (item.data(0, Qt.ItemDataRole.UserRole), item.data(0, FOLDER_ROLE)) == key:
                        if not item.isHidden() and (item.parent() is None or not item.parent().isHidden()):
                            self.tree.setCurrentItem(item)
                        break
            ui_routes.navigate(self, tab)
            self.tree.verticalScrollBar().setValue(vertical)
            self.tree.horizontalScrollBar().setValue(horizontal)
        self.gui_diag_button.setText(T('Диагностика GUI'))
        self.gui_diag_button.setToolTip(T('Диагностика GUI'))

    def show_gui_diagnostics(self):
        dialog = QDialog(self)
        dialog.setWindowTitle(T('Диагностика GUI'))
        dialog.resize(760, 580)
        layout = QVBoxLayout(dialog)
        note = QLabel(T('Задержка event loop — превышение интервала 250 мс, не время выполнения фонового опроса. Медленные обработчики: от 50 мс, задержки event loop: от 100 мс. Отчёт хранится в памяти до закрытия окна программы.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        output = QPlainTextEdit()
        output.setReadOnly(True)
        output.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        layout.addWidget(output, 1)
        start_requested = False
        workload_note = QLabel(T('Тест GUI: 60 шагов, интервал 500 мс. Переключает вкладки и видимые модели, запрашивает мониторинг. Не запускает модели и не меняет профили. Ввод пользователя отменяет тест.'))
        workload_note.setWordWrap(True)
        layout.addWidget(workload_note)

        def refresh():
            report = self._gui_diagnostics.snapshot()
            report['gui_load'] = self._gui_load_report
            report['process_usage'] = self.process_usage_report()
            output.setPlainText(json.dumps(report, ensure_ascii=False, indent=2))

        def start_test():
            nonlocal start_requested
            start_requested = True
            dialog.accept()

        def reset():
            self._gui_diagnostics.reset()
            refresh()

        row = QHBoxLayout()
        row.addWidget(btn(T('↻ Обновить'), refresh))
        row.addWidget(btn(T('Копировать отчёт'), lambda: QApplication.clipboard().setText(output.toPlainText())))
        row.addWidget(btn(T('Сбросить измерения'), reset))
        row.addWidget(btn(T('Запустить тест GUI'), start_test))
        row.addWidget(btn(T('Закрыть'), dialog.accept))
        layout.addLayout(row)
        refresh()
        dialog.exec()
        if start_requested:
            self.start_gui_load()

    def append_log(self,text):
        if hasattr(self,'test_output'):self.test_output.append('\n'+text)

    def live_log_visible(self):
        return (hasattr(self, 'live_logs') and self._model_expert and self.isVisible() and not self.isMinimized()
                and self.tabs.currentWidget() is getattr(self, 'tab_models', None))

    def update_live_log(self):
        if not self.live_log_visible():
            return
        alias = self.selected_log_alias or self.selected_alias()
        state = self._monitor_snapshot.get("states", {}).get(alias)
        if alias and state is not None:
            self._log_poller.request(self._log_generation, alias, dict(state), self._log_cursor)

    def apply_log_tail(self):
        if not self.live_log_visible():
            return
        result = self._log_poller.take()
        if result is None:
            return
        if result["error"]:
            self.live_logs.setToolTip(result["error"])
            return
        data = result["data"]
        if data["generation"] != self._log_generation:
            return
        self.live_logs.setToolTip('')
        tail = data["tail"]
        if tail is None:
            return
        started = time.monotonic()
        self._log_cursor = tail["cursor"]
        bar = self.live_logs.verticalScrollBar()
        position = bar.value()
        follow = tail["reset"] or position == bar.maximum()
        if tail["reset"]:
            self.live_logs.clear()
        if tail["text"]:
            cursor = QTextCursor(self.live_logs.document())
            cursor.movePosition(QTextCursor.MoveOperation.End)
            cursor.insertText(tail["text"])
            # maximumBlockCount alone does not bound a single enormous line.
            if self.live_logs.document().characterCount() > 250_000:
                self.live_logs.setPlainText(self.live_logs.toPlainText()[-100_000:])
            if follow:
                self.live_logs.moveCursor(QTextCursor.MoveOperation.End)
            else:
                bar.setValue(position)
        self._gui_diagnostics.record('gui.log.live', time.monotonic() - started)

    def refresh_status(self):
        if self._monitor_background is not True:
            self.refresh_agent_tools()
            self.update_client_hint()
            self.refresh_benchmark_v2_profiles()
        self._process_monitor.request()
        for channel in self._resource_channels.values():
            channel.request()
        self._service_monitor.request()
        if self._monitor.request(self.selected_alias()):
            self._monitor_started = time.monotonic()
            return True
        return False

    def apply_monitor_snapshot(self):
        result = self._monitor.take()
        if result is None:
            if (self._monitor.pending and self._monitor_started is not None
                    and time.monotonic() - self._monitor_started > 10 and not self._monitor_slow):
                self._monitor_slow = True
                self.status_label.setText(T('Мониторинг: медленный ответ, показаны прежние данные'))
                self.refresh_model_action_button()
                self.render_model_summary(self.selected_model_profile())
                self.update_service_runtime_summary()
                self.render_overview()
            return
        self._monitor_started = None
        self._monitor_slow = False
        self._gui_diagnostics.record('worker.monitor', result['elapsed'], threshold=3)
        if result["error"]:
            self._monitor_error = result["error"]
            self.status_label.setText(T('Мониторинг: ошибка обновления'))
            self.status_label.setToolTip(self._monitor_error)
            self.refresh_model_action_button()
            self.render_model_summary(self.selected_model_profile())
            self.update_service_runtime_summary()
            self.render_overview()
            return
        snapshot = result["data"]
        errors = snapshot.pop("errors", {})
        self._monitor_error = errors.get("states")
        if 'telemetry' in errors or self._monitor_error:
            snapshot['telemetry'] = {}
        self._monitor_snapshot.update(snapshot)
        self.status_label.setToolTip(T('Время опроса: ') + f"{result['elapsed']:.2f} s" +
                                     ("\n" + "\n".join(errors.values()) if errors else ""))
        self._gui_diagnostics.measure('gui.monitor.render', self.render_monitor_snapshot)
        self.render_overview()

    def invalidate_service_snapshot(self, section):
        self._service_monitor.invalidate()
        self._service_monitor_errors.add(section)
        self.render_service_snapshot()
        self._service_monitor.request()

    def apply_service_snapshot(self):
        result = self._service_monitor.take()
        slow = self._service_monitor.slow()
        if result is None:
            if slow != self._service_monitor_slow:
                self._service_monitor_slow = slow
                self.render_service_snapshot()
            return
        self._service_monitor_slow = slow
        self._gui_diagnostics.record('worker.services', result['elapsed'], threshold=3)
        if result['error']:
            self._service_monitor_errors = {'builtins', 'custom'}
            errors = {'services': result['error']}
        else:
            snapshot = result['data']
            errors = snapshot.pop('errors', {})
            self._service_monitor_errors = set(errors).intersection(('builtins', 'custom'))
            self._monitor_snapshot.update(snapshot)
        self.render_service_snapshot()
        tooltip = '\n'.join(errors.values())
        self.custom_services_table.setToolTip(tooltip)
        for label in self.service_labels.values():
            label.setToolTip(tooltip)

    def render_service_snapshot(self):
        measure = self._gui_diagnostics.measure
        measure('gui.services.builtin', self.update_builtin_services, self._monitor_snapshot.get('builtins', {}))
        measure('gui.services.custom', self.refresh_custom_services)
        self.render_overview()

    def apply_process_usage(self):
        result = self._process_monitor.take()
        if result is None:
            if self._process_monitor.slow():
                self._process_usage_error = 'Process usage probe is slow'
            return
        self._gui_diagnostics.record('worker.process_usage', result['elapsed'], threshold=1)
        self._process_usage_error = result['error']
        if result['error'] is None:
            self._process_usage = result['data']
            self._process_sample_at = time.monotonic()

    def process_usage_report(self):
        age = None if self._process_sample_at is None else round(
            max(0, time.monotonic() - self._process_sample_at), 2)
        return dict(sample=self._process_usage, sample_age_s=age,
                    error=self._process_usage_error,
                    background_mode=self._monitor_background,
                    poll_ms=self.timer.interval(),
                    result_poll_ms=self.monitor_result_timer.interval())

    def apply_resource_snapshots(self):
        changed = False
        for key, channel in self._resource_channels.items():
            result = channel.take()
            if result is None:
                if channel.slow():
                    warning = T('Мониторинг: медленный ответ, показаны прежние данные')
                    if self._resource_errors.get(key) != warning:
                        self._resource_errors[key] = warning
                        changed = True
                continue
            self._gui_diagnostics.record('worker.' + key, result['elapsed'], threshold=3)
            if result['error'] or not result['data']:
                self._resource_errors[key] = result['error'] or T('Мониторинг: ошибка обновления')
                if key == 'cpu':
                    self._cpu_history.append({})
                    self.graph_cpu.add_gap()
                changed = True
                continue
            self._resource_errors.pop(key, None)
            self._monitor_snapshot[key] = result['data']
            if key == 'gpus':
                gpus = result['data']
                gpu = next((row for row in gpus if row.get('index') == 0), gpus[0])
                self.graph_gpu.add(gpu.get('gpu'))
                self.graph_temp.add(gpu.get('temp'))
                self.graph_power.add(gpu.get('power'))
                self.graph_vram.maximum = max(0.1, float(gpu.get('vram_total') or 22528) / 1024)
                self.graph_vram.add(gpu.get('vram', 0) / 1024)
            elif key == 'cpu':
                self._cpu_history.append(result['data'])
                if result['data'].get('util') is None:
                    self.graph_cpu.add_gap()
                else:
                    self.graph_cpu.add(result['data']['util'])
            elif key == 'ram':
                ram = result['data']
                self.graph_ram.maximum = max(1, ram.get('ram_total', 64))
                self.graph_ram.add(ram.get('ram'))
            changed = True
        if changed:
            self._gui_diagnostics.measure('gui.resources.render', self.render_resource_snapshot)
            self.render_overview()
            if self._cpu_dialog is not None and self._cpu_dialog.isVisible():
                self.refresh_cpu_dialog()

    def show_report_telemetry(self):
        files = self.selected_reports()
        if len(files) != 1:
            QMessageBox.information(self, T('История ресурсов'), T('Выбери один отчёт.'))
            return
        self.show_telemetry_history(report=files[0])

    def show_telemetry_history(self, *, report=None):
        if self._history_dialog is None:
            self._history_dialog = ResourceHistoryDialog(self, self._telemetry_archive)
        dialog = self._history_dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        if not dialog.poller.pending:
            dialog.set_report(report)
            dialog.load_series()

    def show_cpu_monitor(self):
        if self._cpu_dialog is None:
            self._cpu_dialog = CpuMonitorDialog(self)
        self.refresh_cpu_dialog()
        self._cpu_dialog.show()
        self._cpu_dialog.raise_()
        self._cpu_dialog.activateWindow()

    def refresh_cpu_dialog(self):
        self._cpu_dialog.refresh(self._monitor_snapshot.get('cpu', {}),
                                 list(self._cpu_history), self._resource_errors.get('cpu'))

    def render_resource_snapshot(self):
        snapshot = self._monitor_snapshot
        all_gpus = snapshot.get('gpus', [])
        ram = snapshot.get('ram', {})
        details = [f"GPU {g['index']}: {g['gpu']:.0f}% · VRAM {g['vram']/1024:.1f}/{g['vram_total']/1024:.1f} GiB · {g['temp']:.0f}°C · {g['power']:.0f} W"
                   for g in all_gpus]
        if not details:
            details = [T('Нет данных NVIDIA')]
        if ram:
            details.append(f"RAM {ram.get('ram',0):.1f}/{ram.get('ram_total',0):.1f} GiB · Swap {ram.get('swap',0):.1f} GiB")
        else:
            details.append('RAM: —')
        cpu = snapshot.get('cpu') if 'cpu' not in self._resource_errors else None
        details.append(cpu_summary(cpu))
        labels = {'gpus': 'GPU', 'ram': 'RAM', 'cpu': 'CPU'}
        for key in self._resource_errors:
            details.append(labels[key] + ': ' + T('Данные не обновлены'))
        text = '\n'.join(details)
        if self.metrics_label.text() != text:
            self.metrics_label.setText(text)
        tooltip = '\n'.join(labels[key] + ': ' + error for key, error in self._resource_errors.items())
        if self.metrics_label.toolTip() != tooltip:
            self.metrics_label.setToolTip(tooltip)

    def render_monitor_snapshot(self):
        snapshot = self._monitor_snapshot
        measure = self._gui_diagnostics.measure
        running=[k for k,v in snapshot.get("states", {}).items() if v.get('state')=='running' and v.get('managed')]
        self.setWindowTitle(T(f'AI Model Lab — KDE · работающих моделей: {len(running)}'))
        self.status_label.setText(T('Мониторинг: ошибка обновления') if self._monitor_error else
                                  T('Работают: ')+(', '.join(running) if running else T('нет')))
        measure('gui.models.tree', self.update_model_status_cells)
        measure('gui.models.instances', self.update_instances_table)
        if self._monitor_background is not True:
            measure('gui.models.details', self.render_selected_model)
        measure('gui.models.strata_metrics', self.update_strata_metrics)
        measure('gui.models.action', self.refresh_model_action_button)
        measure('gui.tests.instances', self.refresh_test_instances)

    def closeEvent(self,event):
        self.finish_gui_load('window_closing', restore=False)
        if self.image_tool_running():
            QMessageBox.information(self,T('Генерация SVG'),T('Сначала дождись завершения генерации SVG или останови её.'))
            self.exit_requested=False; event.ignore(); return
        if self.shutdown_job and self.shutdown_job.isRunning():
            event.ignore()
            return
        if self.exit_requested:
            if any(job.isRunning() for job in self.jobs):
                QMessageBox.information(self,T('Идёт операция'),T('Дождись завершения загрузки или остановки серверов. Можно свернуть программу в трей.'))
                self.exit_requested=False; event.ignore(); return
            if self.editor_dirty and not self.confirm_discard_or_save():
                self.exit_requested=False; event.ignore(); return
            if self.proc and self.proc.state()!=QProcess.ProcessState.NotRunning:
                QMessageBox.information(self,T('Активный тест'),T('Сначала останови активное испытание.'))
                self.exit_requested=False; event.ignore(); return
            if self.tray: self.tray.hide()
            self._monitor.close()
            self._process_monitor.close()
            self._service_monitor.close()
            for channel in self._resource_channels.values():
                channel.close()
            self._log_poller.close()
            self._agent_tool_poller.close()
            self._model_details_cache.close()
            self._client_probe.close()
            self._benchmark_profiles_poller.close()
            self.gui_diag_timer.stop()
            event.accept()
            return
        dialog=QMessageBox(self)
        dialog.setWindowTitle(T('Закрыть AI Model Lab?'))
        dialog.setText(T('Выбери способ выхода. Управляемые серверы можно оставить или остановить.'))
        tray_btn=None
        if self.tray and self.tray.isVisible():
            tray_btn=dialog.addButton(T('Свернуть в трей'),QMessageBox.ButtonRole.AcceptRole)
        exit_btn=dialog.addButton(T('Закрыть приложение (серверы оставить)'),QMessageBox.ButtonRole.ActionRole)
        shutdown_btn=dialog.addButton(T('Закрыть и остановить все'),QMessageBox.ButtonRole.DestructiveRole)
        cancel_btn=dialog.addButton(T('Отмена'),QMessageBox.ButtonRole.RejectRole)
        dialog.exec()
        clicked=dialog.clickedButton()
        if tray_btn and clicked==tray_btn:
            event.ignore(); self.hide()
            self.tray.showMessage('AI Model Lab',T('Приложение работает в трее; серверы продолжают работу.'),
                                  QSystemTrayIcon.MessageIcon.Information,3000)
        elif clicked==exit_btn:
            if any(job.isRunning() for job in self.jobs):
                if self.model_launch_cancel is not None:
                    self.cancel_model_launch()
                    event.ignore(); return
                QMessageBox.information(self,T('Идёт операция'),T('Пока идёт операция, приложение можно свернуть в трей.'))
                event.ignore(); return
            if self.editor_dirty and not self.confirm_discard_or_save():
                event.ignore(); return
            if self.proc and self.proc.state()!=QProcess.ProcessState.NotRunning:
                QMessageBox.information(self,T('Активный тест'),T('Сначала останови активное испытание.'))
                event.ignore(); return
            self.exit_requested=True
            if self.tray: self.tray.hide()
            self._monitor.close()
            self._process_monitor.close()
            self._service_monitor.close()
            for channel in self._resource_channels.values():
                channel.close()
            self._log_poller.close()
            self._agent_tool_poller.close()
            self._model_details_cache.close()
            self._client_probe.close()
            self._benchmark_profiles_poller.close()
            self.gui_diag_timer.stop()
            event.accept()
        elif clicked==shutdown_btn:
            event.ignore()
            self.request_full_exit()
        else:
            event.ignore()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName('AI Model Lab')
    app.setOrganizationName('AI Model Lab Local')
    window = Window()
    app._ai_lab_window = window
    window.show()
    sys.exit(app.exec())


if __name__ == '__main__':
    main()

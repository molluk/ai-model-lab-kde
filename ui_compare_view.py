"""Presentation-only projection for two selected historical runs."""
import math

METRICS = (
    ('configured_context', 'Настроенный контекст, токенов', 1, 0),
    ('verified_context_tokens', 'Проверенный контекст, токенов', 1, 0),
    ('generation_tps', 'Генерация, tok/s', 1, 2),
    ('prompt_tps', 'Обработка промпта, tok/s', 1, 2),
    ('vram_peak_mib', 'Пиковая VRAM, GiB', 1 / 1024, 2),
    ('ram_peak_gib', 'Пиковая RAM, GiB', 1, 2),
    ('power_avg_w', 'Средняя мощность, W', 1, 1),
    ('temperature_peak_c', 'Максимальная температура, °C', 1, 1),
    ('mtp_acceptance_rate', 'MTP acceptance, %', 100, 1),
)


def _dict(value):
    return value if isinstance(value, dict) else {}


def quality_cell(record, key, status):
    if not isinstance(status, str) or not status:
        return '—', None
    suite = _dict(_dict(_dict(record.get('summary')).get('suites')).get(key))
    passed, total = suite.get('passed'), suite.get('total')
    valid = (status in ('PASS', 'FAIL') and type(passed) is int and type(total) is int
             and 0 <= passed <= total and total > 0 and (status != 'PASS' or passed == total))
    return status, f'{passed}/{total}' if valid else None


def _number(value, key):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        return None
    if key == 'mtp_acceptance_rate' and value > 1:
        return None
    return value


def metric_rows(a, b):
    """Return observed values in display units, never a quality ranking."""
    rows = []
    for key, label, scale, digits in METRICS:
        left, right = (_number(values.get(key), key) for values in (a, b))
        x, y = (v * scale if v is not None else None for v in (left, right))
        def fmt(value):
            return '—' if value is None else f'{value:.{digits}f}'
        delta = '—' if x is None or y is None else f'{y - x:+.{digits}f}'
        rows.append((label, fmt(x), fmt(y), delta))
    return rows

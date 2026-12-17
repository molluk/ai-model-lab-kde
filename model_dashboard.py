"""Read-only benchmark history, telemetry and llama.cpp Prometheus helpers."""
from __future__ import annotations

import csv
import json
import math
import re
from datetime import datetime
from pathlib import Path


_PROMETHEUS_LINE = re.compile(
    r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{[^}]*\})?\s+"
    r"([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?|NaN|[+-]?Inf)"
    r"(?:\s+\d+)?$"
)

SPECULATIVE_METRICS = {
    "draft_tokens": "llamacpp:spec_decode_num_draft_tokens_total",
    "accepted_tokens": "llamacpp:spec_decode_num_accepted_tokens_total",
    "drafts": "llamacpp:spec_decode_num_drafts_total",
}


def _number(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _read_json(path):
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else None
    except (OSError, ValueError, TypeError):
        return None


def _inside_reports_root(raw_path, root):
    if not raw_path:
        return None
    try:
        candidate = Path(str(raw_path)).expanduser()
        if not candidate.is_absolute():
            candidate = root / candidate
        resolved = candidate.resolve()
        resolved.relative_to(root.resolve())
        return resolved
    except (OSError, ValueError, TypeError):
        return None


def _timestamp(value, fallback=0.0):
    if isinstance(value, str) and value.strip():
        try:
            return datetime.fromisoformat(value.strip().replace("Z", "+00:00")).timestamp()
        except (ValueError, OverflowError):
            pass
    return float(fallback or 0.0)


def _elapsed(started, finished):
    start = _timestamp(started)
    end = _timestamp(finished)
    return round(end - start, 3) if start and end and end >= start else None


def load_records(reports_root, limit=300):
    """Load legacy single-test reports and per-model Benchmark v2 reports.

    Only reads summary.json and telemetry.csv files located below reports_root.
    Absolute report_dir values in JSON are validated before being opened.
    """
    root = Path(reports_root).expanduser()
    if not root.is_dir():
        return []
    records = []

    try:
        v2_summaries = sorted(
            root.glob("benchmark_v2_*/summary.json"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
    except OSError:
        v2_summaries = []

    for global_path in v2_summaries[:max(1, int(limit))]:
        global_data = _read_json(global_path)
        if not global_data:
            continue
        for model in global_data.get("models", []):
            if not isinstance(model, dict):
                continue
            alias = str(model.get("alias") or "").strip()
            if not alias:
                continue
            report_dir = _inside_reports_root(model.get("report_dir"), root)
            nested_summary = report_dir / "summary.json" if report_dir else None
            nested_data = _read_json(nested_summary) if nested_summary and nested_summary.is_file() else None
            detail = nested_data or dict(model)
            summary_path = nested_summary if nested_data is not None else global_path
            try:
                mtime = summary_path.stat().st_mtime
            except OSError:
                mtime = global_path.stat().st_mtime
            started = detail.get("started_at") or model.get("started_at") or global_data.get("started_at")
            finished = detail.get("finished_at") or model.get("finished_at") or global_data.get("finished_at")
            records.append({
                "alias": alias,
                "name": str(detail.get("name") or model.get("name") or alias) + (" · " + str(detail["queue_variant"]) if detail.get("queue_variant") else " · Эксперимент" if detail.get("experiment") else ""),
                "experimental": bool(detail.get("experiment")),
                "kind": "benchmark_v2",
                "status": str(detail.get("status") or model.get("status") or "unknown"),
                "summary": detail,
                "summary_path": str(summary_path),
                "report_dir": str(report_dir) if report_dir else str(global_path.parent),
                "telemetry_path": str(report_dir / "telemetry.csv") if report_dir else "",
                "timestamp": finished or started or "",
                "elapsed_s": _number(detail.get("elapsed_s")) or _elapsed(started, finished),
                "_sort_ts": _timestamp(finished or started, mtime),
            })

    try:
        legacy_summaries = sorted(
            root.glob("*/summary.json"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
    except OSError:
        legacy_summaries = []

    for summary_path in legacy_summaries:
        if summary_path.parent.name.startswith("benchmark_v2_"):
            continue
        data = _read_json(summary_path)
        if not data or not data.get("model"):
            continue
        try:
            mtime = summary_path.stat().st_mtime
        except OSError:
            mtime = 0.0
        started = data.get("started_at")
        finished = data.get("finished_at")
        records.append({
            "alias": str(data.get("model")),
            "name": str(data.get("model")),
            "kind": str(data.get("kind") or "legacy"),
            "status": str((data.get("result") or {}).get("status") or "unknown"),
            "summary": data,
            "summary_path": str(summary_path),
            "report_dir": str(summary_path.parent.resolve()),
            "telemetry_path": str(summary_path.parent / "telemetry.csv"),
            "timestamp": finished or started or "",
            "elapsed_s": _number(data.get("elapsed_s")) or _elapsed(started, finished),
            "_sort_ts": _timestamp(finished or started, mtime),
        })

    records.sort(key=lambda item: item.get("_sort_ts", 0.0), reverse=True)
    for item in records:
        item.pop("_sort_ts", None)
    return records[:max(1, int(limit))]


def load_telemetry(path, limit=5000):
    """Read a bounded CSV telemetry series; invalid/missing values remain absent."""
    if not path:
        return []
    target = Path(path)
    try:
        if not target.is_file() or target.stat().st_size > 8_000_000:
            return []
        rows = []
        with target.open("r", encoding="utf-8", newline="") as source:
            for row in csv.DictReader(source):
                clean = {}
                for key, value in row.items():
                    clean[key] = _number(value)
                rows.append(clean)
                if len(rows) >= max(1, int(limit)):
                    break
        return rows
    except (OSError, csv.Error, UnicodeError):
        return []


def parse_prometheus_metrics(payload):
    """Parse numeric Prometheus samples; repeated labelled series are summed."""
    result = {}
    for line in str(payload or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = _PROMETHEUS_LINE.match(line)
        if not match:
            continue
        name, raw_value = match.groups()
        value = _number(raw_value)
        if value is not None:
            result[name] = result.get(name, 0.0) + value
    return result


def speculative_delta(before, after):
    """Return per-run speculative-decoding counter deltas, preserving unavailable as None."""
    before = before if isinstance(before, dict) else {}
    after = after if isinstance(after, dict) else {}
    deltas = {}
    for key, metric_name in SPECULATIVE_METRICS.items():
        old = _number(before.get(metric_name))
        new = _number(after.get(metric_name))
        deltas[key] = round(new - old, 3) if old is not None and new is not None and new >= old else None
    draft = deltas["draft_tokens"]
    accepted = deltas["accepted_tokens"]
    deltas["available"] = any(value is not None for key, value in deltas.items() if key != "available")
    deltas["acceptance_rate"] = round(accepted / draft, 6) if draft and accepted is not None else None
    deltas["source"] = "prometheus"
    return deltas


def _average(values):
    clean = [value for value in (_number(item) for item in values) if value is not None]
    return round(sum(clean) / len(clean), 3) if clean else None


def _stat(hardware, key, stat="max", aliases=()):
    for candidate in (key, *aliases):
        value = hardware.get(candidate)
        if isinstance(value, dict):
            number = _number(value.get(stat))
            if number is not None:
                return number
        else:
            number = _number(value)
            if number is not None:
                return number
    return None


def _timing_average(runs, keys):
    values = []
    for run in runs:
        timing = run.get("timings") if isinstance(run, dict) else None
        if not isinstance(timing, dict):
            continue
        value = next((_number(timing.get(key)) for key in keys
                      if _number(timing.get(key)) is not None), None)
        if value is not None:
            values.append(value)
    return _average(values)


def extract_metrics(record):
    """Normalize benchmark v2 and legacy reports into comparable display fields."""
    summary = (record or {}).get("summary") or {}
    suites = summary.get("suites") if isinstance(summary.get("suites"), dict) else {}
    result = summary.get("result") if isinstance(summary.get("result"), dict) else {}
    hardware = summary.get("hardware") if isinstance(summary.get("hardware"), dict) else {}
    profile = summary.get("profile") if isinstance(summary.get("profile"), dict) else {}
    speed = suites.get("speed") if isinstance(suites.get("speed"), dict) else {}
    runs = speed.get("runs") if isinstance(speed.get("runs"), list) else []

    if suites:
        generation = _number(speed.get("generation_tps"))
        if generation is None:
            generation = _average([run.get("tokens_per_wall_s") for run in runs if isinstance(run, dict)])
        prompt = _number(speed.get("prompt_tps"))
        if prompt is None:
            prompt = _timing_average(runs, ("prompt_per_second", "prompt_tokens_seconds", "prompt_tps"))
        mtp = summary.get("mtp") if isinstance(summary.get("mtp"), dict) else {}
        request_mtp = mtp.get("request_timings") if isinstance(mtp.get("request_timings"), dict) else {}
        if not request_mtp:
            request_mtp = speed.get("mtp") if isinstance(speed.get("mtp"), dict) else {}
        server_mtp = mtp.get("server_metrics_delta") if isinstance(mtp.get("server_metrics_delta"), dict) else {}
        # Never combine counters from different request populations.
        source = request_mtp if (_number(request_mtp.get("draft_tokens")) is not None
                                and _number(request_mtp.get("accepted_tokens")) is not None) else server_mtp
        if not any(_number(source.get(k)) is not None for k in ("draft_tokens", "accepted_tokens")):
            source = request_mtp
        draft = _number(source.get("draft_tokens"))
        accepted = _number(source.get("accepted_tokens"))
        acceptance = accepted / draft if draft and accepted is not None and 0 <= accepted <= draft else None
        verified_context = []
        for suite_name in ("text_4096", "code_16384"):
            suite = suites.get(suite_name) or {}
            if suite.get("status") != "PASS":
                continue
            capacity = suite.get("capacity") or {}
            actual = _number(capacity.get("actual_input_tokens"))
            if actual is not None and actual > 0:
                verified_context.append(actual)
        for case in (suites.get("long_context") or {}).get("tiers", []):
            if not isinstance(case, dict) or case.get("status") != "PASS":
                continue
            actual = _number(case.get("actual_input_tokens"))
            low, high = _number(case.get("minimum_input_tokens")), _number(case.get("target_input_tokens"))
            if actual is not None and low is not None and high is not None and 0 < low <= actual <= high:
                verified_context.append(actual)
        context_verified = max(verified_context) if verified_context else None
    else:
        cases = result.get("cases") if isinstance(result.get("cases"), list) else []
        generation = _average([case.get("tokens_per_wall_s") for case in cases if isinstance(case, dict)])
        prompt = _average([
            (case.get("timings") or {}).get("prompt_per_second")
            for case in cases if isinstance(case, dict) and isinstance(case.get("timings"), dict)
        ])
        mtp = result.get("mtp") if isinstance(result.get("mtp"), dict) else {}
        draft = _number(mtp.get("draft_tokens"))
        accepted = _number(mtp.get("accepted_tokens"))
        acceptance = _number(mtp.get("acceptance_rate"))
        if acceptance is None and draft and accepted is not None:
            acceptance = accepted / draft
        context_verified = None

    if acceptance is not None:
        acceptance = round(acceptance, 6)
    return {
        "generation_tps": generation,
        "prompt_tps": prompt,
        "vram_peak_mib": _stat(hardware, "vram_mib"),
        "ram_peak_gib": _stat(hardware, "ram_gib"),
        "power_avg_w": _stat(hardware, "power_w", "avg"),
        "power_peak_w": _stat(hardware, "power_w", "max"),
        "temperature_peak_c": _stat(hardware, "temperature_c", "max", ("temp_c",)),
        "configured_context": _number(profile.get("context")),
        "verified_context_tokens": context_verified,
        "mtp_draft_tokens": draft,
        "mtp_accepted_tokens": accepted,
        "mtp_acceptance_rate": acceptance,
        "mtp_available": (draft is not None or accepted is not None),
    }


# Russian human-readable reports; original JSON remains authoritative.
STAGE_TITLES = {
    "startup": "Загрузка / проверка сервера", "warmup": "Прогрев",
    "speed": "Скорость генерации", "qa_logic_instructions": "Логика и инструкции",
    "kotlin_di": "Kotlin + DI", "text_4096": "Текстовый контекст 4K",
    "code_16384": "Анализ кода 16K", "logs": "Диагностика логов",
    "tool_calling": "Вызов инструментов", "vision": "Распознавание изображения",
    "long_context": "Длинный контекст Kotlin 32–128K",
    "shutdown": "Остановка собственного сервера",
}
STATUS_TITLES = {
    "PASS": "Пройден", "FAIL": "Не пройден", "OK": "Ответ получен",
    "EMPTY": "Пустой ответ", "completed": "Завершён",
    "completed_with_errors": "Завершён с ошибками", "partial": "Частично выполнен",
    "error": "Ошибка", "ERROR": "Ошибка", "TIMEOUT": "Тайм-аут",
    "COMPILE_TIMEOUT": "Тайм-аут компиляции", "COMPILE_FAILED": "Ошибка компиляции",
    "RUNTIME_FAILED": "Ошибка выполнения", "COMPILED_REVIEW": "Компиляция подтверждена; runtime не подтверждён",
    "COMPILED": "Скомпилировано", "REVIEW_REQUIRED": "Требуется проверка",
    "PARSER_REVIEW_REQUIRED": "Не удалось разобрать файлы",
    "STAND_FAILURE": "Проблема стенда", "DEPENDENCY_UNAVAILABLE": "Нет зависимостей",
    "UNAVAILABLE": "Недоступно", "NOT_RUN": "Не запускалось", "NOT_REQUESTED": "Не запрошено",
    "NA": "Неприменимо", "NA_CONTEXT_LIMIT": "Недостаточный настроенный контекст",
    "SKIPPED_BUDGET": "Пропущен: исчерпан бюджет", "SKIPPED": "Пропущен",
    "UNDER_TARGET": "Меньше целевого объёма", "OVER_TARGET": "Превышен целевой объём",
    "UNVERIFIED_USAGE": "API не подтвердил токены", "UNVERIFIED_COMPLETION": "Завершение не подтверждено",
    "CANCELLED": "Отменён", "cancelled": "Отменён", "running": "Выполняется",
}


def status_ru(value):
    return STATUS_TITLES.get(str(value), str(value) if value is not None else "Нет данных")


def _md(value):
    if value is None:
        return "—"
    return str(value).replace("\r", " ").replace("\n", " ").replace("|", r"\|").replace("<", "&lt;").replace(">", "&gt;")


def _fmt(value, digits=2):
    value = _number(value)
    if value is None:
        return "—"
    return f"{value:.{digits}f}"


def _runs(suite):
    if not isinstance(suite, dict):
        return []
    for key in ("runs", "steps"):
        if isinstance(suite.get(key), list):
            return [run for run in suite[key] if isinstance(run, dict)]
    if isinstance(suite.get("run"), dict):
        return [suite["run"]]
    return [suite] if "input_tokens" in suite or "output_tokens" in suite else []


def _sum_known(values):
    values = list(values)
    if not values or any(_number(v) is None for v in values):
        return None
    return sum(_number(v) for v in values)


def model_report_values(model):
    """One normalized record, with measured context and separate token totals."""
    metrics = extract_metrics({"summary": model})
    suites = model.get("suites") or {}
    runs = [run for suite in suites.values() for run in _runs(suite)]
    metrics.update(
        input_tokens=_sum_known(run.get("input_tokens") for run in runs),
        output_tokens=_sum_known(run.get("output_tokens") for run in runs),
        elapsed_s=_number(model.get("elapsed_s")),
        wall_tps=_number((suites.get("speed") or {}).get("wall_tps")),
    )
    return metrics


def render_model_report(model):
    """Produce a Russian Markdown explanation without inventing missing metrics."""
    metrics = model_report_values(model)
    profile = model.get("profile") or {}
    backend = model.get("backend") or {}
    engine = backend.get("engine_identity") or {}
    suites = model.get("suites") or {}
    durations = model.get("stage_durations_s") or {}
    hardware = model.get("hardware") or {}
    lines = [
        "# Паспорт испытания: " + _md(model.get("name") or model.get("alias")),
        "",
        "- ID: " + _md(model.get("alias")),
        "- Статус запуска: " + status_ru(model.get("status")),
        "- Начало: " + _md(model.get("started_at")),
        "- Завершение: " + _md(model.get("finished_at")),
        "- Длительность, с: " + _fmt(metrics["elapsed_s"]),
        "- Backend (профиль): " + _md(backend.get("name") or profile.get("backend")),
        "- Версия бинарника профиля: " + _md(backend.get("version")),
        "- Бинарник профиля: " + _md(backend.get("server_bin")),
        "- STRATA Engine SHA-256: " + _md(engine.get("sha256")),
        "- STRATA Engine: " + _md(engine.get("path")),
        "- STRATA Engine verification: " + _md(backend.get("engine_verified")),
        "- STRATA Engine diagnostic: " + _md(backend.get("engine_identity_error")),
        "- GGUF: " + _md(profile.get("path") or profile.get("match")),
        "- GPU: " + _md(profile.get("gpu")),
    ]
    if model.get("experiment"):
        lines.append("- Экспериментальный профиль: " + _md(model["experiment"].get("changes")))
        lines.append("- Временный API alias: " + _md(model.get("api_alias")))
        lines.append("- Изменения не сохранялись в основной профиль при запуске теста.")
    placement = model.get("explicit_gpu_placement")
    if isinstance(placement, dict):
        lines.extend([
            "- GPU split (запрошенный порядок UUID): " + _md(placement.get("gpu_uuids")),
            "- Split mode: " + _md(placement.get("split_mode")),
            "- Tensor split: " + _md(placement.get("tensor_split")),
            "- Скалярная телеметрия VRAM/температуры относится к первой GPU; распределение см. ниже.",
        ])
    if model.get("started_by_benchmark") is False:
        lines.append("- Использован существующий сервер. Совпадение alias не доказывает совпадение всех фактических параметров с текущим профилем.")
    if model.get("error"):
        lines.append("- Ошибка: " + _md(model["error"]))
    lines.extend(["", "## Производительность и ресурсы", "", "| Показатель | Значение |", "|---|---:|"])
    speed = suites.get("speed") or {}
    for label, value, digits in (
        ("Генерация, токенов/с (сервер либо клиентская оценка)", metrics["generation_tps"], 2),
        ("Обработка промпта, токенов/с", metrics["prompt_tps"], 2),
        ("Сквозная скорость Speed, токенов/с", metrics["wall_tps"], 2),
        ("Входные токены в сохранённых ответах", metrics["input_tokens"], 0),
        ("Выходные токены в сохранённых ответах", metrics["output_tokens"], 0),
        ("Настроенный контекст, токенов", metrics["configured_context"], 0),
        ("Контекст успешно пройденного теста, фактические токены", metrics["verified_context_tokens"], 0),
        ("Пиковая VRAM, MiB", metrics["vram_peak_mib"], 1),
        ("Пиковая RAM, GiB", metrics["ram_peak_gib"], 2),
        ("Средняя мощность GPU, Вт", metrics["power_avg_w"], 1),
        ("Пиковая мощность GPU, Вт", metrics["power_peak_w"], 1),
        ("Максимальная температура, °C", metrics["temperature_peak_c"], 1),
        ("Средняя загрузка GPU, %", _stat(hardware, "gpu_percent", "avg"), 1),
        ("Число аппаратных замеров", hardware.get("samples"), 0),
    ):
        lines.append(f"| {label} | {_fmt(value, digits)} |")
    lines.extend(["", "— означает отсутствие измерения. Токены учитываются только по сохранённым ответам; расход неуспешных запросов может быть неизвестен. Основная телеметрия отражает весь выбранный GPU / систему."])
    startup_gpu = model.get("gpu_startup_telemetry")
    if isinstance(startup_gpu, dict):
        lines.extend(["", "## VRAM во время загрузки (EXP-10f3a)", "",
                      "Статус наблюдения: " + _md(startup_gpu.get("status")),
                      "Валидные замеры: " + _md(startup_gpu.get("valid_samples")) + " / " + _md(startup_gpu.get("samples")),
                      "Максимальный интервал между валидными замерами, с: " + _fmt(startup_gpu.get("max_sample_gap_s"), 3),
                      "", "| GPU UUID | До запуска, MiB | Наблюдаемый пик, MiB | Дельта, MiB | Замеры |",
                      "|---|---:|---:|---:|---:|"])
        for uuid, row in sorted((startup_gpu.get("devices") or {}).items()):
            lines.append("| " + " | ".join(_md(value) for value in
                         (uuid, row.get("baseline_used_mib"), row.get("observed_peak_mib"),
                          row.get("observed_delta_mib"), row.get("samples"))) + " |")
        lines.extend(["", "Замеры всей GPU включают фоновую нагрузку; короткие пики могли быть пропущены. "
                      "Не доказаны точный максимум и принадлежность процессу. "
                      "Не используются как разрешение запуска. Подробности: gpu_startup_telemetry.json."])
    process_gpu = model.get("gpu_process_telemetry")
    if isinstance(process_gpu, dict):
        lines.extend(["", "## VRAM процессов по физическим GPU (EXP-10f1)", "",
                      "Статус наблюдения: " + _md(process_gpu.get("status")),
                      "Валидные замеры: " + _md(process_gpu.get("valid_samples")) + " / " + _md(process_gpu.get("samples")),
                      "", "| GPU UUID | Объём, MiB | Пик устройства, MiB | Пик compute-процессов, MiB | Замеры |",
                      "|---|---:|---:|---:|---:|"])
        for uuid, row in sorted((process_gpu.get("devices") or {}).items()):
            lines.append("| " + " | ".join(_md(value) for value in
                         (uuid, row.get("total_mib"), row.get("device_peak_mib"),
                          row.get("process_peak_mib"), row.get("samples"))) + " |")
        lines.extend(["", "Только наблюдаемые compute-аллокации дерева принадлежащего тесту runtime после готовности. "
                      "Нулевое наблюдение не доказывает отсутствие иных аллокаций; пиковые значения разных GPU нельзя складывать. "
                      "Подробности: gpu_process_telemetry.json."])
    workloads = model.get("gpu_workload_telemetry")
    if isinstance(workloads, dict):
        lines.extend(["", "## VRAM по нагрузкам: контекст и Vision (EXP-10f3b1)", "",
                      "| Этап | Тест | Наблюдение | GPU UUID | До, MiB (compute) | Пик compute, MiB | Прирост, MiB | Пик GPU, MiB | Замеры |",
                      "|---|---|---|---|---:|---:|---:|---:|---:|"])
        for stage, row in (workloads.get("stages") or {}).items():
            counts = f"{row.get('valid_samples', 0)}/{row.get('samples', 0)}"
            prefix = (STAGE_TITLES.get(stage, stage), row.get("suite_status"), row.get("status"))
            for uuid, device in sorted((row.get("devices") or {}).items()) or [(None, {})]:
                lines.append("| " + " | ".join(_md(v) for v in (*prefix, uuid,
                    device.get("before_process_mib"), device.get("process_peak_mib"),
                    device.get("observed_process_increase_mib"), device.get("device_peak_mib"), counts)) + " |")
        lines.extend(["", "boundary_only: только границы этапа, нет промежуточного опроса. "
                      "Не точный пик и не расход на отдельное изображение или отдельный context tier. "
                      "Длительный контекст объединяет калибровку и все запрошенные уровни. "
                      "Не используется для автоматической экстраполяции VRAM. Детали в gpu_process_telemetry.json."])
    context_gpu = model.get("gpu_context_tier_telemetry")
    if isinstance(context_gpu, dict):
        lines.extend(["", "## VRAM по запросам длинного контекста (EXP-10f3b2a)", "",
                      "| Запрос | Фактический input | Статус теста | Покрытие | GPU UUID | До, MiB (compute) | Пик compute, MiB | Прирост, MiB | Пик GPU, MiB | Замеры |",
                      "|---|---:|---|---|---|---:|---:|---:|---:|---:|"])
        for label, row in (context_gpu.get("requests") or {}).items():
            name = str(row["target_context"] // 1024) + "K" if row.get("target_context") else "Калибровка"
            counts = f"{row.get('valid_samples', 0)}/{row.get('samples', 0)}"
            for uuid, device in sorted((row.get("devices") or {}).items()) or [(None, {})]:
                lines.append("| " + " | ".join(_md(v) for v in
                    (name, row.get("actual_input_tokens"), row.get("suite_status"), row.get("status"),
                     uuid, device.get("before_process_mib"), device.get("process_peak_mib"),
                     device.get("observed_process_increase_mib"), device.get("device_peak_mib"), counts)) + " |")
        lines.extend(["", "Запросы выполняются последовательно в одном runtime: ранее выделенные KV/cache и буферы "
                      "могут сохраняться. Это не независимые холодные запуски и не точный максимум. "
                      "Не экстраполировать на другой профиль или контекст."])
    lines.extend(["", "## Результаты этапов", "",
                  "| Этап | Результат | Проверки | Секунды | Входные токены | Выходные токены |",
                  "|---|---|---:|---:|---:|---:|"])
    for stage, title in STAGE_TITLES.items():
        suite = suites.get(stage) or {}
        runs = _runs(suite)
        passed = suite.get("passed", suite.get("passed_indicators"))
        total = suite.get("total", suite.get("total_indicators"))
        checks = f"{passed}/{total}" if passed is not None and total is not None else "—"
        state = suite.get("status")
        if stage == "startup" and model.get("started_by_benchmark") is not None:
            state = "OK"
        if stage == "shutdown":
            state = model.get("shutdown_status")
        lines.append(f"| {title} | {_md(status_ru(state))} | {checks} | {_fmt(durations.get(stage))} | "
                     f"{_fmt(_sum_known(r.get('input_tokens') for r in runs), 0)} | "
                     f"{_fmt(_sum_known(r.get('output_tokens') for r in runs), 0)} |")
    lines.extend(["", "## Проверка качества и ограничения"])
    for stage, suite in suites.items():
        if not isinstance(suite, dict):
            continue
        checks = suite.get("checks")
        failed = []
        if isinstance(checks, dict):
            failed = [str(k) for k, v in checks.items() if v is False]
        elif isinstance(checks, list):
            failed = [str(c.get("id")) for c in checks if isinstance(c, dict) and c.get("status") == "FAIL"]
        details = []
        if failed:
            details.append("Не пройдены: " + ", ".join(failed))
        if suite.get("missing_files"):
            details.append("Нет файлов: " + ", ".join(suite["missing_files"]))
        if suite.get("strict_json_schema") is False:
            details.append("Нарушена требуемая JSON-схема")
        for key in ("reason", "error"):
            if suite.get(key):
                details.append(str(suite[key]))
        if stage == "kotlin_di":
            for key, label in (("compiled", "Компиляция"), ("runtime_passed", "Runtime")):
                state = suite.get(key)
                details.append(label + ": " + ("да" if state is True else "нет" if state is False else "не подтверждено"))
            if suite.get("compile_status"):
                details.append("Статус компиляции: " + status_ru(suite["compile_status"]))
        if details:
            lines.append("- " + STAGE_TITLES.get(stage, stage) + ": " + _md("; ".join(details)))
    long_context = suites.get("long_context") or {}
    if long_context.get("tiers"):
        lines.extend(["", "## Длинный контекст — синтетический Kotlin", "",
                      "Резерв ответа и шаблона: " + str(long_context.get("reserve_tokens", "—")),
                      "", "| Уровень | Цель входа | Фактически по API | Проверки | Статус | Секунды |",
                      "|---|---:|---:|---:|---|---:|"])
        for case in long_context["tiers"]:
            lines.append(f"| {case.get('target_context', 0) // 1024}K | {_fmt(case.get('target_input_tokens'), 0)} | "
                         f"{_fmt(case.get('actual_input_tokens'), 0)} | "
                         f"{case.get('passed', '—')}/{case.get('total', '—')} | "
                         f"{_md(status_ru(case.get('status')))} | {_fmt(case.get('elapsed_s'))} |")
        lines.append("Успех означает правильный ответ на синтетическом проекте в измеренном диапазоне входных токенов; не подтверждает весь физический контекст или качество на реальном репозитории.")
    lines.extend(["", "## MTP / speculative decoding", ""])
    mtp = model.get("mtp") or {}
    lines.append("- Признаки настройки MTP: " + _md(", ".join(mtp.get("configuration_sources") or []) or "не обнаружены"))
    for key, label in (("request_timings", "Запросы Speed"), ("server_metrics_delta", "Счётчики сервера за весь интервал")):
        sample = mtp.get(key) or {}
        draft = _number(sample.get("draft_tokens"))
        accepted = _number(sample.get("accepted_tokens"))
        rate = accepted / draft * 100 if draft and accepted is not None and 0 <= accepted <= draft else None
        lines.append(f"- {label}: предложено {_fmt(draft, 0)}, принято {_fmt(accepted, 0)}, доля принятых {_fmt(rate, 1)} %.")
    lines.append("Дельта серверных счётчиков может включать параллельные запросы других клиентов. Отсутствие метрик не доказывает отключение MTP.")
    lines.extend(["", "## Конфигурация профиля", "", "| Параметр | Значение |", "|---|---|"])
    for key, value in profile.items():
        lines.append(f"| {_md(key)} | {_md(value)} |")
    lines.extend(["", "## Файлы для проверки", "",
                  "- summary.json — исходные структурированные результаты.",
                  "- telemetry.csv — аппаратная телеметрия.",
                  "- suites/ — ответы и проверки этапов, если сохранены.",
                  "- kotlin_di/ — сгенерированный код и журналы, если этап выполнялся.",
                  "", "Успешное завершение запуска не означает, что все тесты пройдены. Сравнивайте модели при одинаковых условиях."])
    return "\n".join(lines) + "\n"


OVERVIEW_FIELDS = (
    "alias", "name", "status", "startup_s", "kotlin_di", "code_16384", "vram_peak_mib",
    "generation_tps", "prompt_tps", "wall_tps", "ram_peak_gib", "power_avg_w",
    "power_peak_w", "temperature_peak_c", "configured_context", "verified_context_tokens",
    "input_tokens", "output_tokens", "elapsed_s", "qa_logic_instructions", "text_4096",
    "logs", "tool_calling", "vision", "mtp_draft_tokens", "mtp_accepted_tokens", "mtp_acceptance_rate",
)


def overview_rows(models):
    for model in models:
        suites = model.get("suites") or {}
        row = model_report_values(model)
        row.update({k: model.get(k) for k in ("alias", "name", "status", "startup_s")})
        if model.get("queue_variant") or model.get("experiment"):
            row["name"] = str(row.get("name") or row.get("alias")) + " · " + str(model.get("queue_variant") or "Эксперимент")
        row.update({k: (suites.get(k) or {}).get("status") for k in STAGE_TITLES
                    if k in OVERVIEW_FIELDS})
        yield {k: row.get(k) for k in OVERVIEW_FIELDS}


def render_run_report(summary):
    lines = ["# AI Model Lab — сводка Benchmark v2", "",
             "- Статус запуска: " + status_ru(summary.get("status")),
             f"- Обработано профилей: {summary.get('processed_profiles', '—')}/{summary.get('selected_profiles', '—')}",
             "- Начало: " + _md(summary.get("started_at")),
             "- Завершение: " + _md(summary.get("finished_at")),
             "", "## Сравнение профилей", "",
             "| Модель | Статус запуска | Генерация, ток/с | Промпт, ток/с | VRAM, MiB | RAM, GiB | Kotlin + DI | Код 16K | MTP, % |",
             "|---|---|---:|---:|---:|---:|---|---|---:|"]
    models = summary.get("models") or []
    for row in overview_rows(models):
        rate = row.get("mtp_acceptance_rate")
        lines.append(f"| {_md(row['name'])} | {_md(status_ru(row['status']))} | {_fmt(row['generation_tps'])} | "
                     f"{_fmt(row['prompt_tps'])} | {_fmt(row['vram_peak_mib'], 1)} | {_fmt(row['ram_peak_gib'])} | "
                     f"{_md(status_ru(row['kotlin_di']))} | {_md(status_ru(row['code_16384']))} | "
                     f"{_fmt(rate * 100 if rate is not None else None, 1)} |")
    lines.extend(["", "— означает отсутствие данных. Скорость не является оценкой качества. Статус запуска и результаты испытаний оцениваются отдельно.",
                  "", "## Подробные результаты"])
    for model in models:
        lines.extend(["", render_model_report(model).replace("# Паспорт испытания:", "### Паспорт испытания:", 1).rstrip()])
    return "\n".join(lines) + "\n"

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
                "name": str(detail.get("name") or model.get("name") or alias),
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
        draft = _number(request_mtp.get("draft_tokens"))
        accepted = _number(request_mtp.get("accepted_tokens"))
        if draft is None:
            draft = _number(server_mtp.get("draft_tokens"))
        if accepted is None:
            accepted = _number(server_mtp.get("accepted_tokens"))
        acceptance = _number(request_mtp.get("acceptance_rate"))
        if acceptance is None:
            acceptance = _number(server_mtp.get("acceptance_rate"))
        if acceptance is None and draft and accepted is not None:
            acceptance = accepted / draft
        verified_context = []
        for suite_name in ("text_4096", "code_16384"):
            suite = suites.get(suite_name) or {}
            if suite.get("status") != "PASS":
                continue
            capacity = suite.get("capacity") or {}
            actual = _number(capacity.get("actual_input_tokens"))
            fixture = suite.get("fixture") or {}
            if actual is None:
                actual = _number(fixture.get("target_tokens"))
            if actual is not None:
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

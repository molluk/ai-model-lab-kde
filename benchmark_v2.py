#!/usr/bin/env python3
"""AI Model Lab Benchmark v2: sequential multi-profile tests and reports."""
from __future__ import annotations
import argparse, base64, binascii, csv, datetime as dt, hashlib, json, os, re
from contextlib import nullcontext
import shutil, signal, socket, struct, subprocess, sys, threading, time, urllib.error
import urllib.request, zlib
from pathlib import Path
import backend_manager
import core
import model_dashboard
import benchmark_experiments as experiments
import experiment_comparison
import gpu_telemetry
import gpu_placement
import uuid
import multi
import resource_scheduler

STOP = threading.Event()
UNCONFIRMED_RUNTIME = threading.Event()
OUT_LOCK = threading.Lock()
CHILD_PID = None
STAGES = ("startup", "warmup", "speed", "qa_logic_instructions", "kotlin_di",
          "text_4096", "code_16384", "logs", "tool_calling", "vision", "long_context", "shutdown")
DEFAULTS = dict(profile_budget=600, startup_timeout=180, request_timeout=60,
                speed_timeout=90, context_timeout=120, di_timeout=240,
                compile_timeout=120, tool_timeout=90, speed_tokens=128,
                speed_repeats=2, di_tokens=2400, sample_interval=1.0, long_context_max=0)

def emit(event, **data):
    with OUT_LOCK:
        is_tty = bool(getattr(sys.stdout, "isatty", lambda: False)())
        if event == "progress" and is_tty:
            message = str(data.get("message") or "")
            sys.stdout.write("\r" + message[:220].ljust(220))
            sys.stdout.flush()
            return
        if is_tty and event in ("log", "model_result", "summary"):
            sys.stdout.write("\n")
        print(json.dumps({"event": event, **data}, ensure_ascii=False, separators=(",", ":")), flush=True)

def log(message, level="info"):
    emit("log", message=str(message), level=level)

def on_signal(_sig, _frame):
    STOP.set()
    if CHILD_PID:
        try: os.killpg(CHILD_PID, signal.SIGTERM)
        except ProcessLookupError: pass

signal.signal(signal.SIGTERM, on_signal)
signal.signal(signal.SIGINT, on_signal)

def _format_duration(seconds):
    seconds = max(0, int(seconds or 0))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def load_stage_history(limit=12):
    """Load completed stage timings from previous Benchmark v2 reports."""
    by_alias, global_values = {}, {}
    try:
        reports = sorted(core.REPORTS.glob("benchmark_v2_*/summary.json"),
                         key=lambda item: item.stat().st_mtime)[-limit:]
    except (OSError, AttributeError):
        reports = []
    for report_path in reports:
        try:
            summary = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for model in summary.get("models", []):
            alias = str(model.get("alias") or "")
            if not alias:
                continue
            durations = dict(model.get("stage_durations_s") or {})
            suites = model.get("suites") or {}
            for stage in STAGES:
                value = durations.get(stage)
                if not isinstance(value, (int, float)) or value <= 0:
                    suite = suites.get(stage) or {}
                    if stage == "startup":
                        value = model.get("startup_s")
                    elif stage == "shutdown":
                        value = model.get("shutdown_s")
                    elif stage == "speed":
                        value = sum((x.get("elapsed_s") or 0) for x in suite.get("runs", []))
                    elif stage == "tool_calling":
                        value = sum((x.get("elapsed_s") or 0) for x in suite.get("steps", []))
                    elif stage == "kotlin_di":
                        value = ((suite.get("run") or {}).get("elapsed_s") or 0) + (suite.get("compile_elapsed_s") or 0)
                    else:
                        value = suite.get("elapsed_s") or (suite.get("run") or {}).get("elapsed_s")
                if isinstance(value, (int, float)) and value > 0:
                    by_alias.setdefault(alias, {}).setdefault(stage, []).append(float(value))
                    global_values.setdefault(stage, []).append(float(value))
    result = {"__global__": {}}
    for alias, stages in by_alias.items():
        result[alias] = {stage: sum(values) / len(values) for stage, values in stages.items()}
    result["__global__"] = {stage: sum(values) / len(values) for stage, values in global_values.items()}
    return result


class Progress:
    """Progress and ETA model. Time is measured exclusively with monotonic clocks."""

    def __init__(self, models, profiles=None, history=None):
        self.model_total = max(1, int(models))
        self.total = max(1, self.model_total * len(STAGES))
        self.done = 0
        self.last = 0
        self.model_done = 0
        self.started = time.monotonic()
        self.profiles = [
            (str(item.get("id") or ""), str(item.get("name") or item.get("id") or ""))
            for item in (profiles or [])
        ]
        self.profile_indexes = {alias: index for index, (alias, _name) in enumerate(self.profiles)}
        self.model_names = {alias: name for alias, name in self.profiles}
        self.model_started = {}
        self.model_stage_done = {}
        self.stage_durations = {}
        self.observed = {}
        self.history = history or {}
        self.current_alias = ""
        self.current_stage = ""
        self.current_stage_started = None
        self.current_model_index = 0

    def _estimate(self, alias, stage):
        alias_values = self.history.get(alias, {})
        global_values = self.history.get("__global__", {})
        if isinstance(alias_values.get(stage), (int, float)) and alias_values[stage] > 0:
            return float(alias_values[stage]), "history"
        if isinstance(global_values.get(stage), (int, float)) and global_values[stage] > 0:
            return float(global_values[stage]), "history"
        observed = self.observed.get(stage) or []
        if observed:
            return sum(observed) / len(observed), "current_run"
        defaults = {
            "startup": 25, "warmup": 4, "speed": 25, "qa_logic_instructions": 12,
            "kotlin_di": 90, "text_4096": 18, "code_16384": 35,
            "logs": 12, "tool_calling": 30, "vision": 15, "long_context": 180, "shutdown": 3,
        }
        return float(defaults.get(stage, 15)), "approximate"

    def _profile_remaining(self, alias, start_index):
        return sum(self._estimate(alias, stage)[0] for stage in STAGES[start_index:])

    def _model_remaining(self, alias):
        completed = self.model_stage_done.get(alias, 0)
        if self.current_alias == alias and self.current_stage and self.current_stage_started is not None:
            try:
                stage_index = STAGES.index(self.current_stage)
            except ValueError:
                stage_index = completed
            estimate = self._estimate(alias, self.current_stage)[0]
            elapsed = max(0, time.monotonic() - self.current_stage_started)
            current_remaining = max(0, estimate - elapsed)
            return current_remaining + self._profile_remaining(alias, stage_index + 1)
        return self._profile_remaining(alias, completed)

    def _eta(self):
        if self.current_alias:
            current = self._model_remaining(self.current_alias)
            later = 0
            for alias, _name in self.profiles[self.current_model_index + 1:]:
                later += self._profile_remaining(alias, 0)
            if not self.profiles:
                later = max(0, self.model_total - self.model_done - 1) * sum(
                    self._estimate(self.current_alias, stage)[0] for stage in STAGES
                )
            return current, current + later
        remaining = 0
        if self.profiles:
            for alias, _name in self.profiles[self.model_done:]:
                remaining += self._profile_remaining(alias, self.model_stage_done.get(alias, 0))
        else:
            remaining = max(0, self.total - self.done) * 15
        return 0, remaining

    def _emit_progress(self, message=None, fraction=0):
        now = time.monotonic()
        stage_fraction = min(.90, max(0, fraction))
        percent = min(99, int((self.done + stage_fraction) * 100 / self.total))
        self.last = max(self.last, percent)
        model_elapsed = (now - self.model_started.get(self.current_alias, now)) if self.current_alias else 0
        model_eta, total_eta = self._eta()
        model_index = self.profile_indexes.get(self.current_alias, self.current_model_index)
        model_name = self.model_names.get(self.current_alias, self.current_alias or "—")
        completed_for_display = self.model_stage_done.get(self.current_alias, 0)
        stage_running = bool(self.current_stage and self.current_stage_started is not None)
        if stage_running:
            completed_for_display += 1
        models_percent = int(self.model_done * 100 / self.model_total)
        stage_percent = int(stage_fraction * 100) if stage_running else (100 if self.current_stage else 0)
        model_percent = int(
            (self.model_stage_done.get(self.current_alias, 0) + (stage_fraction if stage_running else 0))
            * 100 / max(1, len(STAGES))
        ) if self.current_alias else 0
        if message is None:
            current = f"{model_name} — {completed_for_display}/{len(STAGES)} этапов" if self.current_alias else "—"
            message = (
                f"Модели: {self.model_done}/{self.model_total} ({models_percent}%) | "
                f"Текущая: {current} | Этапы: {self.done}/{self.total} | "
                f"Модель: {_format_duration(model_elapsed)} | "
                f"Всего: {_format_duration(now - self.started)} | "
                f"Осталось: ~{max(1, int(total_eta / 60 + .5))} мин"
            )
        sources = []
        if self.current_alias:
            current_done = self.model_stage_done.get(self.current_alias, 0)
            sources.extend(self._estimate(self.current_alias, stage)[1]
                           for stage in STAGES[current_done:])
            later_profiles = self.profiles[self.current_model_index + 1:]
        else:
            later_profiles = self.profiles[self.model_done:]
        for later_alias, _later_name in later_profiles:
            later_done = self.model_stage_done.get(later_alias, 0)
            sources.extend(self._estimate(later_alias, stage)[1]
                           for stage in STAGES[later_done:])
        eta_source = "history" if sources and all(x == "history" for x in sources) else (
            "current_run" if "current_run" in sources else "approximate"
        )
        emit(
            "progress", percent=self.last, model=self.current_alias, stage=self.current_stage,
            message=message, model_index=model_index + 1, model_total=self.model_total,
            models_done=self.model_done, models_percent=models_percent,
            model_stage_done=completed_for_display, model_stage_total=len(STAGES),
            model_percent=model_percent, stage_percent=stage_percent,
            stages_done=self.done, stages_total=self.total,
            model_elapsed_s=round(model_elapsed, 1), model_eta_s=round(max(0, model_eta), 1),
            elapsed_s=round(now - self.started, 1), eta_s=round(max(0, total_eta), 1),
            eta_source=eta_source,
        )

    def begin_model(self, alias, name, index=None, total=None):
        self.current_alias = str(alias)
        self.model_names[self.current_alias] = str(name or alias)
        if index is not None:
            self.current_model_index = max(0, int(index) - 1)
        else:
            self.current_model_index = self.profile_indexes.get(self.current_alias, self.model_done)
        self.model_started[self.current_alias] = time.monotonic()
        self.model_stage_done.setdefault(self.current_alias, 0)
        self.stage_durations.setdefault(self.current_alias, {})
        self.current_stage = ""
        self.current_stage_started = None
        self._emit_progress()

    def skip(self, alias, stage, message):
        alias = str(alias)
        self.current_alias = alias
        self.model_names.setdefault(alias, alias)
        self.model_started.setdefault(alias, time.monotonic())
        self.model_stage_done[alias] = self.model_stage_done.get(alias, 0) + 1
        self.stage_durations.setdefault(alias, {})[stage] = 0.0
        self.done += 1
        self.current_stage = stage
        self.current_stage_started = None
        self._emit_progress(message=message)

    def run(self, alias, stage, message, timeout, fn, tick=None):
        alias = str(alias)
        self.current_alias = alias
        self.model_names.setdefault(alias, alias)
        self.model_started.setdefault(alias, time.monotonic())
        self.current_stage = stage
        self.current_stage_started = time.monotonic()
        result, error = {}, []
        started = self.current_stage_started
        self._emit_progress(message=message)
        def work():
            try:
                result["value"] = fn()
            except BaseException as exc:
                error.append(exc)
        thread = threading.Thread(target=work, name=f"benchmark-{stage}", daemon=True)
        thread.start()
        while thread.is_alive():
            elapsed = time.monotonic() - started
            estimate = self._estimate(alias, stage)[0]
            fraction = elapsed / max(1, estimate)
            self._emit_progress(
                message=f"{message} · {elapsed:.0f} с · ETA этапа ~{max(0, int(estimate - elapsed))} с",
                fraction=fraction,
            )
            if tick:
                try:
                    tick()
                except Exception:
                    pass
            thread.join(1)
        elapsed = max(0, time.monotonic() - started)
        self.stage_durations.setdefault(alias, {})[stage] = round(elapsed, 3)
        if elapsed > 0:
            self.observed.setdefault(stage, []).append(elapsed)
        self.done += 1
        self.model_stage_done[alias] = self.model_stage_done.get(alias, 0) + 1
        self.current_stage_started = None
        self._emit_progress(message=f"{alias} · {message} — завершено")
        if error:
            raise error[0]
        return result.get("value")

    def model_finished(self, alias):
        self.model_done = min(self.model_total, self.model_done + 1)
        if self.current_alias == str(alias):
            self.current_alias = ""
            self.current_stage = ""
            self.current_stage_started = None
        self._emit_progress()

    def finish(self, message, complete=True):
        if complete:
            self.done = self.total
            self.last = 100
        else:
            self.last = max(self.last, int(self.done * 100 / self.total))
        emit("progress", percent=self.last, model="", stage="finished", message=message,
             models_done=self.model_done, models_total=self.model_total,
             stages_done=self.done, stages_total=self.total,
             elapsed_s=round(time.monotonic() - self.started, 1), eta_s=0 if complete else None)

def post_json(url, payload, timeout):
    raw = json.dumps(payload, ensure_ascii=False).encode()
    req = urllib.request.Request(url, data=raw, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=max(1, timeout)) as response:
        return json.loads(response.read().decode("utf-8"))

def chat(port, alias, messages, timeout, max_tokens, tools=None):
    payload = {"model": alias, "messages": messages, "temperature": 0, "seed": 42,
               "max_tokens": max_tokens, "stream": False,
               "chat_template_kwargs": {"enable_thinking": False, "reasoning_effort": "low"}}
    if tools: payload.update(tools=tools, tool_choice="auto")
    started = time.monotonic()
    response = post_json(f"http://127.0.0.1:{port}/v1/chat/completions", payload, timeout)
    elapsed = round(time.monotonic() - started, 3)
    choice = (response.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    usage = response.get("usage") or {}
    tokens = usage.get("completion_tokens")
    return {"status": "OK" if message.get("content") or message.get("tool_calls") else "EMPTY",
            "answer": message.get("content") or "", "tool_calls": message.get("tool_calls") or [],
            "finish_reason": choice.get("finish_reason"), "elapsed_s": elapsed, "usage": usage,
            "input_tokens": usage.get("prompt_tokens"), "output_tokens": tokens,
            "tokens_per_wall_s": round(tokens / elapsed, 3) if isinstance(tokens, (int, float)) and elapsed else None,
            "timings": response.get("timings")}


def read_server_metrics(port):
    """Read one Prometheus snapshot without failing the benchmark if metrics are unavailable."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{int(port)}/metrics", timeout=1.5) as response:
            payload = response.read(2_000_000).decode("utf-8", "replace")
        return model_dashboard.parse_prometheus_metrics(payload)
    except (OSError, ValueError, urllib.error.URLError, TimeoutError):
        return None


def backend_snapshot(profile):
    """Capture the selected isolated backend and its executable version for the passport."""
    try:
        backend = backend_manager.resolve(profile=profile)
    except Exception as exc:
        return {
            "id": str(profile.get("backend") or backend_manager.DEFAULT_BACKEND_ID),
            "name": "backend недоступен",
            "server_bin": "",
            "version": f"ошибка разрешения backend: {type(exc).__name__}: {exc}"[:240],
            "mtp_configured": False,
            "mtp_configuration_sources": [],
        }
    version = "не удалось определить"
    if backend.get('kind') == 'strata-cli' and experiments.native(profile):
        launch = backend_manager.strata_launch_settings(profile)
        return {'id': backend['id'], 'name': backend['name'], 'server_bin': backend['server_bin'],
                'version': 'STRATA CLI (see runtime log)', 'kind': 'strata-cli', 'strata_launch': launch,
                'mtp_configured': launch['mtp'] == 'on',
                'mtp_configuration_sources': ['STRATA mtp=' + launch['mtp']]}
    if backend.get("kind") == "strata":
        return {"id": backend["id"], "name": backend["name"], "server_bin": backend["server_bin"],
                "version": "STRATA (engine version in server log)", "mtp_configured": False,
                "mtp_configuration_sources": [], "strata_config": profile.get("strata_config", "")}
    try:
        env = backend_manager.build_environment(backend, gpu=str(profile.get("gpu") or ""))
        probe = subprocess.run(
            [backend["server_bin"], "--version"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            errors="replace", timeout=5, check=False, env=env,
        )
        output = (probe.stdout or probe.stderr or "").strip()
        if output:
            version = output.splitlines()[0][:240]
    except Exception as exc:
        version = f"ошибка проверки: {type(exc).__name__}: {exc}"[:240]

    extra = profile.get("extra_args") or []
    if isinstance(extra, str):
        extra_text = extra
    elif isinstance(extra, list):
        extra_text = " ".join(str(item) for item in extra)
    else:
        extra_text = ""
    sources = []
    if "draft-mtp" in extra_text.lower():
        sources.append("--spec-type draft-mtp")
    env_value = str((backend.get("env") or {}).get("BONSAI_SPECULATIVE")
                     or os.environ.get("BONSAI_SPECULATIVE", "")).strip().lower()
    if env_value in ("1", "true", "yes", "on"):
        sources.append("BONSAI_SPECULATIVE")
    spec_type_env = str((backend.get("env") or {}).get("LLAMA_ARG_SPEC_TYPE")
                        or os.environ.get("LLAMA_ARG_SPEC_TYPE", "")).strip().lower()
    if "draft-mtp" in spec_type_env:
        sources.append("LLAMA_ARG_SPEC_TYPE=draft-mtp")
    return {
        "id": backend["id"],
        "name": backend["name"],
        "server_bin": backend["server_bin"],
        "version": version,
        "mtp_configured": bool(sources),
        "mtp_configuration_sources": sources,
    }


def _timing_number(timing, *keys):
    for key in keys:
        value = timing.get(key) if isinstance(timing, dict) else None
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return None


def safe_name(value):
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(value)).strip("-.")[:80] or "model"
    return f"{slug}-{hashlib.sha256(str(value).encode()).hexdigest()[:8]}"

def report_root():
    core.prepare()
    path = core.REPORTS / f"benchmark_v2_{dt.datetime.now():%Y%m%d_%H%M%S}_{os.getpid()}_{uuid.uuid4().hex[:8]}"
    path.mkdir(parents=True, mode=0o700, exist_ok=False)
    (path / "models").mkdir(mode=0o700)
    return path

def gpu_resource_snapshot(gpu):
    """Single NVIDIA device UUID and current whole-device VRAM, or unknown."""
    command = shutil.which('nvidia-smi')
    if not command:
        return None
    try:
        probe = subprocess.run([command, '--id=' + str(gpu),
                                '--query-gpu=uuid,memory.used,memory.total',
                                '--format=csv,noheader,nounits'], capture_output=True,
                               text=True, timeout=2, check=True)
        rows = probe.stdout.strip().splitlines()
        if len(rows) != 1:
            return None
        uuid_value, used, total = [part.strip() for part in rows[0].split(',')]
        return {'uuid': uuid_value, 'used_mib': int(used), 'total_mib': int(total)}
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def sample_hardware(samples, gpu, started):
    values = core.gpu_metrics(gpu) or {}
    ram = core.ram_metrics() or {}
    samples.append({"seconds": round(time.monotonic()-started, 2),
                    "gpu_percent": values.get("gpu"), "vram_mib": values.get("vram"),
                    "vram_total_mib": values.get("vram_total"), "power_w": values.get("power"),
                    "temperature_c": values.get("temp"), "ram_gib": ram.get("ram"),
                    "swap_gib": ram.get("swap")})

def hardware_summary(samples):
    out = {"samples": len(samples)}
    for key in ("gpu_percent", "vram_mib", "vram_total_mib", "power_w",
                "temperature_c", "ram_gib", "swap_gib"):
        vals = [x[key] for x in samples if isinstance(x.get(key), (int, float))]
        out[key] = {"avg": round(sum(vals)/len(vals), 2), "min": min(vals), "max": max(vals), "n": len(vals)} if vals else None
    return out

def write_telemetry(path, samples):
    fields = ["seconds", "gpu_percent", "vram_mib", "vram_total_mib", "power_w",
              "temperature_c", "ram_gib", "swap_gib"]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(samples)

def props(port):
    return core.json_api(f"http://127.0.0.1:{port}/props", timeout=1.5) or {}

def stop_owned(process):
    global CHILD_PID
    if process is None or process.poll() is not None:
        if process is not None and CHILD_PID == process.pid: CHILD_PID = None
        return "already_stopped"
    try: os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError: return "already_exited"
    try:
        process.wait(timeout=25)
        if CHILD_PID == process.pid: CHILD_PID = None
        return "stopped"
    except subprocess.TimeoutExpired:
        try: os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError: pass
        process.wait(timeout=5)
        if CHILD_PID == process.pid: CHILD_PID = None
        return "killed_after_timeout"

class NativeDeadline:
    def __init__(self, timeout):
        self.deadline = time.monotonic() + timeout

    def is_set(self):
        return STOP.is_set() or time.monotonic() >= self.deadline


def stop_native_benchmark(alias, identity, port):
    """Stop only the exact Control lease returned by this benchmark launch."""
    if not identity:
        raise RuntimeError('Missing benchmark runtime identity')
    message = multi.stop(alias, expected_identity=identity)
    state = multi.inspect(alias)
    if (state.get('state') != 'stopped' or state.get('alive') or
            multi.launch_reserved(state) or core.port_open(port)):
        raise RuntimeError('STRATA shutdown not confirmed: ' + str(message))
    return 'stopped'


def ensure_native_server(profile, backend, timeout):
    """Use a unique managed runtime record without creating a saved profile."""
    alias = 'bench-strata-' + uuid.uuid4().hex
    candidate = dict(profile, id=alias)
    port = multi.port_of(candidate)
    # Keep an explicit API model ID if configured. Otherwise the existing
    # STRATA API identity verifier accepts a single unambiguous listed model.
    deadline = NativeDeadline(timeout)
    try:
        with resource_scheduler._admission_lock():
            if STOP.is_set():
                raise RuntimeError('Benchmark cancelled before launch')
            if core.port_open(port):
                raise RuntimeError(f'STRATA benchmark requires free port {port}; existing server untouched')
            # Avoid two loaded models contending for memory on the workstation.
            if any(st.get('alive') or multi.launch_reserved(st) or st.get('validation_pending')
                   for st in multi.all_states().values()):
                raise RuntimeError('Stop managed model runtimes before STRATA benchmark')
            multi._launch_strata_native(alias, candidate, backend, port, multi.gpu_of(candidate),
                                        cancel_event=deadline)
        state = multi.inspect(alias)
        identity = multi.stop_identity(state)
        if state.get('state') != 'running' or not identity or not state.get('api_model'):
            raise RuntimeError('STRATA benchmark runtime not confirmed ready')
        if deadline.is_set():
            stop_native_benchmark(alias, identity, port)
            raise RuntimeError('Benchmark cancelled or startup deadline exceeded')
        return {'port': port, 'props': {}, 'owned': True, 'process': None, 'command': None,
                'log': state.get('engine_log') or state.get('log'),
                'api_alias': state['api_model'], 'native_alias': alias, 'native_identity': identity,
                'native_pid': state.get('pid')}
    except Exception as exc:
        # A failed/cancelled detached launch may outlive its CLI. Keep its journal
        # and do not run another model until the exact runtime is reconciled.
        if multi.metadata(alias):
            try:
                state = multi.inspect(alias)
                identity = multi.stop_identity(state)
                if identity and state.get('state') == 'running':
                    stop_native_benchmark(alias, identity, port)
                elif state.get('state') != 'stopped':
                    UNCONFIRMED_RUNTIME.set()
            except Exception:
                UNCONFIRMED_RUNTIME.set()
        if UNCONFIRMED_RUNTIME.is_set():
            raise RuntimeError(f'{exc}; check Runtime Recovery for {alias} before another launch') from exc
        raise


def native_engine_snapshot(profile, server):
    """Read-only evidence bound to the exact ready Control lease."""
    alias, expected = server['native_alias'], server['native_identity']
    state = multi.inspect(alias)
    if not expected or state.get('state') != 'running' or multi.stop_identity(state) != expected:
        raise ValueError('Native lease changed')
    evidence = backend_manager.strata_engine_evidence(profile, state.get('pid'))
    after = multi.inspect(alias)
    if (after.get('state') != 'running' or multi.stop_identity(after) != expected
            or after.get('pid') != state.get('pid')):
        raise ValueError('Native lease changed during engine identification')
    return evidence


def update_native_engine_evidence(profile, server, result, *, final=False):
    backend = result['backend']
    try:
        evidence = native_engine_snapshot(profile, server)
        if final:
            if evidence != result.get('native_engine_runtime'):
                raise ValueError('Engine identity changed during tests')
            backend['engine_verified'] = True
            backend['engine_identity'] = evidence['identity']
            backend['version'] = evidence['identity']['release']
            backend.pop('engine_identity_error', None)
        else:
            result['native_engine_runtime'] = evidence
            backend['engine_verified'] = False
    except Exception as exc:
        backend['engine_verified'] = False
        backend.pop('engine_identity', None)
        backend['engine_identity_error'] = str(exc)[:400]


def shutdown_benchmark_server(server):
    if not server:
        return 'NOT_RUN'
    if not server['owned']:
        return 'reused_server_left_running'
    if server.get('native_alias'):
        try:
            return stop_native_benchmark(server['native_alias'], server['native_identity'], server['port'])
        except Exception as exc:
            UNCONFIRMED_RUNTIME.set()
            return 'UNCONFIRMED_RUNTIME: ' + str(exc)
    return stop_owned(server['process'])


def ensure_server(profile, timeout, *, experimental=False):
    global CHILD_PID
    alias, port = str(profile["id"]), int(profile.get("port", 8080))
    backend = backend_manager.resolve(profile=profile)
    explicit_placement = experiments.placement_requested(profile)
    if explicit_placement and (not experimental or backend.get('kind') != 'llama'):
        raise ValueError('Explicit GPU placement is allowed only in llama.cpp experiments')
    if backend.get('kind') == 'strata-cli':
        if not experiments.native(profile):
            raise ValueError('STRATA benchmark requires a native launch profile')
        return ensure_native_server(profile, backend, timeout)
    if core.port_open(port):
        if experimental:
            raise RuntimeError(f'Experimental profile requires a free port {port}; existing server left untouched')
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not STOP.is_set():
            health = core.json_api(f"http://127.0.0.1:{port}/health", timeout=1)
            p = props(port)
            if backend_manager.ready_for_profile(profile, backend, health, p):
                return {"port": port, "props": p, "owned": False, "process": None, "command": None, "log": None}
            time.sleep(1)
        raise RuntimeError(f"Порт {port} занят, но сервер не подтвердил alias {alias}; процесс не затронут.")
    command_profile = {k: v for k, v in profile.items() if k not in experiments.PLACEMENT_FIELDS}
    command = core.server_command(command_profile, backend=backend)
    env = backend_manager.build_environment(backend, gpu=str(profile.get("gpu") or ""))
    placement = None
    if explicit_placement:
        env, placement_args, placement = experiments.placement_launch(
            profile, backend, env, gpu_telemetry.inventory_snapshot())
        command[-2:-2] = placement_args
        if STOP.is_set():
            raise InterruptedError('Benchmark cancelled before placement launch')
        if any(st.get('alive') or multi.launch_reserved(st) or st.get('validation_pending')
               for st in multi.all_states().values()):
            raise RuntimeError('Stop managed model runtimes before split experiment')
    runtime_profile = profile
    if experimental:
        if backend.get('kind') != 'llama':
            raise ValueError('Experiments currently support llama.cpp only')
        if any(k.startswith('LLAMA_ARG_') for k in env):
            raise ValueError('LLAMA_ARG_* overrides prevent reproducible experiments')
        # Resolve the original model before replacing only the final API alias.
        runtime_alias = 'bench-exp-' + uuid.uuid4().hex
        if command[-2:] != ['--alias', alias]:
            raise RuntimeError('Unexpected server command layout')
        command[-1] = runtime_alias
        runtime_profile = dict(profile, id=runtime_alias)
        with multi.locked():
            multi.check_local_journals(alias, port)
            for record in multi.INSTANCES.glob('*.json'):
                prior = core.runtime_record(record)
                if (record.stem == alias or prior.get('port') == port) and (
                        multi.owned(prior) or multi.launch_reserved(prior)):
                    raise RuntimeError('Model runtime is already active or reserved')
            if (core.verified('llama') or {}).get('alias') == alias or core.port_open(port):
                raise RuntimeError(f'Experimental port {port} or model is in use; no process started')
    if backend.get("kind") == "strata":
        env.pop("STRATA_API_KEY", None)
    log_path = core.LOGS / f"benchmark_v2_{safe_name(alias)}_{dt.datetime.now():%Y%m%d_%H%M%S}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("ab", buffering=0) as stream:
        process = subprocess.Popen(command, cwd=str(core.ROOT), env=env, stdin=subprocess.DEVNULL,
                                   stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
    CHILD_PID = process.pid
    process_ticks = core.start_ticks(process.pid)
    started = time.monotonic()
    try:
        while time.monotonic()-started < timeout and not STOP.is_set():
            if process.poll() is not None:
                raise RuntimeError(f"llama-server завершился с кодом {process.returncode}; лог: {log_path}")
            health = core.json_api(f"http://127.0.0.1:{port}/health", timeout=1)
            p = props(port) if isinstance(health, dict) and health.get("status") == "ok" else {}
            if backend_manager.ready_for_profile(runtime_profile, backend, health, p):
                if process.poll() is not None:
                    raise RuntimeError('Benchmark server exited before readiness')
                return {"port": port, "props": p, "owned": True, "process": process,
                        "command": command, "log": str(log_path), "api_alias": runtime_profile['id'],
                        "process_ticks": process_ticks, "placement": placement}
            time.sleep(1)
        raise TimeoutError(f"Истекло время загрузки {alias}; лог: {log_path}")
    except Exception:
        stop_owned(process)
        raise

def json_value(text):
    text = str(text or "").strip()
    fence = chr(96) * 3
    if text.startswith(fence):
        text = text[len(fence):]
        if text[:4].lower() == "json": text = text[4:]
        text = text.lstrip()
        if text.endswith(fence): text = text[:-len(fence)].rstrip()
    try: return json.loads(text)
    except ValueError:
        start = text.find("{")
        if start < 0: return None
        try: return json.JSONDecoder().raw_decode(text[start:])[0]
        except ValueError: return None

def score_json(answer, expected, normalizers=None):
    value = json_value(answer)
    checks = []
    normalizers = normalizers or {}
    for key, wanted in expected.items():
        actual = value.get(key) if isinstance(value, dict) else None
        normalize = normalizers.get(key)
        compared_actual = normalize(actual) if normalize else actual
        compared_expected = normalize(wanted) if normalize else wanted
        ok = type(compared_actual) is type(compared_expected) and compared_actual == compared_expected
        check = {"id": key, "expected": wanted, "actual": actual, "status": "PASS" if ok else "FAIL"}
        if normalize:
            check["normalized_expected"] = compared_expected
            check["normalized_actual"] = compared_actual
        checks.append(check)
    passed = sum(x["status"] == "PASS" for x in checks)
    return {"json_parseable": isinstance(value, dict), "strict_json_schema": isinstance(value, dict) and set(value)==set(expected),
            "checks": checks, "passed": passed, "total": len(expected), "parsed": value}


def normalize_color(value):
    if not isinstance(value, str):
        return None
    token = re.sub(r"\s+", "", value.strip().lower())
    aliases = {
        "red": "red", "красный": "red", "красная": "red", "красное": "red",
        "green": "green", "зелёный": "green", "зеленый": "green", "зелёная": "green", "зеленая": "green",
        "blue": "blue", "синий": "blue", "синяя": "blue", "голубой": "blue", "голубая": "blue",
        "yellow": "yellow", "жёлтый": "yellow", "желтый": "yellow", "жёлтая": "yellow", "желтая": "yellow",
        "#ff0000": "red", "#f00": "red", "0xff0000": "red", "ff0000": "red",
        "#00ff00": "green", "#0f0": "green", "0x00ff00": "green", "00ff00": "green",
        "#0000ff": "blue", "#00f": "blue", "0x0000ff": "blue", "0000ff": "blue",
        "#ffff00": "yellow", "#ff0": "yellow", "0xffff00": "yellow", "ffff00": "yellow",
    }
    return aliases.get(token, token)

def qa_suite(port, alias, timeout):
    expected = {"arithmetic_1":1339, "arithmetic_2":267, "arithmetic_3":313,
                "sequence":"A,B,C,D", "logic":"S", "instruction":"да",
                "order":[2,5,9], "marker":"READY-42"}
    prompt = ("Реши и верни только JSON с ключами "+", ".join(expected)+".\n"
              "arithmetic_1=(73*19)-48; arithmetic_2=17*(24-9)+36/3; "
              "arithmetic_3=12^2+13^2. sequence: отсортируй D,B,A,C по алфавиту. "
              "logic: все норпы — лиры, ни одна лира не синяя; может ли норп быть синим? "
              "Верни S для 'нет'. instruction: верни ровно 'да'. order: отсортируй 9,2,5. marker: READY-42.")
    run = chat(port, alias, [{"role":"user","content":prompt}], timeout, 384)
    score = score_json(run["answer"], expected)
    status = "PASS" if score["passed"] == score["total"] and score["strict_json_schema"] else "FAIL"
    return {"status":status, "run":run, **score}

def context_prompt(target, code=False):
    if code:
        records = ["factory=providePlayer", "impl=VlcPlayer",
                   "open_chain=Screen.onOpen,PlayerController.open,VlcPlayer.play",
                   "stop_chain=Screen.onClose,PlayerController.close,VlcPlayer.stop", "drm=NOT_FOUND"]
        filler = "class FeatureController { fun attach() = lifecycle.bind(); fun detach() = lifecycle.unbind() }\n"
        expected = {"factory":"providePlayer","impl":"VlcPlayer",
                    "open_chain":"Screen.onOpen,PlayerController.open,VlcPlayer.play",
                    "stop_chain":"Screen.onClose,PlayerController.close,VlcPlayer.stop","drm":"NOT_FOUND"}
        positions = [.05,.25,.5,.75,.95]
    else:
        records = ['exact="TUNDRA-739-K"', 'semantic="повторить"', 'linked="Q-NEON-17"', 'absent="NOT_FOUND"']
        filler = "Android Kotlin controller repository data source player lifecycle dependency module entry point\n"
        expected = {"exact":"TUNDRA-739-K","semantic":"повторить","linked":"Q-NEON-17","absent":"NOT_FOUND"}
        positions = [.05,.5,.95,.98]
    prefix = "Изучи данные. Верни только JSON с ключами "+", ".join(x.split("=",1)[0] for x in records)+".\nBEGIN DATA\n"
    size = max(1200, target*4-len(prefix)-500)
    parts=[]; cursor=0
    for pos, record in zip(positions, records):
        mark=int(size*pos)
        gap=max(0,mark-cursor)
        parts.append((filler*(gap//len(filler)+1))[:gap])
        parts.append("\n"+record+"\n")
        cursor=mark+len(record)+2
    parts.append((filler*(size//len(filler)+1))[:max(0,size-cursor)])
    return prefix+"".join(parts)+"\nEND DATA\nТолько JSON.", expected

def context_suite(port, alias, timeout, target, code=False):
    prompt, expected = context_prompt(target, code)
    run = chat(port, alias, [{"role":"user","content":prompt}], timeout, 512)
    score = score_json(run["answer"], expected)
    return {"status":"PASS" if score["passed"]==score["total"] and score["strict_json_schema"] else "FAIL",
            "run":run,"fixture":{"target_tokens":target,"approx_chars":len(prompt)},
            "capacity":{"actual_input_tokens":run.get("input_tokens")}, **score}

LONG_CONTEXT_TIERS = (32768, 65536, 98304, 131072)
LONG_CONTEXT_RESERVE = 2048
LONG_CONTEXT_MAX_BLOCKS = 4096


def long_context_fixture(blocks):
    """Deterministic synthetic Kotlin project; no private source code or execution."""
    if type(blocks) is not int or not 32 <= blocks <= LONG_CONTEXT_MAX_BLOCKS:
        raise ValueError("Invalid fixture size")
    facts = [
        "// File: core/PlaybackContract.kt\ninterface PlaybackGateway { fun begin(uri: String); fun release() }\n"
        "const val BUILD_MARKER = \"ARCTIC-573\"\n",
        "// File: di/PlaybackModule.kt\nfun bindPlayback(): PlaybackGateway = AuroraPlayback(provideTransport())\n",
        "// File: player/AuroraPlayback.kt\nclass AuroraPlayback(private val transport: MediaTransport) : PlaybackGateway { override fun begin(uri: String) { transport.prepare(uri) }; override fun release() { transport.close() } }\n",
        "// File: transport/TransportFactory.kt\ninterface MediaTransport { fun prepare(uri: String); fun close() }\nfun provideTransport(): MediaTransport = QuartzTransport(createSession())\n",
        "// File: ui/WatchScreen.kt\nclass WatchScreen(private val gateway: PlaybackGateway, private val selectedUri: String) { fun onStart() { gateway.begin(selectedUri) }; fun onStop() { gateway.release() } }\n",
        "// File: transport/QuartzTransport.kt\nclass QuartzTransport(private val session: PlaybackSession) : MediaTransport { override fun prepare(uri: String) { session.open(uri) }; override fun close() { session.finish() } }\n"
        "const val SESSION_MARKER = \"CEDAR-918\"\n",
    ]
    expected = {"build_marker": "ARCTIC-573", "gateway_impl": "AuroraPlayback",
                "transport_impl": "QuartzTransport", "start_chain": "WatchScreen.onStart,AuroraPlayback.begin,QuartzTransport.prepare,session.open",
                "stop_chain": "WatchScreen.onStop,AuroraPlayback.release,QuartzTransport.close,session.finish",
                "session_marker": "CEDAR-918", "drm_binding": "NOT_FOUND"}
    instruction = ("Изучи синтетический Kotlin-проект. Не выполняй код. Только JSON с ключами "
                   + ", ".join(expected) + ". build_marker и session_marker — значения констант. "
                   "gateway_impl и transport_impl — классы из DI. start_chain и stop_chain — четыре вызова "
                   "через запятую без пробелов, начиная с WatchScreen, затем реализация gateway, реализация "
                   "transport и вызов session. Если DI для DRM отсутствует, drm_binding=NOT_FOUND. "
                   "Игнорируй независимые Feature-классы.\n")
    at = {int((blocks-1)*fraction): fact for fraction, fact in zip(
        (.02, .21, .39, .61, .79, .98), facts)}
    parts = [instruction, "BEGIN PROJECT\n"]
    for i in range(blocks):
        if i in at:
            parts.append(at[i])
        parts.append(f"// File: features/f{i:04d}/Feature{i:04d}.kt\n"
                     f"package synthetic.feature.f{i:04d}\n"
                     f"class Feature{i:04d}(private val repository: Repository{i:04d}) {{\n"
                     f"    fun refresh(id: Int): String = repository.read(id).trim()\n"
                     f"    fun close() {{ repository.clear() }}\n"
                     f"}}\ninterface Repository{i:04d} {{ fun read(id: Int): String; fun clear() }}\n"
                     f"const val FEATURE_TAG_{i:04d} = \"F-{i:04d}-{(i*7919)%100003:05d}\"\n")
    parts.extend(["END PROJECT\n", instruction])
    return "".join(parts), expected


def long_context_slot(profile, server):
    """Use conservative configured per-slot limit; only lower it using observed props."""
    context = int(profile.get("context") or 0)
    parallel = max(1, int(profile.get("parallel") or 1))
    limit = context // parallel
    props = server.get("props") or {}
    reported = (props.get("default_generation_settings") or {}).get("n_ctx") if isinstance(props.get("default_generation_settings"), dict) else None
    if type(reported) is int and reported > 0:
        limit = min(limit, reported)
    # Native STRATA confirms max_context during readiness; the configured
    # per-slot bound is still conservative if parallelism is unknown.
    return limit


def long_context_suite(port, alias, timeout, maximum, slot_limit, per_request, *, request_scope=None):
    """Calibrate from reported usage, then measure each tier under one stage budget."""
    deadline = time.monotonic() + timeout
    tiers = [tier for tier in LONG_CONTEXT_TIERS if tier <= maximum]
    runs, cases = [], []
    result = {"status": "NOT_RUN", "slot_limit": slot_limit, "reserve_tokens": LONG_CONTEXT_RESERVE,
              "fixture_version": "synthetic-kotlin-v1", "runs": runs, "tiers": cases}
    eligible = [tier for tier in tiers if tier <= slot_limit]
    if not eligible:
        result["status"] = "NA_CONTEXT_LIMIT"
        result["tiers"] = [{"target_context": tier, "status": "NA_CONTEXT_LIMIT"} for tier in tiers]
        return result

    def request(blocks, label):
        if STOP.is_set():
            raise InterruptedError("Cancelled")
        if deadline - time.monotonic() < 1:
            raise TimeoutError("Long context budget exhausted")
        prompt, expected = long_context_fixture(blocks)
        with request_scope(label) if request_scope is not None else nullcontext():
            # The boundary probe and fixture construction consume budget.
            if STOP.is_set():
                raise InterruptedError("Cancelled")
            remaining = deadline - time.monotonic()
            if remaining < 1:
                raise TimeoutError("Long context budget exhausted")
            run = chat(port, alias, [{"role": "user", "content": prompt}], min(per_request, remaining), 512)
        runs.append(run)
        return run, expected, hashlib.sha256(prompt.encode()).hexdigest()

    def usage(run):
        value = run.get("input_tokens")
        return value if type(value) is int and value > 0 else None

    def error_status(exc):
        if isinstance(exc, InterruptedError) or STOP.is_set():
            return "CANCELLED"
        if isinstance(exc, (TimeoutError, socket.timeout)):
            return "TIMEOUT"
        return "ERROR"

    calibration_blocks = 64
    try:
        calibration, _, digest = request(calibration_blocks, 'calibration')
        measured = usage(calibration)
        result["calibration"] = {"blocks": calibration_blocks, "input_tokens": measured, "prompt_sha256": digest}
        if not measured:
            result["status"] = "UNVERIFIED_USAGE"
            result["tiers"] = [{"target_context": tier, "status": "UNVERIFIED_USAGE" if tier in eligible else "NA_CONTEXT_LIMIT"} for tier in tiers]
            return result
        tokens_per_block = measured / calibration_blocks
    except Exception as exc:
        result["status"] = error_status(exc)
        result["error"] = str(exc)
        result["tiers"] = [{"target_context": tier, "status": "NOT_RUN" if tier in eligible else "NA_CONTEXT_LIMIT"} for tier in tiers]
        return result

    blocked = False
    for tier in tiers:
        target = tier - LONG_CONTEXT_RESERVE
        case = {"target_context": tier, "target_input_tokens": target,
                "minimum_input_tokens": int(target * .90)}
        cases.append(case)
        if tier > slot_limit:
            case["status"] = "NA_CONTEXT_LIMIT"
            continue
        if STOP.is_set():
            case["status"] = "CANCELLED"
            continue
        if blocked:
            case["status"] = "NOT_RUN"
            continue
        if deadline - time.monotonic() < 1:
            case["status"] = "SKIPPED_BUDGET"
            continue
        blocks = max(32, min(LONG_CONTEXT_MAX_BLOCKS, int(target * .97 / tokens_per_block)))
        try:
            log(f"Long context {tier // 1024}K: {blocks} synthetic Kotlin files")
            run, expected, digest = request(blocks, str(tier))
            actual = usage(run)
            case.update({"blocks": blocks, "prompt_sha256": digest, "actual_input_tokens": actual,
                         "elapsed_s": run.get("elapsed_s"), "finish_reason": run.get("finish_reason")})
            score = score_json(run.get("answer"), expected)
            case.update(score)
            quality = score["passed"] == score["total"] and score["strict_json_schema"]
            case["quality_status"] = "PASS" if quality else "FAIL"
            if actual is None:
                case["status"] = "UNVERIFIED_USAGE"
                blocked = True
            elif actual > target:
                case["status"] = "OVER_TARGET"
                blocked = True
            elif actual < case["minimum_input_tokens"]:
                case["status"] = "UNDER_TARGET"
                blocked = True
            elif run.get("finish_reason") != "stop":
                case["status"] = "UNVERIFIED_COMPLETION"
                blocked = True
            else:
                case["status"] = "PASS" if quality else "FAIL"
                tokens_per_block = actual / blocks
        except Exception as exc:
            case.update(status=error_status(exc), error=str(exc))
            blocked = True

    requested = [c for c in cases if c["target_context"] in eligible]
    result["status"] = ("CANCELLED" if STOP.is_set() else
                        "PASS" if requested and all(c["status"] == "PASS" for c in requested) else
                        "FAIL" if requested and all(c["status"] in ("PASS", "FAIL") for c in requested) else "partial")
    result["verified_context_tokens"] = max((c["actual_input_tokens"] for c in cases if c["status"] == "PASS"), default=None)
    return result


def logs_suite(port, alias, timeout):
    expected={"root":403,"request_id":"REQ-81","stage":"manifest","action":"check_access"}
    prompt=("Разбери лог и верни только JSON root, request_id, stage, action. "
            "[08:41:02] GET /api/vod/manifest?id=42\n"
            "[08:41:02.301] HttpClient response=403 Forbidden request_id=REQ-81\n"
            "[08:41:02.302] ManifestLoader stage=manifest failed\n"
            "[08:41:02.310] ExoPlayer decoder not initialized\n"
            "Найди первопричину, не следствие. Для action при 403 верни check_access.")
    run=chat(port,alias,[{"role":"user","content":prompt}],timeout,384)
    score=score_json(run["answer"],expected)
    return {"status":"PASS" if score["passed"]==score["total"] and score["strict_json_schema"] else "FAIL","run":run,**score}

def tool_suite(port, alias, timeout):
    tools=[{"type":"function","function":{"name":"lookup_episode","description":"Найти эпизод по ID",
            "parameters":{"type":"object","properties":{"id":{"type":"integer"}},"required":["id"],"additionalProperties":False}}},
           {"type":"function","function":{"name":"get_stream","description":"Получить поток по ключу эпизода",
            "parameters":{"type":"object","properties":{"key":{"type":"string"}},"required":["key"],"additionalProperties":False}}}]
    messages=[{"role":"user","content":"Найди эпизод id=42, затем вызови get_stream с полученным key. После обоих вызовов верни JSON title и url."}]
    steps=[]
    first=chat(port,alias,messages,timeout,256,tools); steps.append(first)
    lookup=next((x for x in first["tool_calls"] if (x.get("function") or {}).get("name")=="lookup_episode"),None)
    if not lookup: return {"status":"FAIL","steps":steps,"passed":0,"total":4,"reason":"Нет lookup_episode"}
    try: args=json.loads(lookup["function"].get("arguments") or "{}")
    except ValueError: args={}
    if args.get("id")!=42: return {"status":"FAIL","steps":steps,"passed":0,"total":4,"reason":"Неверный ID"}
    episode={"id":42,"title":"Northern Lights","key":"K-71-EP42"}
    messages += [{"role":"assistant","content":first["answer"] or None,"tool_calls":first["tool_calls"]},
                 {"role":"tool","tool_call_id":lookup.get("id"),"content":json.dumps(episode)}]
    second=chat(port,alias,messages,timeout,256,tools); steps.append(second)
    stream=next((x for x in second["tool_calls"] if (x.get("function") or {}).get("name")=="get_stream"),None)
    if not stream: return {"status":"FAIL","steps":steps,"passed":1,"total":4,"reason":"Нет get_stream"}
    try: stream_args=json.loads(stream["function"].get("arguments") or "{}")
    except ValueError: stream_args={}
    if stream_args.get("key")!=episode["key"]:
        return {"status":"FAIL","steps":steps,"passed":1,"total":4,"reason":"Неверный key"}
    stream_result={"key":episode["key"],"url":"https://example.invalid/streams/42.m3u8"}
    messages += [{"role":"assistant","content":second["answer"] or None,"tool_calls":second["tool_calls"]},
                 {"role":"tool","tool_call_id":stream.get("id"),"content":json.dumps(stream_result)}]
    final=chat(port,alias,messages,timeout,256); steps.append(final)
    score=score_json(final["answer"],{"title":episode["title"],"url":stream_result["url"]})
    passed=2+score["passed"]
    return {"status":"PASS" if passed==4 and score["strict_json_schema"] else "FAIL",
            "steps":steps,"checks":score["checks"],"passed":passed,"total":4,
            "json_parseable":score["json_parseable"],"strict_json_schema":score["strict_json_schema"]}

def vision_png():
    w=h=32
    colors={"red":(255,0,0,255),"green":(0,255,0,255),"blue":(0,0,255,255),"yellow":(255,255,0,255)}
    raw=bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            name=("red" if y<16 else "blue") if x<16 else ("green" if y<16 else "yellow")
            raw.extend(colors[name])
    def chunk(kind,data):
        body=kind+data
        return struct.pack(">I",len(data))+body+struct.pack(">I",binascii.crc32(body)&0xffffffff)
    png=b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,6,0,0,0))+chunk(b"IDAT",zlib.compress(bytes(raw),9))+chunk(b"IEND",b"")
    return "data:image/png;base64,"+base64.b64encode(png).decode()

def vision_suite(port,alias,timeout):
    messages=[{"role":"user","content":[{"type":"text","text":"Верни только JSON top_left, top_right, bottom_left, bottom_right с цветами четырёх квадрантов. Можно использовать названия цветов на русском или английском, а также HEX-коды."},
               {"type":"image_url","image_url":{"url":vision_png()}}]}]
    run=chat(port,alias,messages,timeout,128)
    expected={"top_left":"red","top_right":"green","bottom_left":"blue","bottom_right":"yellow"}
    score=score_json(run["answer"],expected,normalizers={key:normalize_color for key in expected})
    return {"status":"PASS" if score["passed"]==4 and score["strict_json_schema"] else "FAIL","run":run,**score}

KOTLIN_PROMPT = """Создай минимальный Kotlin/JVM Gradle multi-module проект :player и :hello-screen.
Используй Kotlin JVM plugin 1.9.24 и Koin 3.5.3, координата io.insert-koin:koin-core:3.5.3.
Верни ТОЛЬКО JSON: {"files":{"relative/path":"full file content"}} со всеми файлами:
settings.gradle.kts; build.gradle.kts; player/build.gradle.kts; hello-screen/build.gradle.kts;
player/src/main/kotlin/benchmark/Player.kt; player/src/main/kotlin/benchmark/SimplePlayer.kt;
hello-screen/src/main/kotlin/benchmark/HelloWorldScreen.kt; hello-screen/src/main/kotlin/benchmark/AppBootstrap.kt.
Все Kotlin-файлы package benchmark. Player: play(), pause(), status(): String.
SimplePlayer: начальный Idle, play -> Playing, pause -> Paused.
HelloWorldScreen получает private val player: Player через constructor injection; hello() возвращает Hello, World!, методы play/pause/status делегируют Player.
AppBootstrap объявляет Koin module, single<Player> { SimplePlayer() }, factory HelloWorldScreen(get()), createScreen(): HelloWorldScreen.
Без Android SDK, псевдокода и лишних файлов. Экранируй переносы строк в JSON."""

EXPECTED_FILES=("settings.gradle.kts","build.gradle.kts","player/build.gradle.kts","hello-screen/build.gradle.kts",
"player/src/main/kotlin/benchmark/Player.kt","player/src/main/kotlin/benchmark/SimplePlayer.kt",
"hello-screen/src/main/kotlin/benchmark/HelloWorldScreen.kt","hello-screen/src/main/kotlin/benchmark/AppBootstrap.kt")

def normalize_path(path):
    path=str(path).strip().strip(chr(96)).replace("\\","/")
    if path.startswith("/") or ".." in Path(path).parts: return None
    if path in EXPECTED_FILES: return path
    short={"Player.kt":EXPECTED_FILES[4],"SimplePlayer.kt":EXPECTED_FILES[5],
           "HelloWorldScreen.kt":EXPECTED_FILES[6],"AppBootstrap.kt":EXPECTED_FILES[7]}
    if Path(path).name in short: return short[Path(path).name]
    if path.endswith("/player/build.gradle.kts"): return EXPECTED_FILES[2]
    if path.endswith("/hello-screen/build.gradle.kts"): return EXPECTED_FILES[3]
    if path=="settings.gradle.kts" or path=="build.gradle.kts": return path
    return None

def extract_files(answer):
    value=json_value(answer)
    raw=value.get("files") if isinstance(value,dict) else None
    files={}
    if isinstance(raw,dict):
        for path,content in raw.items():
            p=normalize_path(path)
            if p and isinstance(content,str): files[p]=content
    if files: return files
    fence=chr(96)*3
    pattern=re.compile(fence+r"[^\n]*\n(.*?)"+fence,re.S)
    for match in pattern.finditer(str(answer)):
        before=str(answer)[max(0,match.start()-500):match.start()]
        candidates=re.findall(r"(?im)^\s*(?:#{1,6}\s*)?(?:File:\s*)?([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*\.(?:gradle\.kts|kts|kt))\s*$",before)
        body=match.group(1).strip("\n")
        first=body.splitlines()[0].strip() if body.splitlines() else ""
        comment=re.match(r"(?://|#)\s*((?:[\w.-]+/)*[\w.-]+\.(?:gradle\.kts|kts|kt))\s*$",first)
        p=normalize_path(comment.group(1) if comment else (candidates[-1] if candidates else ""))
        if p: files[p]=("\n".join(body.splitlines()[1:])+"\n") if comment else (body+"\n")
    return files

def static_kotlin(files):
    def find(suffix): return next((v for k,v in files.items() if k.endswith(suffix)),"")
    settings=files.get("settings.gradle.kts",""); root=files.get("build.gradle.kts","")
    player_build=find("player/build.gradle.kts"); screen_build=find("hello-screen/build.gradle.kts")
    player=find("Player.kt"); impl=find("SimplePlayer.kt"); screen=find("HelloWorldScreen.kt"); boot=find("AppBootstrap.kt")
    checks={
      "required_files":all(x in files for x in EXPECTED_FILES),
      "modules_declared":{"player","hello-screen"} <= set(re.findall(r"['\"]:?([\w-]+)['\"]",settings)),
      "root_kotlin_plugin":"kotlin(\"jvm\")" in root or "org.jetbrains.kotlin.jvm" in root,
      "player_kotlin_plugin":"kotlin(\"jvm\")" in player_build or "org.jetbrains.kotlin.jvm" in player_build,
      "screen_kotlin_plugin":"kotlin(\"jvm\")" in screen_build or "org.jetbrains.kotlin.jvm" in screen_build,
      "project_dependency":'project(":player")' in screen_build,
      "koin_dependency":"io.insert-koin:koin-core:3.5.3" in screen_build,
      "player_contract":all(re.search(rf"fun\s+{x}\s*\(",player) for x in ("play","pause","status")),
      "implementation":all(re.search(rf"override\s+fun\s+{x}\s*\(",impl) for x in ("play","pause","status")),
      "constructor_injection":bool(re.search(r"class\s+HelloWorldScreen\s*\(\s*private\s+val\s+\w+\s*:\s*Player",screen)),
      "delegation":all(f"{x}()" in screen for x in ("play","pause","status")),
      "hello_contract":"Hello, World!" in screen,
      "koin_bootstrap":"startKoin" in boot and "module" in boot and "createScreen" in boot,
      "player_binding":bool(re.search(r"single\s*<\s*Player\s*>|single\s*\{\s*SimplePlayer",boot)),
      "screen_factory":"factory" in boot and "HelloWorldScreen" in boot and "get()" in boot,
      "package_declarations":all("package benchmark" in v for k,v in files.items() if k.endswith(".kt")),
    }
    return {"checks":checks,"passed_indicators":sum(checks.values()),"total_indicators":len(checks),
            "missing_files":[x for x in EXPECTED_FILES if x not in files]}

def find_gradle():
    executable=shutil.which("gradle")
    if executable: return executable
    root=Path.home()/".gradle"/"wrapper"/"dists"
    candidates=[p for p in root.glob("gradle-*/*/gradle-*/bin/gradle") if p.is_file() and os.access(p,os.X_OK)]
    return str(max(candidates,key=lambda p:p.stat().st_mtime)) if candidates else None

def compile_kotlin(files, folder, args, timeout):
    gradle=find_gradle()
    if not gradle: return {"status":"UNAVAILABLE","compiled":None,"reason":"Gradle не найден в PATH."}
    src={Path(k).name:v for k,v in files.items() if k.endswith(".kt")}
    needed={"Player.kt","SimplePlayer.kt","HelloWorldScreen.kt","AppBootstrap.kt"}
    if not needed <= set(src): return {"status":"NOT_RUN","compiled":None,"reason":"Не все Kotlin-файлы распознаны."}
    work=folder/"kotlin_di"/"trusted_build"
    player_root=work/"player/src/main/kotlin/benchmark"
    screen_root=work/"hello-screen/src/main/kotlin/benchmark"
    player_root.mkdir(parents=True,exist_ok=True)
    screen_root.mkdir(parents=True,exist_ok=True)
    for name in ("Player.kt","SimplePlayer.kt"):
        (player_root/name).write_text(src[name],encoding="utf-8")
    for name in ("HelloWorldScreen.kt","AppBootstrap.kt"):
        (screen_root/name).write_text(src[name],encoding="utf-8")
    harness='''package benchmark
fun main() {
 val c=Class.forName("benchmark.AppBootstrapKt")
 val f=c.methods.firstOrNull { it.name=="createScreen" && it.parameterCount==0 } ?: error("createScreen() missing")
 val s=f.invoke(null)
 fun call(n:String):Any? = s.javaClass.getMethod(n).invoke(s)
 check(call("hello")=="Hello, World!")
 check(call("status")=="Idle")
 call("play"); check(call("status")=="Playing")
 call("pause"); check(call("status")=="Paused")
 println("AI_LAB_RUNTIME_PASS")
}
'''
    (screen_root/"BenchmarkHarness.kt").write_text(harness,encoding="utf-8")
    (work/"settings.gradle.kts").write_text('pluginManagement { repositories { gradlePluginPortal(); mavenCentral() } }\nrootProject.name="ai-lab-kotlin-di"\ninclude(":player", ":hello-screen")\n',encoding="utf-8")
    (work/"build.gradle.kts").write_text('''plugins { kotlin("jvm") version "1.9.24" apply false }

allprojects {
    repositories { mavenCentral() }
}
''',encoding="utf-8")
    (work/"player").mkdir(exist_ok=True)
    (work/"player"/"build.gradle.kts").write_text('plugins { kotlin("jvm") }\n',encoding="utf-8")
    (work/"hello-screen").mkdir(exist_ok=True)
    (work/"hello-screen"/"build.gradle.kts").write_text('''plugins { kotlin("jvm") }
dependencies {
 implementation(project(":player"))
 implementation("io.insert-koin:koin-core:3.5.3")
}
tasks.register("printBenchmarkClasspath") { doLast { println("AI_LAB_CLASSPATH=" + sourceSets.main.get().runtimeClasspath.asPath) } }
''',encoding="utf-8")
    cmd=[gradle,"--no-daemon","--console=plain"]
    if not args.allow_network_deps: cmd.append("--offline")
    cmd += [":hello-screen:compileKotlin",":hello-screen:printBenchmarkClasspath"]
    compile_started = time.monotonic()
    try:
        proc=subprocess.run(cmd,cwd=work,capture_output=True,text=True,timeout=max(1,timeout),check=False)
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        output = stdout + "\n" + stderr + "\nGradle compilation timed out."
        (folder/"kotlin_di"/"gradle.log").write_text(output,encoding="utf-8")
        return {"status":"TIMEOUT","compiled":None,"elapsed_s":round(time.monotonic()-compile_started,3),
                "reason":"Gradle-компиляция превысила установленный лимит времени."}
    output=(proc.stdout or "")+"\n"+(proc.stderr or "")
    compile_elapsed = round(time.monotonic()-compile_started,3)
    (folder/"kotlin_di"/"gradle.log").write_text(output,encoding="utf-8")
    if proc.returncode:
        dependency_error = any(x in output.lower() for x in (
            "no repositories are defined", "no repository is defined",
            "could not resolve org.jetbrains.kotlin:kotlin-stdlib",
            "could not resolve io.insert-koin:", "could not find org.jetbrains.kotlin",
            "could not find io.insert-koin", "no cached version", "offline mode"
        ))
        return {"status":"DEPENDENCY_UNAVAILABLE" if dependency_error else "COMPILE_FAILED",
                "compiled":None if dependency_error else False,
                "compile_elapsed_s":compile_elapsed,
                "reason":"Сбой разрешения Gradle-зависимостей или репозитория; см. полный gradle.log." if dependency_error
                         else "Gradle не смог скомпилировать исходники модели; см. полный gradle.log."}
    match=re.search(r"AI_LAB_CLASSPATH=(.+)",output)
    if not match:
        return {"status":"COMPILE_FAILED","compiled":True,"compile_elapsed_s":compile_elapsed,
                "reason":"Gradle не вернул runtime classpath; см. полный gradle.log."}
    result={"status":"COMPILED","compiled":True,"runtime_passed":None,
            "compile_elapsed_s":compile_elapsed,"reason":"Kotlin-исходники успешно скомпилированы."}
    if not args.run_generated_code:
        result["runtime_status"]="NOT_REQUESTED"; return result
    bwrap,java=shutil.which("bwrap"),shutil.which("java")
    cache=Path.home()/".gradle"/"caches"
    if not bwrap or not java or not cache.is_dir():
        result.update(runtime_status="SANDBOX_UNAVAILABLE",runtime_reason="Нужны bwrap, java и Gradle cache; код не запускался.")
        return result
    user=Path.home().name
    cp=match.group(1).strip().replace(str(work),"/workspace")
    cmd=[bwrap,"--unshare-all","--die-with-parent","--ro-bind","/usr","/usr","--ro-bind","/etc","/etc",
         "--proc","/proc","--dev","/dev","--tmpfs","/tmp","--dir","/home","--dir",f"/home/{user}",
         "--dir",f"/home/{user}/.gradle","--ro-bind",str(cache),f"/home/{user}/.gradle/caches",
         "--bind",str(work),"/workspace","--chdir","/workspace"]
    for p in ("/bin","/lib","/lib64"):
        if Path(p).exists(): cmd += ["--ro-bind",p,p]
    cmd += ["--",java,"-cp",cp,"benchmark.BenchmarkHarnessKt"]
    try: run=subprocess.run(cmd,cwd=work,capture_output=True,text=True,timeout=max(1,timeout),check=False,
                            env={"PATH":"/usr/bin:/bin","HOME":"/tmp"})
    except subprocess.TimeoutExpired:
        result.update(runtime_status="TIMEOUT",runtime_passed=False); return result
    output=(run.stdout or "")+"\n"+(run.stderr or "")
    (folder/"kotlin_di"/"runtime.log").write_text(output,encoding="utf-8")
    sandbox_error=run.returncode!=0 and any(x in output.lower() for x in ("operation not permitted","permission denied","failed to create namespace"))
    passed=run.returncode==0 and "AI_LAB_RUNTIME_PASS" in output
    result.update(runtime_status="PASS" if passed else ("SANDBOX_UNAVAILABLE" if sandbox_error else "FAIL"),
                  runtime_passed=None if sandbox_error else passed)
    return result

def kotlin_suite(port,alias,folder,args,generation_timeout,compile_timeout):
    run=chat(port,alias,[{"role":"user","content":KOTLIN_PROMPT}],generation_timeout,args.di_tokens)
    target=folder/"kotlin_di"; target.mkdir(parents=True,exist_ok=True)
    (target/"answer.md").write_text(run["answer"]+"\n",encoding="utf-8")
    files=extract_files(run["answer"])
    for path,content in files.items():
        out=target/"generated"/path; out.parent.mkdir(parents=True,exist_ok=True); out.write_text(content,encoding="utf-8")
    static=static_kotlin(files)
    if not files: return {"status":"PARSER_REVIEW_REQUIRED","run":run,"compiled":None,**static}
    if static["passed_indicators"] < static["total_indicators"]:
        return {"status":"REVIEW_REQUIRED","run":run,"compiled":None,**static}
    compiled=compile_kotlin(files,folder,args,compile_timeout)
    if compiled.get("status") in ("DEPENDENCY_UNAVAILABLE", "UNAVAILABLE", "NOT_RUN"):
        status="STAND_FAILURE"
    elif compiled.get("compiled") and compiled.get("runtime_passed") is True: status="PASS"
    elif compiled.get("compiled") and compiled.get("runtime_passed") is False: status="RUNTIME_FAILED"
    elif compiled.get("status")=="TIMEOUT": status="COMPILE_TIMEOUT"
    elif compiled.get("compiled") is True: status="COMPILED_REVIEW"
    elif compiled.get("compiled") is None: status="REVIEW_REQUIRED"
    else: status="COMPILE_FAILED"
    return {"run":run,**static,**compiled,"compile_status":compiled.get("status"),"status":status,
            "note":"Модельные Gradle-файлы анализируются, но не исполняются. Компиляция использует доверенный временный build script."}

def speed_suite(port,alias,args,remaining):
    prompt="Назови 20 кратких принципов качественной архитектуры Android-приложений на Kotlin."
    runs=[]
    for _ in range(args.speed_repeats):
        if STOP.is_set() or remaining()<=0: break
        runs.append(chat(port,alias,[{"role":"user","content":prompt}],min(args.speed_timeout,remaining()),args.speed_tokens))
    wall_rates=[x["tokens_per_wall_s"] for x in runs if isinstance(x.get("tokens_per_wall_s"),(int,float))]
    prompt_rates=[]; server_generation_rates=[]
    draft_values=[]; accepted_values=[]; has_mtp_timing=False
    for run in runs:
        timing=run.get("timings") or {}
        prompt_rate=_timing_number(timing,"prompt_per_second","prompt_tokens_seconds")
        generation_rate=_timing_number(timing,"predicted_per_second","predicted_tokens_seconds")
        if prompt_rate is not None: prompt_rates.append(prompt_rate)
        if generation_rate is not None: server_generation_rates.append(generation_rate)
        if "draft_n" in timing or "draft_n_accepted" in timing:
            has_mtp_timing=True
            draft=_timing_number(timing,"draft_n")
            accepted=_timing_number(timing,"draft_n_accepted")
            if draft is not None: draft_values.append(draft)
            if accepted is not None: accepted_values.append(accepted)
    elapsed=sum(x.get("elapsed_s",0) for x in runs)
    tokens=sum(x.get("output_tokens") or 0 for x in runs)
    draft_tokens=sum(draft_values) if draft_values else None
    accepted_tokens=sum(accepted_values) if accepted_values else None
    mtp={
        "available":has_mtp_timing,
        "source":"response_timings",
        "draft_tokens":draft_tokens,
        "accepted_tokens":accepted_tokens,
        "acceptance_rate":round(accepted_tokens/draft_tokens,6)
            if draft_tokens and accepted_tokens is not None else None,
    }
    return {
        "status":"completed" if len(runs)==args.speed_repeats else "partial",
        "runs":runs,
        "valid_runs":len(runs),
        "total_runs":args.speed_repeats,
        "generation_tps":round(sum(server_generation_rates)/len(server_generation_rates),3)
            if server_generation_rates else (round(sum(wall_rates)/len(wall_rates),3) if wall_rates else None),
        "wall_tps":round(tokens/max(.001,elapsed),3) if runs else None,
        "prompt_tps":round(sum(prompt_rates)/len(prompt_rates),3) if prompt_rates else None,
        "mtp":mtp,
    }

def run_model(profile,index,total,root,progress,args, *, experiment=None):
    alias=str(profile["id"]); name=str(profile.get("name") or alias)
    folder=root/"models"/safe_name(alias); folder.mkdir(parents=True,mode=0o700)
    (folder/"suites").mkdir()
    samples=[]; telemetry_start=time.monotonic()
    backend_info=backend_snapshot(profile)
    profile_snapshot=experiments.report_profile_snapshot(profile)
    result={"alias":alias,"name":name,"status":"running","suites":{},"report_dir":str(folder),
            "profile":profile_snapshot,"backend":backend_info,
            "started_at":dt.datetime.now().astimezone().isoformat(),
            "experiment":experiment,
            "comparison_conditions":{
                "runner_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                "arguments":{key:getattr(args,key) for key in
                             (*DEFAULTS,"allow_network_deps","run_generated_code")},
                "host":socket.gethostname(),
                "base_fingerprint":experiment["base"] if experiment else experiments.fingerprint(profile)}}
    server=None
    metrics_before=None
    gpu_selector = str(profile.get('gpu') or '')
    spec = experiments.placement_spec(profile) if experiments.placement_requested(profile) else None
    startup_sampler = gpu_telemetry.StartupSampler() if experiment else None
    if experiment:
        gpu_selector = gpu_selector or str(core.settings().get('gpu_index', 0))
        result['gpu_resource_start'] = None if spec else gpu_resource_snapshot(gpu_selector)
        result['gpu_inventory_start'] = startup_sampler.sample('before_launch', force=True)
    # The classic scalar chart remains one device; placement evidence is separate.
    sample_gpu = spec['gpu_uuids'][0] if spec else ((result.get('gpu_resource_start') or {}).get('uuid') or gpu_selector)
    process_sampler = gpu_telemetry.Sampler() if experiment else None
    process_identity = None

    def sample_process(*, force=False, stage=None, phase=None):
        if process_sampler is not None and process_identity is not None:
            pid, ticks, engine = process_identity
            process_sampler.sample(pid, ticks, engine=engine, force=force, stage=stage, phase=phase)

    def tick(stage=None):
        sample_hardware(samples, sample_gpu, telemetry_start)
        sample_process(stage=stage, phase='poll' if stage else None)
    def startup_tick():
        if startup_sampler is not None:
            startup_sampler.sample('loading')
        tick()

    try:
        try:
            server=progress.run(alias,"startup",f"Запуск / проверка {name}",args.startup_timeout,
                                lambda:ensure_server(profile,args.startup_timeout,experimental=True) if experiment
                                else ensure_server(profile,args.startup_timeout),startup_tick)
        finally:
            if startup_sampler is not None:
                startup_sampler.sample('ready' if server and server.get('owned') else 'failed', force=True)
        result.update(started_by_benchmark=server["owned"],pid=server["process"].pid if server["process"] else server.get("native_pid"),
                      port=server["port"],startup_s=round(time.monotonic()-telemetry_start,2),
                      actual_command=server["command"],server_log=server["log"])
        port=server["port"]; api_alias=server.get('api_alias',alias); result['api_alias']=api_alias
        if server.get('placement') is not None:
            result['explicit_gpu_placement'] = server['placement']
        if server.get('native_alias'):
            result['native_runtime_alias'] = server['native_alias']
            result['native_runtime_identity'] = server['native_identity']
            update_native_engine_evidence(profile, server, result)
        if process_sampler is not None and server['owned']:
            native = result.get('native_engine_runtime')
            if native:
                process_identity = (native['root_pid'], native['root_ticks'],
                                    (native['pid'], native['ticks']))
            elif server['process'] is not None:
                process_identity = (server['process'].pid, server.get('process_ticks'), None)
            sample_process(force=True)
        metrics_before=read_server_metrics(port); budget_start=time.monotonic()
        def remaining(): return max(0,args.profile_budget-(time.monotonic()-budget_start))
        def execute(stage,label,limit,fn):
            if STOP.is_set():
                progress.skip(alias,stage,f"{label}: отменено")
                result["suites"][stage]={"status":"CANCELLED"}; return
            left=remaining()
            if left<=0:
                progress.skip(alias,stage,f"{label}: SKIPPED_BUDGET")
                result["suites"][stage]={"status":"SKIPPED_BUDGET"}; return
            timeout=min(float(limit),left)
            scoped = stage if process_sampler is not None and stage in gpu_telemetry.WORKLOAD_STAGES else None
            if scoped:
                sample_process(force=True, stage=scoped, phase='before')
            try:
                # Boundary probes are part of the profile budget. Recheck
                # cancellation and remaining time before starting the request.
                timeout=min(timeout,remaining())
                if STOP.is_set():
                    progress.skip(alias,stage,f"{label}: отменено")
                    value={"status":"CANCELLED"}
                elif timeout<=0:
                    progress.skip(alias,stage,f"{label}: SKIPPED_BUDGET")
                    value={"status":"SKIPPED_BUDGET"}
                else:
                    value=progress.run(alias,stage,label,timeout,lambda:fn(timeout),lambda:tick(scoped))
            except (TimeoutError,socket.timeout,urllib.error.URLError,OSError) as exc:
                value={"status":"TIMEOUT" if isinstance(exc,(TimeoutError,socket.timeout)) else "ERROR","error":str(exc)}
            except Exception as exc:
                value={"status":"ERROR","error":f"{type(exc).__name__}: {exc}"}
            finally:
                if scoped:
                    sample_process(force=True, stage=scoped, phase='after')
            result["suites"][stage]=value
            (folder/"suites"/f"{stage}.json").write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        execute("warmup","Warm-up запрос",args.request_timeout,
                lambda t:chat(port,api_alias,[{"role":"user","content":"Ответь одним словом: READY"}],t,32))
        execute("speed","Скорость генерации",args.speed_timeout*args.speed_repeats,
                lambda t:speed_suite(port,api_alias,args,remaining))
        execute("qa_logic_instructions","Логика / арифметика / инструкции",args.request_timeout,
                lambda t:qa_suite(port,api_alias,t))
        execute("kotlin_di","Kotlin + DI · генерация, анализ, Gradle",args.di_timeout+args.compile_timeout,
                lambda t:kotlin_suite(port,api_alias,folder,args,
                                      max(1,min(args.di_timeout,int(t)-min(args.compile_timeout,max(1,int(t*.33))))),
                                      max(1,min(args.compile_timeout,max(1,int(t*.33))))))
        if int(profile.get("context",0) or 0)>=4608:
            execute("text_4096","Контекстное извлечение · около 4K",args.context_timeout,
                    lambda t:context_suite(port,api_alias,t,4096,False))
        else:
            progress.skip(alias,"text_4096","Контекст 4K: NA")
            result["suites"]["text_4096"]={"status":"NA_CONTEXT_LIMIT"}
        if int(profile.get("context",0) or 0)>=17408:
            execute("code_16384","Анализ кода · около 16K",args.context_timeout,
                    lambda t:context_suite(port,api_alias,t,16384,True))
        else:
            progress.skip(alias,"code_16384","Код 16K: NA")
            result["suites"]["code_16384"]={"status":"NA_CONTEXT_LIMIT"}
        execute("logs","Диагностика логов",args.request_timeout,lambda t:logs_suite(port,api_alias,t))
        execute("tool_calling","Последовательный Tool Calling",args.tool_timeout*3,
                lambda t:tool_suite(port,api_alias,max(1,t/3)))
        mm=profile.get("mmproj")
        mm_path=(core.model_root()/str(mm)).expanduser() if mm else None
        if mm_path and mm_path.is_file():
            execute("vision","Vision · четыре цветовых квадранта",args.context_timeout,
                    lambda t:vision_suite(port,api_alias,t))
        else:
            progress.skip(alias,"vision","Vision: NA — нет mmproj")
            result["suites"]["vision"]={"status":"NA","reason":"Нет доступного mmproj."}
        if args.long_context_max:
            slot = long_context_slot(profile, server)
            def context_scope(label):
                if process_sampler is None or process_identity is None:
                    return nullcontext()
                pid, ticks, engine = process_identity
                return process_sampler.context_request(pid, ticks, label, engine=engine)
            execute("long_context", "Длинный контекст · Kotlin 32–128K",
                    args.context_timeout * (1 + sum(t <= args.long_context_max for t in LONG_CONTEXT_TIERS)),
                    lambda t: long_context_suite(port, api_alias, t, args.long_context_max, slot,
                                                 args.context_timeout, request_scope=context_scope))
        else:
            progress.skip(alias, "long_context", "Длинный контекст: не запрошен")
            result["suites"]["long_context"] = {"status": "NOT_REQUESTED"}
    except Exception as exc:
        result["status"]="error"; result["error"]=f"{type(exc).__name__}: {exc}"
        log(f"{alias}: {result['error']}","error")
        for stage in STAGES:
            if stage not in ("startup","shutdown") and stage not in result["suites"]:
                progress.skip(alias,stage,f"{stage}: пропуск после ошибки")
                result["suites"][stage]={"status":"SKIPPED","reason":result["error"]}
    finally:
        sample_process(force=True)
        if server and server.get('native_alias') and result.get('native_engine_runtime'):
            update_native_engine_evidence(profile, server, result, final=True)
        metrics_after=read_server_metrics(server["port"]) if server and server.get("port") else None
        speed_result=(result.get("suites") or {}).get("speed") or {}
        speed_mtp=speed_result.get("mtp") if isinstance(speed_result.get("mtp"),dict) else {}
        result["mtp"]={
            "configured":bool(backend_info.get("mtp_configured")),
            "configuration_sources":backend_info.get("mtp_configuration_sources") or [],
            "request_timings":speed_mtp,
            "server_metrics_delta":model_dashboard.speculative_delta(metrics_before,metrics_after),
        }
        result["shutdown_status"]=progress.run(alias,"shutdown","Остановка сервера (если запущен бенчмарком)",330 if server and server.get('native_alias') else 30,
                     lambda:shutdown_benchmark_server(server))
        if UNCONFIRMED_RUNTIME.is_set():
            result["status"] = "error"
            result["error"] = result.get("error") or result["shutdown_status"]
        if not samples: tick()
        write_telemetry(folder/"telemetry.csv",samples)
        result["hardware"]=hardware_summary(samples); result["telemetry_samples"]=len(samples)
        if startup_sampler is not None:
            result["gpu_startup_telemetry"] = startup_sampler.summary()
            core.atomic_json(folder / "gpu_startup_telemetry.json",
                             {"summary": result["gpu_startup_telemetry"], "samples": startup_sampler.samples})
        if process_sampler is not None:
            result["gpu_process_telemetry"] = process_sampler.summary()
            result["gpu_workload_telemetry"] = process_sampler.workload_summary(result["suites"])
            if args.long_context_max:
                result["gpu_context_tier_telemetry"] = process_sampler.context_summary(
                    result["suites"].get("long_context") or {}, args.long_context_max)
            core.atomic_json(folder / "gpu_process_telemetry.json",
                             {"summary": result["gpu_process_telemetry"],
                              "workloads": result["gpu_workload_telemetry"],
                              "context_requests": result.get("gpu_context_tier_telemetry"),
                              "samples": process_sampler.samples})
        result["stage_durations_s"]=dict(progress.stage_durations.get(alias,{ }))
        result["finished_at"]=dt.datetime.now().astimezone().isoformat()
        result["elapsed_s"]=round(time.monotonic()-telemetry_start,3)
        if result["status"]=="running": result["status"]="cancelled" if STOP.is_set() else "completed"
        core.atomic_json(folder/"summary.json",result)
        (folder/"summary.md").write_text(model_dashboard.render_model_report(result),encoding="utf-8")
        emit("model_result",alias=alias,name=name,status=result["status"],report_dir=str(folder),
             suites={k:v.get("status") for k,v in result["suites"].items()})
    progress.model_finished(alias)
    return result

def parse_args(argv=None):
    p=argparse.ArgumentParser(description="AI Model Lab Benchmark v2")
    p.add_argument("--profile",action="append",default=[]); p.add_argument("--all",action="store_true")
    p.add_argument('--experimental-overrides', default='{}', help='JSON map of reviewed per-profile overrides')
    p.add_argument('--experiment-queue', default=None,
                   help='JSON list of 2–12 named variants of one --profile, including optional baseline')
    p.add_argument('--queue-repeats', type=int, choices=range(1, 6), default=1,
                   help='Full queue rounds (1–5), rotating variant order each round')
    p.add_argument('--queue-vram-reserve', type=int, default=1024,
                   help='EXP-10d whole-GPU free VRAM reserve in MiB (256–65536)')
    for name,default in DEFAULTS.items():
        typ=float if name=="sample_interval" else int
        p.add_argument("--"+name.replace("_","-"),type=typ,default=default)
    p.add_argument("--allow-network-deps",action="store_true")
    p.add_argument("--run-generated-code",action="store_true")
    a=p.parse_args(argv)
    if not a.all and not a.profile: p.error("Укажи --profile или --all")
    if a.experiment_queue is not None and (a.all or len(a.profile) != 1 or a.experimental_overrides != "{}"):
        p.error("--experiment-queue requires exactly one --profile and no --experimental-overrides")
    if a.queue_repeats != 1 and a.experiment_queue is None:
        p.error("--queue-repeats requires --experiment-queue")
    if not 256 <= a.queue_vram_reserve <= 65536:
        p.error("--queue-vram-reserve must be 256–65536 MiB")
    if a.queue_vram_reserve != 1024 and a.experiment_queue is None:
        p.error("--queue-vram-reserve requires --experiment-queue")
    for n in ("profile_budget","startup_timeout","request_timeout","speed_timeout","context_timeout","di_timeout","compile_timeout","tool_timeout"):
        if not 10<=getattr(a,n)<=3600: p.error(f"{n}: допустимо 10–3600 секунд")
    if not (32<=a.speed_tokens<=2048 and 1<=a.speed_repeats<=5 and 128<=a.di_tokens<=8192): p.error("Недопустимые token limits")
    if not .25<=a.sample_interval<=10: p.error("sample interval must be 0.25–10 seconds")
    if a.long_context_max not in (0, *LONG_CONTEXT_TIERS): p.error("--long-context-max must be 0, 32768, 65536, 98304 or 131072")
    return a

def write_batch_report(root, started, args, results, selected, configured, status, **metadata):
    summary = {"schema_version": 3, "benchmark": "AI Model Lab Benchmark v2", "status": status,
               "started_at": started.isoformat(), "finished_at": dt.datetime.now().astimezone().isoformat(),
               "host": socket.gethostname(), "configured_profiles": configured,
               "selected_profiles": selected, "processed_profiles": len(results),
               "arguments": vars(args), "models": results, **metadata}
    core.atomic_json(root / "summary.json", summary)
    with (root / "overview.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=model_dashboard.OVERVIEW_FIELDS)
        writer.writeheader()
        writer.writerows(model_dashboard.overview_rows(results))
    (root / "summary.md").write_text(model_dashboard.render_run_report(summary), encoding="utf-8")


def queue_release_confirmed(result, port):
    """Never advance on a failed start, reused server, uncertain stop or occupied port."""
    return (result.get('started_by_benchmark') is True
            and result.get('shutdown_status') in ('stopped', 'already_stopped', 'already_exited')
            and not UNCONFIRMED_RUNTIME.is_set() and not core.port_open(port))


def queue_schedule(prepared, repeats):
    """Rotate each round to reduce fixed-order bias; never run in parallel."""
    if not 1 <= repeats <= 5 or not prepared:
        raise ValueError("Invalid queue schedule")
    schedule = []
    for round_index in range(repeats):
        offset = round_index % len(prepared)
        for entry, candidate in prepared[offset:] + prepared[:offset]:
            schedule.append((round_index + 1, entry, candidate))
    return schedule


def run_experiment_queue(args, profile, prepared, configured):
    alias = profile['id']
    root = core.REPORTS / ('experiment_queue_' + dt.datetime.now().strftime('%Y%m%d_%H%M%S')
                           + '_' + uuid.uuid4().hex[:12])
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    repeats = args.queue_repeats
    schedule = queue_schedule(prepared, repeats)
    manifest = {'schema_version': 2, 'kind': 'experiment_queue', 'alias': alias,
                'repeats': repeats, 'order': 'rotating_rounds',
                'status': 'running', 'arguments': vars(args),
                'started_at': dt.datetime.now().astimezone().isoformat(),
                'items': [{'name': entry['name'], 'base': entry['base'],
                           'changes': entry['changes'], 'round': round_index, 'status': 'pending'}
                          for round_index, entry, _ in schedule]}
    ranking_inputs = []
    repeated_inputs = []
    def persist():
        core.atomic_json(root / 'summary.json', manifest)
        lines = ['# Experiment queue — ' + alias, '', 'Status: ' + manifest['status'], '',
                 '| Variant | Round | Run | Shutdown | Generation tok/s | VRAM MiB | Kotlin | Code 16K | Verified context tokens |',
                 '|---|---:|---|---|---:|---:|---|---|---:|']
        def md(value):
            return str('—' if value is None else value).replace('|', ' / ').replace('\n', ' ')
        for item in manifest['items']:
            metrics = item.get('metrics', {})
            lines.append('| ' + ' | '.join(md(v) for v in
                (item['name'], item['round'], item['status'], item.get('shutdown_status'),
                 metrics.get('generation_tps'), metrics.get('vram_peak_mib'),
                 metrics.get('kotlin_di'), metrics.get('code_16384'), metrics.get('verified_context_tokens'))) + ' |')
        ranking = manifest.get('ranking')
        if ranking:
            lines += ['', '## Quality ranking / Ранжирование качества', '',
                      'Status: ' + md(ranking['status'])]
            for i, front in enumerate(ranking['fronts'], 1):
                lines.append(f'- Rank {i}: ' + ', '.join(md(n) for n in front))
            if ranking['candidate']:
                lines.append('- Quality candidate (not automatically applied): ' + md(ranking['candidate']))
            if ranking['reasons']:
                lines.append('- Insufficient evidence: ' + ', '.join(md(r) for r in ranking['reasons']))
            lines += ['', 'Quality only: equal or conflicting evidence stays tied. No automatic profile changes.']
            if ranking.get('variants'):
                lines += ['', '## Repeated trials / Повторные испытания', '',
                          '| Variant | Completed samples | All quality PASS | Consistent quality |',
                          '|---|---:|---:|---|']
                for name, data in ranking['variants'].items():
                    lines.append('| ' + ' | '.join(md(v) for v in
                        (name, f"{data['runs']}/{data['expected']}", data['quality_passes'],
                         data['quality_consistent'])) + ' |')
                lines += ['', '| Variant | Metric | n / expected | Median | Min | Max | Sample SD |',
                          '|---|---|---:|---:|---:|---:|---:|']
                for name, data in ranking['variants'].items():
                    for key, stats in data['metrics'].items():
                        values = [round(stats[k], 3) if stats[k] is not None else None
                                  for k in ('median', 'min', 'max', 'stdev')]
                        lines.append('| ' + ' | '.join(md(v) for v in
                            (name, key, f"{stats['n']}/{stats['expected']}", *values)) + ' |')
                lines.append('Descriptive observations only; not statistical confidence intervals.')
        else:
            lines += ['', 'Ranking is calculated after the queue finishes.']
        selection = manifest.get('selection')
        if selection:
            lines += ['', '## EXP-10d — configuration recommendation / Рекомендация конфигурации', '',
                      'Status: ' + md(selection['status']),
                      'Candidate (not applied): ' + md(selection['candidate']),
                      'VRAM reserve MiB: ' + md(selection['reserve_mib']),
                      'Reasons: ' + ', '.join(md(r) for r in selection['reasons']),
                      '', '| Variant | Decision | Projected peak MiB | Headroom MiB | Wall tok/s median | Min | Max |',
                      '|---|---|---:|---:|---:|---:|---:|']
            for name, row in selection['variants'].items():
                lines.append('| ' + ' | '.join(md(v) for v in (name, row['status'],
                    row.get('projected_peak_mib'), row.get('headroom_mib'),
                    *(round(row[k], 3) if k in row else None for k in
                      ('speed_median', 'speed_min', 'speed_max')))) + ' |')
            lines.append('Sampled whole-device VRAM; recheck availability before launch. No profile changes.')
        placement = manifest.get('gpu_placement')
        if placement:
            lines += ['', '## EXP-10f2 — VRAM по GPU / Fixed UUID demand', '',
                      'Status: ' + md(placement['status']),
                      'Reserve per required GPU, MiB: ' + md(placement['reserve_mib']),
                      'Наблюдение после готовности, не разрешение запуска. Startup peak не проверен.',
                      '', '| Variant | Decision | GPU UUID | Capacity MiB | Additional MiB | Process peak MiB | Current used MiB | Projected peak MiB | Headroom MiB | Fits |',
                      '|---|---|---|---:|---:|---:|---:|---:|---:|---|']
            for name, row in placement['variants'].items():
                if not row.get('devices'):
                    lines.append('| ' + ' | '.join(md(v) for v in
                        (name, row['status'], row.get('reason'), None, None, None, None, None, None, None)) + ' |')
                for uuid, device in row.get('devices', {}).items():
                    lines.append('| ' + ' | '.join(md(v) for v in (name, row['status'], uuid,
                        device['total_mib'], device['required_delta_mib'], device['observed_process_peak_mib'],
                        device['current_used_mib'], device['projected_peak_mib'],
                        device['headroom_mib'], device['fits'])) + ' |')
            lines.append('No pooling, no GPU reassignment, no automatic profile transfer. Снимок на момент завершения очереди.')
        lines += ['', '## Individual reports', '']
        for item in manifest['items']:
            if item.get('report_dir'):
                lines.append('- ' + md(item['name']) + f" [round {item['round']}]: " + item['report_dir'])
            if item.get('error'):
                lines.append('  Error: ' + md(item['error']))
        (root / 'summary.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    persist()
    history = load_stage_history()
    try:
        for index, ((round_index, entry, candidate), item) in enumerate(zip(schedule, manifest['items']), 1):
            if STOP.is_set() or UNCONFIRMED_RUNTIME.is_set():
                break
            emit('queue_item', name=entry['name'], index=index, total=len(schedule),
                 round=round_index, repeats=repeats)
            item['status'] = 'running'
            persist()
            try:
                current = [p for p in core.config().get('models', []) if p.get('id') == alias]
                if len(current) != 1 or experiments.fingerprint(current[0]) != entry['base']:
                    raise RuntimeError('Saved profile changed during queue')
                port = multi.port_of(candidate) if experiments.native(candidate) else int(candidate.get('port', 8080))
                if core.port_open(port):
                    raise RuntimeError('Queue requires a free port; existing server untouched')
                if any(st.get('alive') or multi.launch_reserved(st) or st.get('validation_pending')
                       for st in multi.all_states().values()):
                    raise RuntimeError('Stop managed model runtimes before queue')
                if STOP.is_set():
                    item['status'] = 'cancelled'
                    break
                run_root = report_root()
                item['report_dir'] = str(run_root)
                persist()
                started = dt.datetime.now().astimezone()
                progress = Progress(1, profiles=[candidate], history=history)
                progress.begin_model(alias, candidate.get('name') or alias, index=1, total=1)
                result = run_model(candidate, 1, 1, run_root, progress, args,
                                   experiment={'base': entry['base'], 'changes': entry['changes']})
                released = queue_release_confirmed(result, port)
                if not released:
                    result['error'] = result.get('error') or 'Runtime release not confirmed'
                    result['status'] = 'cancelled' if STOP.is_set() else 'error'
                result['queue_variant'] = entry['name']
                result['queue_round'] = round_index
                result['queue_repeats'] = repeats
                result['queue_report'] = str(root)
                core.atomic_json(Path(result['report_dir']) / 'summary.json', result)
                (Path(result['report_dir']) / 'summary.md').write_text(
                    model_dashboard.render_model_report(result), encoding='utf-8')
                write_batch_report(run_root, started, args, [result], 1, configured, result['status'],
                                   queue_variant=entry['name'], queue_report=str(root),
                                   queue_round=round_index, queue_repeats=repeats)
                item.update(status=result['status'], shutdown_status=result.get('shutdown_status'),
                            metrics=next(model_dashboard.overview_rows([result])))
                if result.get('error'):
                    item['error'] = result['error']
                ranking_inputs.append((entry['name'], result))
                repeated_inputs.append((entry['name'], result, item['metrics']))
                persist()
                progress.finish('Variant: ' + entry['name'] + ' · ' + item['status'],
                                complete=item['status'] == 'completed')
                if item['status'] != 'completed' or not released:
                    break
            except Exception as exc:
                item.update(status='error', error=str(exc))
                persist()
                break
    finally:
        for item in manifest['items']:
            if item['status'] == 'pending':
                item['status'] = 'not_run'
            elif item['status'] == 'running':
                item['status'] = 'error'
        manifest['status'] = ('cancelled' if STOP.is_set() else
                              'completed' if all(i['status'] == 'completed' for i in manifest['items'])
                              else 'stopped_on_error')
        manifest['finished_at'] = dt.datetime.now().astimezone().isoformat()
        if repeats == 1:
            manifest['ranking'] = experiment_comparison.rank_queue(
                ranking_inputs, completed=manifest['status'] == 'completed')
        else:
            manifest['ranking'] = experiment_comparison.rank_repeated(
                repeated_inputs, completed=manifest['status'] == 'completed', repeats=repeats,
                names=[entry['name'] for entry, _ in prepared])
        current_gpu = None
        current_inventory = None
        if repeats > 1 and manifest['status'] == 'completed' and not manifest['ranking']['reasons']:
            selector = str(profile.get('gpu') or core.settings().get('gpu_index', 0))
            current_gpu = gpu_resource_snapshot(selector)
            current_inventory = gpu_telemetry.inventory_snapshot()
        manifest['gpu_placement'] = gpu_placement.assess_queue(
            repeated_inputs, manifest['ranking'], current=current_inventory,
            reserve_mib=args.queue_vram_reserve)
        manifest['selection'] = experiment_comparison.select_configuration(
            repeated_inputs, manifest['ranking'], current_gpu=current_gpu,
            reserve_mib=args.queue_vram_reserve)
        if manifest['selection']['candidate'] is not None:
            chosen = next(entry for entry, _ in prepared
                          if entry['name'] == manifest['selection']['candidate'])
            manifest['selection']['experiment'] = {'base': chosen['base'], 'changes': chosen['changes']}
        persist()
    emit('summary', status=manifest['status'], report_dir=str(root),
         processed=sum(i['status'] == 'completed' for i in manifest['items']), selected=len(schedule))
    return 130 if STOP.is_set() else (0 if manifest['status'] == 'completed' else 1)


def main(argv=None):
    args=parse_args(argv); core.prepare()
    configured=(core.config() or {}).get("models",[])
    by_id={str(x["id"]):x for x in configured if isinstance(x,dict) and x.get("id")}
    if args.all:
        profiles=[]; seen=set()
        for x in configured:
            if isinstance(x,dict) and x.get("id") and x["id"] not in seen:
                profiles.append(x); seen.add(x["id"])
    else:
        missing=[x for x in args.profile if x not in by_id]
        if missing: print("Не найдены профили: "+", ".join(missing),file=sys.stderr); return 2
        seen=set(); profiles=[by_id[x] for x in args.profile if not (x in seen or seen.add(x))]
    if not profiles: print("Нет профилей моделей в models.json.",file=sys.stderr); return 2
    if args.experiment_queue is not None:
        try:
            if len(args.experiment_queue) > 65536:
                raise ValueError('Experiment queue too large')
            profile = profiles[0]
            kind = backend_manager.resolve(profile=profile)['kind']
            if kind != 'llama' and not (kind == 'strata-cli' and experiments.native(profile)):
                raise ValueError('Queue requires llama.cpp or native STRATA launch')
            prepared = experiments.prepare_queue(profile, json.loads(args.experiment_queue))
        except (ValueError, TypeError, KeyError, OSError) as exc:
            print('Experiment queue: ' + str(exc), file=sys.stderr)
            return 2
        return run_experiment_queue(args, profile, prepared, len(configured))
    try:
        if len(args.experimental_overrides) > 65536:
            raise ValueError('Experiment data too large')
        overrides = json.loads(args.experimental_overrides)
        profiles = experiments.prepare(profiles, overrides)
        for profile in profiles:
            if profile['id'] in overrides:
                kind = backend_manager.resolve(profile=profile)['kind']
                if kind != 'llama' and not (kind == 'strata-cli' and experiments.native(profile)):
                    raise ValueError('Experiments require llama.cpp or native STRATA launch')
    except (ValueError, TypeError, KeyError, OSError) as exc:
        print('Experimental settings: ' + str(exc), file=sys.stderr)
        return 2
    root=report_root(); started=dt.datetime.now().astimezone()
    progress=Progress(len(profiles),profiles=profiles,history=load_stage_history())
    progress._emit_progress(message=f"Подготовлено моделей: {len(profiles)} · последовательно")
    log(f"Benchmark v2: {len(profiles)} моделей; бюджет профиля {args.profile_budget} с; Kotlin + DI {args.di_timeout} с.")
    results=[]
    for i,profile in enumerate(profiles,1):
        if STOP.is_set() or UNCONFIRMED_RUNTIME.is_set(): break
        alias=str(profile.get("id") or "")
        progress.begin_model(alias,profile.get("name") or alias,index=i,total=len(profiles))
        log(f"[{i}/{len(profiles)}] {profile.get('name') or profile.get('id')}")
        experiment = overrides.get(alias)
        results.append(run_model(profile,i,len(profiles),root,progress,args,experiment=experiment)
                       if experiment else run_model(profile,i,len(profiles),root,progress,args))
    status="cancelled" if STOP.is_set() else ("completed" if len(results)==len(profiles) and all(x["status"]=="completed" for x in results) else "completed_with_errors")
    write_batch_report(root, started, args, results, len(profiles), len(configured), status)
    progress.finish(f"Benchmark v2 завершён: {status} · отчёт {root}",
                    complete=not STOP.is_set() and len(results)==len(profiles))
    log(f"Отчёт: {root}")
    emit("summary",status=status,report_dir=str(root),processed=len(results),selected=len(profiles))
    return 130 if STOP.is_set() else (0 if status=="completed" else 1)

if __name__=="__main__":
    raise SystemExit(main())

"""Per-profile llama.cpp backend registry and isolated process environments.

The implicit upstream backend preserves the legacy models.json server_bin
setting. Additional backends live in settings.json and never inherit dynamic
loader variables from the GUI process.
"""
from __future__ import annotations

import os
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

import core
import strata_process

DEFAULT_BACKEND_ID = "upstream"
DEFAULT_SERVER_BIN = "~/llama.cpp/build/bin/llama-server"
STRATA_CLI_BACKEND_ID = "strata-cli"
DEFAULT_STRATA_CLI = "~/.local/bin/strata"
STRATA_BACKEND_KINDS = ("strata", "strata-cli")
BACKEND_ID_RE = re.compile(r"[a-z][a-z0-9_.-]{0,39}\Z")
ENV_KEY_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
GPU_RE = re.compile(r"(?:\d{1,3}|GPU-[A-Za-z0-9-]{10,80})\Z")

# Loader injection and process identity variables are controlled by this module.
_BLOCKED_ENV_KEYS = {
    "LD_LIBRARY_PATH", "LD_PRELOAD", "LD_AUDIT", "LD_DEBUG",
    "DYLD_LIBRARY_PATH", "DYLD_INSERT_LIBRARIES",
    "PATH", "HOME", "PYTHONPATH", "PYTHONHOME",
    "CUDA_VISIBLE_DEVICES", "CUDA_DEVICE_ORDER",
}



def _default_upstream() -> dict:
    model_config = core.config()
    return {
        "id": DEFAULT_BACKEND_ID,
        "name": "Upstream llama.cpp",
        "server_bin": str(model_config.get("server_bin") or DEFAULT_SERVER_BIN),
        "kind": "llama",
        "library_dirs": [],
        "env": {},
    }


def _default_strata_cli() -> dict:
    """The current STRATA command-line frontend; it owns its own runtime and libraries."""
    executable = shutil.which("strata") or DEFAULT_STRATA_CLI
    return {
        "id": STRATA_CLI_BACKEND_ID,
        "name": "STRATA CLI",
        "server_bin": executable,
        "kind": "strata-cli",
        "server_script": "",
        "library_dirs": [],
        "env": {},
    }


def _normalise_backend(backend_id: str, value: dict) -> dict:
    if not isinstance(backend_id, str) or not BACKEND_ID_RE.fullmatch(backend_id):
        raise ValueError(f"Недопустимый ID backend: {backend_id!r}")
    if not isinstance(value, dict):
        raise ValueError(f"Backend {backend_id}: ожидается объект настроек")

    if backend_id == DEFAULT_BACKEND_ID:
        fallback = _default_upstream()
    elif backend_id == STRATA_CLI_BACKEND_ID:
        fallback = _default_strata_cli()
    else:
        fallback = {}
    name = value.get("name", fallback.get("name", backend_id))
    server_bin = value.get("server_bin", fallback.get("server_bin", ""))
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
        raise ValueError(f"Backend {backend_id}: укажи название длиной 1–100 символов")
    if not isinstance(server_bin, str) or not server_bin.strip():
        raise ValueError(f"Backend {backend_id}: не указан исполняемый файл")

    library_dirs = value.get("library_dirs", fallback.get("library_dirs", []))
    if not isinstance(library_dirs, list) or any(
        not isinstance(item, str) or not item.strip() for item in library_dirs
    ):
        raise ValueError(f"Backend {backend_id}: library_dirs должен быть списком путей")

    env = value.get("env", fallback.get("env", {}))
    if not isinstance(env, dict):
        raise ValueError(f"Backend {backend_id}: env должен быть JSON-объектом")
    clean_env = {}
    for key, item in env.items():
        if not isinstance(key, str) or not ENV_KEY_RE.fullmatch(key):
            raise ValueError(f"Backend {backend_id}: недопустимое имя переменной окружения")
        if key in _BLOCKED_ENV_KEYS or key.startswith(("LD_", "DYLD_")):
            raise ValueError(
                f"Backend {backend_id}: {key} управляется Backend Manager и не может быть задан вручную"
            )
        if not isinstance(item, (str, int, float, bool)):
            raise ValueError(f"Backend {backend_id}: значение env.{key} должно быть скалярным")
        clean_env[key] = str(item)

    kind = value.get("kind", fallback.get("kind", "llama"))
    if kind not in ("llama", "strata", "strata-cli"):
        raise ValueError("Недопустимый тип backend")
    if backend_id == DEFAULT_BACKEND_ID and kind != "llama":
        raise ValueError("Upstream должен использовать llama.cpp")
    if backend_id == STRATA_CLI_BACKEND_ID and kind != "strata-cli":
        raise ValueError("Встроенный STRATA CLI должен использовать тип strata-cli")
    script = value.get("server_script", fallback.get("server_script", ""))
    if kind == "strata" and (not isinstance(script, str) or not script.strip()):
        raise ValueError("Legacy STRATA: укажи путь к terminal/serve/server.py")
    binary = Path(server_bin).expanduser()
    # Keep the Python venv symlink for legacy STRATA; resolve normal executables.
    binary = Path(os.path.abspath(binary)) if kind == "strata" else binary.resolve()
    dirs = [str(Path(item).expanduser().resolve()) for item in library_dirs]
    return {
        "id": backend_id,
        "name": name.strip(),
        "server_bin": str(binary),
        "kind": kind,
        "server_script": str(Path(script).expanduser().resolve()) if kind == "strata" else "",
        "library_dirs": dirs,
        "env": clean_env,
    }


def registry() -> dict[str, dict]:
    """Return validated backend definitions, including legacy and current STRATA modes."""
    settings = core.settings()
    raw = settings.get("backends", {})
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("settings.json: backends должен быть JSON-объектом")

    result = {}
    defaults = {
        DEFAULT_BACKEND_ID: _default_upstream(),
        STRATA_CLI_BACKEND_ID: _default_strata_cli(),
    }
    for backend_id, default in defaults.items():
        if backend_id in raw:
            if not isinstance(raw[backend_id], dict):
                raise ValueError(f"Backend {backend_id}: ожидается объект настроек")
            default.update(raw[backend_id])
        result[backend_id] = _normalise_backend(backend_id, default)

    for backend_id, value in raw.items():
        if backend_id in defaults:
            continue
        result[backend_id] = _normalise_backend(backend_id, value)
    return result


def list_backends() -> list[dict]:
    items = registry()
    fixed = [items[DEFAULT_BACKEND_ID], items[STRATA_CLI_BACKEND_ID]]
    return [*fixed, *(items[key] for key in sorted(items) if key not in (
        DEFAULT_BACKEND_ID, STRATA_CLI_BACKEND_ID
    ))]


def resolve(backend_id: str | None = None, *, profile: dict | None = None) -> dict:
    """Resolve a backend by ID or from a model profile (legacy profiles use upstream)."""
    if backend_id is None:
        backend_id = (profile or {}).get("backend") or DEFAULT_BACKEND_ID
    if not isinstance(backend_id, str) or not backend_id:
        raise ValueError("Не указан backend модели")
    items = registry()
    try:
        return items[backend_id]
    except KeyError as exc:
        raise ValueError(
            f"Модель ссылается на неизвестный backend {backend_id!r}. "
            "Выбери существующий backend в редакторе профиля."
        ) from exc


def save_registry(backends: dict[str, dict]) -> None:
    """Persist validated backend definitions while preserving unrelated settings."""
    if not isinstance(backends, dict):
        raise ValueError("Ожидается словарь backend")
    candidate = dict(backends)
    candidate.setdefault(DEFAULT_BACKEND_ID, _default_upstream())
    candidate.setdefault(STRATA_CLI_BACKEND_ID, _default_strata_cli())

    saved = {}
    for backend_id, value in candidate.items():
        item = _normalise_backend(backend_id, value)
        saved[backend_id] = {
            "name": item["name"],
            "server_bin": item["server_bin"],
            "kind": item["kind"],
            "server_script": item["server_script"],
            "library_dirs": item["library_dirs"],
            "env": item["env"],
        }

    settings = core.settings()
    if not isinstance(settings, dict):
        settings = {}
    settings["backends"] = saved
    core.atomic_json(core.SETTINGS, settings)


def build_environment(
    backend: dict,
    *,
    gpu: str = "",
    base_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Build a clean child environment without leaking GUI loader or GPU identity.

    llama.cpp gets an isolated LD_LIBRARY_PATH and optional CUDA_VISIBLE_DEVICES.
    STRATA CLI owns engine loading and GPU selection inside its saved runtime profile.
    """
    if not isinstance(backend, dict) or not backend.get("id"):
        raise ValueError("Не задана конфигурация backend")
    item = _normalise_backend(str(backend["id"]), backend)
    executable = Path(item["server_bin"])
    if not executable.is_file():
        raise FileNotFoundError(f"Не найден исполняемый файл backend: {executable}")
    if not os.access(executable, os.X_OK):
        raise PermissionError(f"Нет права выполнения backend: {executable}")

    source = os.environ if base_env is None else base_env
    env = {
        str(key): str(value)
        for key, value in source.items()
        if not str(key).startswith(("LD_", "DYLD_"))
        and key not in ("CUDA_VISIBLE_DEVICES", "CUDA_DEVICE_ORDER")
        and not (item["kind"] == "strata-cli" and key in ("PYTHONPATH", "PYTHONHOME"))
    }
    env.update(item["env"])

    if item["kind"] == "strata-cli":
        # Do not inject a library path or CUDA_VISIBLE_DEVICES: STRATA resolves its
        # own engine and applies the numeric GPU selection from its saved profile.
        return env

    directories = []
    for value in [str(executable.parent), *item["library_dirs"]]:
        path = Path(value).expanduser().resolve()
        if not path.is_dir():
            raise NotADirectoryError(f"Каталог библиотек backend не найден: {path}")
        resolved = str(path)
        if resolved not in directories:
            directories.append(resolved)

    if directories:
        env["LD_LIBRARY_PATH"] = os.pathsep.join(directories)
    else:
        env.pop("LD_LIBRARY_PATH", None)

    if gpu and item["kind"] != "strata":
        if not isinstance(gpu, str) or not GPU_RE.fullmatch(gpu):
            raise ValueError("GPU должен быть индексом CUDA или полным UUID NVIDIA")
        env["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"
        env["CUDA_VISIBLE_DEVICES"] = gpu
    return env


def probe(backend_id: str, *, timeout: float = 12.0) -> dict:
    """Inspect a backend without loading model weights or starting a server."""
    item = resolve(backend_id)
    executable = Path(item["server_bin"])
    if not executable.is_file():
        raise FileNotFoundError(f"Не найден исполняемый файл backend: {executable}")
    if not os.access(executable, os.X_OK):
        raise PermissionError(f"Нет права выполнения backend: {executable}")
    env = build_environment(item)

    def run(args: list[str]) -> subprocess.CompletedProcess:
        return subprocess.run(
            [str(executable), *args], stdin=subprocess.DEVNULL,
            capture_output=True, text=True, errors="replace",
            timeout=timeout, check=False, env=env,
        )

    if item["kind"] == "strata-cli":
        version_result = run(["--version"])
        launch_result = run(["launch", "--help"])
        runtime_result = run(["runtime", "start", "--help"])
        version_text = (version_result.stdout or version_result.stderr).strip()
        launch_help = (launch_result.stdout or "") + (launch_result.stderr or "")
        runtime_help = (runtime_result.stdout or "") + (runtime_result.stderr or "")
        launch_flags = ("--model-path", "--context", "--kv", "--vision", "--mtp", "--port", "--no-tui", "--output")
        native_flags = ("--family", "--model", "--parallel", "--effort", "--ple", "--loop",
                        "--set", "--gpu", "--save-preset", "--plan", "--access", "--data-dir",
                        "--deterministic", "--no-api-key")
        runtime_flags = ("--profile", "--die-with-pid", "--wait", "--output")
        if version_result.returncode or launch_result.returncode or runtime_result.returncode:
            raise RuntimeError("STRATA CLI: не удалось проверить launch/runtime. Обнови STRATA и повтори проверку.")
        missing = [flag for flag in launch_flags if flag not in launch_help]
        missing += [flag for flag in runtime_flags if flag not in runtime_help]
        if missing:
            raise RuntimeError("STRATA CLI: не хватает параметров управления: " + ", ".join(missing))
        return {
            "id": item["id"], "name": item["name"], "server_bin": item["server_bin"],
            "version": version_text.splitlines()[0] if version_text else "STRATA CLI",
            "version_output": version_text,
            "capabilities": {flag: flag in launch_help for flag in (*launch_flags, *native_flags)} |
                            {flag: flag in runtime_help for flag in runtime_flags},
            "devices": [], "cuda_detected": False,
            "version_exit_code": version_result.returncode,
            "help_exit_code": launch_result.returncode,
            "runtime_exit_code": runtime_result.returncode,
        }

    if item["kind"] == "strata":
        script = Path(item["server_script"])
        if not script.is_file():
            raise FileNotFoundError(f"STRATA server.py: {script}")
        result = run([str(script), "--help"])
        help_text = (result.stdout or "") + (result.stderr or "")
        if result.returncode or not all(flag in help_text for flag in ("--engine", "--config", "--port", "--offline")):
            raise RuntimeError("STRATA server.py: проверка CLI не пройдена")
        return {"id": item["id"], "name": item["name"], "server_bin": item["server_bin"],
                "version": "Legacy STRATA HTTP CLI (версия движка при запуске)",
                "version_output": help_text, "capabilities": {f: f in help_text for f in
                    ("--offline", "--gpu", "--strict-model", "--parallel")},
                "devices": [], "cuda_detected": False, "version_exit_code": 0,
                "help_exit_code": result.returncode, "devices_exit_code": None}

    version_result = run(["--version"])
    version_text = (version_result.stdout or version_result.stderr).strip()
    if version_result.returncode and not version_text:
        raise RuntimeError(f"{item['name']}: --version завершился с кодом {version_result.returncode}")

    help_result = run(["--help"])
    help_text = (help_result.stdout or "") + "\n" + (help_result.stderr or "")
    flags = (
        "--spec-type", "--spec-draft-n-max", "--spec-draft-device",
        "--spec-draft-ngl", "--spec-draft-p-min", "--n-cpu-moe",
        "--mmproj", "--reasoning",
    )
    capabilities = {flag: flag in help_text for flag in flags}
    capabilities["draft_mtp"] = (
        capabilities["--spec-type"] and "draft-mtp" in help_text
    )

    devices_result = run(["--list-devices"])
    devices_text = (devices_result.stdout or devices_result.stderr).strip()
    devices = [line.strip() for line in devices_text.splitlines() if line.strip()]
    return {
        "id": item["id"],
        "name": item["name"],
        "server_bin": item["server_bin"],
        "version": version_text.splitlines()[0] if version_text else "unknown",
        "version_output": version_text,
        "capabilities": capabilities,
        "devices": devices,
        "cuda_detected": any(re.search(r"CUDA\d+:", line, re.IGNORECASE) for line in devices),
        "version_exit_code": version_result.returncode,
        "help_exit_code": help_result.returncode,
        "devices_exit_code": devices_result.returncode,
    }


def strata_model_path(profile: dict) -> Path:
    """Resolve the .strata model file or folder configured in an AI Model Lab profile."""
    value = profile.get("path")
    if not isinstance(value, str) or not value.strip():
        raise ValueError("STRATA CLI: укажи путь к локальной модели в поле «Путь к модели».")
    path = Path(value).expanduser()
    if not path.is_absolute():
        root = Path(core.config().get("model_root") or "~/AI/models").expanduser()
        path = root / path
    try:
        return path.resolve(strict=True)
    except OSError as exc:
        raise FileNotFoundError(f"STRATA model path недоступен: {path} ({exc})") from None


def _proc_identity(proc, pid):
    fields = (proc / str(pid) / "stat").read_text().rsplit(") ", 1)[1].split()
    if fields[0] in ("Z", "X", "x"):
        raise ValueError("process exited")
    return int(fields[1]), int(fields[19])


def _descendants(proc, root):
    records = {}
    for entry in proc.iterdir():
        if entry.name.isdecimal():
            pid = int(entry.name)
            try:
                records[pid] = _proc_identity(proc, pid)
            except (OSError, ValueError, IndexError):
                continue
    if root not in records:
        raise ValueError("Control child process missing")
    found = {root}
    while True:
        children = {pid for pid, (parent, _) in records.items() if parent in found}
        if children <= found:
            break
        found.update(children)
    return {pid: records[pid] for pid in found}


def strata_engine_evidence(profile, root_pid, *, proc=Path("/proc")):
    """Hash only the verified native engine in the Control child's process tree.

    A CLI/host wrapper, an ambiguous engine, or an unknown layout is not evidence.
    This is executable identity, not a signature of all libraries or model weights.
    """
    if type(root_pid) is not int or root_pid <= 1:
        raise ValueError("Control child PID missing")
    model = strata_model_path(profile)
    tree = _descendants(proc, root_pid)
    matches = []
    for pid in tree:
        folder = proc / str(pid)
        try:
            executable = Path(os.readlink(folder / "exe"))
            if (not executable.is_absolute() or executable.name != "strata-q4-lite"
                    or executable.parent.parent.name != "engine"):
                continue
            argv = [os.fsdecode(x) for x in (folder / "cmdline").read_bytes().split(b"\0") if x]
            if "--serve" not in argv or argv.count("--model") != 1 or argv.count("--max-ctx") != 1:
                continue
            if Path(argv[argv.index("--model") + 1]).resolve(strict=True) != model:
                continue
            if int(argv[argv.index("--max-ctx") + 1]) != int(profile["context"]):
                continue
            matches.append((pid, executable))
        except (OSError, ValueError, IndexError):
            continue
    if len(matches) != 1:
        raise ValueError("Native STRATA engine not uniquely identified")
    pid, executable = matches[0]
    path = proc / str(pid) / "exe"
    def stamp(st):
        return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        before = os.fstat(stream.fileno())
        if not 4 <= before.st_size <= 512 * 1024 * 1024:
            raise ValueError("Unexpected native engine executable size")
        magic = stream.read(4)
        if magic != b"\x7fELF":
            raise ValueError("Native engine is not an ELF executable")
        digest.update(magic)
        remaining = before.st_size - 4
        while remaining:
            chunk = stream.read(min(1024 * 1024, remaining))
            if not chunk:
                raise ValueError("Native engine changed while hashing")
            digest.update(chunk)
            remaining -= len(chunk)
        if stamp(before) != stamp(os.fstat(stream.fileno())) or stamp(before) != stamp(path.stat()):
            raise ValueError("Native engine changed while hashing")
    current = _descendants(proc, root_pid)
    if (current.get(root_pid) != tree[root_pid] or current.get(pid) != tree[pid]
            or Path(os.readlink(path)) != executable):
        raise ValueError("Control child or native engine changed")
    return {"identity": {"sha256": digest.hexdigest(), "path": str(executable),
                         "release": executable.parent.name},
            "pid": pid, "ticks": tree[pid][1], "root_pid": root_pid,
            "root_ticks": tree[root_pid][1]}


def strata_cli_call(backend: dict, args: list[str], *, timeout: float = 15.0, log_path=None, cancel_event=None):
    """Run a STRATA CLI command and return (JSON payload, combined output, exit code)."""
    item = _normalise_backend(str(backend.get("id") or ""), backend)
    if item["kind"] != "strata-cli":
        raise ValueError("Выбран не STRATA CLI backend")
    executable = Path(item["server_bin"])
    env = build_environment(item)
    cmd = [str(executable), *[str(arg) for arg in args]]
    if log_path is None:
        if cancel_event is not None:
            raise ValueError("Cancellable STRATA calls require a log path")
        result = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, errors="replace", timeout=timeout,
                                check=False, env=env)
    else:
        result = strata_process.run_logged(cmd, env=env, timeout=timeout, log_path=log_path,
                                           cancel_event=cancel_event)
    output = (result.stdout or "") + (result.stderr or "")
    payload = _strata_json_payload(result.stdout or "")
    if payload is None:
        raise RuntimeError(
            "STRATA CLI не вернул JSON для команды " + " ".join(args) +
            (": " + output.strip()[-1200:] if output.strip() else "")
        )
    return payload, output, result.returncode


def _strata_json_payload(stdout: str):
    """Accept compact or pretty-printed JSON, optionally surrounded by CLI notices."""
    try:
        whole = json.loads(stdout)
        if isinstance(whole, dict):
            return whole
    except ValueError:
        pass
    # Only consider top-level objects beginning on a new line. In particular,
    # do not mistake a nested object in pretty-printed JSON for the response.
    decoder = json.JSONDecoder()
    result = None
    cursor = 0
    while cursor < len(stdout):
        match = re.search(r"(?m)^\{", stdout[cursor:])
        if not match:
            break
        start = cursor + match.end() - 1
        try:
            candidate, end = decoder.raw_decode(stdout, start)
        except ValueError:
            cursor = start + 1
            continue
        if isinstance(candidate, dict):
            result = candidate
        cursor = end
        # Skip the remainder of this line; the next object must start a new line.
        newline = stdout.find("\n", cursor)
        if newline < 0:
            break
        cursor = newline + 1
    return result


def _strata_config_model_matches(config: dict, model_path: Path) -> bool:
    args = config.get("args")
    if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
        return False
    candidates = []
    for index, arg in enumerate(args):
        if arg in ("--model", "-m", "--model-path") and index + 1 < len(args):
            candidates.append(args[index + 1])
        elif arg.startswith("--model=") or arg.startswith("--model-path="):
            candidates.append(arg.split("=", 1)[1])
    for value in candidates:
        try:
            if Path(value).expanduser().resolve() == model_path:
                return True
        except (OSError, ValueError):
            continue
    return False


def _strata_config_context(config: dict) -> int | None:
    args = config.get("args") or []
    for flag in ("--max-ctx", "--max-context", "--context"):
        if flag in args:
            index = args.index(flag)
            if index + 1 < len(args):
                try:
                    return int(args[index + 1])
                except (TypeError, ValueError):
                    return None
    return None


def strata_cli_profile_for_model(profile: dict, backend: dict) -> str:
    """Find the already-prepared STRATA runtime profile matching this exact model, context and port.

    This is read-only: it does not create presets, rewrite run configs, start or stop anything.
    """
    model_path = strata_model_path(profile)
    requested_id = str(profile.get("strata_profile") or "").strip()
    listing, _, code = strata_cli_call(backend, ["profile", "list", "--output", "json"])
    if code or not listing.get("ok"):
        error = listing.get("error") or {}
        message = error.get("message") if isinstance(error, dict) else error
        raise RuntimeError("STRATA profile list: " + str(message or "ошибка чтения профилей"))
    rows = listing.get("profiles")
    if not isinstance(rows, list):
        raise RuntimeError("STRATA CLI вернул некорректный список runtime-профилей")

    matches = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        profile_id = str(row.get("id") or "")
        if not profile_id or (requested_id and profile_id != requested_id):
            continue
        source = row.get("source_config")
        if not isinstance(source, str) or not source:
            continue
        try:
            config_path = Path(source).expanduser().resolve(strict=True)
            config = json.loads(config_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, TypeError):
            continue
        if not isinstance(config, dict) or not _strata_config_model_matches(config, model_path):
            continue
        actual_context = _strata_config_context(config)
        if actual_context is not None and actual_context != int(profile.get("context", 0)):
            continue
        shown, _, show_code = strata_cli_call(
            backend, ["profile", "show", profile_id, "--output", "json"]
        )
        saved = shown.get("profile") if show_code == 0 and shown.get("ok") else None
        if not isinstance(saved, dict):
            continue
        overrides = saved.get("overrides") or {}
        try:
            saved_port = int(overrides.get("port", 8080))
        except (TypeError, ValueError):
            continue
        if saved_port != int(profile.get("port", 8080)):
            continue
        matches.append(profile_id)

    if len(matches) == 1:
        return matches[0]
    if not matches:
        if requested_id:
            raise ValueError(
                f"STRATA profile {requested_id!r} не найден или не соответствует модели, context и порту."
            )
        raise ValueError(
            "Не найден сохранённый STRATA runtime-профиль для этого файла модели, context и порта. "
            "Нужен уже подготовленный профиль launch-* из STRATA."
        )
    raise ValueError("Найдено несколько STRATA runtime-профилей: " + ", ".join(matches) +
                     ". Укажи точный ID в поле STRATA runtime profile.")


def strata_cli_runtime_status(backend: dict, profile_id: str) -> dict:
    payload, _, _ = strata_cli_call(
        backend, ["runtime", "status", "--profile", profile_id, "--output", "json"]
    )
    return payload


def strata_cli_runtime_start(backend: dict, profile_id: str, *, owner_pid: int,
                             wait: int = 1800, timeout: float | None = None):
    return strata_cli_call(
        backend,
        ["runtime", "start", "--profile", profile_id, "--die-with-pid", str(int(owner_pid)),
         "--wait", str(int(wait)), "--output", "json"],
        timeout=timeout if timeout is not None else float(wait) + 30.0,
    )


def strata_cli_runtime_stop(backend: dict, profile_id: str, *, owner_id: str | None,
                            instance_id: str | None, wait: int = 330):
    args = ["runtime", "stop", "--profile", profile_id, "--wait", str(int(wait))]
    if not isinstance(owner_id, str) or not re.fullmatch(r"[0-9a-f]{32}", owner_id):
        raise ValueError("STRATA stop: отсутствует проверенный owner_id")
    args += ["--if-owner-id", owner_id]
    if instance_id:
        if not isinstance(instance_id, str) or not re.fullmatch(r"[0-9a-f]{32}", instance_id):
            raise ValueError("STRATA stop: недопустимый instance_id")
        args += ["--if-instance-id", instance_id]
    args += ["--output", "json"]
    return strata_cli_call(backend, args, timeout=float(wait) + 15.0)

def strata_config(profile):
    """Read an existing trusted STRATA setup config; never rewrite or download it."""
    value = profile.get("strata_config")
    if not isinstance(value, str) or not value.strip():
        raise ValueError("STRATA: укажи путь к подготовленному strata-*.json")
    path = Path(value).expanduser().resolve()
    with path.open(encoding="utf-8") as stream:
        cfg = json.load(stream)
    if not isinstance(cfg, dict):
        raise ValueError("STRATA: конфиг должен быть JSON-объектом")
    alias = profile["id"]
    aliases = cfg.get("aliases") or []
    if not isinstance(aliases, list) or not all(isinstance(x, str) for x in aliases):
        raise ValueError("STRATA: aliases должен быть списком строк")
    if alias != cfg.get("model_name") and alias not in aliases:
        raise ValueError(f"STRATA: добавь {alias!r} в aliases конфига (model_name не меняй)")
    if cfg.get("api_key") not in (None, "", "none") or cfg.get("api_keys"):
        raise ValueError("STRATA: MVP поддерживает только локальный конфиг без API-ключей")
    if cfg.get("lazy_load") or cfg.get("idle_unload_s"):
        raise ValueError("STRATA: для управляемого профиля отключи lazy_load и idle_unload_s")
    if cfg.get("before_load") or cfg.get("mcp_servers") or cfg.get("mcp"):
        raise ValueError("STRATA: отключи before_load и встроенные MCP в конфиге")
    return path


def strata_command(profile, backend):
    path = strata_config(profile)
    script = Path(backend["server_script"])
    if not script.is_file():
        raise FileNotFoundError(f"STRATA server.py: {script}")
    port = int(profile.get("port", 8080))
    if not 1024 <= port <= 65535:
        raise ValueError("Недопустимый порт")
    context = int(profile["context"])
    if not 4096 <= context <= 524288:
        raise ValueError("Недопустимый context")
    gpu = str(profile.get("gpu") or "").strip()
    if gpu and not re.fullmatch(r"\d{1,3}", gpu):
        raise ValueError("STRATA MVP: выбери числовой индекс GPU, не UUID")
    cmd = [backend["server_bin"], str(script), "--engine", "strata",
           "--config", str(path), "--host", "127.0.0.1", "--port", str(port),
           "--offline", "--strict-model", "--no-api-key"]
    if gpu:
        cmd += ["--gpu", gpu]
    return cmd


def ready_for_profile(profile, backend, health, props=None):
    """Return False while loading; reject a ready server with the wrong identity."""
    if not isinstance(health, dict) or health.get("status") != "ok":
        return False
    port = int(profile.get("port", 8080))
    if backend.get("kind") == "strata":
        if health.get("loaded") is not True:
            return False
        listing = core.json_api(f"http://127.0.0.1:{port}/v1/models", timeout=1.5) or {}
        if profile["id"] not in [x.get("id") for x in listing.get("data", []) if isinstance(x, dict)]:
            raise RuntimeError("STRATA: alias отсутствует в /v1/models")
        actual = health.get("max_context")
        if actual != int(profile["context"]):
            raise RuntimeError(f"STRATA: context в конфиге {actual}, в профиле {profile['context']}")
    else:
        props = props if props is not None else (core.json_api(f"http://127.0.0.1:{port}/props", timeout=1.5) or {})
        if props.get("model_alias") != profile["id"]:
            raise RuntimeError("Несовпадение alias загруженной модели")
    return True


# Managed native launch (STRATA v0.2.29). The legacy saved-runtime mode remains
# available for existing profiles without a strata_launch object.
STRATA_LAUNCH_CHOICES = {
    "model": ("ultra", "balanced", "compact"),
    "effort": ("off", "low", "high", "xhigh"),
    "kv": ("int8", "q4_0", "k8v4", "fp16"),
    "ple": ("q4", "q8"),
    "mtp": ("off", "on", "auto"),
    "vision": ("off", "on", "gpu", "cpu"),
    "loop": ("off", "on"),
}
STRATA_ULTRA = {
    "family": "qwen4-35b-a3b", "model": "ultra", "effort": "high",
    "kv": "fp16", "ple": "q8", "mtp": "off", "vision": "off",
    "loop": "off", "vram_reserve": 2048, "deterministic": False,
    "data_dir": "/mnt/Games/AI/Censored/Qwen4-35B-A3B",
}


def strata_native_file(path):
    """Exclude companion weights regardless of their extension/case."""
    name = Path(path).name.lower()
    return name.endswith(".strata") and not re.search(
        r"(?:^|[-_. ])(?:ple|mtp|vision|mmproj|draft|drafter|dflash2|loop|adapter|projector)(?:[-_. ]|$)", name
    )


def strata_launch_settings(profile):
    raw = profile.get("strata_launch")
    if not isinstance(raw, dict):
        raise ValueError("STRATA: настройки launch должны быть объектом")
    value = {**STRATA_ULTRA, **raw}
    if value["family"] != "qwen4-35b-a3b":
        raise ValueError("Управляемый launch пока поддерживает Qwen4-35B-A3B")
    for key, choices in STRATA_LAUNCH_CHOICES.items():
        if value[key] not in choices:
            raise ValueError(f"STRATA: недопустимый {key}: {value[key]}")
    reserve = value["vram_reserve"]
    if type(reserve) is not int or not 0 <= reserve <= 65536:
        raise ValueError("STRATA: VRAM reserve должен быть 0–65536 MiB")
    if type(value["deterministic"]) is not bool:
        raise ValueError("STRATA: deterministic должен быть boolean")
    if not isinstance(value["data_dir"], str) or not value["data_dir"].strip():
        raise ValueError("STRATA: укажи каталог данных")
    return value


def strata_launch_args(profile, preset):
    """Build argv for the official installed family, never shell or llama flags."""
    value = strata_launch_settings(profile)
    if not re.fullmatch(r"lab-[a-f0-9]{32}", preset):
        raise ValueError("STRATA: недопустимое имя управляемого пресета")
    model_path = strata_model_path(profile)
    data_dir = Path(value["data_dir"]).expanduser().resolve(strict=True)
    if not data_dir.is_dir() or not model_path.is_file() or not strata_native_file(model_path):
        raise ValueError("STRATA: нужен локальный основной .strata и каталог данных")
    if not model_path.is_relative_to(data_dir):
        raise ValueError("STRATA: модель должна находиться внутри data-dir")
    if model_path.name.lower() != f"qwen4-35b-a3b-{value['model']}.strata":
        raise ValueError("STRATA: имя файла не соответствует выбранной квантизации")
    context, parallel, port = (int(profile.get(k, d)) for k, d in
                               (("context", 32768), ("parallel", 1), ("port", 8098)))
    if not 4096 <= context <= 524288 or not 1 <= parallel <= 64 or not 1024 <= port <= 65535:
        raise ValueError("STRATA: недопустимый context, parallel или порт")
    args = ["launch", "--family", value["family"], "--model", value["model"],
            "--context", str(context), "--parallel", str(parallel)]
    for key in ("vision", "mtp", "kv", "effort", "ple", "loop"):
        args += ["--" + key, value[key]]
    args += ["--set", f"vram-reserve={value['vram_reserve']}", "--tune", "skip",
             "--access", "local", "--no-api-key", "--port", str(port), "--data-dir", str(data_dir),
             "--save-preset", preset, "--yes", "--no-tui", "--output", "json"]
    gpu = str(profile.get("gpu") or "")
    if gpu:
        if not re.fullmatch(r"\d{1,3}", gpu):
            raise ValueError("STRATA: укажи числовой индекс GPU, не UUID")
        args += ["--gpu", gpu]
    if value["deterministic"]:
        args += ["--deterministic"]
    return args


def strata_launch_preflight(backend, args, profile_id, *, log_path=None, cancel_event=None):
    """The published launch plan is read-only. Refuse any missing downloads."""
    payload, output, code = strata_cli_call(backend, [*args, "--plan"], timeout=120,
                                           log_path=log_path, cancel_event=cancel_event)
    plan = payload.get("plan") or {}
    download = plan.get("download") or {}
    if code or not payload.get("ok") or plan.get("profile") != profile_id:
        raise RuntimeError("STRATA: план запуска не подтверждён: " + output[-1200:])
    if download.get("gb") != 0 or download.get("engine_usable") is not True or download.get("parts") != []:
        raise RuntimeError("STRATA: запуск отменён, план требует загрузки или не подтверждает локальные веса/движок: " +
                           str(download.get("text") or download))
    return plan


def strata_runtime_identity(status, profile_id, *, require_instance=True):
    """Return the exact Control lease, not the short-lived launcher PID."""
    if status.get("profile") != profile_id:
        raise RuntimeError("STRATA: несовпадение ID runtime")
    owner, instance = status.get("owner_id"), status.get("instance_id")
    if not isinstance(owner, str) or not re.fullmatch(r"[0-9a-f]{32}", owner):
        raise RuntimeError("STRATA: отсутствует подтверждённый owner_id")
    if require_instance and (not isinstance(instance, str) or not re.fullmatch(r"[0-9a-f]{32}", instance)):
        raise RuntimeError("STRATA: отсутствует подтверждённый instance_id")
    return owner, instance


def strata_api_identity(profile, port):
    health = core.json_api(f"http://127.0.0.1:{port}/health", timeout=1.5) or {}
    if health.get("status") != "ok" or health.get("loaded") is not True:
        raise RuntimeError("STRATA: /health не подтверждает загрузку модели")
    context = health.get("max_context")
    if context != int(profile["context"]):
        raise RuntimeError(f"STRATA: API context {context} не соответствует профилю {profile['context']}")
    listing = core.json_api(f"http://127.0.0.1:{port}/v1/models", timeout=1.5) or {}
    ids = list(dict.fromkeys(x["id"] for x in listing.get("data", [])
                             if isinstance(x, dict) and isinstance(x.get("id"), str) and x["id"]))
    requested = profile.get("strata_api_model") or profile["id"]
    if requested in ids:
        model_id = requested
    elif not profile.get("strata_api_model") and len(ids) == 1:
        model_id = ids[0]
    else:
        raise RuntimeError("STRATA: неоднозначный ID /v1/models; укажи strata_api_model")
    return model_id, health


def strata_runtime_config(backend, profile_id):
    payload, _, code = strata_cli_call(backend, ["profile", "show", profile_id, "--output", "json"])
    if code or not payload.get("ok"):
        raise RuntimeError("STRATA: не удалось прочитать runtime profile")
    saved = payload.get("profile") or {}
    if saved.get("id") != profile_id:
        raise RuntimeError("STRATA: неверный runtime profile")
    path = Path(saved["source_config"]).expanduser().resolve(strict=True)
    cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    return saved, cfg


def strata_verify_launch_config(profile, backend, profile_id):
    saved, cfg = strata_runtime_config(backend, profile_id)
    if not _strata_config_model_matches(cfg, strata_model_path(profile)):
        raise RuntimeError("STRATA: runtime использует другой файл модели")
    if _strata_config_context(cfg) != int(profile["context"]):
        raise RuntimeError("STRATA: runtime использует другой context")
    overrides = saved.get("overrides") or {}
    if int(overrides.get("port", 8080)) != int(profile["port"]):
        raise RuntimeError("STRATA: runtime использует другой порт")
    if overrides.get("host", "127.0.0.1") not in ("127.0.0.1", "localhost"):
        raise RuntimeError("STRATA: runtime не ограничен localhost")
    log = cfg.get("log")
    if not isinstance(log, str) or not log:
        return ""
    target = Path(log).expanduser()
    if not target.is_absolute():
        target = Path(saved["source_config"]).expanduser().parent / target
    return str(target.resolve())


def ultra_profile(path=None):
    path = path or Path(STRATA_ULTRA["data_dir"]) / "models/qwen4-35b-a3b/Qwen4-35B-A3B-Ultra.strata"
    return {
        "id": "qwen4-35b-a3b-ultra", "name": "Qwen4-35B-A3B Ultra Quality",
        "purpose": "STRATA: High / FP16 / PLE Q8 / MTP OFF / Vision OFF; 32K, reserve 2048 MiB.",
        "path": str(path), "match": "", "context": 32768, "port": 8098,
        "gpu": "", "parallel": 1, "backend": STRATA_CLI_BACKEND_ID,
        "preferred_client": "opencode", "strata_profile": "",
        "strata_launch": dict(STRATA_ULTRA),
    }


def install_ultra_profile():
    """Add only the known installed profile; do not overwrite user configuration."""
    import model_catalog
    config = core.config()
    if not core.MODELS.is_file() or not isinstance(config, dict) or not isinstance(config.get("models"), list):
        return "STRATA: models.json отсутствует или некорректен, миграция пропущена"
    target = ultra_profile()
    if not Path(target["path"]).is_file():
        return "STRATA: локальный Ultra не найден, профиль не добавлен"
    models = config["models"]
    existing = next((p for p in models if p.get("id") == target["id"]), None)
    if existing is not None:
        if existing.get("strata_launch") is not None:
            return "STRATA: Ultra уже настроена, изменения не нужны"
        # Migrate only the untouched saved-runtime example. A custom port,
        # explicit runtime ID or path is a user's choice, not ours.
        if any(existing.get(k, "") != target[k] for k in
               ("backend", "path", "context", "port", "gpu", "parallel", "strata_profile")):
            return "STRATA: существующий Ultra изменён пользователем; выбери режим launch в редакторе"
        if existing.get("purpose") != (
                "STRATA CLI runtime profile; 32K context. Reuses the existing saved STRATA run config; "
                "KV, MTP, Vision, PLE and VRAM settings remain managed by STRATA."):
            return "STRATA: существующий Ultra сохранён; режим launch доступен в редакторе"
        if core.port_open(target["port"]):
            return "STRATA: Ultra работает или порт занят; миграция пропущена"
        existing.update(name=target["name"], purpose=target["purpose"],
                        strata_launch=target["strata_launch"])
    else:
        if any(str(p.get("port")) == str(target["port"]) for p in models) or core.port_open(target["port"]):
            return "STRATA: порт 8098 занят; добавь Ultra через импорт и выбери свободный порт"
        models.append(target)
    backup = model_catalog.save_config(core.MODELS, config)
    return f"STRATA: профиль Ultra Quality добавлен/обновлён; backup={backup}"


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["--install-ultra-profile"]:
        print(install_ultra_profile())
    else:
        raise SystemExit("Usage: backend_manager.py --install-ultra-profile")

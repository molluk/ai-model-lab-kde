"""Per-profile llama.cpp backend registry and isolated process environments.

The implicit upstream backend preserves the legacy models.json server_bin
setting. Additional backends live in settings.json and never inherit dynamic
loader variables from the GUI process.
"""
from __future__ import annotations

import os
import json
from pathlib import Path
import re
import subprocess

import core

DEFAULT_BACKEND_ID = "upstream"
DEFAULT_SERVER_BIN = "~/llama.cpp/build/bin/llama-server"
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
        "library_dirs": [],
        "env": {},
    }


def _normalise_backend(backend_id: str, value: dict) -> dict:
    if not isinstance(backend_id, str) or not BACKEND_ID_RE.fullmatch(backend_id):
        raise ValueError(f"Недопустимый ID backend: {backend_id!r}")
    if not isinstance(value, dict):
        raise ValueError(f"Backend {backend_id}: ожидается объект настроек")

    fallback = _default_upstream() if backend_id == DEFAULT_BACKEND_ID else {}
    name = value.get("name", fallback.get("name", backend_id))
    server_bin = value.get("server_bin", fallback.get("server_bin", ""))
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
        raise ValueError(f"Backend {backend_id}: укажи название длиной 1–100 символов")
    if not isinstance(server_bin, str) or not server_bin.strip():
        raise ValueError(f"Backend {backend_id}: не указан путь к llama-server")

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

    kind = value.get("kind", "llama")
    if kind not in ("llama", "strata") or (backend_id == DEFAULT_BACKEND_ID and kind != "llama"):
        raise ValueError("Недопустимый тип backend")
    script = value.get("server_script", "")
    if kind == "strata" and (not isinstance(script, str) or not script.strip()):
        raise ValueError("STRATA: укажи путь к terminal/serve/server.py")
    # Do not resolve the Python venv symlink: Python locates pyvenv.cfg from argv[0].
    binary = Path(server_bin).expanduser()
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
    """Return validated backend definitions, always including legacy upstream."""
    settings = core.settings()
    raw = settings.get("backends", {})
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("settings.json: backends должен быть JSON-объектом")

    result = {}
    upstream = _default_upstream()
    if DEFAULT_BACKEND_ID in raw:
        if not isinstance(raw[DEFAULT_BACKEND_ID], dict):
            raise ValueError("Backend upstream: ожидается объект настроек")
        upstream.update(raw[DEFAULT_BACKEND_ID])
    result[DEFAULT_BACKEND_ID] = _normalise_backend(DEFAULT_BACKEND_ID, upstream)

    for backend_id, value in raw.items():
        if backend_id == DEFAULT_BACKEND_ID:
            continue
        result[backend_id] = _normalise_backend(backend_id, value)
    return result


def list_backends() -> list[dict]:
    items = registry()
    return [items[DEFAULT_BACKEND_ID], *(
        items[key] for key in sorted(items) if key != DEFAULT_BACKEND_ID
    )]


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
    if DEFAULT_BACKEND_ID not in candidate:
        candidate[DEFAULT_BACKEND_ID] = _default_upstream()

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
    """Build an isolated child environment for one backend.

    The backend's own binary directory is first in LD_LIBRARY_PATH, followed by
    explicitly configured runtime/library directories. Parent LD_/DYLD_ variables
    are never inherited. GPU visibility is always controlled by the model profile.
    """
    if not isinstance(backend, dict) or not backend.get("id"):
        raise ValueError("Не задана конфигурация backend")
    item = _normalise_backend(str(backend["id"]), backend)
    executable = Path(item["server_bin"])
    if not executable.is_file():
        raise FileNotFoundError(f"Не найден llama-server: {executable}")
    if not os.access(executable, os.X_OK):
        raise PermissionError(f"Нет права выполнения llama-server: {executable}")

    directories = []
    for value in [str(executable.parent), *item["library_dirs"]]:
        path = Path(value).expanduser().resolve()
        if not path.is_dir():
            raise NotADirectoryError(f"Каталог библиотек backend не найден: {path}")
        resolved = str(path)
        if resolved not in directories:
            directories.append(resolved)

    source = os.environ if base_env is None else base_env
    env = {
        str(key): str(value)
        for key, value in source.items()
        if not str(key).startswith(("LD_", "DYLD_"))
        and key not in ("CUDA_VISIBLE_DEVICES", "CUDA_DEVICE_ORDER")
    }
    env.update(item["env"])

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
        raise FileNotFoundError(f"Не найден llama-server: {executable}")
    if not os.access(executable, os.X_OK):
        raise PermissionError(f"Нет права выполнения llama-server: {executable}")
    env = build_environment(item)

    if item["kind"] == "strata":
        script = Path(item["server_script"])
        if not script.is_file():
            raise FileNotFoundError(f"STRATA server.py: {script}")
        result = subprocess.run([str(executable), str(script), "--help"],
                                stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                errors="replace", timeout=timeout, check=False, env=env)
        help_text = (result.stdout or "") + (result.stderr or "")
        if result.returncode or not all(flag in help_text for flag in ("--engine", "--config", "--port", "--offline")):
            raise RuntimeError("STRATA server.py: проверка CLI не пройдена")
        return {"id": item["id"], "name": item["name"], "server_bin": item["server_bin"],
                "version": "STRATA HTTP CLI (версия движка при запуске)",
                "version_output": help_text, "capabilities": {f: f in help_text for f in
                    ("--offline", "--gpu", "--strict-model", "--parallel")},
                "devices": [], "cuda_detected": False, "version_exit_code": 0,
                "help_exit_code": result.returncode, "devices_exit_code": None}

    def run(flag: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [str(executable), flag],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
            env=env,
        )

    version_result = run("--version")
    version_text = (version_result.stdout or version_result.stderr).strip()
    if version_result.returncode and not version_text:
        raise RuntimeError(f"{item['name']}: --version завершился с кодом {version_result.returncode}")

    help_result = run("--help")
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

    devices_result = run("--list-devices")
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

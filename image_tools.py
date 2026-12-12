"""Local image-to-SVG tool integration for the Unlimited-SVG GGUF model.

This module builds argv without a shell, validates all local inputs, and accepts
only a real SVG document from the model's stdout.
"""
from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import backend_manager
import core


CONFIG_KEY = "image_to_svg"
MODEL_NAME = "Unlimited-SVG-Q8_0.gguf"
MMPROJ_NAME = "mmproj-Unlimited-SVG-F16.gguf"
ALLOWED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


def default_config() -> dict:
    """Build local defaults from the configured upstream llama.cpp and model root."""
    model_dir = core.model_root() / "Unlimited-SVG"
    if not (model_dir / MODEL_NAME).is_file():
        fallback = Path("/mnt/Games/AI/Censored/Unlimited-SVG")
        if (fallback / MODEL_NAME).is_file():
            model_dir = fallback

    try:
        server = Path(backend_manager.resolve("upstream")["server_bin"]).expanduser()
        cli = server.with_name("llama-mtmd-cli")
    except (KeyError, OSError, ValueError, TypeError):
        cli = Path.home() / "llama.cpp" / "build" / "bin" / "llama-mtmd-cli"

    fallback_cli = Path.home() / "llama.cpp" / "build" / "bin" / "llama-mtmd-cli"
    if not cli.is_file() and fallback_cli.is_file():
        cli = fallback_cli

    return {
        "cli": str(cli),
        "model": str(model_dir / MODEL_NAME),
        "mmproj": str(model_dir / MMPROJ_NAME),
        "context": 32768,
        "max_tokens": 30000,
        "gpu_layers": 99,
        "temperature": 0.0,
        "flash_attn": True,
        "keep_mmproj_on_cpu": True,
        "prompt": "SVG:",
        "last_image": "",
        "last_output": str(Path.home() / "Unlimited-SVG-output.svg"),
    }


def load_config() -> dict:
    """Load per-user tool settings, preserving portable defaults for new installs."""
    result = default_config()
    stored = core.settings().get(CONFIG_KEY, {})
    if isinstance(stored, dict):
        for key in result:
            if key in stored:
                result[key] = stored[key]
    return result


def save_config(values: dict) -> dict:
    """Persist only known tool fields while preserving every other app setting."""
    if not isinstance(values, dict):
        raise ValueError("Настройки Unlimited-SVG должны быть объектом")
    result = load_config()
    for key in result:
        if key in values:
            result[key] = values[key]
    state = core.settings()
    if not isinstance(state, dict):
        state = {}
    state[CONFIG_KEY] = result
    core.atomic_json(core.SETTINGS, state)
    return result


def _existing_file(value, label: str) -> Path:
    raw = str(value or "").strip()
    if not raw:
        raise ValueError(f"Не указан путь: {label}")
    path = Path(raw).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"{label}: файл не найден: {path}")
    return path.resolve()


def build_command(config: dict, image_path) -> list[str]:
    """Build a validated llama-mtmd-cli command. No shell expansion is used."""
    if not isinstance(config, dict):
        raise ValueError("Настройки Unlimited-SVG должны быть объектом")

    cli = _existing_file(config.get("cli"), "llama-mtmd-cli")
    if not os.access(cli, os.X_OK):
        raise PermissionError(f"Нет права выполнения: {cli}")
    model = _existing_file(config.get("model"), "Модель GGUF")
    mmproj = _existing_file(config.get("mmproj"), "Vision projector")
    image = _existing_file(image_path, "Входное изображение")

    if model.suffix.lower() != ".gguf" or mmproj.suffix.lower() != ".gguf":
        raise ValueError("Модель и mmproj должны быть файлами GGUF")
    if image.suffix.lower() not in ALLOWED_IMAGE_SUFFIXES:
        raise ValueError("Поддерживаются изображения PNG, JPG и WEBP")

    try:
        context = int(config.get("context", 32768))
        max_tokens = int(config.get("max_tokens", 30000))
        gpu_layers = int(config.get("gpu_layers", 99))
        temperature = float(config.get("temperature", 0.0))
    except (TypeError, ValueError) as exc:
        raise ValueError("Проверь числовые параметры генерации") from exc

    if not 2048 <= context <= 262144:
        raise ValueError("Контекст должен быть в диапазоне 2048–262144")
    if not 128 <= max_tokens <= 100000:
        raise ValueError("Максимум токенов должен быть в диапазоне 128–100000")
    if not 0 <= gpu_layers <= 999:
        raise ValueError("GPU layers должен быть в диапазоне 0–999")
    if not 0.0 <= temperature <= 2.0:
        raise ValueError("Temperature должна быть в диапазоне 0–2")

    prompt = str(config.get("prompt", "SVG:"))
    if not prompt.strip() or "\x00" in prompt or len(prompt) > 8000:
        raise ValueError("Промпт пустой, слишком длинный или содержит NUL")

    args = [
        str(cli),
        "-m", str(model),
        "--mmproj", str(mmproj),
        "--image", str(image),
        "-p", prompt,
        "--chat-template", "deepseek-ocr",
        "--temp", f"{temperature:g}",
        "-n", str(max_tokens),
        "-c", str(context),
        "-ngl", str(gpu_layers),
    ]
    if bool(config.get("keep_mmproj_on_cpu", True)):
        args.append("--no-mmproj-offload")
    if bool(config.get("flash_attn", True)):
        args += ["--flash-attn", "on"]
    return args


def _validate_css(value):
    # Conservative CSS subset: block escaped/obfuscated resource syntax and
    # at-rules, allow only fragment-local url(#id) references.
    if "@" in value or "\\" in value:
        raise ValueError("SVG содержит неподдерживаемый CSS")
    for target in re.findall(r"url\s*\(([^)]*)\)", value, flags=re.IGNORECASE):
        if not re.fullmatch(r"\s*(['\"]?)#[\w.-]+\1\s*", target):
            raise ValueError("SVG содержит внешнюю CSS-ссылку")
    if len(re.findall(r"url\s*\(", value, flags=re.IGNORECASE)) != len(re.findall(r"url\s*\([^)]*\)", value, flags=re.IGNORECASE)):
        raise ValueError("SVG содержит незавершенный CSS url")


def extract_svg(stdout: str | bytes) -> str:
    """Extract and XML-validate the first complete SVG document in CLI stdout."""
    if isinstance(stdout, bytes):
        text = stdout.decode("utf-8", errors="replace")
    else:
        text = str(stdout)
    text = text.lstrip("\ufeff")
    match = re.search(r"<svg\b[\s\S]*?</svg\s*>", text, flags=re.IGNORECASE)
    if not match:
        raise ValueError("Ответ модели не содержит завершённый элемент <svg>…</svg>")
    svg = match.group(0).strip()
    if "<?" in svg or "<!DOCTYPE" in svg.upper():
        raise ValueError("SVG содержит XML-инструкцию")
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as exc:
        raise ValueError(f"Модель вернула некорректный XML/SVG: {exc}") from exc
    if root.tag.rsplit("}", 1)[-1].lower() != "svg":
        raise ValueError("Корневой XML-элемент результата не является SVG")
    for element in root.iter():
        tag = element.tag.rsplit("}", 1)[-1].lower()
        if element.tag.startswith("{") and not element.tag.startswith("{http://www.w3.org/2000/svg}"):
            raise ValueError("SVG содержит стороннее пространство имен")
        if tag in {"script", "foreignobject", "animate", "animatetransform", "animatemotion", "set"}:
            raise ValueError("SVG содержит активный script или foreignObject")
        for attribute, value in element.attrib.items():
            name = attribute.rsplit("}", 1)[-1].lower()
            text_value = str(value).strip()
            if name.startswith("on") or name == "base":
                raise ValueError("SVG содержит обработчик событий или внешний base")
            if re.search(r"javascript\s*:", text_value, flags=re.IGNORECASE):
                raise ValueError("SVG содержит javascript-ссылку")
            if name in {"href", "src"} and text_value and not text_value.startswith("#"):
                raise ValueError("SVG содержит внешнюю ссылку")
            if name == "style" or re.search(r"url\s*\(", text_value, flags=re.IGNORECASE):
                _validate_css(text_value)
        if tag == "style":
            _validate_css(element.text or "")
    return svg + "\n"


def save_svg(output_path, stdout: str | bytes) -> Path:
    """Validate and atomically save generated SVG text to the selected destination."""
    path = Path(output_path).expanduser()
    if path.suffix.lower() != ".svg":
        raise ValueError("Файл результата должен иметь расширение .svg")
    if not path.parent.is_dir():
        raise FileNotFoundError(f"Каталог результата не существует: {path.parent}")
    svg = extract_svg(stdout)
    import tempfile
    fd, filename = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=path.parent)
    temp = Path(filename)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(svg)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return path

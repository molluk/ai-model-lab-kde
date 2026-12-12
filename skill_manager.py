"""DreamTeam library adapter. Explicit actions only; no skill execution.

The DreamTeam hub owns validation, import, replacement and role persistence.
No TOML rewriting, proxy use, redirects or non-loopback API destinations.
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import re
import stat
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request

import core

BASE = "http://127.0.0.1:8765"
MAX_RESPONSE = 16 * 1024 * 1024
MAX_ARCHIVE = 50 * 1024 * 1024


class HubError(RuntimeError):
    def __init__(self, status, data):
        self.status = status
        self.data = data
        super().__init__(str(data.get("error") or f"DreamTeam HTTP {status}"))


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(method, path, payload=None, *, timeout=15):
    if not path.startswith("/api/") or path.startswith("//"):
        raise ValueError("Invalid DreamTeam API path")
    headers = {"Accept": "application/json"}
    token = os.environ.get("DREAMTEAM_HUB_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode()
        headers["Content-Type"] = "application/json"
    req = Request(BASE + path, data=data, headers=headers, method=method)
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    try:
        response = opener.open(req, timeout=timeout)
    except HTTPError as exc:
        with exc:
            try:
                body = json.loads(exc.read(65536))
            except (ValueError, UnicodeError):
                body = {}
        raise HubError(exc.code, body if isinstance(body, dict) else {}) from None
    except (URLError, OSError) as exc:
        raise RuntimeError("DreamTeam недоступен на 127.0.0.1:8765: " + str(exc)) from None
    with response:
        raw = response.read(MAX_RESPONSE + 1)
    if len(raw) > MAX_RESPONSE:
        raise RuntimeError("Ответ DreamTeam слишком большой")
    try:
        result = json.loads(raw)
    except ValueError:
        raise RuntimeError("DreamTeam не вернул JSON; проверь версию и порт") from None
    if not isinstance(result, dict):
        raise RuntimeError("Неожиданный формат ответа DreamTeam")
    return result


def skill_name(name):
    if not isinstance(name, str) or len(name) > 64 or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
        raise ValueError("Недопустимое имя Skill")
    return name


def library():
    data = request("GET", "/api/skills")
    if not isinstance(data.get("library"), list) or not isinstance(data.get("library_dir"), str):
        raise RuntimeError("Эта версия DreamTeam не поддерживает API библиотеки Skills")
    return data


def show(name):
    return request("GET", "/api/skills/" + quote(skill_name(name)) + "?from=library")


def remove(name):
    name = quote(skill_name(name))
    return request("DELETE", "/api/skills/" + name + "?confirm=" + name)


def import_body(kind, value):
    if kind == "git":
        if not isinstance(value, str) or not value.startswith("https://github.com/"):
            raise ValueError("Поддерживается HTTPS GitHub URL; для других источников используй ZIP")
        # No credentials embedded in URLs.
        from urllib.parse import urlsplit
        parts = urlsplit(value)
        if parts.netloc != "github.com" or not parts.path.strip("/"):
            raise ValueError("Укажи публичный GitHub URL без credentials")
        return {"git": value}
    source = Path(value).expanduser().resolve(strict=True)
    if kind == "folder" and source.is_dir():
        return {"path": str(source)}
    if kind != "zip" or not source.is_file() or source.suffix.lower() != ".zip":
        raise ValueError("Выбери папку или ZIP")
    with source.open("rb") as stream:
        data = stream.read(MAX_ARCHIVE + 1)
    if len(data) > MAX_ARCHIVE:
        raise ValueError("ZIP превышает 50 MiB")
    return {"zip": base64.b64encode(data).decode("ascii"), "filename": source.name}


def import_skill(body, *, pick=None, replace=False):
    payload = dict(body)
    if pick is not None:
        payload["pick"] = [skill_name(n) for n in pick]
    if replace:
        payload["replace"] = True
    try:
        return request("POST", "/api/skills", payload, timeout=180)
    except HubError as exc:
        if exc.status == 409 and isinstance(exc.data.get("exists"), list):
            return {"exists": exc.data["exists"]}
        raise


def roles():
    data = request("GET", "/api/settings")
    entries = data.get("settings", {}).get("roles")
    catalog = data.get("role_catalog")
    if not isinstance(entries, list) or not isinstance(catalog, list):
        raise RuntimeError("DreamTeam не поддерживает API каталога ролей")
    # Discard all other settings, including model credentials.
    return {"entries": entries, "catalog": catalog}


def role_update(snapshot, name, selected):
    """Modify only this skill, preserving the other role fields and skills."""
    name = skill_name(name)
    catalog = {r["key"]: r for r in snapshot["catalog"]}
    selected = set(selected)
    if not selected <= catalog.keys():
        raise ValueError("Неизвестная роль")
    entries = [dict(e) for e in snapshot["entries"]]
    by_key = {" ".join(e["name"].split()).casefold(): e for e in entries}
    for key, role in catalog.items():
        if role.get("hidden") and key not in selected:
            # Hidden roles are not edited by the dialog.
            continue
        current = list(role.get("skills") or [])
        wanted = name in current
        if wanted == (key in selected):
            continue
        entry = by_key.get(key.casefold())
        if entry is None:
            if not role.get("builtin"):
                raise RuntimeError("Не найдена исходная настройка роли")
            entry = {"name": key}
            entries.append(entry)
            by_key[key.casefold()] = entry
        updated = [s for s in current if s != name]
        if key in selected:
            updated.append(name)
        if len(updated) > 20:
            raise ValueError("Максимум 20 Skills на роль")
        entry["skills"] = updated
    return entries


def assign_roles(snapshot, name, selected):
    # Fresh snapshot check avoids overwriting edits made while the dialog was open.
    if roles() != snapshot:
        raise RuntimeError("Роли изменились в DreamTeam; открой назначение заново")
    entries = role_update(snapshot, name, selected)
    if entries == snapshot["entries"]:
        return "Без изменений"
    request("PUT", "/api/settings", {"settings": {"roles": entries}})
    return "Назначение сохранено в DreamTeam"


def source_dir(root, name):
    root = Path(root).expanduser()
    if not root.is_absolute() or root.is_symlink():
        raise ValueError("Нужен локальный каталог библиотеки")
    source = root / skill_name(name)
    if source.is_symlink() or not source.is_dir():
        raise ValueError("Локальная папка Skill недоступна (Docker/удалённый hub?)")
    # Do not follow links or special files on scan/export.
    count = total = 0
    for directory, dirs, files in os.walk(source, followlinks=False):
        for item in [*dirs, *files]:
            path = Path(directory) / item
            mode = path.lstat().st_mode
            if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                raise ValueError("Skill содержит ссылку или специальный файл")
            if stat.S_ISREG(mode):
                count += 1
                total += path.stat().st_size
            if count > 200 or total > 10 * 1024 * 1024:
                raise ValueError("Skill превышает локальный лимит 200 файлов / 10 MiB")
    if not (source / "SKILL.md").is_file():
        raise ValueError("SKILL.md не найден")
    return source


def export_markdown(root, name, client):
    """Publish Markdown-only skills to standard local client folders, never overwrite."""
    import shutil
    source = source_dir(root, name)
    files = [p for p in source.rglob("*") if p.is_file() and p.name != ".dreamteam.json"]
    if any(p.suffix.lower() != ".md" for p in files):
        raise ValueError("Экспорт в клиенты разрешён только для Markdown-only Skills; проверь остальные файлы вручную")
    if client == "opencode":
        parent = Path(os.environ.get("XDG_CONFIG_HOME") or core.HOME / ".config") / "opencode/skills"
    elif client == "pi":
        parent = core.HOME / ".pi/agent/skills"
    else:
        raise ValueError("Неизвестный клиент")
    parent.mkdir(parents=True, exist_ok=True)
    target = parent / skill_name(name)
    # mkdir fails atomically on a conflict, including symlinks.
    target.mkdir(mode=0o700)
    try:
        for path in files:
            dest = target / path.relative_to(source)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as stream:
                stream.write(path.read_bytes())
            dest.chmod(0o600)
    except BaseException:
        shutil.rmtree(target)
        raise
    return str(target)


# Curated source discovery, not a trust list or an installation manifest.
# Entries are repository-level recommendations; review each individual skill.
CURATED_SOURCES = (
    ("S", "addyosmani/agent-skills", "Engineering lifecycle; select debugging, review, planning, testing", True),
    ("S", "pablitoarango/android-skills", "Android Kotlin, Gradle, architecture; Compose is optional", True),
    ("S", "petrkindlmann/qa-skills", "Mobile/API testing, bug reproduction, test strategy", True),
    ("S", "openqa-cn/codexqa", "Change impact, defect analysis, root cause, code wiki", True),
    ("S", "DietrichGebert/ponytail", "Simplification and scope control; avoid duplicate copies", True),
    ("S", "backnotprop/pstack", "Architecture, evidence, root causes and context discipline", True),
    ("S", "darkrishabh/agent-skills-eval", "Separate evaluation runner; compare baseline versus skills", False),
    ("A", "tt-a1i/archify", "Architecture diagrams; check tool dependencies", True),
    ("A", "cathrynlavery/diagram-design", "HTML/SVG diagrams and documentation", True),
    ("A", "anthropics/skills", "Select skill-creator, mcp-builder, document skills; check per-skill licenses", True),
    ("A", "Leonxlnx/taste-skill", "UI design review, primarily web", True),
    ("A", "erkamyaman/unslop-anything", "UI/UX quality review", True),
    ("A", "emilkowalski/skills", "UI motion and interaction design", True),
    ("A", "product-on-purpose/pm-skills", "Requirements, discovery, acceptance criteria", True),
    ("A", "obsidianmd/obsidian-skills", "Knowledge base, Markdown and Canvas", True),
    ("A", "blader/humanizer", "Editorial review, not a factuality check", True),
    ("A", "WenyuChiou/ai-research-skills", "Research methods and evidence synthesis", True),
    ("B", "morluto/rea", "Separate CLI/MCP; authorized local inspection only", False),
    ("B", "alibaba/open-code-review", "Separate review engine; test endpoint and privacy", False),
    ("B", "garrytan/gstack", "Workflow/tool bundle; check dependencies and client assumptions", False),
    ("B", "paperclipai/paperclip", "Separate agent orchestration application", False),
    ("B", "rohitg00/skillkit", "Separate portable skill manager; integration reference", False),
    ("B", "skillhub-club/skillhub-desktop", "Separate GUI; integration reference", False),
    ("B", "LeoYeAI/agent-master-skills", "Large discovery catalog; audit individual upstream sources", False),
    ("B", "K-Dense-AI/scientific-agent-skills", "Large specialized research library; select only relevant methods", False),
    ("B", "elementalsouls/Claude-OSINT", "Restricted research; no automatic use on external targets", False),
    ("C", "coreyhaines31/marketingskills", "Marketing, optional for launch", False),
    ("C", "Snowflake-Labs/cocoplus", "Snowflake-specific data engineering workflows", False),
    ("C", "career-ops-hq/career-ops", "Job search workflows", False),
    ("C", "vaibhavarora14/job-application-agent", "Job applications", False),
)


def curated_sources():
    """Return independent source records; this function performs no I/O."""
    return [{"priority": rank, "repo": repo, "url": "https://github.com/" + repo,
             "note": note, "importable": importable}
            for rank, repo, note, importable in CURATED_SOURCES]

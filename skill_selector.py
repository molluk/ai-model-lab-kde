"""Explainable, task-local Skill suggestions using installed metadata only.

No inference requests, Skill execution, downloads, role mutations or automatic
DreamTeam attachment. Explicit selections and assigned guardrails are retained.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import context_handoff as handoff
import skill_manager as sm
import team_benchmark as tb

# Match bilingual domain stems to specific Skill families, not generic role words.
TOPICS = {
    "android": ("android", "андроид", "leanback", "dpad", "androidtv"),
    "playback": ("playback", "воспроизвед", "libvlc", "vlc", "hls", "dash", "seek", "перемот", "буферизац", "widevine", "drm", "плеер", "media"),
    "network": ("network", "сеть", "сетев", "http", "okhttp", "timeout", "таймаут", "retry", "ретра", "range", "dns"),
    "concurrency": ("concurren", "coroutine", "корутин", "поток", "deadlock", "race", "гонк", "lifecycle", "жизненн", "mutex", "lock"),
    "performance": ("performance", "производитель", "оптимизац", "latency", "задерж", "profil", "профилир", "memory", "памят", "oom", "benchmark", "бенчмарк"),
    "build": ("gradle", "jetifier", "agp", "сборк", "build", "dependency", "зависимост", "r8", "signing", "подпис"),
    "release": ("release", "релиз", "rollback", "откат", "deployment"),
    "security": ("security", "безопас", "permission", "разрешен", "auth", "аутентиф", "credential", "секрет", "vulnerab", "уязвим"),
    "ui": ("ux", "ui", "interface", "интерфейс", "accessibility", "доступност", "focus", "фокус", "layout", "верстк", "дизайн", "dpad"),
    "testing": ("test", "тест", "regression", "регрес", "fixture", "провер"),
    "diagnosis": ("bug", "баг", "ошиб", "crash", "паден", "anr", "logcat", "лог", "debug", "диагност", "reproduc", "воспроизвест"),
    "research": ("research", "исслед", "альтернатив", "alternative", "сравнен", "эксперимент", "experiment", "гипотез"),
    "feature": ("feature", "фич", "функционал", "requirements", "требован", "спецификац"),
    "architecture": ("architect", "архитект", "contract", "контракт", "api", "migration", "миграц"),
    "llm": ("llm", "llama", "strata", "qwen", "gguf", "vram", "kv", "токен", "контекст", "inference", "модел"),
    "docs": ("documentation", "документац", "readme", "knowledge", "знани", "adr"),
    "analytics": ("analytics", "аналитик", "appmetrica", "telemetry", "телеметр", "event", "событи"),
    "career": ("career", "карьер", "resume", "резюме", "vacancy", "ваканс", "ats", "achievement", "достижен"),
}
PINNED = frozenset(("studio-delivery-gate", "studio-tool-discipline",
                    "studio-shared-context-handoff", "studio-dynamic-skill-routing",
                    "studio-career-audit", "studio-career-fact-verification"))
# Explicit mappings cover Skill names whose descriptions use other terminology.
ALIASES = {
    "studio-media-playback": ("playback", "network"),
    "studio-android-tv": ("android", "ui"),
    "studio-android-device-qa": ("android", "testing"),
    "studio-network-resilience": ("network",),
    "studio-concurrency-lifecycle": ("concurrency",),
    "studio-log-diagnostics": ("diagnosis",),
    "studio-regression-isolation": ("diagnosis", "testing"),
    "studio-feature-discovery": ("feature", "research"),
    "studio-problem-research": ("research", "diagnosis"),
    "studio-controlled-experiment": ("research", "performance"),
    "studio-local-llm-operations": ("llm",),
    "studio-agent-eval": ("llm", "testing"),
    "studio-context-budget": ("llm",),
    "studio-ui-design-contract": ("ui",),
    "studio-api-contract": ("architecture", "network"),
    "studio-dependency-audit": ("build", "security"),
}
STOP = frozenset(("studio", "agent", "skill", "using", "with", "from", "task", "work",
                  "code", "project", "для", "при", "как", "или", "это", "задача", "проект", "код"))


def words(text):
    return set(re.findall(r"[a-zа-яё0-9]+", text.casefold()))


def topics(tokens):
    return {topic for topic, stems in TOPICS.items()
            if any(token.startswith(stem) for token in tokens for stem in stems)}


def recommend(profile, card, library, *, limit=4):
    if type(limit) is not int or not 0 <= limit <= 20:
        raise ValueError("Optional Skill limit must be between 0 and 20")
    card = handoff.validate(card, [profile])
    if not isinstance(library, list):
        raise ValueError("Skill library metadata unavailable")
    assigned = list(dict.fromkeys(sm.skill_name(n) for n in profile["skills"]))
    installed = {r["name"]: r for r in library if isinstance(r, dict) and
                 isinstance(r.get("name"), str) and not r.get("error")}
    selected = set(card["skills"])
    pinned = PINNED.intersection(assigned)
    # Task content stays in process; only goal, acceptance and evidence labels influence ranking.
    query = words(" ".join([card["goal"], *card["acceptance"], *card["evidence"]]))
    task_topics = topics(query)
    candidates = []
    for name in assigned:
        metadata = installed.get(name)
        description = str(metadata.get("description") or "")[:2000] if metadata else ""
        name_words = words(name)
        desc_words = words(description)
        matched = sorted(task_topics & (topics(name_words | desc_words) | set(ALIASES.get(name, ()))))
        exact = sorted((query & name_words) - STOP)
        desc_exact = sorted((query & desc_words) - STOP)
        score = 5 * len(matched) + 3 * len(exact) + min(3, len(desc_exact))
        candidates.append({"name": name, "available": metadata is not None,
                           "pinned": name in pinned, "manual": name in selected,
                           "score": score, "topics": matched, "terms": exact,
                           "description": description})
    candidates.sort(key=lambda r: (not r["pinned"], not r["manual"], -r["score"], r["name"]))
    chosen = selected | pinned
    optional = [r for r in candidates if r["available"] and r["name"] not in chosen and r["score"] > 0]
    chosen.update(r["name"] for r in optional[:limit])
    missing = sorted(n for n in chosen if n not in installed)
    return {"selected": [n for n in assigned if n in chosen], "missing": missing,
            "topics": sorted(task_topics), "candidates": candidates, "optional_limit": limit,
            "method": "local_metadata_heuristic", "token_count": None}


def apply_selection(profile, card, result, chosen):
    # Recheck current role/card scope. Never silently remove explicit or pinned selections.
    card = handoff.validate(card, [profile])
    rows = {r["name"]: r for r in result["candidates"]}
    chosen = set(chosen)
    required = set(card["skills"]) | (PINNED & set(profile["skills"]))
    if not required <= chosen or not chosen <= set(profile["skills"]):
        raise ValueError("Selection removes a required Skill or includes an unassigned Skill")
    if any(n not in rows or not rows[n]["available"] for n in chosen):
        raise ValueError("Selected Skill is missing from the library; refresh or install it first")
    card["skills"] = [n for n in profile["skills"] if n in chosen]
    return handoff.validate(card, [profile])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--team", required=True)
    parser.add_argument("--draft", required=True, type=Path)
    parser.add_argument("--limit", type=int, default=4)
    args = parser.parse_args()
    snapshot = sm.team_snapshot()
    team = next((t for t in snapshot["teams"] if t["name"] == args.team), None)
    if team is None:
        parser.error("Unknown team")
    profiles = tb.profiles_for_team(snapshot, team)
    card = handoff.read(args.draft, profiles)
    profile = next(p for p in profiles if p["key"] == card["recipient"])
    result = recommend(profile, card, sm.library()["library"], limit=args.limit)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["missing"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

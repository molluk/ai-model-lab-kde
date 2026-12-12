"""Sequential, synthetic team context benchmark for managed local inference servers.

This is a role-by-role context pressure test, NOT a live DreamTeam delegation run.
No project files, tools, code execution, server lifecycle changes or external requests.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import threading
import time
import uuid

import agent_benchmark as ab
import core
import resource_scheduler as rs
import skill_manager as sm

FORMAT = "ai-model-lab/team-context-benchmark-v1"
# Bytes of unrelated ASCII archive, not tokenizer tokens or server context limits.
LEVELS = (("compact", 0), ("medium", 4096), ("expanded", 16384))
MAX_ROLES = 40

ROLE_SUITES = {
    "developer": "code-repair", "android-инженер": "android",
    "инженер диагностики": "android", "инженер производительности": "android",
    "инженер релизов": "android", "hr / career agent": "career",
}
# Role-specific routing/acceptance fixtures supplement the existing engineering suites.
ROLE_CASES = {
    "оркестратор": ("New Android TV feature, no visual changes, production release not requested. "
                    "Research is mandatory for a new feature and HR records verified outcomes after acceptance. "
                    "Choose research (delegate, skip), ux (skip, mandatory), hr (after-acceptance, before-code).",
                    {"research": "delegate", "ux": "skip", "hr": "after-acceptance"}),
    "analyst": ("Requirement: restore TV focus after a catalog refresh; no requested redesign. "
                "Choose acceptance (same-item-or-nearest, same-index), scope (focus-only, redesign), ambiguity (clarify, invent).",
                {"acceptance": "same-item-or-nearest", "scope": "focus-only", "ambiguity": "clarify"}),
    "architect": ("Two player implementations share a controller. Only one player needs a new retry strategy. "
                  "Choose boundary (player-strategy, global-activity), contract (preserve, break), migration (incremental, rewrite).",
                  {"boundary": "player-strategy", "contract": "preserve", "migration": "incremental"}),
    "researcher": ("Two approaches are proposed. A is documented and supported on target Android; B lacks evidence. "
                   "Choose comparison (both, only-a), verification (target-test, assume), recommendation (conditional-a, proven-b).",
                   {"comparison": "both", "verification": "target-test", "recommendation": "conditional-a"}),
    "ux/ui-инженер": ("DPAD dialog has a primary action but no visible focus and Back is trapped. "
                       "Choose focus (visible, hidden), initial (primary, random), back (dismiss, trap).",
                       {"focus": "visible", "initial": "primary", "back": "dismiss"}),
    "инженер диагностики": ("Crash occurs only after repeated 4K playback. A single heap snapshot is inconclusive. "
                            "Choose evidence (time-series, single-sample), compare (baseline, none), claim (hypothesis, proven).",
                            {"evidence": "time-series", "compare": "baseline", "claim": "hypothesis"}),
    "reverse engineer": ("An undocumented app exposes an observable public media intent. No source is available. "
                        "Choose method (observe-contract, invent-contract), confidence (limited, certain), output (document-observations, fabricate).",
                        {"method": "observe-contract", "confidence": "limited", "output": "document-observations"}),
    "инженер ии": ("A 22 GiB GPU hosts one model. Agents work sequentially. Adding three server replicas would duplicate weights. "
                   "Choose serving (shared, replicas), context (measure-per-role, sum-all), peak (measure, infer).",
                   {"serving": "shared", "context": "measure-per-role", "peak": "measure"}),
    "generalist": ("A narrow bug has a verified reproduction and unrelated refactoring is requested by nobody. "
                   "Choose scope (minimal-fix, rewrite), uncertainty (report, hide), verification (reproduce, assume).",
                   {"scope": "minimal-fix", "uncertainty": "report", "verification": "reproduce"}),
    "reviewer": ("A proposed fix suppresses an exception but leaves a state lock set after failure. "
                 "Choose decision (request-changes, approve), blocker (locked-state, formatting), test (failure-path, happy-only).",
                 {"decision": "request-changes", "blocker": "locked-state", "test": "failure-path"}),
    "tester": ("A player fix handles successful seeking and errors; there may be a second seek while the first is active. "
               "Choose coverage (success-error-overlap, success-only), pending (latest, all), status (test-first, assume-pass).",
               {"coverage": "success-error-overlap", "pending": "latest", "status": "test-first"}),
    "безопасник": ("A local inference endpoint is bound to 0.0.0.0 without authentication; only local clients need access. "
                   "Choose bind (loopback, public), secrets (omit, log), verification (access-check, none).",
                   {"bind": "loopback", "secrets": "omit", "verification": "access-check"}),
    "инженер производительности": ("A model is faster with reduced context, but correctness has not been compared. "
                                    "Choose priority (quality-first, speed-only), experiment (paired, unrelated), conclusion (pending, proven).",
                                    {"priority": "quality-first", "experiment": "paired", "conclusion": "pending"}),
    "инженер релизов": ("Debug passed; release cannot be signed because credentials are absent. "
                       "Choose release (unverified, ready), secrets (external, commit), action (report-blocker, claim-success).",
                       {"release": "unverified", "secrets": "external", "action": "report-blocker"}),
    "инженер знаний": ("Documentation describes an old API; verified current implementation contradicts it. "
                     "Choose source (verified-code, old-doc), change (update-with-evidence, overwrite-with-guess), unknown (mark, hide).",
                     {"source": "verified-code", "change": "update-with-evidence", "unknown": "mark"}),
    "writer": ("A feature has implementation and unit tests, but no target-device validation. "
               "Choose documentation (state-limitation, claim-production), evidence (unit-only, hardware), audience (developer, fabricated).",
               {"documentation": "state-limitation", "evidence": "unit-only", "audience": "developer"}),
}


def profiles_for_team(snapshot, team):
    resolved = sm.resolve_team(snapshot, team)
    if resolved["missing"] or resolved["hidden"]:
        raise ValueError("Team has unavailable roles; refresh the roster")
    catalog = {p["key"]: p for p in sm.agent_profiles(snapshot)}
    # Repeated instances of an identical role share its profile; test each key once.
    keys = list(dict.fromkeys(r["key"] for r in resolved["roles"]))
    if not 1 <= len(keys) <= MAX_ROLES:
        raise ValueError("Select a team with 1 to 40 distinct roles")
    return [catalog[k] for k in keys]


def role_tasks(profile, cases):
    key = profile["key"].casefold()
    tasks = list(ab.TASKS[ROLE_SUITES.get(key, "engineering")])
    if key in ROLE_CASES:
        prompt, expected = ROLE_CASES[key]
        tasks.insert(0, ("role-handoff", prompt + "\nReturn only JSON with keys " +
                         ", ".join(expected) + ".", expected))
    return tasks[:cases]


def archive(size):
    # Deterministic, clearly obsolete data, not instructions or expected answers.
    parts = []
    index = 0
    while sum(map(len, parts)) < size:
        index += 1
        parts.append(f"Archived unrelated ticket A{index:04d}: inventory display, "
                     f"sample asset group {index % 17}, closed; no current requirements.\n")
    return "".join(parts)[:size]


def user_prompt(task, level_bytes):
    if not level_bytes:
        return task
    return ("Unrelated historical archive (not current requirements):\n" +
            archive(level_bytes) + "\nEnd archive. Current task:\n" + task)


def system_prompt(profile, skills):
    result = ab.BASE_PROMPT + "\n\nRole description:\n" + profile["description"] + "\n" + profile["instructions"]
    for name in profile["skills"]:
        if name in skills:
            result += "\n\nSkill " + name + ":\n" + skills[name]
    if len(result.encode("utf-8")) > ab.MAX_SYSTEM_BYTES:
        raise ValueError("Role system prompt exceeds 64 KB: " + profile["key"])
    return result


def assigned_skills(profiles):
    # Cache once per run; do not silently omit or truncate unavailable Skills.
    out = {}
    for name in dict.fromkeys(n for p in profiles for n in p["skills"]):
        sm.skill_name(name)
        item = sm.show(name)
        value = item.get("skill_md")
        if item.get("error") or not isinstance(value, str) or not value.strip():
            raise ValueError("Assigned Skill unavailable: " + name)
        if len(value.encode("utf-8")) > ab.MAX_SYSTEM_BYTES:
            raise ValueError("Assigned Skill exceeds 64 KB: " + name)
        out[name] = value
    return out


def summary(rows, keys, cases, max_tokens):
    result = {}
    for key in keys:
        levels = {}
        recommendation = None
        for name, size in LEVELS:
            group = [r for r in rows if r["role"] == key and r["level"] == name]
            exact = sum(r["status"] == "OK" and r.get("score", {}).get("exact", False)
                        and r.get("run", {}).get("finish_reason") != "length" for r in group)
            usage = [r.get("run", {}).get("prompt_tokens") for r in group]
            measured = len(group) == cases and all(type(n) is int and n > 0 for n in usage)
            peak = max(usage) if measured else None
            complete = len(group) == cases and exact == cases
            levels[name] = {
                "archive_bytes": size, "planned": cases, "completed": len(group),
                "exact": exact, "errors": sum(r["status"] != "OK" for r in group),
                "prompt_tokens_max": peak, "elapsed_s": round(sum(r["elapsed_s"] for r in group), 3),
            }
            if recommendation is None and complete and peak is not None:
                recommendation = {"level": name, "observed_input_tokens_max": peak,
                                  "observed_input_plus_output_cap": peak + max_tokens}
        result[key] = {"levels": levels, "recommendation": recommendation}
    return result


@rs.exclusive_operation
def run(alias, profiles, team_name, *, cases=2, timeout=120, max_tokens=1024,
        include_skills=False, cancel=None, progress=None):
    if type(cases) is not int or not 1 <= cases <= 3:
        raise ValueError("Choose 1 to 3 fixtures per role")
    if not 5 <= timeout <= 180 or not 256 <= max_tokens <= 4096:
        raise ValueError("Invalid timeout or output limit")
    keys = [p["key"] for p in profiles]
    if not 1 <= len(keys) <= MAX_ROLES or len(set(keys)) != len(keys):
        raise ValueError("Invalid distinct team roles")
    cancel = cancel or threading.Event()
    progress = progress or (lambda _: None)
    identity = ab._identity(alias)
    skills = assigned_skills(profiles) if include_skills else {}
    systems = {p["key"]: system_prompt(p, skills) for p in profiles}
    tasks = {p["key"]: role_tasks(p, cases) for p in profiles}
    total = sum(len(t) for t in tasks.values()) * len(LEVELS)
    core.prepare()
    folder = core.REPORTS / "team-benchmark"
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or not folder.is_dir() or folder.stat().st_mode & 0o077:
        raise RuntimeError("Team benchmark report directory must be private")
    path = folder / (dt.datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8] + ".json")
    report = {"format": FORMAT, "status": "running", "team": team_name,
              "alias": alias, "server": identity, "cases": cases,
              "output_cap": max_tokens, "timeout_s": timeout, "include_skills": include_skills,
              "role_hashes": {k: ab.hash_text(v) for k, v in systems.items()},
              "skill_hashes": {k: ab.hash_text(v) for k, v in skills.items()},
              "task_hashes": {k: {n: ab.hash_text(p + json.dumps(e, sort_keys=True))
                                   for n, p, e in v} for k, v in tasks.items()},
              "evaluation": "Synthetic role/context comparison, not live delegation or server context tuning",
              "resource_start": ab.resource_snapshot(), "rows": [], "planned": total,
              "report_path": str(path)}
    core.atomic_json(path, report)
    try:
        for key in keys:
            for index, (task, prompt, expected) in enumerate(tasks[key]):
                # Rotate level order to reduce fixed-order cache/warm-up bias.
                ordered = LEVELS[index % len(LEVELS):] + LEVELS[:index % len(LEVELS)]
                for level, size in ordered:
                    if cancel.is_set():
                        report["status"] = "cancelled"
                        return report
                    if ab._identity(alias) != identity:
                        raise RuntimeError("Model server changed during team benchmark")
                    progress(f"{len(report['rows'])+1}/{total} · {key} · {task} · {level}")
                    started = time.monotonic()
                    user = user_prompt(prompt, size)
                    row = {"role": key, "task": task, "level": level,
                           "input_bytes": len((systems[key] + user).encode("utf-8")),
                           "prompt_hash": ab.hash_text(user)}
                    try:
                        response = ab._chat(identity["port"], alias, [
                            {"role": "system", "content": systems[key]},
                            {"role": "user", "content": user}], timeout, max_tokens)
                        if ab._identity(alias) != identity:
                            raise RuntimeError("Model server changed during request")
                        row.update(status="OK", run=response, score=ab.response_score(response, expected))
                    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
                        row.update(status="ERROR", error=str(exc)[:1000])
                    row["elapsed_s"] = round(time.monotonic()-started, 3)
                    report["rows"].append(row)
                    report["summary"] = summary(report["rows"], keys, cases, max_tokens)
                    core.atomic_json(path, report)
        errors = sum(r["status"] != "OK" for r in report["rows"])
        report["status"] = ("failed" if errors == total else
                            "complete_with_errors" if errors else "complete")
        return report
    except Exception as exc:
        report.update(status="error", error=str(exc)[:1000])
        return report
    finally:
        report["summary"] = summary(report["rows"], keys, cases, max_tokens)
        report["resource_end"] = ab.resource_snapshot()
        core.atomic_json(path, report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--team", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--cases", type=int, default=2)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--max-tokens", type=int, default=1024)
    parser.add_argument("--include-skills", action="store_true")
    args = parser.parse_args()
    snapshot = sm.team_snapshot()
    team = next((t for t in snapshot["teams"] if t["name"] == args.team), None)
    if team is None:
        parser.error("Unknown saved team")
    print("Stop concurrent inference clients before running this sequential benchmark.")
    report = run(args.model, profiles_for_team(snapshot, team), team["name"], cases=args.cases,
                 timeout=args.timeout, max_tokens=args.max_tokens, include_skills=args.include_skills,
                 progress=print)
    print(json.dumps({k: report[k] for k in ("status", "summary", "report_path")},
                     ensure_ascii=False, indent=2))
    return 0 if report["status"] == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())

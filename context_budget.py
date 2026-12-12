"""Local, advisory per-role context budgets. No DreamTeam settings mutation.

A budget is a target for the entire request (input + reserved output), not
a server KV allocation. Synthetic evidence is a lower bound, not proof.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import tempfile
from pathlib import Path

import agent_benchmark as ab
import core
import skill_manager as sm
import team_benchmark as tb

FORMAT = "ai-model-lab/context-budget-v1"
SHARED_WINDOW_TARGET = 32768
MIN_TOTAL = 2048
MAX_TOTAL = 262144
DEFAULTS = {
    "оркестратор": (24576, 2048, "goal, decisions, task graph, acceptance and blockers"),
    "architect": (32768, 4096, "contracts, boundaries, call graph, alternatives and rollback"),
    "developer": (32768, 4096, "requirements, affected symbols, relevant source and tests"),
    "android-инженер": (24576, 4096, "Android APIs, lifecycle, device constraints and relevant code"),
    "researcher": (16384, 2048, "question, target versions, source evidence and alternatives"),
    "reviewer": (16384, 2048, "actual diff, requirements, call sites and independent findings"),
    "инженер диагностики": (16384, 2048, "reproduction, relevant logs, timeline and hypotheses"),
    "reverse engineer": (16384, 2048, "observed contracts, evidence, uncertainty and permitted scope"),
    "инженер производительности": (16384, 2048, "baseline, measurements, workload and experiment"),
    "инженер ии": (16384, 2048, "model, backend, token measurements, hardware and parameters"),
    "безопасник": (12288, 2048, "threat model, changed interfaces, trust boundaries and findings"),
    "tester": (12288, 2048, "acceptance criteria, regression matrix, exact test results"),
    "analyst": (8192, 1024, "business goal, constraints, acceptance and open questions"),
    "ux/ui-инженер": (8192, 1024, "user flows, layout, DPAD focus, accessibility and constraints"),
    "generalist": (8192, 1024, "bounded task, relevant facts and verification"),
    "инженер знаний": (8192, 1024, "verified decisions, sources, changed symbols and gaps"),
    "инженер релизов": (8192, 1024, "release scope, artifacts, test evidence and rollback"),
    "writer": (8192, 1024, "audience, verified features, limitations and examples"),
    "hr / career agent": (4096, 1024, "accepted outcomes, verified contribution and approved evidence only"),
}
FALLBACK = (8192, 1024, "assigned task, relevant evidence, constraints and acceptance")


def _positive(n):
    return n if type(n) is int and n > 0 else None


def _valid_budget(total, output):
    if (type(total) is not int or type(output) is not int or
            not MIN_TOTAL <= total <= MAX_TOTAL or not 256 <= output <= 32768 or
            total - output < 1024):
        raise ValueError("Invalid total/output context budget")
    return total, output


def profile_hash(profile):
    # No role instructions or Skill text persisted in the budget file.
    return ab.hash_text(json.dumps({k: profile.get(k) for k in
        ("key", "description", "instructions", "skills", "model")},
        sort_keys=True, ensure_ascii=False))


def server_info(alias):
    import multi
    state = multi.inspect(alias)
    identity = ab._identity(alias)
    configured = _positive(identity.get("context"))
    kind, backend = state.get("backend_kind"), identity.get("backend")
    info = {"alias": alias, "backend": backend, "configured_context": configured,
            "slot_context": None, "slots": None, "capacity_status": "unverified"}
    if kind == "llama" or (kind is None and backend == "upstream"):
        try:
            props = sm._llama_slot_properties(identity["port"])
            info.update(props)
            if _positive(info.get("slot_context")):
                info["capacity_status"] = "measured_slot"
        except (OSError, ValueError, RuntimeError):
            info["capacity_status"] = "probe_failed"
    elif configured:
        info["capacity_status"] = "configured_only"
    if ab._identity(alias) != identity:
        raise RuntimeError("Model server changed while checking context")
    return info


def _key(team, alias, backend):
    if not isinstance(team, str) or not team.strip() or len(team) > 200:
        raise ValueError("Invalid team name")
    if not isinstance(alias, str) or not alias.strip() or len(alias) > 200:
        raise ValueError("Invalid model alias")
    if backend is not None and (not isinstance(backend, str) or len(backend) > 200):
        raise ValueError("Invalid backend")
    return hashlib.sha256(json.dumps([team, alias, backend], ensure_ascii=False).encode()).hexdigest()


def _path(team, alias, backend):
    return sm._private_dir("context-budgets") / (_key(team, alias, backend) + ".json")


def load(team, alias, backend):
    path = _path(team, alias, backend)
    if not path.exists() and not path.is_symlink():
        return {}
    data = sm._read_private_json(path, 256 * 1024)
    if (not isinstance(data, dict) or data.get("format") != FORMAT or
            (data.get("team"), data.get("alias"), data.get("backend")) != (team, alias, backend) or
            not isinstance(data.get("roles"), dict)):
        raise ValueError("Invalid saved budget profile")
    return data["roles"]


def save(plan, expected):
    team, alias, backend = plan["team"], plan["server"]["alias"], plan["server"]["backend"]
    path = _path(team, alias, backend)
    if load(team, alias, backend) != expected:
        raise RuntimeError("Context budgets changed; reload before saving")
    roles = {}
    for row in plan["roles"]:
        total, output = _valid_budget(row["total"], row["output"])
        roles[row["key"]] = {"total": total, "output": output, "profile_hash": row["profile_hash"]}
    data = {"format": FORMAT, "team": team, "alias": alias, "backend": backend, "roles": roles}
    # Unique private temporary file and atomic replacement; no symlink traversal.
    fd, name = tempfile.mkstemp(prefix=".budget-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
    return path


def read_report(path):
    return sm._read_private_json(Path(path), 32 * 1024 * 1024)


def report_evidence(report, server, team, profiles):
    if (not isinstance(report, dict) or report.get("format") != tb.FORMAT or
            report.get("team") != team or report.get("alias") != server["alias"] or
            not isinstance(report.get("server"), dict) or
            report["server"].get("backend") != server["backend"]):
        raise ValueError("Benchmark belongs to a different team, model or backend")
    if report.get("status") != "complete":
        raise ValueError("Select a completed Team Benchmark report")
    cases, output = report.get("cases"), report.get("output_cap")
    rows, hashes, task_hashes = report.get("rows"), report.get("role_hashes"), report.get("task_hashes")
    if (type(cases) is not int or not 1 <= cases <= 3 or
            type(output) is not int or not 256 <= output <= 4096 or
            not isinstance(rows, list) or len(rows) > 360 or not isinstance(hashes, dict) or
            not isinstance(task_hashes, dict)):
        raise ValueError("Invalid benchmark evidence")
    evidence = {}
    # Recompute evidence from actual rows; never trust imported recommendation fields.
    for p in profiles:
        key = p["key"]
        # Skill-enabled reports require loading current Skill text before hash comparison.
        # Keep them out of automatic lower-bound calculations until verified explicitly.
        if report.get("include_skills") is not False:
            evidence[key] = {"status": "skill_hash_unverified"}
            continue
        if hashes.get(key) != ab.hash_text(tb.system_prompt(p, {})):
            evidence[key] = {"status": "role_changed"}
            continue
        tasks = {name: (prompt, expected) for name, prompt, expected in tb.role_tasks(p, cases)}
        expected = set(tasks)
        current_hashes = {name: ab.hash_text(prompt + json.dumps(wanted, sort_keys=True))
                          for name, (prompt, wanted) in tasks.items()}
        if len(expected) != cases or task_hashes.get(key) != current_hashes:
            evidence[key] = {"status": "benchmark_tasks_changed"}
            continue
        for level, _ in tb.LEVELS:
            group = [r for r in rows if isinstance(r, dict) and
                     r.get("role") == key and r.get("level") == level]
            if len(group) != cases or {r.get("task") for r in group} != expected:
                continue
            usage = []
            for r in group:
                result = r.get("run")
                if (r.get("status") != "OK" or not isinstance(result, dict) or
                        not isinstance(result.get("answer"), str) or
                        not ab.response_score(result, tasks[r["task"]][1])["exact"] or
                        r.get("prompt_hash") != ab.hash_text(tb.user_prompt(tasks[r["task"]][0], dict(tb.LEVELS)[level])) or
                        not _positive(result.get("prompt_tokens"))):
                    break
                usage.append(result["prompt_tokens"])
            if len(usage) == cases:
                evidence[key] = {"status": "synthetic", "level": level,
                                 "input_max": max(usage), "output_cap": output,
                                 "context_matches": _positive(report["server"].get("context")) ==
                                                    _positive(server.get("configured_context")) and
                                                    _positive(server.get("configured_context")) is not None}
                break
    return evidence


def build_plan(team, profiles, server, saved=None, evidence=None, edits=None):
    saved, evidence, edits = saved or {}, evidence or {}, edits or {}
    roles = []
    for p in profiles:
        key = p["key"]
        total, output, focus = DEFAULTS.get(key.casefold(), FALLBACK)
        digest = profile_hash(p)
        source = "experimental_default"
        warnings = []
        previous = saved.get(key)
        if previous is not None:
            if previous.get("profile_hash") == digest:
                total, output = _valid_budget(previous.get("total"), previous.get("output"))
                source = "saved"
            else:
                warnings.append("saved_role_changed")
        if key in edits:
            edited = _valid_budget(*edits[key])
            if edited != (total, output):
                total, output = edited
                source = "manual"
        ev = evidence.get(key, {})
        # Only use measured synthetic tokens as an advisory floor; never shrink defaults.
        floor = None
        if ev.get("status") == "synthetic":
            floor = ev["input_max"] + max(output, ev["output_cap"])
            if not ev["context_matches"]:
                warnings.append("benchmark_context_changed_or_unknown")
            if total < floor:
                warnings.append("below_synthetic_observation")
        elif ev:
            warnings.append(ev["status"])
        cap = _positive(server.get("slot_context"))
        if cap:
            if total > cap:
                warnings.append("exceeds_measured_slot")
        else:
            warnings.append("slot_capacity_unverified")
            configured = _positive(server.get("configured_context"))
            if configured and total > configured:
                warnings.append("exceeds_configured_context")
        if p.get("model") and p["model"] != server["alias"]:
            warnings.append("role_model_binding_not_verified")
        roles.append({"key": key, "name": p.get("display_name", key),
                      "total": total, "output": output, "input": total - output,
                      "source": source, "profile_hash": digest, "focus": focus,
                      "evidence": ev, "synthetic_floor": floor, "warnings": warnings})
    if not roles:
        raise ValueError("No roles")
    return {"team": team, "server": dict(server), "roles": roles,
            "max_target": max(r["total"] for r in roles),
            "mode": "advisory_sequential", "parallel_calls": 1,
            "shared_window_target": SHARED_WINDOW_TARGET,
            "shared_window_verified": bool(_positive(server.get("slot_context")) and
                                          server["slot_context"] >= SHARED_WINDOW_TARGET)}


def policy_text(plan):
    lines = [
        "Context budgets (advisory targets, tokens per full request; not runtime enforcement).",
        "One LLM call at a time. Do not create separate model replicas for roles.",
        "Every role can use the full available model window if needed; shared target 32768 tokens "
        "if supported by the active server. The role-specific targets below are soft, not hard caps.",
        "Keep mandatory task requirements, evidence, contracts and acceptance criteria. "
        "Pass a task-local handoff with relevant file/symbol references, verified facts, decisions, "
        "open questions and checks; do not copy entire conversation histories.",
        "Read more source or split work if required evidence does not fit. Never silently discard "
        "mandatory evidence or reduce quality. Report unknown token counts rather than inventing them.",
        "Select only relevant assigned Skills; retain mandatory instructions. "
        "Do not run an unrelated role merely because it is present.",
        "Role | total target | output reserve | task-local context:",
    ]
    for r in plan["roles"]:
        lines.append(f"{r['key']} | {r['total']} | {r['output']} | {r['focus']}")
    if any(r["warnings"] for r in plan["roles"]):
        lines.append("Some budgets or model bindings are unverified; inspect warnings and do not treat targets as hard limits.")
    return "\n".join(lines)


def launch_command(snapshot, team, plan):
    command = shlex.split(sm.career_team_launch_command(snapshot, team))
    command[-1] += "\n\n" + policy_text(plan)
    return shlex.join(command)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--team", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--policy", action="store_true")
    args = parser.parse_args()
    snapshot = sm.team_snapshot()
    team = next((t for t in snapshot["teams"] if t["name"] == args.team), None)
    if team is None:
        parser.error("Unknown saved team")
    profiles = tb.profiles_for_team(snapshot, team)
    server = server_info(args.model)
    stored = load(team["name"], args.model, server["backend"])
    evidence = report_evidence(read_report(args.report), server, team["name"], profiles) if args.report else {}
    plan = build_plan(team["name"], profiles, server, stored, evidence)
    print(policy_text(plan) if args.policy else json.dumps(plan, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

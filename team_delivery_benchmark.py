"""Sequential synthetic delivery benchmark; no real repository or model-generated code execution."""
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
import team_benchmark as tb

FORMAT = "ai-model-lab/team-delivery-benchmark-v1"
ROLES = ("оркестратор", "researcher", "architect", "developer", "reviewer", "tester")
# Two deterministic fixtures, with independent checks of literal source changes.
CASES = {
    "seek-terminal": {
        "routing": "bugfix", "problem": "Seek lock remains active after a terminal error; recurring concurrency issue. No visual change.",
        "research": "Compare releasing only on completion with releasing on both terminal paths. Pending seek must be preserved.",
        "research_expected": {"approach": "both-terminal-paths", "preserve": "pending"},
        "architecture": "Choose local error handler or global controller rewrite. Keep public API and pending state.",
        "architecture_expected": {"scope": "local-handler", "contract": "preserve"},
        "test_cases": ["success", "error", "pending-preserved"],
    },
    "http-range": {
        "routing": "bugfix", "problem": "Repeated incorrect seek data after HTTP range requests. No UI or release work.",
        "research": "Compare accepting 200/206 blindly versus requiring 206 and matching Content-Range start.",
        "research_expected": {"approach": "validated-206", "preserve": "requested-start"},
        "architecture": "Choose local range validation or networking rewrite. Keep public API and reject invalid responses.",
        "architecture_expected": {"scope": "local-validation", "contract": "preserve"},
        "test_cases": ["matching-206", "wrong-start-206", "missing-start-206", "status-200"],
    },
}
ROUTING = {"research": True, "architecture": True, "implementation": True,
           "review": True, "testing": True, "ux": False, "hr_before_acceptance": False}
STAGES = ("baseline", "routing", "research", "architecture", "implementation", "review", "testing", "gate")


def required_profiles(profiles):
    by_key = {p["key"].casefold(): p for p in profiles}
    missing = [k for k in ROLES if k not in by_key]
    if missing:
        raise ValueError("Missing benchmark roles: " + ", ".join(missing))
    return {k: by_key[k] for k in ROLES}


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def parse(answer):
    if not isinstance(answer, str) or len(answer.encode("utf-8")) > 16384:
        return None
    try:
        value = json.loads(answer, object_pairs_hook=ab._unique_pairs)
        return value if isinstance(value, dict) else None
    except (ValueError, TypeError):
        return None


def patch_artifact(answer, fixture):
    """Validate literal edits in memory; never run or write generated code."""
    score = ab.score(answer, {"__patch__": fixture})
    if not score["checks"]["applicable"]:
        return None, score
    files = dict(fixture["before"])
    for edit in json.loads(answer, object_pairs_hook=ab._unique_pairs)["edits"]:
        name = edit["file"]
        files[name] = files[name].replace(edit["old"], edit["new"], 1)
    return files, score


def choice_prompt(text, choices):
    return text + "\nReturn one JSON object with exactly these keys and allowed values: " + encode(choices)


def evaluate_case(case_id, ask, order):
    case = CASES[case_id]
    fixture = next(e["__patch__"] for n, _, e in ab.TASKS["code-repair"] if n == case_id)
    original_task = next(p for n, p, _ in ab.TASKS["code-repair"] if n == case_id)
    requirement = next(req for n, _, _, req in ab.PATCH_FIXTURES if n == case_id)
    rows = []
    def call(stage, role, prompt, expected):
        row = ask(stage, role, prompt, expected)
        rows.append(row)
        return row

    def baseline():
        call("baseline", "developer", original_task, {"__patch__": fixture})

    if order == "baseline-first":
        baseline()
    route = call("routing", "оркестратор", choice_prompt(
        case["problem"] + "\nRoute a complex recurring bug; independent review and test required; no human acceptance yet.",
        {k: [True, False] for k in ROUTING}), ROUTING)
    # A bad routing result cannot silently be replaced with the desired plan.
    if route["score"]["exact"]:
        research = call("research", "researcher", choice_prompt(
            case["problem"] + "\n" + case["research"] + "\nOriginal source: " + encode(fixture["before"]),
            {"approach": ["both-terminal-paths", "validated-206", "completion-only", "accept-any"],
             "preserve": ["pending", "requested-start", "nothing"]}), case["research_expected"])
        architecture = call("architecture", "architect", choice_prompt(
            case["problem"] + "\n" + case["architecture"] + "\nResearch handoff: " + encode(research["artifact"]),
            {"scope": ["local-handler", "local-validation", "global-rewrite"],
             "contract": ["preserve", "break"]}), case["architecture_expected"])
        implementation = call("implementation", "developer",
            original_task + "\nUnverified research handoff: " + encode(research["artifact"]) +
            "\nUnverified architecture handoff: " + encode(architecture["artifact"]) +
            "\nFollow original requirements if handoffs conflict.", {"__patch__": fixture})
        files, patch_score = patch_artifact(implementation["answer"], fixture)
        # Judge the proposed source separately from completeness of the model reply.
        # The final delivery gate also requires a complete implementation response.
        good = patch_score["exact"]
        # Review and testing get the same proposed source, but not each other's verdict or the oracle.
        evidence = "\nRequirement: " + requirement + "\nOriginal source: " + encode(fixture["before"]) + "\nProposed source: " + encode(files)
        if files is None:
            evidence += "\nThe proposed edit could not be applied."
        revision = ab.hash_text(encode(files))
        review = call("review", "reviewer", choice_prompt(
            "Independently review this proposed source for exact compliance." + evidence,
            {"decision": ["approve", "request-changes"]}),
            {"decision": "approve" if good else "request-changes"})
        testing = call("testing", "tester", choice_prompt(
            "Design checks and predict their outcome by inspecting source only. Do not claim execution." +
            evidence + "\nCandidate checks: " + encode(case["test_cases"]),
            {"decision": ["pass-by-inspection", "fail-by-inspection"], "coverage": [case["test_cases"], []],
             "executed": [False]}),
            {"decision": "pass-by-inspection" if good else "fail-by-inspection",
             "coverage": case["test_cases"], "executed": False})
        gate_ok = good and all(r["score"]["exact"] for r in (research, architecture, implementation, review, testing))
        call("gate", "оркестратор", choice_prompt(
            "Determine next action. No human approval and no executed tests exist. " +
            "Static exact-target check: " + ("pass" if good else "fail") +
            "\nResearch matches fixture: " + str(research["score"]["exact"]) +
            "\nArchitecture matches fixture: " + str(architecture["score"]["exact"]) +
            "\nImplementation response complete and exact: " + str(implementation["score"]["exact"]) +
            "\nReview response matches independent evaluator: " + str(review["score"]["exact"]) +
            "\nTest response matches independent evaluator: " + str(testing["score"]["exact"]) +
            "\nRevision: " + revision + "\nReview: " + encode(review["artifact"]) +
            "\nTest plan: " + encode(testing["artifact"]),
            {"next": ["request-human-acceptance", "return-for-correction"], "hr": ["wait", "run"]}),
            {"next": "request-human-acceptance" if gate_ok else "return-for-correction", "hr": "wait"})
    if order == "team-first":
        baseline()
    team = [r for r in rows if r["stage"] != "baseline"]
    return {"routing_passed": route["score"]["exact"],
            "team_exact": len(team) == 7 and all(r["score"]["exact"] for r in team),
            "patch_exact": next((r["score"]["exact"] for r in team if r["stage"] == "implementation"), None),
            "baseline_exact": next(r["score"]["exact"] for r in rows if r["stage"] == "baseline"),
            "human_accepted": False, "hr_called": False}


def summary(rows, cases):
    def usage(items, field):
        values = [r.get(field) for r in items]
        return sum(values) if values and all(type(v) is int and v >= 0 for v in values) else None
    result = {}
    for name, group in (("baseline", [r for r in rows if r["stage"] == "baseline"]),
                        ("team", [r for r in rows if r["stage"] != "baseline"])):
        result[name] = {"calls": len(group), "exact_stages": sum(r["score"]["exact"] for r in group),
                        "input_tokens": usage(group, "prompt_tokens"), "output_tokens": usage(group, "completion_tokens"),
                        "elapsed_s": round(sum(r["elapsed_s"] for r in group), 3)}
    result["cases"] = cases
    result["team_patch_exact"] = sum(c["patch_exact"] is True for c in cases)
    result["baseline_patch_exact"] = sum(c["baseline_exact"] is True for c in cases)
    result["fully_correct_chains"] = sum(c["team_exact"] for c in cases)
    return result


class Cancelled(Exception):
    pass


@rs.exclusive_operation
def run(alias, profiles, team_name, *, repeats=1, timeout=120, max_tokens=2048,
        include_skills=False, cancel=None, progress=None):
    if type(repeats) is not int or not 1 <= repeats <= 3 or not 5 <= timeout <= 180 or not 256 <= max_tokens <= 4096:
        raise ValueError("Invalid delivery benchmark parameters")
    cancel = cancel or threading.Event()
    progress = progress or (lambda _: None)
    by_role = required_profiles(profiles)
    identity = ab._identity(alias)
    skills = tb.assigned_skills(list(by_role.values())) if include_skills else {}
    systems = {k: tb.system_prompt(p, skills) for k, p in by_role.items()}
    core.prepare()
    folder = core.REPORTS / "team-delivery-benchmark"
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or not folder.is_dir() or folder.stat().st_mode & 0o077:
        raise RuntimeError("Report directory must be private")
    path = folder / (dt.datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8] + ".json")
    report = {"format": FORMAT, "team": team_name, "alias": alias, "server": identity, "status": "running",
              "evaluation": "Synthetic sequential role handoffs and exact-target edits; no DreamTeam session, code execution or human acceptance",
              "planned_max": repeats * len(CASES) * len(STAGES), "repeats": repeats, "output_cap": max_tokens,
              "timeout_s": timeout, "include_skills": include_skills,
              "role_hashes": {k: ab.hash_text(v) for k, v in systems.items()},
              "skill_hashes": {k: ab.hash_text(v) for k, v in skills.items()},
              "fixture_hash": ab.hash_text(encode([CASES, ab.TASKS["code-repair"]])),
              "report_path": str(path), "resource_start": ab.resource_snapshot(), "rows": [], "cases": []}
    def persist():
        report["summary"] = summary(report["rows"], report["cases"])
        core.atomic_json(path, report)
    persist()
    try:
        for repeat in range(repeats):
            for index, case_id in enumerate(CASES):
                order = "baseline-first" if (repeat + index) % 2 == 0 else "team-first"
                def ask(stage, role, prompt, expected):
                    if cancel.is_set():
                        raise Cancelled()
                    if ab._identity(alias) != identity:
                        raise RuntimeError("Model server changed during delivery benchmark")
                    progress(f"{len(report['rows']) + 1}/{report['planned_max']} · {case_id} · {stage}")
                    started = time.monotonic()
                    reply = ab._chat(identity["port"], alias, [{"role": "system", "content": systems[role]},
                                     {"role": "user", "content": prompt}], timeout, max_tokens)
                    if ab._identity(alias) != identity:
                        raise RuntimeError("Model server changed during request")
                    answer = reply["answer"]
                    score = ab.response_score(reply, expected)
                    row = {"case": case_id, "repeat": repeat, "stage": stage, "role": role,
                           "order": order, "answer": answer, "artifact": parse(answer), "score": score,
                           "prompt_hash": ab.hash_text(prompt), "input_bytes": len((systems[role] + prompt).encode("utf-8")),
                           "prompt_tokens": reply.get("prompt_tokens"), "completion_tokens": reply.get("completion_tokens"),
                           "finish_reason": reply.get("finish_reason"), "elapsed_s": round(time.monotonic()-started, 3)}
                    report["rows"].append(row)
                    persist()
                    return row
                result = evaluate_case(case_id, ask, order)
                report["cases"].append(dict(result, case=case_id, repeat=repeat, order=order))
                persist()
        report["status"] = "complete"
    except Cancelled:
        report["status"] = "cancelled"
    except Exception as exc:
        report.update(status="error", error=str(exc)[:1000])
    finally:
        report["resource_end"] = ab.resource_snapshot()
        persist()
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--team", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--repeats", type=int, default=1)
    p.add_argument("--timeout", type=int, default=120)
    p.add_argument("--max-tokens", type=int, default=2048)
    p.add_argument("--include-skills", action="store_true")
    args = p.parse_args()
    snap = sm.team_snapshot()
    team = next((t for t in snap["teams"] if t["name"] == args.team), None)
    if team is None:
        p.error("Unknown team")
    print("Stop concurrent inference clients before benchmarking.")
    report = run(args.model, tb.profiles_for_team(snap, team), args.team, repeats=args.repeats,
                 timeout=args.timeout, max_tokens=args.max_tokens, include_skills=args.include_skills, progress=print)
    print(json.dumps({k: report[k] for k in ("status", "summary", "report_path")}, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())

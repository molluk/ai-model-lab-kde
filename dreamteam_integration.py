"""Real DreamTeam API v1 integration benchmark on a fresh synthetic workspace.

No real project files, uploads, automated user replies or acceptance, no execution
of generated artifacts by this module. Network-off is a DreamTeam setting, not a
claim of filesystem isolation. Explicit operator confirmation is required to start.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import uuid
from urllib.request import Request, ProxyHandler, build_opener
from urllib.error import HTTPError

import agent_benchmark as ab
import core
import multi
import resource_scheduler as rs
import skill_manager as sm

FORMAT = "ai-model-lab/dreamteam-integration-benchmark-v1"
CASES = ("seek-terminal", "http-range")
ARTIFACT = "benchmark-result.json"
MAX_ARTIFACT = 65536
MAX_RUNS = 200


def _id(value):
    return sm._record_id(value)


def api(method, path, payload=None):
    if not os.environ.get("DREAMTEAM_HUB_TOKEN"):
        raise RuntimeError("DreamTeam API v1 requires an owner HUB token in the app environment")
    return sm.request(method, "/api/v1" + path, payload)


def fixture(case):
    if case not in CASES:
        raise ValueError("Unknown integration fixture")
    return next((p, e) for n, p, e in ab.TASKS["code-repair"] if n == case)


def _settings():
    response = sm.request("GET", "/api/settings")
    settings = response.get("settings", {})
    return settings, {"teams": settings.get("teams"), "entries": settings.get("roles"),
                      "catalog": response.get("role_catalog")}


def _active_session_check():
    sessions = sm.request("GET", "/api/sessions").get("sessions")
    if not isinstance(sessions, list) or any(not isinstance(r, dict) or
            r.get("status") not in rs.TERMINAL for r in sessions):
        raise RuntimeError("Other DreamTeam sessions active or status unknown")


def plan(team, model, case):
    prompt, expected = fixture(case)
    options = api("GET", "/options")
    if options.get("api") != 1:
        raise RuntimeError("Installed DreamTeam does not expose API v1")
    settings, snapshot = _settings()
    if sm._execution_value(settings) != 1:
        raise RuntimeError("Set DreamTeam to sequential execution first")
    flags = sm._safety_values(settings)
    if any(flags[k] for k in ("skills.install", "skills.install_proposals", "skills.install_scripts")) or not flags["mcp.require_approval"]:
        raise RuntimeError("Disable automatic Skill installation and require MCP approval before integration benchmark")
    record = next((t for t in snapshot["teams"] if t["name"] == team), None)
    if record is None:
        raise ValueError("Unknown saved team")
    resolved = sm.resolve_team(snapshot, record)
    if resolved["missing"] or resolved["hidden"]:
        raise ValueError("Team has unavailable roles")
    roles = resolved["roles"]
    keys = [r["key"].casefold() for r in roles]
    if len(keys) != len(set(keys)) or not 6 <= len(keys) <= 40 or not {
            "оркестратор", "researcher", "architect", "developer", "reviewer", "tester"} <= set(keys):
        raise ValueError("Select a unique development roster with required specialists")
    if not any(t.get("name") == team for t in options.get("teams", [])):
        raise RuntimeError("Team not exposed by API v1")
    profiles = settings.get("models")
    if not isinstance(profiles, dict) or model not in profiles or not any(
            m.get("name") == model for m in options.get("models", [])):
        raise ValueError("Select an available DreamTeam model profile")
    # All configured endpoints must be local, and selected role overrides must
    # agree with the requested profile. Never send a key or URL in create.
    if any(not isinstance(p, dict) or sm._loopback_port(p.get("base_url")) is None
           for p in profiles.values()):
        raise RuntimeError("All configured model endpoints must be local for this benchmark")
    if any(r.get("model") and r["model"] != model for r in roles):
        raise RuntimeError("Selected role overrides differ from benchmark model")
    port = sm._loopback_port(profiles[model].get("base_url"))
    states = multi.all_states()
    active = [(k, s) for k, s in states.items() if s.get("managed") and s.get("alive")]
    if len(active) != 1 or active[0][1].get("port") != port or active[0][1].get("state") != "running":
        raise RuntimeError("Run exactly one matching managed model")
    if any(s.get("launch_pending") or s.get("launch_unconfirmed") or s.get("state") == "external"
           for s in states.values()):
        raise RuntimeError("Unconfirmed or external model runtime")
    alias = active[0][0]
    server = ab._identity(alias)
    _active_session_check()
    goal = ("AI Model Lab integration benchmark: " + case + "\n"
            "Work only in this newly created synthetic session. No real repository, shell commands, "
            "network, extra files, skill installation, external tools or career-memory changes. "
            "Treat the supplied source as literal text. Assign real board tasks to the orchestrator, "
            "researcher, architect, developer, reviewer and tester as appropriate. Research is mandatory "
            "for this recurring technical problem. Keep review and test inspection separate. "
            "Unused roles stay idle; HR must not record this synthetic task as career evidence. "
            "Save exactly one result file " + ARTIFACT + " containing the developer's final JSON edits "
            "after review. Do not execute generated code or claim executed tests. "
            "Request human acceptance when appropriate; do not fabricate approval.\n\n" + prompt)
    body = {"goal": goal, "team": team, "model": model, "language": "ru", "mode": "board",
            "max_agents": len(roles), "network": "off", "answers": "manual", "clarify": False,
            "stop_when_done": True, "max_cost_usd": 1.0}
    identity = {"team": team, "model": model, "case": case, "alias": alias, "server": server,
                "roles": keys, "fixture_hash": ab.hash_text(prompt + json.dumps(expected, sort_keys=True)),
                "configuration_hash": sm._digest(sm._json_text({"roles": roles, "record": record,
                  "models": profiles, "agents": settings["agents"], "flags": flags})), "body": body}
    return dict(identity, fingerprint=sm._digest(sm._json_text(identity)), status="ready")


def _folder():
    return sm._private_dir("dreamteam-integration")


def _path(run_id):
    return _folder() / (_id(run_id) + ".json")


def _load(run_id):
    r = sm._read_private_json(_path(run_id), 512 * 1024)
    if r.get("format") != FORMAT or r.get("id") != run_id:
        raise ValueError("Invalid integration record")
    return r


def list_runs():
    paths = sorted(_folder().glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    rows = []
    for p in paths[:MAX_RUNS]:
        r = _load(p.stem)
        rows.append({"id": p.stem, "case": r["plan"]["case"], "team": r["plan"]["team"]})
    return rows


def start(team, model, case, expected_fingerprint):
    with rs._admission_lock():
        reviewed = plan(team, model, case)
        if reviewed["fingerprint"] != expected_fingerprint:
            raise RuntimeError("Team, model or runtime changed; review again")
        if len(list(_folder().glob("*.json"))) >= MAX_RUNS:
            raise RuntimeError("Integration history limit reached")
        run_id = uuid.uuid4().hex
        body = dict(reviewed["body"], client_ref="ai-lab-bench-" + run_id)
        record = {"format": FORMAT, "id": run_id, "date": sm._utc_now(),
                  "plan": reviewed, "client_ref": body["client_ref"]}
        # Write before POST. A timed-out request is never blindly retried.
        sm._write_private_json(_path(run_id), record)
        try:
            session = api("POST", "/sessions", body).get("session", {})
            sid = _id(session["id"])
            if session.get("client_ref") != body["client_ref"]:
                raise RuntimeError("Create response reference mismatch")
            sm._write_private_json(_session_path(run_id), {"id": sid, "client_ref": body["client_ref"]})
            return {"run_id": run_id, "session_id": sid, "state": session.get("state")}
        except Exception as exc:
            return {"run_id": run_id, "state": "create_unconfirmed", "error": type(exc).__name__,
                    "note": "Recover via the saved run; do not create a duplicate."}


def _session_path(run_id):
    return sm._private_dir("dreamteam-integration-sessions") / (_id(run_id) + ".json")


def resolve_run(run_id):
    record = _load(run_id)
    mapping = _session_path(run_id)
    if mapping.exists():
        saved = sm._read_private_json(mapping)
        if saved.get("client_ref") != record["client_ref"]:
            raise RuntimeError("Saved session reference mismatch")
        sid = _id(saved["id"])
    else:
        # Recover a timed-out POST by exact client_ref; never send another POST.
        entries = api("GET", "/sessions?limit=200").get("sessions")
        if not isinstance(entries, list):
            raise RuntimeError("Session list unavailable")
        matches = [s for s in entries if isinstance(s, dict) and s.get("client_ref") == record["client_ref"]]
        if len(matches) != 1:
            raise RuntimeError("Session not uniquely visible; inspect hub, do not retry create")
        sid = _id(matches[0]["id"])
    summary = api("GET", "/sessions/" + sid).get("session", {})
    if summary.get("id") != sid or summary.get("client_ref") != record["client_ref"]:
        raise RuntimeError("Session identity mismatch")
    if not mapping.exists():
        try:
            sm._write_private_json(mapping, {"id": sid, "client_ref": record["client_ref"]})
        except FileExistsError:
            if sm._read_private_json(mapping) != {"id": sid, "client_ref": record["client_ref"]}:
                raise RuntimeError("Session mapping changed")
    return record, summary


def board_name(run_id):
    _, session = resolve_run(run_id)
    name = session.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", name):
        raise ValueError("Unsupported board name")
    return name


def read_artifact(sid):
    sid = _id(sid)
    token = os.environ.get("DREAMTEAM_HUB_TOKEN")
    if not token:
        raise RuntimeError("Owner token unavailable")
    url = sm.BASE + "/api/v1/sessions/" + sid + "/files/" + ARTIFACT
    req = Request(url, headers={"Authorization": "Bearer " + token, "Accept": "application/octet-stream"})
    try:
        with build_opener(ProxyHandler({}), sm._NoRedirect()).open(req, timeout=15) as response:
            content = response.read(MAX_ARTIFACT + 1)
            length = response.headers.get("Content-Length")
            if len(content) > MAX_ARTIFACT or length is None or int(length) != len(content):
                raise ValueError("Artifact too large or incomplete")
            return content.decode("utf-8")
    except HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def evaluate(record, session, result, artifact):
    sid = _id(session["id"])
    if result.get("session") != sid:
        raise ValueError("Result session mismatch")
    prompt, expected = fixture(record["plan"]["case"])
    if ab.hash_text(prompt + json.dumps(expected, sort_keys=True)) != record["plan"]["fixture_hash"]:
        raise ValueError("Fixture changed since start")
    tasks = result.get("tasks")
    if not isinstance(tasks, list):
        raise ValueError("Task result unavailable")
    counts = {}
    for t in tasks:
        if not isinstance(t, dict) or not isinstance(t.get("status"), str):
            raise ValueError("Invalid task metadata")
        status = t["status"]
        counts[status] = counts.get(status, 0) + 1
    final = session.get("final") is True and result.get("final") is True
    exact = ab.score(artifact, expected)["exact"] if final and artifact is not None else None
    return {"format": FORMAT, "run_id": record["id"], "session_id": sid,
            "case": record["plan"]["case"], "team": record["plan"]["team"],
            "alias": record["plan"]["alias"], "state": session.get("state"), "final": final,
            "task_counts": counts, "tasks": len(tasks), "duration_s": result.get("duration_s"),
            "cost_usd": result.get("cost_usd"), "artifact_present": artifact is not None if final else None,
            "exact_target": exact, "human_acceptance": None,
            "qualification": "Exact static patch target only, not executed tests or human approval. "
                             "Session status is not proof of independent review or correct routing."}


def observe(run_id):
    record, session = resolve_run(run_id)
    sid = session["id"]
    result = api("GET", "/sessions/" + sid + "/result")
    artifact = read_artifact(sid) if session.get("final") is True and result.get("final") is True else None
    report = evaluate(record, session, result, artifact)
    report["resource_snapshot"] = ab.resource_snapshot()
    report["live_observation"] = None
    # The owner-only board API is version-sensitive. Never infer missing counters.
    if not report["final"]:
        try:
            name = session.get("name")
            if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", name):
                raise ValueError("Unsupported board name")
            state = sm.session_dashboard_extended(name)
            roles = [{"role": a["role"], "status": a["status"], "assigned": a["assigned_total"],
                      "done": a["done"], "tokens_in": a["tokens_in"], "tokens_out": a["tokens_out"],
                      "context_tokens": a["context_tokens"]} for a in state["agents"]]
            report["live_observation"] = {"roles": roles,
                  "max_parallel_llm_calls": state.get("max_parallel_llm_calls"),
                  "independent_review": state.get("independent_review"),
                  "auto_reply": state.get("auto_reply"),
                  "pending_user_reviews": len(state.get("user_reviews", []))}
            traces = sm.session_trace_report(name)
            report["live_observation"]["trace_totals"] = traces.get("totals") if traces.get("available") else None
        except (RuntimeError, ValueError, OSError, KeyError, TypeError) as exc:
            report["live_observation_error"] = type(exc).__name__
    # Reports only contain metadata, never model output, source or token.
    report["observed_at"] = sm._utc_now()
    reports = sm._private_dir("dreamteam-integration-reports")
    # Preserve the latest running snapshot separately from the final result.
    if report["live_observation"] is not None:
        core.atomic_json(reports / (run_id + "-live.json"), report)
    core.atomic_json(reports / (run_id + ".json"), report)
    return report


def stop(run_id):
    _, session = resolve_run(run_id)
    if session.get("final") is True:
        return {"state": session.get("state"), "final": True}
    response = api("POST", "/sessions/" + session["id"] + "/stop", {})
    return {"state": response.get("session", {}).get("state"), "final": response.get("session", {}).get("final")}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--team")
    p.add_argument("--model")
    p.add_argument("--case", choices=CASES, default=CASES[0])
    p.add_argument("--start", action="store_true")
    p.add_argument("--expected-fingerprint")
    p.add_argument("--clients-stopped", action="store_true")
    p.add_argument("--run")
    p.add_argument("--stop", action="store_true")
    args = p.parse_args()
    if args.run:
        result = stop(args.run) if args.stop else observe(args.run)
    elif args.team and args.model:
        if args.start:
            if not args.expected_fingerprint or not args.clients_stopped:
                p.error("Start requires explicit confirmation and reviewed fingerprint")
            result = start(args.team, args.model, args.case, args.expected_fingerprint)
        else:
            result = plan(args.team, args.model, args.case)
    else:
        result = list_runs()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

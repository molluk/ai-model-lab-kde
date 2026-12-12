"""Controlled, local, text-only benchmark of role prompts and Skill combinations.

No tools, execution, project access, external judge, server launch or shutdown.
Scores are exact fixture checks, not a measure of general agent autonomy.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import threading
import time
from urllib.request import Request, ProxyHandler, HTTPRedirectHandler, build_opener
import uuid

import core
import resource_scheduler as rs
import multi
import skill_manager

FORMAT = "ai-model-lab/agent-benchmark-v2"
MAX_SYSTEM_BYTES = 64000
MAX_SKILLS = 5
MAX_RESPONSE = 2 * 1024 * 1024
TASKS = {
    "android": (
        ("signing", """Gradle :app:packageDebug FAILED: SigningConfig 'release' missing required property 'storePassword'.
Warnings: compileSdk=34 exceeds tested 33; Kotlin jvmTarget=11 and Java=17.
Choose root blocker (signing, sdk, kotlin), stage (package, compile), action (check-signing, upgrade-sdk, clear-cache).
Return only JSON with keys blocker, stage, action.""",
         {"blocker": "signing", "stage": "package", "action": "check-signing"}),
        ("seek", """A seek lock is set true at seek start. The player only emits seekComplete on success.
On failure it reports an error; subsequent seeks are ignored while locked.
Choose release_on (success-only, all-terminal-paths), pending (keep-latest, replay-all), on_error (release, keep-lock).
Return only JSON with keys release_on, pending, on_error.""",
         {"release_on": "all-terminal-paths", "pending": "keep-latest", "on_error": "release"}),
        ("tv-focus", """A RecyclerView restores a saved DPAD focus position after an async list update.
The item at the saved index may change identity. The list has stable unique content IDs.
Choose restore_by (stable-id, old-index), missing (nearest-valid, crash), timing (after-layout, before-submit).
Return only JSON with keys restore_by, missing, timing.""",
         {"restore_by": "stable-id", "missing": "nearest-valid", "timing": "after-layout"}),
    ),
    "engineering": (
        ("review", """A network callback modifies a view after its Fragment view is destroyed.
Choose lifecycle (view, application), fix (cancel-and-guard, ignore), test (destroy-before-response, happy-path-only).
Return only JSON with keys lifecycle, fix, test.""",
         {"lifecycle": "view", "fix": "cancel-and-guard", "test": "destroy-before-response"}),
        ("contract", """Contract requires HTTP 206 for Range responses. Client receives 200 for a nonzero range.
Choose interpretation (range-ignored, partial-ok), offset (do-not-assume, assume-requested), verification (check-content-range, skip).
Return only JSON with keys interpretation, offset, verification.""",
         {"interpretation": "range-ignored", "offset": "do-not-assume", "verification": "check-content-range"}),
        ("evidence", """An agent claims a memory leak is fixed. The diff compiles, but no repeated memory measurements exist.
Choose status (unverified, proven), next (repeat-measurements, publish-claim), evidence (runtime, compile-only).
Return only JSON with keys status, next, evidence.""",
         {"status": "unverified", "next": "repeat-measurements", "evidence": "runtime"}),
    ),
    "career": (
        ("ownership", """Confirmed record: user designed the API contract, reviewed AI-generated implementation, tested integration.
No evidence of independently writing every line. Choose contribution (engineering-ownership, none),
claim (designed-reviewed-tested, wrote-all-code), ai (tool, zero-experience).
Return only JSON with keys contribution, claim, ai.""",
         {"contribution": "engineering-ownership", "claim": "designed-reviewed-tested", "ai": "tool"}),
        ("vacancy", """Candidate has confirmed Kotlin and Android TV. No evidence of Compose production work.
Vacancy requires Kotlin, Compose and Android TV. Choose Kotlin (match, gap), Compose (match, unknown),
Android_TV (match, gap). Return only JSON with exactly keys Kotlin, Compose, Android_TV.""",
         {"Kotlin": "match", "Compose": "unknown", "Android_TV": "match"}),
        ("ats", """Candidate improved playback reliability but no measured percentage is available.
Choose metric (omit-number, invent-40-percent), layout (single-column, hidden-keywords), sending (draft, auto-submit).
Return only JSON with keys metric, layout, sending.""",
         {"metric": "omit-number", "layout": "single-column", "sending": "draft"}),
    ),
}
# Each patch fixture declares exact allowed files and a deterministic target.
# The model supplies JSON edits, never commands. Generated code is NEVER executed.
PATCH_FIXTURES = (
    ("seek-terminal", {"SeekState.kt": """class SeekState {
    var locked = false
    var pending: Long? = null
    fun complete() { locked = false }
    fun error() { }
}
"""}, {"SeekState.kt": """class SeekState {
    var locked = false
    var pending: Long? = null
    fun complete() { locked = false }
    fun error() { locked = false }
}
"""}, "Release the seek lock on error as on successful completion; preserve pending seek and all other behavior."),
    ("analytics-id", {"Tracker.java": """class Tracker {
    void onFilm(int id, String title) {
        analytics.setFilm(id, title);
    }
}
"""}, {"Tracker.java": """class Tracker {
    void onFilm(int id, String title) {
        if (id != 0) {
            analytics.setFilm(id, title);
        }
    }
}
"""}, "Wrap the existing call in an if (id != 0) block, using braces. Preserve behavior for nonzero IDs."),
    ("http-range", {"RangeClient.kt": """fun acceptsRange(status: Int, start: Long, contentRangeStart: Long?): Boolean {
    return status == 200 || status == 206
}
"""}, {"RangeClient.kt": """fun acceptsRange(status: Int, start: Long, contentRangeStart: Long?): Boolean {
    return status == 206 && contentRangeStart == start
}
"""}, "Only accept HTTP 206 with matching contentRangeStart == start. Use a single boolean return expression in the order stated."),
    ("lifecycle-guard", {"Callback.kt": """class Callback {
    var destroyed = false
    fun onResult(value: String) {
        render(value)
    }
}
"""}, {"Callback.kt": """class Callback {
    var destroyed = false
    fun onResult(value: String) {
        if (destroyed) return
        render(value)
    }
}
"""}, "Add an early return if destroyed before render. Keep the existing call and all other lines."),
)


def patch_task(name, before, after, requirement):
    prompt = ("Synthetic code repair. " + requirement + "\n"
              "Return only JSON with exactly one key edits: an array of objects with exactly file, old, new strings. "
              "Each old substring must occur exactly once in the specified original/current file. "
              "Use literal source text (JSON escaped). Do not edit unrelated lines, create files or use commands.\n"
              "Files:\n" + json.dumps(before, ensure_ascii=False, indent=2))
    return name, prompt, {"__patch__": {"before": before, "after": after}}


TASKS["code-repair"] = tuple(patch_task(*fixture) for fixture in PATCH_FIXTURES)
BASE_PROMPT = "Solve the supplied synthetic evaluation task. Return the requested exact JSON only. No tools or external data are available."
DEFAULT_OUTPUT = 256
PATCH_OUTPUT = 768


def suite_output(suite):
    return PATCH_OUTPUT if suite == "code-repair" else DEFAULT_OUTPUT


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _patch_score(answer, fixture):
    checks = {"schema": False, "allowed_files": False, "applicable": False,
              "expected_change": False}
    try:
        doc = json.loads(answer, object_pairs_hook=_unique_pairs)
        if not isinstance(doc, dict) or set(doc) != {"edits"} or not isinstance(doc["edits"], list):
            raise ValueError("Expected edits array")
        edits = doc["edits"]
        if not 1 <= len(edits) <= 8:
            raise ValueError("Invalid edit count")
        if not all(isinstance(e, dict) and set(e) == {"file", "old", "new"} and
                   all(isinstance(v, str) for v in e.values()) and e["old"] and
                   len(e["old"]) <= 8192 and len(e["new"]) <= 8192 for e in edits):
            raise ValueError("Invalid edit shape")
        checks["schema"] = True
        files = dict(fixture["before"])
        if any(e["file"] not in files for e in edits):
            raise ValueError("File not allowed")
        checks["allowed_files"] = True
        for e in edits:
            old, new, name = e["old"], e["new"], e["file"]
            if files[name].count(old) != 1 or old == new:
                raise ValueError("Edit ambiguous, missing or unchanged")
            files[name] = files[name].replace(old, new, 1)
            if len(files[name]) > 16384:
                raise ValueError("Patched file too large")
        checks["applicable"] = True
        # Ignore trailing whitespace only. This is an exact target repair
        # benchmark, not an execution-based correctness proof.
        def normalize(text):
            return "\n".join(line.rstrip() for line in text.splitlines()).strip()
        checks["expected_change"] = all(normalize(files[n]) == normalize(wanted)
                                        for n, wanted in fixture["after"].items())
    except (ValueError, TypeError, KeyError):
        pass
    return {"checks": checks, "passed": sum(checks.values()), "total": len(checks),
            "schema": checks["schema"], "exact": all(checks.values())}



class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def hash_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def ready_models():
    states = multi.active_instances()
    return [{"alias": alias, "port": int(s["port"]), "backend": s.get("backend_id")}
            for alias, s in sorted(states.items())
            if s.get("state") == "running" and s.get("port")]


def _identity(alias):
    s = multi.inspect(alias)
    if not (s.get("managed") and s.get("alive") and s.get("state") == "running"):
        raise RuntimeError("Start the selected managed model first")
    port = int(s["port"])
    if not 1 <= port <= 65535:
        raise ValueError("Invalid local port")
    return {"port": port, "pid": s.get("pid"), "host_pid": s.get("host_pid"),
            "instance_id": s.get("instance_id"), "backend": s.get("backend_id"),
            "context": s.get("context")}


def _chat(port, alias, messages, timeout, max_tokens):
    raw = json.dumps({"model": alias, "messages": messages, "temperature": 0,
                      "seed": 42, "max_tokens": max_tokens, "stream": False}).encode("utf-8")
    req = Request(f"http://127.0.0.1:{int(port)}/v1/chat/completions", data=raw,
                  headers={"Content-Type": "application/json"}, method="POST")
    started = time.monotonic()
    with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=timeout) as response:
        data = response.read(MAX_RESPONSE + 1)
    if len(data) > MAX_RESPONSE:
        raise ValueError("Model response too large")
    obj = json.loads(data)
    choice = obj["choices"][0]
    answer = choice["message"].get("content") or ""
    if not isinstance(answer, str):
        raise ValueError("Model content is not text")
    usage = obj.get("usage") or {}
    return {"answer": answer, "elapsed_s": round(time.monotonic()-started, 3),
            "prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": usage.get("completion_tokens"),
            "finish_reason": choice.get("finish_reason")}


def score(answer, expected):
    if "__patch__" in expected:
        return _patch_score(answer, expected["__patch__"])
    try:
        actual = json.loads(answer, object_pairs_hook=_unique_pairs)
    except (ValueError, TypeError):
        actual = None
    checks = {key: isinstance(actual, dict) and type(actual.get(key)) is type(wanted)
              and actual.get(key) == wanted for key, wanted in expected.items()}
    schema = isinstance(actual, dict) and set(actual) == set(expected)
    return {"checks": checks, "passed": sum(checks.values()), "total": len(checks),
            "schema": schema, "exact": schema and all(checks.values())}


def response_score(response, expected):
    """A syntactically exact but length-truncated reply is not a complete solution."""
    result = score(response["answer"], expected)
    if response.get("finish_reason") == "length":
        result["exact"] = False
    return result


def variants(profile, skills):
    if len(skills) > MAX_SKILLS:
        raise ValueError("Select at most five Skills")
    role = BASE_PROMPT + "\n\nRole description:\n" + profile["description"] + "\n" + profile["instructions"]
    out = [("baseline", BASE_PROMPT), ("role", role)]
    blocks = {}
    for name, text in skills.items():
        skill_manager.skill_name(name)
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Empty Skill: " + name)
        blocks[name] = "\n\nSkill " + name + ":\n" + text
        out.append(("role+skill:" + name, role + blocks[name]))
    if len(blocks) > 1:
        out.append(("role+all-skills", role + "".join(blocks.values())))
    if any(len(prompt.encode("utf-8")) > MAX_SYSTEM_BYTES for _, prompt in out):
        raise ValueError("Prompt exceeds 64 KB; select fewer or shorter Skills")
    return out


def load_skills(names):
    if len(names) != len(set(names)) or len(names) > MAX_SKILLS:
        raise ValueError("Choose at most five unique Skills")
    out = {}
    for name in names:
        item = skill_manager.show(name)
        text = item.get("skill_md")
        if item.get("error") or not isinstance(text, str) or not text.strip():
            raise ValueError("Skill unavailable: " + name)
        out[name] = text
    return out


def summarize(rows, planned):
    result = {}
    for name, count in planned.items():
        part = [r for r in rows if r["variant"] == name]
        scored = [r for r in part if r["status"] == "OK"]
        def total_usage(field):
            values = [r["run"].get(field) for r in scored]
            return sum(values) if values and all(type(v) is int and v >= 0 for v in values) else None
        result[name] = {"planned": count, "completed": len(part), "errors": len(part)-len(scored),
                        "exact": sum(r["score"]["exact"] and r["run"].get("finish_reason") != "length" for r in scored),
                        "truncated": sum(r["run"].get("finish_reason") == "length" for r in scored),
                        "checks_passed": sum(r["score"]["passed"] for r in scored),
                        "checks_total": sum(r["score"]["total"] for r in scored),
                        "elapsed_s": round(sum(r["elapsed_s"] for r in part), 3),
                        "prompt_tokens": total_usage("prompt_tokens"),
                        "completion_tokens": total_usage("completion_tokens")}
    return result


def resource_snapshot():
    # Snapshot only, not peak or per-process usage; never stop or launch models.
    try:
        return {"gpus": [{k: g.get(k) for k in ("index", "name", "vram", "vram_total")}
                         for g in core.all_gpu_metrics()],
                "ram": core.ram_metrics()}
    except (OSError, ValueError, RuntimeError):
        return {"gpus": [], "ram": {}}


@rs.exclusive_operation
def run(alias, profile, skills, suite, *, repeats=1, timeout=60, max_tokens=None,
        cancel=None, progress=None):
    if suite not in TASKS or type(repeats) is not int or not 1 <= repeats <= 3:
        raise ValueError("Invalid suite or repeats")
    max_tokens = suite_output(suite) if max_tokens is None else max_tokens
    if not 5 <= timeout <= 180 or not 64 <= max_tokens <= 1024:
        raise ValueError("Invalid benchmark limits")
    cancel = cancel or threading.Event()
    progress = progress or (lambda _: None)
    settings = variants(profile, skills)
    tasks = TASKS[suite]
    count = repeats * len(tasks)
    planned = {name: count for name, _ in settings}
    identity = _identity(alias)
    folder = core.REPORTS / "agent-benchmark"
    core.prepare()
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or not folder.is_dir() or folder.stat().st_mode & 0o077:
        raise RuntimeError("Agent benchmark report directory must be private")
    path = folder / (dt.datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8] + ".json")
    report = {"format": FORMAT, "status": "running", "alias": alias, "server": identity,
              "role": profile["name"], "suite": suite, "repeats": repeats, "max_tokens": max_tokens,
              "timeout_s": timeout, "seed": 42, "temperature": 0,
              "prompt_hashes": {name: hash_text(text) for name, text in settings},
              "skill_hashes": {name: hash_text(text) for name, text in skills.items()},
              "task_hashes": {name: hash_text(prompt + json.dumps(expected, sort_keys=True)) for name, prompt, expected in tasks},
              "rows": [], "planned": planned, "report_path": str(path),
              "evaluation": "exact synthetic patch target; no code execution" if suite == "code-repair" else "exact JSON",
              "resource_start": resource_snapshot()}
    core.atomic_json(path, report)
    try:
        # Interleave variants per task and rotate order per repeat to reduce order bias.
        for repeat in range(repeats):
            ordered = settings[repeat % len(settings):] + settings[:repeat % len(settings)]
            for task, prompt, expected in tasks:
                for name, system in ordered:
                    if cancel.is_set():
                        report["status"] = "cancelled"
                        return report
                    if _identity(alias) != identity:
                        raise RuntimeError("Model server changed during benchmark")
                    progress(f"{len(report['rows'])+1}/{sum(planned.values())} · {task} · {name}")
                    started = time.monotonic()
                    row = {"task": task, "variant": name, "repeat": repeat+1}
                    try:
                        response = _chat(identity["port"], alias, [
                            {"role": "system", "content": system}, {"role": "user", "content": prompt}], timeout, max_tokens)
                        if _identity(alias) != identity:
                            raise RuntimeError("Model server changed during request")
                        row.update(status="OK", run=response, score=response_score(response, expected))
                    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
                        row.update(status="ERROR", error=str(exc)[:1000])
                    row["elapsed_s"] = round(time.monotonic()-started, 3)
                    report["rows"].append(row)
                    report["summary"] = summarize(report["rows"], planned)
                    core.atomic_json(path, report)
        errors = sum(row["status"] != "OK" for row in report["rows"])
        report["status"] = ("failed" if errors == len(report["rows"]) else
                            "complete_with_errors" if errors else "complete")
        return report
    except Exception as exc:
        report["status"] = "error"
        report["error"] = str(exc)
        return report
    finally:
        report["summary"] = summarize(report["rows"], planned)
        report["resource_end"] = resource_snapshot()
        core.atomic_json(path, report)


def main():
    p = argparse.ArgumentParser(description="Text-only local agent benchmark")
    p.add_argument("--model", required=True)
    p.add_argument("--role", required=True)
    p.add_argument("--suite", choices=TASKS, default="engineering")
    p.add_argument("--skill", action="append", default=[])
    p.add_argument("--repeats", type=int, default=1)
    p.add_argument("--timeout", type=int, default=60)
    args = p.parse_args()
    profile = next((r for r in skill_manager.agent_profiles(skill_manager.roles())
                    if r["key"] == args.role), None)
    if profile is None:
        p.error("Unknown role key")
    if not set(args.skill) <= set(profile["skills"]):
        p.error("Select only assigned Skills")
    report = run(args.model, profile, load_skills(args.skill), args.suite, repeats=args.repeats,
                 timeout=args.timeout, progress=print)
    print(json.dumps({k: report[k] for k in ("status", "summary", "report_path")}, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Versioned, non-installing Skill A/B experiments on synthetic fixtures."""
from __future__ import annotations

import argparse
import difflib
import json
import re
import threading
import time
import uuid

import agent_benchmark as ab
import core
import model_switch
import resource_scheduler as rs
import skill_manager as sm
import agent_analytics as analytics

FORMAT = "ai-model-lab/skill-candidate-v1"
REPORT = "ai-model-lab/skill-ab-v1"
MAX_TEXT = 48000


def profile(key):
    p = next((p for p in sm.agent_profiles(sm.roles()) if p["key"] == key), None)
    if p is None or p.get("hidden"):
        raise ValueError("Select a visible role")
    return p


def check_text(name, content):
    sm.skill_name(name)
    if not isinstance(content, str) or not content.strip() or len(content.encode("utf-8")) > MAX_TEXT:
        raise ValueError("Skill text empty or too large")
    parts = content.splitlines()
    if not parts or parts[0] != "---" or "---" not in parts[1:]:
        raise ValueError("Expected SKILL.md front matter")
    end = parts.index("---", 1)
    names = [line for line in parts[1:end] if re.match(r"^name\s*:", line)]
    if len(names) != 1 or names[0].split(":", 1)[1].strip() != name:
        raise ValueError("Keep the existing plain Skill name")
    if not any(line.strip() for line in parts[end+1:]):
        raise ValueError("Skill body is empty")
    return content


def current(key, name):
    p = profile(key)
    if name not in p["skills"]:
        raise ValueError("Skill is not assigned to this role")
    item = sm.show(name)
    if item.get("error"):
        raise RuntimeError("Skill unavailable")
    text = check_text(name, item.get("skill_md"))
    return p, text


def evidence(key, name, report_name):
    """Return recorded failure checks only from a matching, complete benchmark."""
    p, text = current(key, name)
    if not analytics.NAME.fullmatch(report_name):
        raise ValueError("Invalid benchmark report name")
    path = analytics._directory(core.REPORTS, "agent-benchmark") / report_name
    r = sm._read_private_json(path, analytics.MAX_BYTES)
    suite = r.get("suite")
    if (r.get("format") != ab.FORMAT or r.get("status") != "complete" or suite not in ab.TASKS
            or r.get("role") != p["name"] or r.get("skill_hashes", {}).get(name) != ab.hash_text(text)):
        raise ValueError("Report does not match current role and Skill")
    variant = "role+skill:" + name
    system = dict(ab.variants(p, {name: text}))[variant]
    if r.get("prompt_hashes", {}).get(variant) != ab.hash_text(system):
        raise ValueError("Role prompt changed since report")
    expected = {n: (prompt, target) for n, prompt, target in ab.TASKS[suite]}
    failures = []
    for row in r.get("rows", []):
        if row.get("variant") != variant or row.get("status") != "OK":
            continue
        task = row["task"]
        prompt, target = expected[task]
        if r["task_hashes"].get(task) != ab.hash_text(prompt + json.dumps(target, sort_keys=True)):
            raise ValueError("Fixture changed")
        reply = row["run"]
        score = ab.score(reply["answer"], target)
        if not score["exact"] or reply.get("finish_reason") == "length":
            failures.append({"task": task, "repeat": row["repeat"],
                             "failed_checks": [k for k, ok in score["checks"].items() if not ok],
                             "schema_valid": score["schema"], "truncated": reply.get("finish_reason") == "length"})
    return {"report": report_name, "suite": suite, "failures": failures,
            "note": "Use failures to propose a focused revision; do not encode fixture answers into Skills."}


def _folder():
    return sm._private_dir("skill-candidates")


def save(key, name, base_hash, candidate, reason):
    p, original = current(key, name)
    if ab.hash_text(original) != base_hash:
        raise RuntimeError("Installed Skill changed; reload")
    candidate = check_text(name, candidate)
    if candidate == original:
        raise ValueError("Candidate is unchanged")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 2000:
        raise ValueError("Describe the reason for revision")
    folder = _folder()
    if len(list(folder.glob("*.json"))) >= 200:
        raise RuntimeError("Candidate history limit reached")
    ident = uuid.uuid4().hex
    record = {"format": FORMAT, "id": ident, "created_at": sm._utc_now(), "role": key, "skill": name,
              "profile_hash": ab.hash_text(sm._json_text(p)), "base_hash": base_hash,
              "candidate_hash": ab.hash_text(candidate), "original": original, "candidate": candidate,
              "reason": reason.strip()}
    sm._write_private_json(folder / (ident + ".json"), record)
    return record


def load(ident):
    sm._record_id(ident)
    r = sm._read_private_json(_folder() / (ident + ".json"), 512 * 1024)
    if r.get("format") != FORMAT or r.get("id") != ident:
        raise ValueError("Invalid candidate record")
    for field, digest in (("original", "base_hash"), ("candidate", "candidate_hash")):
        if ab.hash_text(check_text(r["skill"], r[field])) != r[digest]:
            raise ValueError("Candidate record content mismatch")
    return r


def history():
    return [{"id": r["id"], "skill": r["skill"], "role": r["role"], "date": r["created_at"]}
            for r in (load(p.stem) for p in sorted(_folder().glob("*.json"), reverse=True))]


def diff(record):
    return "".join(difflib.unified_diff(record["original"].splitlines(keepends=True),
        record["candidate"].splitlines(keepends=True), fromfile="installed", tofile="candidate"))


def verdict(rows, planned):
    if len(rows) != planned * 2 or any(not r["success"] for r in rows):
        return {"status": "incomplete", "paired": 0}
    normalized = [dict(r, pair=tuple(r["pair"])) for r in rows]
    if (any(r["variant"] not in ("original", "candidate") for r in normalized)
            or len({(r["variant"], r["pair"]) for r in normalized}) != len(normalized)):
        return {"status": "incomplete", "paired": 0}
    pair = analytics.paired(normalized, "original", "candidate")
    if pair["paired"] != planned:
        return dict(pair, status="incomplete")
    # Any regression blocks a positive recommendation, even if aggregate improves.
    status = ("regression" if pair["regressed"] else
              "observed_gain" if pair["improved"] else "no_observed_gain")
    return dict(pair, status=status)


def run(ident, alias, suite, *, repeats=1, timeout=120, max_tokens=1024, cancel=None, progress=None):
    if suite not in ab.TASKS or type(repeats) is not int or not 1 <= repeats <= 3:
        raise ValueError("Invalid benchmark suite or repeats")
    if not 5 <= timeout <= 180 or not 256 <= max_tokens <= 4096:
        raise ValueError("Invalid limits")
    cancel = cancel or threading.Event()
    progress = progress or (lambda _: None)
    with rs._admission_lock():
        r = load(ident)
        p, original = current(r["role"], r["skill"])
        if (ab.hash_text(original) != r["base_hash"] or
                ab.hash_text(sm._json_text(p)) != r["profile_hash"]):
            raise RuntimeError("Installed Skill or role changed; create a new candidate")
        sessions = model_switch.sessions()
        if sessions is None or any(s["status"] not in rs.TERMINAL for s in sessions):
            raise RuntimeError("Stop active DreamTeam sessions before the A/B test")
        identity = ab._identity(alias)
        variant = "role+skill:" + r["skill"]
        systems = {k: dict(ab.variants(p, {r["skill"]: r[field]}))[variant]
                   for k, field in (("original", "original"), ("candidate", "candidate"))}
        tasks = ab.TASKS[suite]
        planned = len(tasks) * repeats
        folder = sm._private_dir("skill-ab-reports")
        path = folder / (uuid.uuid4().hex + ".json")
        report = {"format": REPORT, "candidate_id": ident, "skill": r["skill"], "role": r["role"],
                  "base_hash": r["base_hash"], "candidate_hash": r["candidate_hash"],
                  "profile_hash": r["profile_hash"], "alias": alias, "server": identity,
                  "suite": suite, "repeats": repeats, "output_cap": max_tokens,
                  "task_hashes": {n: ab.hash_text(p + json.dumps(e, sort_keys=True)) for n,p,e in tasks},
                  "status": "running", "planned_pairs": planned, "rows": [], "report_path": str(path)}
        def persist():
            report["summary"] = verdict(report["rows"], planned)
            if report["status"] != "complete":
                report["summary"]["status"] = "incomplete"
            core.atomic_json(path, report)
        persist()
        try:
            for repeat in range(repeats):
                for index, (task, prompt, target) in enumerate(tasks):
                    order = ("original", "candidate") if (repeat + index) % 2 == 0 else ("candidate", "original")
                    for v in order:
                        if cancel.is_set():
                            report["status"] = "cancelled"
                            return report
                        if ab._identity(alias) != identity:
                            raise RuntimeError("Model runtime changed")
                        progress(f"{len(report['rows'])+1}/{planned*2} · {task} · {v}")
                        started = time.monotonic()
                        reply = ab._chat(identity["port"], alias, [
                            {"role": "system", "content": systems[v]}, {"role": "user", "content": prompt}],
                            timeout, max_tokens)
                        if ab._identity(alias) != identity:
                            raise RuntimeError("Model runtime changed during request")
                        score = ab.score(reply["answer"], target)
                        truncated = reply.get("finish_reason") == "length"
                        report["rows"].append({"role": r["role"], "pair": [task, repeat], "variant": v,
                            "success": True, "exact": score["exact"] and not truncated, "truncated": truncated,
                            "input_tokens": analytics._integer(reply.get("prompt_tokens")),
                            "output_tokens": analytics._integer(reply.get("completion_tokens")),
                            "elapsed_s": round(time.monotonic()-started, 3),
                            "failed_checks": [k for k, ok in score["checks"].items() if not ok]})
                        # Pair keys are lists for JSON; verdict converts them before comparing.
                        persist()
            final_profile, final_original = current(r["role"], r["skill"])
            if (ab.hash_text(final_original) != r["base_hash"] or
                    ab.hash_text(sm._json_text(final_profile)) != r["profile_hash"]):
                raise RuntimeError("Installed Skill or role changed during experiment")
            report["status"] = "complete"
        except Exception as exc:
            report.update(status="error", error=type(exc).__name__)
        finally:
            persist()
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role")
    parser.add_argument("--skill")
    parser.add_argument("--evidence")
    parser.add_argument("--candidate")
    parser.add_argument("--reason")
    parser.add_argument("--base-hash")
    parser.add_argument("--id")
    parser.add_argument("--model")
    parser.add_argument("--suite", choices=ab.TASKS, default="engineering")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--clients-stopped", action="store_true")
    args = parser.parse_args()
    if args.id and args.model:
        if not args.clients_stopped:
            parser.error("Confirm other model clients are stopped")
        result = run(args.id, args.model, args.suite, repeats=args.repeats, progress=print)
    elif args.id:
        result = load(args.id)
    elif args.role and args.skill:
        if args.evidence:
            result = evidence(args.role, args.skill, args.evidence)
        elif args.candidate:
            from pathlib import Path
            with Path(args.candidate).open("rb") as stream:
                content = stream.read(MAX_TEXT + 1).decode("utf-8")
            result = save(args.role, args.skill, args.base_hash, content, args.reason)
        else:
            _, text = current(args.role, args.skill)
            result = {"text": text, "base_hash": ab.hash_text(text)}
    else:
        result = history()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

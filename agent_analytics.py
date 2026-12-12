"""Read-only analytics for local synthetic agent, context and delivery benchmarks.

Do not pool unlike tasks or model/role configurations. No raw answers in aggregates,
no inferred live agent quality, and no automated changes to profiles or Skills.
"""
from __future__ import annotations

import argparse
import json
import math
import re
from collections import defaultdict
from pathlib import Path

import core
import skill_manager as sm

FORMATS = {
    "agent-benchmark": "ai-model-lab/agent-benchmark-v2",
    "team-benchmark": "ai-model-lab/team-context-benchmark-v1",
    "team-delivery-benchmark": "ai-model-lab/team-delivery-benchmark-v1",
}
MAX_BYTES = 32 * 1024 * 1024
MAX_REPORTS = 200
MAX_ROWS = 10000
NAME = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{8}\.json")


def _integer(value):
    return value if type(value) is int and value >= 0 else None


def _elapsed(value):
    return value if type(value) in (int, float) and math.isfinite(value) and value >= 0 else None


def _text(value, limit=200):
    if not isinstance(value, str) or not value or len(value) > limit:
        raise ValueError("Invalid benchmark label")
    return value


def _total(values):
    return sum(values) if values and all(v is not None for v in values) else None


def _metric(rows):
    good = [r for r in rows if r["success"]]
    return {"attempts": len(rows), "responses": len(good), "exact": sum(r["exact"] for r in rows),
            "errors": len(rows) - len(good), "truncated": sum(r["truncated"] for r in rows),
            "exact_rate": round(sum(r["exact"] for r in rows) / len(rows), 4) if rows else None,
            "elapsed_s": _total([r["elapsed_s"] for r in rows]),
            "input_tokens": _total([r["input_tokens"] for r in rows]),
            "output_tokens": _total([r["output_tokens"] for r in rows])}


def normalize(kind, report):
    if kind not in FORMATS or not isinstance(report, dict) or report.get("format") != FORMATS[kind]:
        raise ValueError("Unknown benchmark format")
    raw = report.get("rows")
    if not isinstance(raw, list) or len(raw) > MAX_ROWS:
        raise ValueError("Invalid benchmark rows")
    rows, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("Invalid benchmark row")
        if kind == "agent-benchmark":
            role, task, variant = _text(report.get("role")), _text(item.get("task")), _text(item.get("variant"))
            repeat = _integer(item.get("repeat"))
            if repeat is None:
                raise ValueError("Missing repeat")
            pair = (task, repeat)
        elif kind == "team-benchmark":
            role, task, variant = _text(item.get("role")), _text(item.get("task")), _text(item.get("level"))
            pair = (role, task)
        else:
            role, task, variant = _text(item.get("role")), _text(item.get("case")), _text(item.get("stage"))
            repeat = _integer(item.get("repeat"))
            if repeat is None:
                raise ValueError("Missing repeat")
            pair = (task, repeat)
        identity = (role, pair, variant)
        if identity in seen:
            raise ValueError("Duplicate benchmark observation")
        seen.add(identity)
        response = item if kind == "team-delivery-benchmark" else item.get("run", {})
        if not isinstance(response, dict):
            raise ValueError("Invalid benchmark response")
        success = item.get("status") == "OK" if kind != "team-delivery-benchmark" else isinstance(item.get("answer"), str)
        score = item.get("score", {})
        if not isinstance(score, dict) or (success and type(score.get("exact")) is not bool):
            raise ValueError("Invalid benchmark score")
        truncated = response.get("finish_reason") == "length"
        rows.append({"role": role, "task": task, "variant": variant, "pair": pair,
                     "success": success, "exact": success and not truncated and score.get("exact") is True,
                     "truncated": truncated, "elapsed_s": _elapsed(item.get("elapsed_s")),
                     "input_tokens": _integer(response.get("prompt_tokens")),
                     "output_tokens": _integer(response.get("completion_tokens"))})
    return rows


def paired(rows, baseline, candidate):
    left = {r["pair"]: r for r in rows if r["variant"] == baseline}
    right = {r["pair"]: r for r in rows if r["variant"] == candidate}
    keys = sorted(left.keys() & right.keys())
    a, b = [left[k] for k in keys], [right[k] for k in keys]
    gains = sum(not x["exact"] and y["exact"] for x, y in zip(a, b))
    losses = sum(x["exact"] and not y["exact"] for x, y in zip(a, b))
    return {"baseline": baseline, "candidate": candidate, "paired": len(keys),
            "unpaired_baseline": len(left) - len(keys), "unpaired_candidate": len(right) - len(keys),
            "improved": gains, "regressed": losses, "unchanged": len(keys)-gains-losses,
            "baseline_metrics": _metric(a), "candidate_metrics": _metric(b),
            "interpretation": "mixed" if gains and losses else "observed_gain" if gains else
                              "observed_regression" if losses else "no_observed_change" if keys else "no_pairs"}


def analyze(kind, report):
    rows = normalize(kind, report)
    groups = defaultdict(list)
    for r in rows:
        groups[(r["role"], r["variant"])].append(r)
    aggregates = [dict(_metric(items), role=role, variant=variant)
                  for (role, variant), items in sorted(groups.items())]
    comparisons = []
    if kind == "agent-benchmark":
        variants = sorted({r["variant"] for r in rows})
        for v in variants:
            if v != "baseline":
                b = "role" if v.startswith("role+") else "baseline"
                comparisons.append(dict(paired(rows, b, v), role=report["role"]))
    elif kind == "team-benchmark":
        for role in sorted({r["role"] for r in rows}):
            part = [r for r in rows if r["role"] == role]
            for v in ("medium", "expanded"):
                comparisons.append(dict(paired(part, "compact", v), role=role))
    else:
        comparisons.append(dict(paired([r for r in rows if r["role"] == "developer"], "baseline", "implementation"), role="developer"))
    server = report.get("server", {})
    if not isinstance(server, dict):
        raise ValueError("Invalid server identity")
    return {"kind": kind, "status": _text(report.get("status")), "alias": _text(report.get("alias")),
            "backend": server.get("backend"), "context": _integer(server.get("context")),
            "team": report.get("team"), "suite": report.get("suite"), "rows": len(rows),
            "groups": aggregates, "comparisons": comparisons,
            "qualification": "Recorded synthetic observations only; incomplete runs, exact-target scoring, "
                             "model configuration and sample size limit interpretation. No live-agent ranking."}


def _directory(root, kind):
    if kind not in FORMATS:
        raise ValueError("Unknown benchmark kind")
    root = Path(root)
    folder = root / kind
    if root.is_symlink() or folder.is_symlink():
        raise ValueError("Report directory is a symlink")
    return folder


def list_reports(root=None):
    root = core.REPORTS if root is None else root
    paths = []
    for kind in FORMATS:
        folder = _directory(root, kind)
        if not folder.is_dir():
            continue
        for path in folder.iterdir():
            if NAME.fullmatch(path.name) and not path.is_symlink() and path.is_file():
                paths.append({"kind": kind, "name": path.name})
    paths.sort(key=lambda r: (r["name"], r["kind"]), reverse=True)
    return {"reports": paths[:MAX_REPORTS], "omitted": max(0, len(paths)-MAX_REPORTS)}


def read_report(kind, name, root=None):
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError("Invalid report name")
    path = _directory(core.REPORTS if root is None else root, kind) / name
    return analyze(kind, sm._read_private_json(path, MAX_BYTES))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--kind", choices=FORMATS)
    p.add_argument("--report")
    args = p.parse_args()
    if bool(args.kind) != bool(args.report):
        p.error("--kind and --report must be supplied together")
    result = read_report(args.kind, args.report) if args.kind else list_reports()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

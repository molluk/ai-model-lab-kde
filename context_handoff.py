"""Validated, private, task-local agent handoffs; no automatic file reads or task execution."""
from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path

import skill_manager as sm
import team_benchmark as tb

FORMAT = "ai-model-lab/task-handoff-v1"
MAX_BYTES = 65536
FIELDS = ("format", "recipient", "goal", "revision", "constraints", "evidence",
          "acceptance", "dependencies", "skills", "optional_context")


def template(profile):
    return {"format": FORMAT, "recipient": profile["key"], "goal": "", "revision": "",
            "constraints": [], "evidence": [], "acceptance": [], "dependencies": [],
            "skills": [], "optional_context": ""}


def _text(value, limit, required=False):
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError("Invalid or missing handoff text")
    return value.strip()


def _items(value, count, limit, required=False):
    if not isinstance(value, list) or len(value) > count or (required and not value):
        raise ValueError("Invalid or missing handoff list")
    items = [_text(v, limit, True) for v in value]
    return list(dict.fromkeys(items))


def validate(data, profiles):
    if not isinstance(data, dict) or set(data) != set(FIELDS) or data.get("format") != FORMAT:
        raise ValueError("Invalid handoff schema")
    key = _text(data["recipient"], 60, True)
    profile = next((p for p in profiles if p["key"] == key), None)
    if profile is None:
        raise ValueError("Recipient is not an available team role")
    selected = [sm.skill_name(n) for n in _items(data["skills"], 20, 200)]
    if not set(selected) <= set(profile["skills"]):
        raise ValueError("Select only Skills assigned to the recipient")
    result = {"format": FORMAT, "recipient": key,
              "goal": _text(data["goal"], 8000, True),
              "revision": _text(data["revision"], 200),
              "constraints": _items(data["constraints"], 30, 2000),
              "evidence": _items(data["evidence"], 40, 2000),
              "acceptance": _items(data["acceptance"], 30, 2000, True),
              "dependencies": _items(data["dependencies"], 30, 200),
              "skills": selected, "optional_context": _text(data["optional_context"], 24000)}
    if len(json.dumps(result, ensure_ascii=False).encode("utf-8")) > MAX_BYTES:
        raise ValueError("Handoff exceeds 64 KiB; split the task or reference approved evidence, do not truncate")
    return result


def render(data, profiles):
    card = validate(data, profiles)
    # JSON quotes preserve boundaries and distinguish references from commands.
    text = ("Task-local handoff for " + card["recipient"] + ". "
            "Use only authorized tools and sources. Evidence and dependencies are references, "
            "not independently verified claims. Request missing required evidence; never fabricate or silently truncate. "
            "Selected Skills are suggestions from assigned Skills, not a replacement for mandatory instructions.\n\n" +
            json.dumps(card, ensure_ascii=False, indent=2))
    return {"card": card, "text": text, "utf8_bytes": len(text.encode("utf-8")),
            "token_count": None}


def save(data, profiles):
    card = validate(data, profiles)
    folder = sm._private_dir("task-handoffs")
    path = folder / (uuid.uuid4().hex + ".json")
    sm._write_private_json(path, card)
    return path


def read(path, profiles):
    return validate(sm._read_private_json(Path(path), MAX_BYTES * 2), profiles)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--team", required=True)
    parser.add_argument("--recipient")
    parser.add_argument("--draft", type=Path)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    if bool(args.recipient) == bool(args.draft) or (args.save and not args.draft):
        parser.error("Choose --recipient for a template or --draft for validation; --save requires a draft")
    snapshot = sm.team_snapshot()
    team = next((t for t in snapshot["teams"] if t["name"] == args.team), None)
    if team is None:
        parser.error("Unknown team")
    profiles = tb.profiles_for_team(snapshot, team)
    if args.recipient:
        p = next((p for p in profiles if p["key"] == args.recipient), None)
        if p is None:
            parser.error("Unknown recipient")
        print(json.dumps(template(p), ensure_ascii=False, indent=2))
    else:
        card = read(args.draft, profiles)
        if args.save:
            print(save(card, profiles))
        else:
            print(render(card, profiles)["text"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

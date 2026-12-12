"""Reversible task-local compaction, with no mutation of live model history."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import context_handoff as handoff
import skill_manager as sm
import team_benchmark as tb

FORMAT = "ai-model-lab/context-checkpoint-v1"
MARKER = "Archived optional context checkpoint: "
MAX_BLOCKS = 400


def blocks(text):
    """Split only plain optional context; keep fenced or structured memory together."""
    if not text:
        return []
    if MARKER in text:
        raise ValueError("Restore or start a new handoff before further compaction")
    if any(x in text for x in ("```", "~~~", "Technical memory —", "{", "[")):
        parts = [text]
    else:
        parts = re.split(r"\r?\n[ \t]*\r?\n(?:[ \t]*\r?\n)*", text)
    if len(parts) > MAX_BLOCKS:
        raise ValueError("Too many optional blocks")
    seen = set()
    rows = []
    for index, part in enumerate(parts):
        rows.append({"index": index, "text": part, "duplicate": part in seen,
                     "bytes": len(part.encode("utf-8"))})
        seen.add(part)
    return rows


def _identity(team, original, selected, reason):
    return {"format": FORMAT, "team": team, "original": original,
            "archived": selected, "reason": reason}


def plan(team, profiles, data, selected, reason):
    if not isinstance(team, str) or not team.strip() or len(team) > 200:
        raise ValueError("Invalid team")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise ValueError("Provide an explicit archival reason")
    original = handoff.validate(data, profiles)
    rows = blocks(original["optional_context"])
    if (not isinstance(selected, list) or not selected or
            any(type(i) is not int or not 0 <= i < len(rows) for i in selected)):
        raise ValueError("Select optional blocks explicitly")
    selected = sorted(set(selected))
    identity = _identity(team, original, selected, reason.strip())
    identifier = sm._digest(sm._json_text(identity))[:32]
    remaining = "\n\n".join(r["text"] for r in rows if r["index"] not in selected)
    marker = (MARKER + identifier + ". Ask the owner for the original if relevant; "
              "the checkpoint is local and is not evidence or an accessible model tool.")
    compacted = dict(original, optional_context=(remaining + "\n\n" + marker).strip())
    compacted = handoff.validate(compacted, profiles)
    before = handoff.render(original, profiles)["utf8_bytes"]
    after = handoff.render(compacted, profiles)["utf8_bytes"]
    if after >= before:
        raise ValueError("No byte reduction; keep the original handoff")
    return dict(identity, id=identifier, compacted=compacted,
                before_bytes=before, after_bytes=after, token_savings=None)


def _path(identifier):
    return sm._private_dir("context-checkpoints") / (sm._record_id(identifier) + ".json")


def save(team, profiles, data, selected, reason):
    result = plan(team, profiles, data, selected, reason)
    path = _path(result["id"])
    try:
        sm._write_private_json(path, result)
    except FileExistsError:
        if sm._read_private_json(path, 512 * 1024) != result:
            raise RuntimeError("Checkpoint conflict")
    return result


def restore(team, profiles, current, identifier):
    current = handoff.validate(current, profiles)
    saved = sm._read_private_json(_path(identifier), 512 * 1024)
    if not isinstance(saved, dict) or saved.get("team") != team:
        raise ValueError("Checkpoint belongs to another team")
    verified = plan(team, profiles, saved.get("original"), saved.get("archived"), saved.get("reason"))
    if saved != verified or verified["id"] != identifier:
        raise ValueError("Checkpoint integrity check failed")
    if current != verified["compacted"]:
        raise ValueError("Current draft changed; restore from the original checkpoint separately")
    return verified["original"]


def pressure(model):
    """Read-only advisory; context counter + output reserve, never a VRAM estimate."""
    def positive(n):
        return n if type(n) is int and n > 0 else None
    slot = positive(model.get("slot_context"))
    configured = positive(model.get("configured_context"))
    cap = min(slot, configured) if slot and configured else slot or configured
    used = model.get("largest_agent_context")
    reserve = positive(model.get("max_output"))
    if not cap or type(used) is not int or used < 0:
        return {"status": "unknown", "capacity": cap, "ratio": None, "verified_slot": bool(slot)}
    ratio = (used + (reserve or 0)) / cap
    status = "review_context" if ratio >= .85 else "monitor" if ratio >= .70 else "normal"
    return {"status": status, "capacity": cap, "ratio": round(ratio, 4),
            "verified_slot": bool(slot), "output_reserve_known": reserve is not None}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--team", required=True)
    p.add_argument("--draft", required=True, type=Path)
    p.add_argument("--archive", type=int, nargs="+")
    p.add_argument("--reason")
    p.add_argument("--restore")
    p.add_argument("--save", action="store_true")
    args = p.parse_args()
    if args.restore and (args.archive or args.reason or args.save):
        p.error("Restore cannot be combined with archive options")
    if args.save and not args.archive:
        p.error("--save requires --archive")
    snap = sm.team_snapshot()
    team = next((t for t in snap["teams"] if t["name"] == args.team), None)
    if team is None:
        p.error("Unknown team")
    profiles = tb.profiles_for_team(snap, team)
    card = handoff.read(args.draft, profiles)
    if args.restore:
        result = restore(args.team, profiles, card, args.restore)
    elif args.archive:
        action = save if args.save else plan
        result = action(args.team, profiles, card, args.archive, args.reason)
    else:
        result = blocks(card["optional_context"])
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

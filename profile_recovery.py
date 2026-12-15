#!/usr/bin/env python3
"""Read-only catalogue recovery audit. Never modifies models, backups or servers."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import state_paths


def read_catalog(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    profiles = data.get("models")
    if not isinstance(profiles, list):
        raise ValueError("models must be a list")
    by_id = {}
    for profile in profiles:
        alias = profile.get("id")
        if not isinstance(alias, str) or not alias or alias in by_id:
            raise ValueError("missing or duplicate model ID")
        by_id[alias] = profile
    return by_id


def candidates(root):
    yield root / "models.json"
    backup = root / "data" / "backups"
    yield from sorted(backup.glob("models_*.json"), reverse=True)
    yield from sorted(backup.glob("release-*/models.json"), reverse=True)
    yield from sorted((root / 'data' / 'migration-snapshots').glob('*/*/models.json'), reverse=True)


def difference(active, candidate):
    missing = sorted(candidate.keys() - active.keys())
    favorites = sorted(alias for alias, p in candidate.items()
                       if p.get("favorite") and not active.get(alias, {}).get("favorite"))
    changed = sorted(alias for alias in active.keys() & candidate.keys()
                     if active[alias] != candidate[alias])
    return missing, favorites, changed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=state_paths.state_root())
    parser.add_argument("--other", type=Path, action="append", default=[],
                        help="another checkout/installed directory containing models.json")
    args = parser.parse_args(argv)
    active_path = args.root.expanduser().resolve() / "models.json"
    print("ACTIVE:", active_path)
    try:
        active = read_catalog(active_path)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        print("Active catalogue unreadable:", exc)
        active = {}
    print(f"Profiles: {len(active)} | favorites: {sum(bool(p.get('favorite')) for p in active.values())}")
    for alias, p in sorted(active.items()):
        print(f"  {'*' if p.get('favorite') else ' '} {alias} | port={p.get('port', '—')} | ctx={p.get('context', '—')}")
    seen = set()
    for root in [args.root, *args.other]:
        for candidate in candidates(root.expanduser().resolve()):
            if candidate == active_path or candidate in seen or not candidate.is_file():
                continue
            seen.add(candidate)
            try:
                profiles = read_catalog(candidate)
            except (OSError, ValueError, TypeError, AttributeError) as exc:
                print("UNREADABLE:", candidate, exc)
                continue
            missing, favorites, changed = difference(active, profiles)
            print(f"\nCANDIDATE: {candidate}")
            print(f"  profiles={len(profiles)} favorites={sum(bool(p.get('favorite')) for p in profiles.values())}"
                  f" missing={len(missing)} lost_favorites={len(favorites)} changed={len(changed)}")
            if missing:
                for alias in missing:
                    p = profiles[alias]
                    print(f"  MISSING {alias} | port={p.get('port', '—')} | ctx={p.get('context', '—')}")
            if favorites:
                print("  FAVORITES:", ", ".join(favorites))
            if changed:
                print("  CHANGED:", ", ".join(changed))
    print("\nRead-only audit: no files changed. Historical differences may be intentional.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

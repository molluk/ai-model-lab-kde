#!/usr/bin/env python3
"""One-time, non-destructive migration from the installed lab to shared state."""
from __future__ import annotations

import argparse
import datetime
import fcntl
import json
import os
from pathlib import Path
import shutil
import tempfile

from state_paths import MARKER, state_root

CONFIGS = ('models.json', 'settings.json', 'services.json')


def validate_config(path, name):
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError(f'Invalid configuration: {path}')
    if name == 'models.json':
        models = data.get('models')
        if not isinstance(models, list) or any(not isinstance(p, dict) or not p.get('id') for p in models):
            raise ValueError(f'Invalid profiles: {path}')
        ids = [p['id'] for p in models]
        if len(ids) != len(set(ids)):
            raise ValueError(f'Duplicate IDs: {path}')
    return data


def copy_config(source, target, name):
    validate_config(source, name)
    shutil.copy2(source, target)
    target.chmod(0o600)


def copy_data(source, target):
    if source.is_symlink():
        raise RuntimeError(f'Refusing symlinked legacy data directory: {source}')
    if source.is_dir():
        # Keep historical links as links; never follow them into model directories.
        shutil.copytree(source, target, symlinks=True)
    else:
        target.mkdir(mode=0o700)
    target.chmod(0o700)


def active_records(root):
    """Conservative migration blocker, not authority to terminate processes."""
    data = root / 'data'
    records = [*data.glob('*.json'), *data.glob('instances/*.json'),
               *data.glob('custom_services/*.json')]
    for path in records:
        try:
            obj = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(obj, dict):
            continue
        stack = [obj]
        while stack:
            value = stack.pop()
            if not isinstance(value, dict):
                continue
            for key in ('pid', 'child_pid', 'launcher_pid'):
                pid = value.get(key)
                if type(pid) is int and pid > 1:
                    try:
                        stat = (Path('/proc') / str(pid) / 'stat').read_text().rsplit(')', 1)[1].split()
                        if stat[0] not in ('Z', 'X', 'x') and (
                                value.get('ticks') is None or str(value['ticks']) == stat[19]):
                            yield path
                    except (FileNotFoundError, ProcessLookupError):
                        pass
            stack.extend(v for v in value.values() if isinstance(v, dict))


def migrate(primary, secondary, target):
    primary, secondary, target = map(lambda p: Path(p).expanduser().resolve(),
                                      (primary, secondary, target))
    if target in (primary, secondary, Path.home().resolve(), Path('/')):
        raise ValueError('State directory must be separate from code and home')
    if any(target.is_relative_to(p) or p.is_relative_to(target) for p in (primary, secondary)):
        raise ValueError('State and legacy directories must not overlap')
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    target.chmod(0o700)
    marker = target / MARKER
    with (target / '.migration.lock').open('a+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if marker.is_file():
            for name in CONFIGS:
                validate_config(target / name, name)
            return {'state': str(target), 'status': 'already_initialized'}
        for source in {primary, secondary}:
            busy = sorted(set(active_records(source)))
            if busy:
                raise RuntimeError('Stop legacy managed servers before migration: ' + ', '.join(map(str, busy)))
        for name in (*CONFIGS, 'data'):
            if (target / name).exists() or (target / name).is_symlink():
                raise RuntimeError(f'Unmarked shared state exists: {target / name}. Refusing to overwrite.')
        authoritative = primary if (primary / 'models.json').is_file() else secondary
        if authoritative == secondary and (primary / 'data').is_dir() and any((primary / 'data').iterdir()):
            raise RuntimeError('Installed data exists without models.json; manual review required')
        stage = Path(tempfile.mkdtemp(prefix='.migration-', dir=target))
        moved = []
        try:
            for name in CONFIGS:
                source = authoritative / name
                if not source.is_file():
                    source = secondary / name.replace('.json', '.example.json')
                copy_config(source, stage / name, name)
            copy_data(authoritative / 'data', stage / 'data')
            stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
            archive = stage / 'data' / 'migration-snapshots' / stamp
            archive.mkdir(mode=0o700, parents=True)
            for label, source in (('installed', primary), ('checkout', secondary)):
                if source == authoritative or not source.is_dir():
                    continue
                destination = archive / label
                destination.mkdir(mode=0o700)
                for name in CONFIGS:
                    if (source / name).is_file():
                        # Preserve even invalid legacy JSON for later manual recovery.
                        shutil.copy2(source / name, destination / name)
                        (destination / name).chmod(0o600)
                if (source / 'data').is_dir():
                    copy_data(source / 'data', destination / 'data')
            models = validate_config(stage / 'models.json', 'models.json')['models']
            result = {'version': 1, 'state': str(target), 'primary': str(authoritative),
                      'secondary': str(secondary), 'profiles': len(models),
                      'favorites': sum(bool(p.get('favorite')) for p in models),
                      'status': 'migrated'}
            for name in (*CONFIGS, 'data'):
                os.replace(stage / name, target / name)
                moved.append(name)
            (stage / MARKER).write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
            (stage / MARKER).chmod(0o600)
            os.replace(stage / MARKER, marker)
            return result
        except Exception:
            for name in reversed(moved):
                os.replace(target / name, stage / name)
            raise
        finally:
            shutil.rmtree(stage)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--primary', type=Path, required=True)
    p.add_argument('--secondary', type=Path, required=True)
    p.add_argument('--target', type=Path, default=state_root())
    args = p.parse_args()
    print(json.dumps(migrate(args.primary, args.secondary, args.target), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

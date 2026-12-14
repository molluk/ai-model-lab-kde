"""Bounded local library of named experiment overrides, never saved profiles."""
import fcntl
import json
import os
import re
import tempfile
from pathlib import Path

MAX_BYTES = 1024 * 1024
MAX_RECORDS = 500


def _identity(alias, name):
    if not isinstance(alias, str) or not alias or len(alias) > 256:
        raise ValueError('Invalid model alias')
    if (not isinstance(name, str) or not name or name != name.strip()
            or len(name) > 80 or any(ord(c) < 32 for c in name)):
        raise ValueError('Invalid experiment name (1–80 characters)')
    return alias, name


def _validate(record):
    if not isinstance(record, dict) or set(record) != {'alias', 'name', 'base', 'changes'}:
        raise ValueError('Invalid experiment record')
    _identity(record['alias'], record['name'])
    if not isinstance(record['base'], str) or not re.fullmatch(r'[a-f0-9]{64}', record['base']):
        raise ValueError('Invalid base fingerprint')
    changes = record['changes']
    if not isinstance(changes, dict) or not changes or len(changes) > 32:
        raise ValueError('Invalid experiment overrides')
    if any(not isinstance(k, str) or len(k) > 80 or type(v) not in (int, bool, str)
           or (isinstance(v, str) and len(v) > 128) for k, v in changes.items()):
        raise ValueError('Invalid experiment override values')


def _read(path):
    try:
        with path.open('rb') as stream:
            raw = stream.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return []
    if len(raw) > MAX_BYTES:
        raise ValueError('Experiment library is too large')
    data = json.loads(raw)
    if (not isinstance(data, dict) or set(data) != {'version', 'records'}
            or type(data['version']) is not int or data['version'] != 1
            or not isinstance(data['records'], list) or len(data['records']) > MAX_RECORDS):
        raise ValueError('Unsupported experiment library format')
    seen = set()
    for record in data['records']:
        _validate(record)
        key = (record['alias'], record['name'])
        if key in seen:
            raise ValueError('Duplicate experiment name')
        seen.add(key)
    return data['records']


def list_records(path, alias):
    return sorted((r for r in _read(Path(path)) if r['alias'] == alias),
                  key=lambda r: r['name'].casefold())


def _mutate(path, change):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(str(path) + '.lock', os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        records = _read(path)
        change(records)
        raw = (json.dumps({'version': 1, 'records': records}, ensure_ascii=False,
                          indent=2) + '\n').encode('utf-8')
        if len(records) > MAX_RECORDS or len(raw) > MAX_BYTES:
            raise ValueError('Experiment library capacity exceeded')
        tmp_fd, name = tempfile.mkstemp(prefix='.' + path.name + '.', dir=path.parent)
        try:
            with os.fdopen(tmp_fd, 'wb') as out:
                out.write(raw)
                out.flush()
                os.fsync(out.fileno())
            os.replace(name, path)
        finally:
            Path(name).unlink(missing_ok=True)
    finally:
        os.close(fd)


def save(path, alias, name, entry):
    record = {'alias': alias, 'name': name, 'base': entry['base'], 'changes': entry['changes']}
    _validate(record)

    def change(records):
        if any((r['alias'], r['name']) == (alias, name) for r in records):
            raise ValueError('Experiment name already exists')
        records.append(record)

    _mutate(path, change)


def delete(path, expected):
    _validate(expected)

    def change(records):
        if expected not in records:
            raise ValueError('Experiment changed or was deleted')
        records.remove(expected)

    _mutate(path, change)

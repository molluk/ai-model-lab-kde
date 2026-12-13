"""Opt-in, bounded cgroup v2 / systemd user-scope capability probe.

No production launcher is changed. No sudo, cgroup writes, unit stop/kill,
resource limits or external process adoption. The probe child exits itself.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import uuid

CGROUP_ROOT = Path('/sys/fs/cgroup')
SCOPE_RE = re.compile(r'ai-model-lab-probe-[0-9a-f]{32}\.scope\Z')


def unified_path(text):
    lines = [line[3:] for line in text.splitlines() if line.startswith('0::')]
    if len(lines) != 1:
        raise ValueError('Expected one unified cgroup v2 entry')
    raw = lines[0]
    path = PurePosixPath(raw)
    if not path.is_absolute() or '..' in path.parts or str(path) != raw:
        raise ValueError('Invalid unified cgroup path')
    return raw


def scope_path(raw, unit, root=CGROUP_ROOT):
    """Accept only the exact unique probe scope, never a shared parent."""
    if not SCOPE_RE.fullmatch(unit):
        raise ValueError('Invalid probe scope unit')
    path = PurePosixPath(raw)
    if not path.is_absolute() or '..' in path.parts or str(path) != raw or path.name != unit:
        raise ValueError('Cgroup does not identify the requested probe scope')
    root = root.resolve(strict=True)
    directory = (root / str(path).lstrip('/')).resolve(strict=True)
    if not directory.is_relative_to(root) or directory.name != unit:
        raise ValueError('Cgroup escaped its expected directory')
    return directory


def populated(directory):
    fields = {}
    for line in (directory / 'cgroup.events').read_text().splitlines():
        key, value = line.split()
        if key in fields:
            raise ValueError('Duplicate cgroup event field')
        fields[key] = value
    if fields.get('populated') not in ('0', '1'):
        raise ValueError('Invalid cgroup populated state')
    return fields['populated'] == '1'


def capability():
    report = {'cgroup_v2': (CGROUP_ROOT / 'cgroup.controllers').is_file(),
              'systemd_run': bool(shutil.which('systemd-run')),
              'systemctl': bool(shutil.which('systemctl')),
              'user_manager': False, 'scope_probe': 'not_run'}
    if report['systemctl']:
        try:
            result = subprocess.run(['systemctl', '--user', 'show', '--property=Version', '--value'],
                                    capture_output=True, text=True, timeout=5, check=False)
            report['user_manager'] = result.returncode == 0 and bool(result.stdout.strip())
        except (OSError, subprocess.TimeoutExpired):
            pass
    report['ready_for_probe'] = all(report[key] for key in
                                    ('cgroup_v2', 'systemd_run', 'systemctl', 'user_manager'))
    return report


def scope_command(unit, argv):
    if not SCOPE_RE.fullmatch(unit) or not argv:
        raise ValueError('Invalid probe command')
    # No shell, and no resource/sandbox settings that would alter GPU access.
    return ['systemd-run', '--user', '--scope', '--quiet', '--unit=' + unit, '--', *argv]


PROBE_FIELDS = ('same_cgroup', 'different_session', 'populated',
                'launcher_exited', 'descendant_alive')


def _process_snapshot(pid):
    """Read live proc identity; do not treat a zombie as a surviving child."""
    base = Path('/proc') / str(pid)
    stat = (base / 'stat').read_text().rsplit(')', 1)[1].split()
    return (stat[0], int(stat[1]), int(stat[19]),
            unified_path((base / 'cgroup').read_text()))


def _detached_child_snapshot():
    """Reap an intermediate launcher before inspecting its detached child.

    The child waits for pipe EOF, with a hard six-second self-exit deadline.
    Closing the observer's write end releases it even on exceptions or crashes.
    No signals, process adoption or unbounded waits.
    """
    reader, writer = os.pipe()
    try:
        code = (
            'import json,os,subprocess,sys; '
            'fd=int(sys.argv[1]); '
            'p=subprocess.Popen([sys.executable,"-c",'
            '"import select,sys; select.select([int(sys.argv[1])],[],[],6)",str(fd)],'
            'start_new_session=True,pass_fds=(fd,),stdin=subprocess.DEVNULL,'
            'stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL); '
            'print(json.dumps({"pid":p.pid,"launcher":os.getpid()}),flush=True)'
        )
        launcher = subprocess.run([sys.executable, '-c', code, str(reader)],
                                  pass_fds=(reader,), capture_output=True, text=True,
                                  timeout=3, check=True)
        reply = json.loads(launcher.stdout)
        pid, parent = reply['pid'], reply['launcher']
        if type(pid) is not int or type(parent) is not int or min(pid, parent) <= 1 or pid == parent:
            raise ValueError('Invalid detached child identity')
        before = _process_snapshot(pid)
        sid = os.getsid(pid)
        after = _process_snapshot(pid)
        alive = (before[0] not in ('Z', 'X', 'x') and after[0] not in ('Z', 'X', 'x')
                 and before[2:] == after[2:])
        return {'cgroup': after[3], 'different_session': sid == pid and sid != os.getsid(0),
                'launcher_exited': before[1] != parent and after[1] != parent,
                'descendant_alive': alive}
    finally:
        os.close(writer)
        os.close(reader)


def _child(unit):
    """Inspect a live detached descendant after its own launcher exits."""
    own = unified_path(Path('/proc/self/cgroup').read_text())
    directory = scope_path(own, unit)
    child = _detached_child_snapshot()
    report = {'same_cgroup': child['cgroup'] == own,
              'different_session': child['different_session'],
              'launcher_exited': child['launcher_exited'],
              'descendant_alive': child['descendant_alive'],
              'populated': populated(directory)}
    print(json.dumps(report))
    return 0 if all(report.values()) else 1


def smoke_probe(*, confirmed=False):
    if confirmed is not True:
        raise ValueError('Explicit confirmation required for scope probe')
    report = capability()
    if not report['ready_for_probe']:
        return {**report, 'scope_probe': 'unavailable'}
    unit = 'ai-model-lab-probe-' + uuid.uuid4().hex + '.scope'
    try:
        result = subprocess.run(scope_command(unit, [sys.executable,
                                str(Path(__file__).resolve()), '--child', unit]),
                                capture_output=True, text=True, timeout=15, check=False)
        if result.returncode:
            return {**report, 'scope_probe': 'failed', 'returncode': result.returncode}
        reply = json.loads(result.stdout)
        if not isinstance(reply, dict) or not all(reply.get(key) is True for key in
                PROBE_FIELDS):
            return {**report, 'scope_probe': 'failed'}
        return {**report, 'scope_probe': 'passed', **{key: reply[key] for key in
                PROBE_FIELDS}}
    except subprocess.TimeoutExpired:
        # Do not automatically retry or kill a named unit on an ambiguous result.
        return {**report, 'scope_probe': 'unconfirmed', 'unit': unit}
    except (OSError, ValueError, TypeError):
        return {**report, 'scope_probe': 'failed'}


def main(argv=None):
    parser = argparse.ArgumentParser(description='AI Model Lab cgroup v2 capability check')
    parser.add_argument('--probe', action='store_true')
    parser.add_argument('--confirm', action='store_true')
    parser.add_argument('--child', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.child:
        if not SCOPE_RE.fullmatch(args.child):
            parser.error('invalid probe scope')
        return _child(args.child)
    if args.probe and not args.confirm:
        parser.error('--probe requires --confirm')
    report = smoke_probe(confirmed=True) if args.probe else capability()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.probe:
        return 0 if report['scope_probe'] == 'passed' else 1
    return 0 if report['ready_for_probe'] else 1


if __name__ == '__main__':
    raise SystemExit(main())

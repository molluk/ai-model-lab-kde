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
import stat
import subprocess
import sys
import uuid

CGROUP_ROOT = Path('/sys/fs/cgroup')
SCOPE_RE = re.compile(r'ai-model-lab-probe-[0-9a-f]{32}\.scope\Z')
RUNTIME_SCOPE_RE = re.compile(r'ai-model-lab-runtime-[0-9a-f]{32}\.scope\Z')
LAUNCH_ID_RE = re.compile(r'[0-9a-f]{32}\Z')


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
    """Accept only an exact AI Model Lab scope, never a shared parent."""
    if not isinstance(unit, str) or not (SCOPE_RE.fullmatch(unit) or RUNTIME_SCOPE_RE.fullmatch(unit)):
        raise ValueError('Invalid AI Model Lab scope unit')
    path = PurePosixPath(raw)
    if not path.is_absolute() or '..' in path.parts or str(path) != raw or path.name != unit:
        raise ValueError('Cgroup does not identify the requested probe scope')
    root = root.resolve(strict=True)
    directory = (root / str(path).lstrip('/')).resolve(strict=True)
    if not directory.is_relative_to(root) or directory != root / str(path).lstrip('/') or directory.name != unit:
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


def _scope_argv(unit, argv):
    if (not isinstance(argv, (list, tuple)) or not argv
            or any(not isinstance(arg, str) or '\x00' in arg for arg in argv)
            or not argv[0] or argv[0].startswith('-')):
        raise ValueError('Invalid scope command')
    # No shell and no resource/sandbox settings that would alter GPU access.
    return ['systemd-run', '--user', '--scope', '--quiet', '--unit=' + unit, '--', *argv]


def scope_command(unit, argv):
    if not isinstance(unit, str) or not SCOPE_RE.fullmatch(unit):
        raise ValueError('Invalid probe unit')
    return _scope_argv(unit, argv)


def runtime_scope_unit(launch_id):
    if not isinstance(launch_id, str) or not LAUNCH_ID_RE.fullmatch(launch_id):
        raise ValueError('Invalid launch identity')
    return 'ai-model-lab-runtime-' + launch_id + '.scope'


def runtime_scope_plan(launch_id, argv, *, opted_in=False):
    """Pure builder for the future launcher; does not run any process.

    The caller must persist launch_id before dispatch and complete a real
    capability probe. Never fall back to a second start after uncertain dispatch.
    """
    if opted_in is not True:
        raise ValueError('Experimental scope launcher requires explicit opt-in')
    unit = runtime_scope_unit(launch_id)
    command = _scope_argv(unit, argv)
    command[5:5] = ['--property=KillMode=control-group', '--property=KillSignal=SIGTERM',
                    '--property=SendSIGKILL=no', '--property=SendSIGHUP=no']
    return {'launch_id': launch_id, 'unit': unit, 'argv': command}


def _boot_id():
    return str(uuid.UUID(Path('/proc/sys/kernel/random/boot_id').read_text().strip()))


def capture_scope_identity(unit, raw, root=CGROUP_ROOT):
    """Capture a boot-bound cgroup filesystem identity, not process ownership."""
    directory = scope_path(raw, unit, root)
    stat = directory.stat()
    if not directory.is_dir() or stat.st_ino <= 0:
        raise ValueError('Invalid cgroup directory')
    return {'unit': unit, 'cgroup': raw, 'boot_id': _boot_id(),
            'uid': os.getuid(), 'device': stat.st_dev, 'inode': stat.st_ino}


def scope_state(identity, root=CGROUP_ROOT):
    """Read-only identity check: uncertainty must never mean an empty scope.

    A missing directory is ambiguous, as is a reused path. This is not
    authorization to stop a scope, release a port or adopt a process.
    """
    try:
        if not isinstance(identity, dict) or type(identity.get('uid')) is not int:
            return 'unconfirmed'
        if identity['uid'] != os.getuid():
            return 'unconfirmed'
        recorded_boot = identity['boot_id']
        if str(uuid.UUID(recorded_boot)) != recorded_boot:
            return 'unconfirmed'
        if recorded_boot != _boot_id():
            return 'previous_boot'
        if (type(identity.get('device')) is not int or identity['device'] < 0
                or type(identity.get('inode')) is not int or identity['inode'] <= 0):
            return 'unconfirmed'
        current = capture_scope_identity(identity['unit'], identity['cgroup'], root)
        if current != identity:
            return 'unconfirmed'
        directory = scope_path(identity['cgroup'], identity['unit'], root)
        active = populated(directory)
        if capture_scope_identity(identity['unit'], identity['cgroup'], root) != identity:
            return 'unconfirmed'
        return 'populated' if active else 'empty'
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return 'unconfirmed'


def scope_invocation(identity, root=CGROUP_ROOT):
    """Corroborate a populated cgroup with its active systemd unit.

    Returns the invocation ID or None. This is diagnostic evidence only,
    not permission to stop or adopt the unit. No state is changed.
    """
    if scope_state(identity, root) != 'populated':
        return None
    unit = identity['unit']
    fields = ('Id', 'LoadState', 'ActiveState', 'ControlGroup', 'InvocationID')
    try:
        reply = subprocess.run(['systemctl', '--user', '--no-pager', 'show',
                                *('--property=' + key for key in fields), '--', unit],
                               capture_output=True, text=True, timeout=5, check=False)
        if reply.returncode:
            return None
        values = {}
        for line in reply.stdout.splitlines():
            key, sep, value = line.partition('=')
            if not sep or key not in fields or key in values:
                return None
            values[key] = value
        if (set(values) != set(fields) or values['Id'] != unit
                or values['LoadState'] != 'loaded' or values['ActiveState'] != 'active'
                or values['ControlGroup'] != identity['cgroup']):
            return None
        invocation = values['InvocationID']
        if not LAUNCH_ID_RE.fullmatch(invocation) or invocation == '0' * 32:
            return None
        if scope_state(identity, root) != 'populated':
            return None
        return invocation
    except (OSError, ValueError, TypeError, subprocess.TimeoutExpired):
        return None


def scope_stop_ready(identity, invocation, root=CGROUP_ROOT):
    """Verify the exact active transient scope and its graceful stop policy."""
    if (not isinstance(invocation, str) or not LAUNCH_ID_RE.fullmatch(invocation)
            or invocation == '0' * 32):
        return False
    try:
        unit = identity['unit']
        if not RUNTIME_SCOPE_RE.fullmatch(unit) or scope_state(identity, root) != 'populated':
            return False
        fields = ('Id', 'LoadState', 'ActiveState', 'ControlGroup', 'InvocationID',
                  'Transient', 'KillMode', 'KillSignal', 'SendSIGKILL', 'SendSIGHUP',
                  'Job', 'RequiredBy', 'RequisiteOf', 'BoundBy', 'ConsistsOf', 'PropagatesStopTo')
        reply = subprocess.run(['systemctl', '--user', '--no-pager', 'show',
                                *('--property=' + key for key in fields), '--', unit],
                               capture_output=True, text=True, timeout=5, check=False)
        if reply.returncode:
            return False
        values = {}
        for line in reply.stdout.splitlines():
            key, sep, value = line.partition('=')
            if not sep or key not in fields or key in values:
                return False
            values[key] = value
        return (set(values) == set(fields) and values['Id'] == unit
                and values['LoadState'] == 'loaded' and values['ActiveState'] == 'active'
                and values['ControlGroup'] == identity['cgroup'] and values['InvocationID'] == invocation
                and values['Transient'] == 'yes' and values['KillMode'] == 'control-group'
                and values['KillSignal'] in ('15', 'SIGTERM')
                and values['SendSIGKILL'] == 'no' and values['SendSIGHUP'] == 'no'
                and values['Job'] in ('', '0')
                and all(not values[key] for key in ('RequiredBy', 'RequisiteOf', 'BoundBy',
                                                    'ConsistsOf', 'PropagatesStopTo'))
                and scope_state(identity, root) == 'populated')
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.TimeoutExpired):
        return False


def request_scope_stop(identity, invocation, *, confirmed=False):
    """Submit exactly one graceful stop job; acceptance is not completion.

    Caller must have persisted a stop intent under the lifecycle lock.
    systemd's StopUnit is name-based, so verification is not an atomic
    compare-and-stop against an independent actor reusing that name.
    """
    if confirmed is not True:
        raise ValueError('Explicit scope stop confirmation required')
    if not scope_stop_ready(identity, invocation):
        raise RuntimeError('Scope stop identity or policy cannot be confirmed')
    try:
        reply = subprocess.run(['systemctl', '--user', '--no-pager', '--no-block',
                                '--job-mode=fail', 'stop', '--', identity['unit']],
                               capture_output=True, text=True, timeout=8, check=False)
        return 'requested' if reply.returncode == 0 else 'unconfirmed'
    except (OSError, subprocess.TimeoutExpired):
        return 'unconfirmed'


def _finished_cgroup(identity, root):
    """Empty or absent exact cgroup, never permission errors or reused paths."""
    if (not isinstance(identity, dict) or identity.get('boot_id') != _boot_id()
            or type(identity.get('uid')) is not int or identity['uid'] != os.getuid()
            or type(identity.get('device')) is not int or identity['device'] < 0
            or type(identity.get('inode')) is not int or identity['inode'] <= 0):
        return False
    unit = identity.get('unit')
    if not isinstance(unit, str) or not RUNTIME_SCOPE_RE.fullmatch(unit):
        return False
    raw = identity['cgroup']
    path = PurePosixPath(raw)
    if not path.is_absolute() or str(path) != raw or '..' in path.parts or path.name != unit:
        return False
    root = root.resolve(strict=True)
    if not (root / 'cgroup.controllers').is_file():
        return False
    directory = root
    for part in path.parts[1:]:
        directory = directory / part
        try:
            entry = directory.lstat()
        except FileNotFoundError:
            return True
        if not stat.S_ISDIR(entry.st_mode):
            return False
    return scope_state(identity, root) == 'empty'


def _inactive_scope_unit(identity, invocation):
    fields = ('Id', 'LoadState', 'ActiveState', 'SubState', 'ControlGroup', 'InvocationID', 'Job')
    reply = subprocess.run(['systemctl', '--user', '--no-pager', 'show',
                            *('--property=' + key for key in fields), '--', identity['unit']],
                           capture_output=True, text=True, timeout=5, check=False)
    if reply.returncode:
        return False
    values = {}
    for line in reply.stdout.splitlines():
        key, sep, value = line.partition('=')
        if not sep or key not in fields or key in values:
            return False
        values[key] = value
    return (set(values) == set(fields) and values['Id'] == identity['unit']
            and values['LoadState'] in ('loaded', 'not-found')
            and values['ActiveState'] == 'inactive' and values['SubState'] == 'dead'
            and values['ControlGroup'] in ('', identity['cgroup'])
            and values['InvocationID'] in ('', '0' * 32, invocation)
            and values['Job'] in ('', '0'))


def scope_finished(identity, invocation, root=CGROUP_ROOT):
    """Conservative, read-only proof of a checkpointed scope's completion.

    No unit is stopped or adopted. Require successful manager queries, even
    for a collected unit; manager errors are not evidence of absence.
    """
    if (not isinstance(invocation, str) or not LAUNCH_ID_RE.fullmatch(invocation)
            or invocation == '0' * 32):
        return False
    try:
        return (_finished_cgroup(identity, root)
                and _inactive_scope_unit(identity, invocation)
                and _finished_cgroup(identity, root)
                and _inactive_scope_unit(identity, invocation)
                and _finished_cgroup(identity, root))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.TimeoutExpired):
        return False


PROBE_FIELDS = ('same_cgroup', 'different_session', 'populated',
                'launcher_exited', 'descendant_alive', 'scope_identity_verified')


def _process_snapshot(pid):
    """Read live proc identity; do not treat a zombie as a surviving child."""
    base = Path('/proc') / str(pid)
    stat = (base / 'stat').read_text().rsplit(')', 1)[1].split()
    return (stat[0], int(stat[1]), int(stat[19]),
            unified_path((base / 'cgroup').read_text()))


def capture_process_scope(pid, unit, root=CGROUP_ROOT):
    """Read membership of a live process twice; no signals or ownership claim."""
    if type(pid) is not int or pid <= 1 or not isinstance(unit, str) or not RUNTIME_SCOPE_RE.fullmatch(unit):
        raise ValueError('Invalid runtime process scope')
    before = _process_snapshot(pid)
    identity = capture_scope_identity(unit, before[3], root)
    if scope_state(identity, root) != 'populated':
        raise RuntimeError('Runtime scope is not confirmed populated')
    after = _process_snapshot(pid)
    if before[0] in ('Z', 'X', 'x') or after[0] in ('Z', 'X', 'x') or before[2:] != after[2:]:
        raise RuntimeError('Runtime process identity changed')
    return identity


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
    identity = capture_scope_identity(unit, own)
    child = _detached_child_snapshot()
    report = {'same_cgroup': child['cgroup'] == own,
              'different_session': child['different_session'],
              'launcher_exited': child['launcher_exited'],
              'descendant_alive': child['descendant_alive'],
              'populated': populated(directory),
              'scope_identity_verified': scope_invocation(identity) is not None}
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

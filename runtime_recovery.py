"""Inspect and explicitly resolve checkpointed local runtime launch intents."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import core
import multi
import custom_services
import runtime_isolation

BUILTINS = ('llama', 'office', 'dreamteam', 'comfy', 'webui')


def record_ids(folder):
    names = {path.stem for path in folder.glob('*.json')}
    names.update(path.name[1:-len('.json.launch')]
                 for path in folder.glob('.*.json.launch'))
    return sorted(names)


def inventory():
    rows = []

    def add(kind, ident, path, verify):
        row = {'kind': kind, 'id': ident, 'state': 'no_record'}
        try:
            meta = core.runtime_record(path)
            pending = core.pending_launch(path)
            if pending:
                if 'scope_unit' in pending:
                    row['state'] = 'scope_pending'
                    identity = pending.get('scope_identity')
                    row['scope_phase'] = pending.get('scope_phase', 'unknown')
                    row['scope_state'] = 'unconfirmed'
                    row['can_cancel_prepared'] = core.scope_prepared(pending)
                    if isinstance(identity, dict):
                        row['scope_state'] = core.recorded_scope_state(pending)
                    if pending.get('scope_phase') == 'checkpointed':
                        row['can_record_scope'] = row['scope_state'] == 'populated'
                else:
                    row['state'] = 'launch_unconfirmed'
            elif not meta:
                return
            elif 'scope_unit' in meta:
                if not core.scope_record_reserved(meta):
                    row['state'] = 'stopped'
                    row['scope_state'] = 'previous_boot'
                else:
                    row['state'] = 'scope_recorded'
                    row['scope_phase'] = 'recorded'
                    row['scope_state'] = core.recorded_scope_state(meta)
                    if 'scope_stop' in meta:
                        row['scope_stop'] = meta['scope_stop'].get('state', 'unconfirmed') if isinstance(meta['scope_stop'], dict) else 'unconfirmed'
            elif meta.get('backend_kind') == 'strata-cli' and multi.launch_reserved(meta):
                row['state'] = 'launch_unconfirmed'
            elif verify(meta):
                row['state'] = 'owned'
            elif meta.get('backend_kind') == 'strata-cli' and meta.get('owner_id'):
                row['state'] = 'unconfirmed'
            else:
                remaining = core.remaining_session(meta)
                if remaining:
                    row['state'] = 'session_remaining'
                    row['remaining_pids'] = remaining
                elif meta.get('state') == 'stopped':
                    row['state'] = 'stopped'
                else:
                    row['state'] = 'not_verified'
            pid = meta.get('pid')
            if isinstance(pid, int) and not isinstance(pid, bool) and pid > 1:
                row['pid'] = pid
        except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
            row['state'] = 'record_error'
            row['error'] = type(exc).__name__
        rows.append(row)

    for ident in BUILTINS:
        add('service', ident, core.pid_file(ident),
            lambda meta, i=ident: core.same_process(core.verified(i), meta))
    for kind, folder, path_for, verify in (
            ('model', multi.INSTANCES, multi.meta_path, multi.owned),
            ('custom', custom_services.STATE_DIR, custom_services.meta_path, custom_services.owned)):
        try:
            names = record_ids(folder)
        except OSError:
            rows.append({'kind': kind, 'id': '', 'state': 'record_error'})
            continue
        for ident in names:
            try:
                path = path_for(ident)
            except ValueError:
                rows.append({'kind': kind, 'id': ident, 'state': 'record_error'})
                continue
            add(kind, ident, path, verify)
    return rows


def unresolved(rows):
    return [row for row in rows if row['state'] in ('launch_unconfirmed', 'unconfirmed', 'record_error', 'session_remaining', 'scope_pending', 'scope_recorded')]


def _target(kind, ident):
    if kind == 'model':
        return multi.meta_path(ident), multi.locked(), multi.owned
    if kind == 'custom':
        path = custom_services.meta_path(ident)
        return path, core.runtime_lock(path), custom_services.owned
    if kind == 'service' and ident in BUILTINS:
        path = core.pid_file(ident)
        return path, core.runtime_lock(path), lambda meta: bool(core.verify_service_record(ident, meta))
    raise ValueError('Unknown runtime kind or ID')


def session_members(session):
    return core.session_members(session)

def _release_scope_candidate(meta):
    """Require a valid checkpoint and a free recorded loopback TCP port."""
    if (meta.get('scope_phase') != 'recorded' or meta.get('state') != 'scope_recorded'
            or not core.scope_record_reserved(meta)
            or meta.get('boot_id') != core.boot_id()
            or meta.get('scope_unit') != runtime_isolation.runtime_scope_unit(meta.get('launch_id'))
            or not isinstance(meta.get('scope_identity'), dict)
            or meta['scope_identity'].get('unit') != meta['scope_unit']
            or meta['scope_identity'].get('boot_id') != meta['boot_id']):
        return False
    port = meta.get('port')
    if port is not None and (type(port) is not int or not 1024 <= port <= 65535):
        return False
    if not runtime_isolation.scope_finished(meta['scope_identity'], meta.get('scope_invocation')):
        return False
    return port is None or not core.port_open(port)


def _stop_scope_candidate(meta):
    if (meta.get('scope_phase') != 'recorded' or meta.get('state') != 'scope_recorded'
            or 'scope_stop' in meta or not core.scope_record_reserved(meta)
            or meta.get('boot_id') != core.boot_id()
            or meta.get('scope_unit') != runtime_isolation.runtime_scope_unit(meta.get('launch_id'))
            or not isinstance(meta.get('scope_identity'), dict)
            or meta['scope_identity'].get('unit') != meta['scope_unit']
            or meta['scope_identity'].get('boot_id') != meta['boot_id']):
        return False
    return runtime_isolation.scope_stop_ready(meta['scope_identity'], meta.get('scope_invocation'))


def _plan(kind, ident, path, verify):
    intent = core.pending_launch(path)
    if not intent:
        current = core.runtime_record(path)
        if 'scope_unit' in current:
            if _release_scope_candidate(current):
                action = 'release_finished_scope'
            elif _stop_scope_candidate(current):
                action = 'stop_scope'
            else:
                raise RuntimeError('Scope completion or stop policy cannot be confirmed; reservation retained')
            return {'kind': kind, 'id': ident, 'action': action,
                    'revision': core.runtime_revision(current)}
        raise RuntimeError('No unresolved local launch journal')
    if 'scope_unit' in intent:
        if intent.get('scope_phase') == 'checkpointed':
            candidate = core.scope_runtime_record(intent)
            current = core.runtime_record(path)
            if current != candidate:
                if (core.core_scope_prior_changed(path, intent) or verify(current)
                        or core.scope_record_reserved(current)
                        or (kind == 'model' and multi.launch_reserved(current))):
                    raise RuntimeError('Runtime record changed since scope launch')
            if _release_scope_candidate(candidate):
                return {'kind': kind, 'id': ident, 'action': 'release_finished_scope',
                        'revision': core.runtime_revision(intent)}
            if core.recorded_scope_state(candidate) != 'populated':
                raise RuntimeError('Scope invocation cannot be confirmed; reservation retained')
            return {'kind': kind, 'id': ident, 'action': 'record_scope',
                    'revision': core.runtime_revision(intent)}
        boot = core.boot_id()
        if (not core.scope_prepared(intent) or not boot or intent.get('boot_id') != boot
                or core.core_scope_prior_changed(path, intent)):
            raise RuntimeError('Scope launch requires separate recovery; reservation retained')
        current = core.runtime_record(path)
        if verify(current) or (kind == 'model' and multi.launch_reserved(current)):
            raise RuntimeError('A different runtime or reservation is present')
        return {'kind': kind, 'id': ident, 'action': 'cancel_prepared_scope',
                'revision': core.runtime_revision(intent)}
    candidate = intent.get('candidate')
    boot = core.boot_id()
    if not isinstance(candidate, dict) or not boot or intent.get('boot_id') != boot:
        raise RuntimeError('No checkpointed child identity for this boot; reboot or inspect manually')
    pid, ticks = candidate.get('pid'), candidate.get('ticks')
    if (type(pid) is not int or pid < 2 or type(ticks) is not int or ticks <= 0
            or candidate.get('boot_id') != boot or candidate.get('launch_id') != intent.get('launch_id')
            or not candidate.get('exe')):
        raise RuntimeError('Invalid checkpointed child identity')
    if kind == 'model' and (candidate.get('alias') != ident or candidate.get('backend_kind') == 'strata-cli'):
        raise RuntimeError('Checkpoint does not identify this local model')
    if kind == 'service' and candidate.get('service') != ident:
        raise RuntimeError('Checkpoint does not identify this service')
    current = core.runtime_record(path)
    if core.runtime_revision(current) != intent.get('prior_revision'):
        raise RuntimeError('Runtime record changed since launch; recovery cancelled')
    if verify(current) or (kind == 'model' and multi.launch_reserved(current)):
        raise RuntimeError('A different runtime or reservation is present')
    # Live adoption requires the same exact PID, ticks, executable and backend
    # ownership checks already used by normal runtime management.
    if core.start_ticks(pid) == ticks:
        if not verify(candidate) or os.getsid(pid) != pid:
            raise RuntimeError('Checkpointed process ownership cannot be confirmed')
        action = 'restore_record'
    else:
        # A missing stat due to permission/I/O failure is not confirmed exit.
        try:
            stat = (Path('/proc') / str(pid) / 'stat').read_text()
            actual = int(stat.rsplit(') ', 1)[1].split()[19])
            if actual == ticks:
                raise RuntimeError('Checkpointed process still exists')
        except (FileNotFoundError, ProcessLookupError):
            pass
        if session_members(pid):
            raise RuntimeError('Processes remain in the checkpointed session')
        port = intent.get('port')
        if port is not None and (type(port) is not int or not 1024 <= port <= 65535 or core.port_open(port)):
            raise RuntimeError('Checkpointed port is occupied or invalid')
        action = 'release_reservation'
    return {'kind': kind, 'id': ident, 'pid': pid, 'action': action,
            'revision': core.runtime_revision(intent)}


def resolution_plan(kind, ident):
    path, lock, verify = _target(kind, ident)
    with lock:
        return _plan(kind, ident, path, verify)


def resolve(kind, ident, expected_revision, expected_action, *, confirmed=False):
    if confirmed is not True:
        raise ValueError('Explicit recovery confirmation required')
    path, lock, verify = _target(kind, ident)
    with lock:
        plan = _plan(kind, ident, path, verify)
        if plan['revision'] != expected_revision or plan['action'] != expected_action:
            raise RuntimeError('Recovery plan changed; inspect and confirm again')
        intent = core.pending_launch(path)
        if plan['action'] == 'stop_scope':
            current = core.runtime_record(path)
            if intent or core.runtime_revision(current) != expected_revision or not _stop_scope_candidate(current):
                raise RuntimeError('Scope stop plan changed; reservation retained')
            # Write before dispatch. Any crash or uncertain result keeps the
            # record reserved and prohibits a second automatic stop request.
            marker = {'state': 'dispatching'}
            saved = {**current, 'scope_stop': marker}
            core.atomic_json(path, saved)
            result = runtime_isolation.request_scope_stop(current['scope_identity'],
                                                          current['scope_invocation'], confirmed=True)
            core.atomic_json(path, {**saved, 'scope_stop': {'state': result}})
            return {**plan, 'stop_result': result}
        if plan['action'] == 'release_finished_scope':
            current = core.runtime_record(path)
            if intent:
                if core.runtime_revision(intent) != expected_revision:
                    raise RuntimeError('Recovery journal changed')
                candidate = core.scope_runtime_record(intent)
                if current != candidate and core.core_scope_prior_changed(path, intent):
                    raise RuntimeError('Runtime record changed since scope launch')
                if not _release_scope_candidate(candidate):
                    raise RuntimeError('Scope completion cannot be confirmed; reservation retained')
                # Remove intent first. If interrupted, the identical committed
                # record remains reserved and can be released on the next plan.
                core.launch_journal(path).unlink()
                if current == candidate:
                    path.unlink()
            else:
                if core.runtime_revision(current) != expected_revision or not _release_scope_candidate(current):
                    raise RuntimeError('Scope completion cannot be confirmed; reservation retained')
                path.unlink()
            return plan
        if core.runtime_revision(intent) != expected_revision:
            raise RuntimeError('Recovery journal changed')
        if plan['action'] == 'record_scope':
            candidate = core.scope_runtime_record(intent)
            current = core.runtime_record(path)
            if current != candidate and core.core_scope_prior_changed(path, intent):
                raise RuntimeError('Runtime record changed since scope launch')
            if core.recorded_scope_state(candidate) != 'populated':
                raise RuntimeError('Scope invocation cannot be confirmed; reservation retained')
            if current != candidate:
                core.atomic_json(path, candidate)
            # If unlink fails, retry accepts only this exact deterministic record.
            core.launch_journal(path).unlink()
            return plan
        if plan['action'] == 'cancel_prepared_scope':
            # Only a pre-dispatch reservation under the same lifecycle lock.
            # Never use legacy finish or touch a process or runtime record.
            core.launch_journal(path).unlink()
            return plan
        if plan['action'] == 'restore_record':
            candidate = intent['candidate']
            # Pin the exact child during the final ownership recheck and commit.
            with core.process_handle(candidate, lambda: verify(candidate) and os.getsid(candidate['pid']) == candidate['pid']) as fd:
                if core.process_exited(fd):
                    raise RuntimeError('Checkpointed process exited during recovery')
                core.atomic_json(path, candidate)
        core.finish_local_launch(path, intent['launch_id'])
        return plan


def main(argv=None):
    parser = argparse.ArgumentParser(description='AI Model Lab runtime recovery')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--plan', nargs=2, metavar=('KIND', 'ID'))
    group.add_argument('--apply', nargs=2, metavar=('KIND', 'ID'))
    parser.add_argument('--revision')
    parser.add_argument('--action', choices=('restore_record', 'release_reservation', 'cancel_prepared_scope', 'record_scope', 'release_finished_scope', 'stop_scope'))
    parser.add_argument('--confirm', action='store_true')
    args = parser.parse_args(argv)
    try:
        if args.plan:
            result = resolution_plan(*args.plan)
        elif args.apply:
            if not args.revision or not args.action or not args.confirm:
                parser.error('--apply requires --revision, --action and --confirm')
            result = resolve(*args.apply, args.revision, args.action, confirmed=args.confirm)
        else:
            rows = inventory()
            print(json.dumps(rows, ensure_ascii=False, indent=2))
            return 1 if unresolved(rows) else 0
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        import sys
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())

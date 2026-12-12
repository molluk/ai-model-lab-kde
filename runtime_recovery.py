"""Read-only inventory of saved runtime records; never adopts unknown processes."""
from __future__ import annotations
import core
import multi
import custom_services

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
                row['state'] = 'launch_unconfirmed'
            elif not meta:
                return
            elif meta.get('backend_kind') == 'strata-cli' and multi.launch_reserved(meta):
                row['state'] = 'launch_unconfirmed'
            elif verify(meta):
                row['state'] = 'owned'
            elif meta.get('backend_kind') == 'strata-cli' and meta.get('owner_id'):
                row['state'] = 'unconfirmed'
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
    return [row for row in rows if row['state'] in ('launch_unconfirmed', 'unconfirmed', 'record_error')]


def main():
    import json
    rows = inventory()
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 1 if unresolved(rows) else 0


if __name__ == '__main__':
    raise SystemExit(main())

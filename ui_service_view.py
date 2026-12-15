"""Read-only presentation helpers for service and media workspaces."""


def runtime_summary(snapshot, stale=False):
    if stale or not isinstance(snapshot, dict):
        return None
    active = [row for row in snapshot.values()
              if isinstance(row, dict) and row.get('managed') is True and row.get('alive') is True]
    return {'active': len(active),
            'ready': sum(row.get('state') == 'running' for row in active),
            'starting': sum(row.get('state') == 'starting' for row in active)}


def service_counts(ids, states, busy=(), stale=False):
    counts = dict(running=0, stopped=0, external=0, busy=0, unknown=0)
    for sid in dict.fromkeys(ids):
        state = 'busy' if sid in busy else ('unknown' if stale else states.get(sid))
        counts[state if state in ('running', 'stopped', 'external', 'busy') else 'unknown'] += 1
    return counts


def service_display_state(sid, states, busy=(), stale=False):
    if sid in busy:
        return 'busy'
    value = states.get(sid)
    return value if not stale and value in ('running', 'stopped', 'external') else 'unknown'

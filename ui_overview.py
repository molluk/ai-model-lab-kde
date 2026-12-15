"""Read-only overview projection from existing monitor snapshots."""
import math


def _dict(value):
    return value if isinstance(value, dict) else {}


def _number(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        return None
    return float(value)


def _pair(used, total):
    used, total = _number(used), _number(total)
    return (used, total) if used is not None and total and used <= total else None


def project(snapshot, *, runtime_stale=False, resource_errors=(), service_errors=(),
            service_stale=False):
    """Unknown and stale values stay unknown. GPU memory remains per device."""
    snapshot = _dict(snapshot)
    states = snapshot.get('states')
    running = None
    if isinstance(states, dict) and not runtime_stale:
        running = sorted(alias for alias, row in states.items()
                         if isinstance(alias, str) and _dict(row).get('managed') is True
                         and _dict(row).get('alive') is True
                         and _dict(row).get('state') == 'running')
    gpus = []
    raw_gpus = snapshot.get('gpus')
    if isinstance(raw_gpus, list) and 'gpus' not in resource_errors:
        for row in raw_gpus:
            if not isinstance(row, dict):
                continue
            pair = _pair(row.get('vram'), row.get('vram_total'))
            util = _number(row.get('gpu'))
            gpus.append({'index': row.get('index'), 'memory': pair,
                         'util': util if util is not None and util <= 100 else None,
                         'temp': _number(row.get('temp'))})
    ram = _dict(snapshot.get('ram'))
    memory = None if 'ram' in resource_errors else _pair(ram.get('ram'), ram.get('ram_total'))
    services = {}
    if not service_stale and 'builtins' not in service_errors:
        for sid, state in _dict(snapshot.get('builtins')).items():
            if state in ('running', 'external', 'stopped'):
                services[sid] = state
    return {'running': running, 'gpus': gpus, 'ram': memory, 'services': services}

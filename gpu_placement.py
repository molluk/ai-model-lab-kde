"""EXP-10f2: advisory, fixed-UUID memory demand from repeated observations."""
from __future__ import annotations

import re


def _int(value, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError('invalid memory or count')
    return value


def _inventory(value):
    if not isinstance(value, dict) or not value:
        raise ValueError('missing GPU inventory')
    result = {}
    indices = set()
    for uuid, row in value.items():
        if not isinstance(uuid, str) or not re.fullmatch(r'GPU-[A-Za-z0-9-]+', uuid) or not isinstance(row, dict):
            raise ValueError('invalid GPU inventory')
        index = _int(row.get('index'))
        total = _int(row.get('total_mib'), 1)
        used = _int(row.get('used_mib'))
        if used > total or index in indices:
            raise ValueError('invalid GPU inventory')
        indices.add(index)
        result[uuid] = (total, used)
    return result


def _trial(summary):
    if (summary.get('status') != 'completed' or summary.get('started_by_benchmark') is not True
            or summary.get('shutdown_status') != 'stopped'):
        raise ValueError('runtime lifecycle not confirmed')
    start = _inventory(summary.get('gpu_inventory_start'))
    evidence = summary.get('gpu_process_telemetry')
    if not isinstance(evidence, dict) or (evidence.get('schema_version') != 1
            or evidence.get('scope') != 'owned_compute_tree_after_readiness'
            or evidence.get('status') != 'observed' or evidence.get('inventory_consistent') is not True
            or evidence.get('truncated') is not False):
        raise ValueError('incomplete process observations')
    count = _int(evidence.get('samples'), 2)
    devices = evidence.get('devices')
    if evidence.get('valid_samples') != count or not isinstance(devices, dict) or set(devices) != set(start):
        raise ValueError('incomplete GPU coverage')
    demand = {}
    observed = []
    for uuid, (total, baseline) in start.items():
        row = devices[uuid]
        if not isinstance(row, dict) or row.get('samples') != count or row.get('total_mib') != total:
            raise ValueError('GPU capacity or coverage changed')
        device_peak = _int(row.get('device_peak_mib'))
        process_peak = _int(row.get('process_peak_mib'))
        if max(device_peak, process_peak) > total:
            raise ValueError('invalid GPU peak')
        if process_peak:
            observed.append(uuid)
        demand[uuid] = {'total_mib': total, 'required_delta_mib': max(0, device_peak - baseline, process_peak),
                        'observed_device_peak_mib': device_peak, 'observed_process_peak_mib': process_peak}
    if not observed or evidence.get('observed_gpu_uuids') != sorted(observed):
        raise ValueError('unknown process placement')
    from benchmark_experiments import placement_spec
    profile = summary.get('profile') or {}
    if not isinstance(profile, dict):
        raise ValueError('invalid profile snapshot')
    # Old/defaulted optional values appear as null in the report snapshot.
    spec = placement_spec({k: v for k, v in profile.items() if v is not None})
    if (spec is None and summary.get('explicit_gpu_placement') is not None
            or spec is not None and (summary.get('explicit_gpu_placement') != spec
                                     or sorted(spec['gpu_uuids']) != sorted(observed))):
        raise ValueError('requested GPU placement was not observed')
    return demand, sorted(observed)


def check_vector(vector, current, reserve_mib=1024):
    """Recheck a derived vector against a fresh inventory; never authorize launch."""
    if not 256 <= _int(reserve_mib) <= 65536:
        raise ValueError('invalid reserve')
    now = _inventory(current)
    if not isinstance(vector, dict) or set(vector) != set(now):
        raise ValueError('physical GPU set changed')
    result = {}
    for uuid, row in vector.items():
        total, used = now[uuid]
        if not isinstance(row, dict) or row.get('total_mib') != total:
            raise ValueError('GPU capacity changed')
        delta = _int(row.get('required_delta_mib'))
        peak = _int(row.get('observed_device_peak_mib'))
        process = _int(row.get('observed_process_peak_mib'))
        if max(delta, peak, process) > total or delta < process:
            raise ValueError('invalid GPU demand')
        projected = max(peak, used + delta)
        headroom = total - projected
        # An unobserved GPU with no measured increase is informational only.
        required = delta > 0 or process > 0
        result[uuid] = dict(row, current_used_mib=used, projected_peak_mib=projected,
                            headroom_mib=headroom, reserve_required=required,
                            fits=(headroom >= reserve_mib) if required else None)
    return {'status': 'observed_demand_fits' if all(r['fits'] is not False for r in result.values())
            else 'insufficient_vram', 'devices': result}


def assess_queue(items, ranking, *, current, reserve_mib=1024):
    """Quality-first advisory per variant, not a winner or migration plan."""
    out = {'schema_version': 1, 'policy': 'fixed_uuid_observed_demand_v1', 'advisory_only': True,
           'startup_peak_verified': False, 'reserve_mib': reserve_mib, 'current_inventory': current,
           'status': 'insufficient_evidence', 'variants': {}}
    if (ranking.get('policy') != 'repeated_quality_pareto_v1' or ranking.get('reasons')
            or not ranking.get('fronts')):
        return out
    try:
        _inventory(current)
        if not 256 <= _int(reserve_mib) <= 65536:
            return out
    except ValueError:
        return out
    for name, quality in ranking['variants'].items():
        row = out['variants'][name] = {'status': 'excluded_quality'}
        repeats = quality.get('expected')
        if (type(repeats) is not int or repeats < 2 or quality.get('quality_passes') != repeats
                or quality.get('quality_consistent') is not True):
            continue
        try:
            runs = [s for n, s, _ in items if n == name]
            if len(runs) != repeats:
                raise ValueError('missing repetitions')
            vector, placement = _trial(runs[0])
            for run in runs[1:]:
                other, observed = _trial(run)
                if observed != placement or set(other) != set(vector):
                    raise ValueError('observed placement changed between repetitions')
                for uuid, demand in vector.items():
                    if demand['total_mib'] != other[uuid]['total_mib']:
                        raise ValueError('GPU capacity changed between repetitions')
                    for key in ('required_delta_mib', 'observed_device_peak_mib', 'observed_process_peak_mib'):
                        demand[key] = max(demand[key], other[uuid][key])
            row.update(check_vector(vector, current, reserve_mib), observed_gpu_uuids=placement)
        except ValueError as exc:
            row.update(status='insufficient_evidence', reason=str(exc))
    if any(row['status'] in ('observed_demand_fits', 'insufficient_vram') for row in out['variants'].values()):
        out['status'] = 'assessed'
    return out

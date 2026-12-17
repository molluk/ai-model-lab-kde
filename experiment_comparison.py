"""Conservative, read-only comparison of Benchmark v2 quality evidence."""

import math
import statistics

SCORED = ('code_16384', 'logs', 'qa_logic_instructions', 'text_4096', 'tool_calling')
CONCLUSIVE_KOTLIN = {'PASS', 'RUNTIME_FAILED'}
PROFILE_IDENTITY = ('path', 'match', 'mmproj', 'gpu', 'backend', 'sampling',
                    'jinja', 'reasoning_off', 'thinking_off', 'extra_args')


def _dict(value):
    return value if isinstance(value, dict) else {}


def compare(first, second):
    """Never infer quality from throughput or a skipped/unfinished test."""
    a, b = (_dict(r.get('summary')) for r in (first, second))
    reasons = []
    if any(r.get('kind') != 'benchmark_v2' for r in (first, second)):
        reasons.append('different_kind')
    if not first.get('alias') or first.get('alias') != second.get('alias'):
        reasons.append('different_model')
    if any(r.get('status') != 'completed' or s.get('status') != 'completed'
           for r, s in ((first, a), (second, b))):
        reasons.append('incomplete_run')
    if any(s.get('started_by_benchmark') is not True for s in (a, b)):
        reasons.append('reused_runtime')
    if any(s.get('shutdown_status') not in ('stopped', 'already_stopped', 'already_exited') for s in (a, b)):
        reasons.append('incomplete_run')
    ca, cb = (_dict(s.get('comparison_conditions')) for s in (a, b))
    required = ('runner_sha256', 'arguments', 'host', 'base_fingerprint')
    if any(not c.get(k) for c in (ca, cb) for k in required):
        reasons.append('missing_conditions')
    elif any(ca[k] != cb[k] for k in required):
        reasons.append('different_conditions')
    pa, pb = (_dict(s.get('profile')) for s in (a, b))
    if not pa.get('path') and not pa.get('match'):
        reasons.append('missing_profile')
    elif any(pa.get(k) != pb.get(k) for k in PROFILE_IDENTITY):
        reasons.append('different_profile')
    ba, bb = (_dict(s.get('backend')) for s in (a, b))
    native = any(x.get('kind') == 'strata-cli' for x in (ba, bb))
    if native:
        def verified(backend):
            engine = _dict(backend.get('engine_identity'))
            digest = engine.get('sha256')
            return (backend.get('kind') == 'strata-cli' and backend.get('engine_verified') is True
                    and all(backend.get(k) for k in ('id', 'server_bin', 'version'))
                    and isinstance(digest, str) and len(digest) == 64
                    and all(c in '0123456789abcdef' for c in digest)
                    and isinstance(engine.get('path'), str) and engine['path'].startswith('/')
                    and engine.get('release') == backend['version'])
        if not all(verified(x) for x in (ba, bb)):
            reasons.append('missing_backend')
        elif any(ba.get(k) != bb.get(k) for k in ('id', 'server_bin', 'version', 'engine_identity')):
            reasons.append('different_backend')
        elif not a.get('api_alias') or a.get('api_alias') != b.get('api_alias'):
            reasons.append('different_model')
        else:
            # STRATA launch parameters (KV, MTP, PLE, etc.) are the experiment,
            # not backend identity. Model family, quant and data root must match.
            la, lb = (_dict(x.get('strata_launch')) for x in (ba, bb))
            if any(not la.get(k) or la.get(k) != lb.get(k) for k in ('family', 'model', 'data_dir')):
                reasons.append('different_profile')
    elif any(not x.get(k) for x in (ba, bb) for k in ('id', 'server_bin', 'version')):
        reasons.append('missing_backend')
    elif any(x in str(backend['version']).lower() for backend in (ba, bb)
             for x in ('ошибка', 'не удалось', 'strata', 'unknown')):
        reasons.append('missing_backend')
    elif ba != bb:
        reasons.append('different_backend')
    sa, sb = (_dict(s.get('suites')) for s in (a, b))
    rows = []
    ka, kb = (_dict(s.get('kotlin_di')) for s in (sa, sb))
    left, right = ka.get('status'), kb.get('status')
    rows.append(('kotlin_di', left, right))
    if left not in CONCLUSIVE_KOTLIN or right not in CONCLUSIVE_KOTLIN:
        reasons.append('incomplete_quality')
    elif any(k.get('compiled') is not True or
             (k.get('runtime_passed') is not (k['status'] == 'PASS')) or
             k.get('runtime_status') != ('PASS' if k['status'] == 'PASS' else 'FAIL')
             for k in (ka, kb)):
        reasons.append('incomplete_quality')
    directions = []
    if left in CONCLUSIVE_KOTLIN and right in CONCLUSIVE_KOTLIN:
        directions.append(int(right == 'PASS') - int(left == 'PASS'))
    optional_vision = any(_dict(s.get('vision')).get('status') not in (None, 'NA', 'NOT_REQUESTED')
                          for s in (sa, sb))
    for key in (SCORED + ('vision',) if optional_vision else SCORED):
        x, y = (_dict(s.get(key)) for s in (sa, sb))
        rows.append((key, x.get('status'), y.get('status')))
        def valid(z):
            p, t = z.get('passed'), z.get('total')
            return (z.get('status') in ('PASS', 'FAIL') and type(p) is int
                    and type(t) is int and 0 <= p <= t and t > 0
                    and (z['status'] != 'PASS' or p == t))
        if not valid(x) or not valid(y) or x['total'] != y['total']:
            reasons.append('incomplete_quality')
            continue
        # Prefer strict PASS to a malformed full-score response.
        directions.append(((y['status'] == 'PASS', y['passed']) > (x['status'] == 'PASS', x['passed']))
                          - ((y['status'] == 'PASS', y['passed']) < (x['status'] == 'PASS', x['passed'])))
    la, lb = (_dict(s.get('long_context')) for s in (sa, sb))
    requested_long = any(_dict(c.get('arguments')).get('long_context_max', 0) for c in (ca, cb))
    if requested_long or any(c.get('status') not in (None, 'NOT_REQUESTED') for c in (la, lb)):
        ta, tb = (c.get('tiers') for c in (la, lb))
        if not isinstance(ta, list) or not isinstance(tb, list) or not ta or len(ta) != len(tb):
            reasons.append('incomplete_long_context')
        else:
            for x, y in zip(ta, tb):
                x, y = _dict(x), _dict(y)
                tier = x.get('target_context')
                rows.append((f'long_context_{tier}', x.get('status'), y.get('status')))
                def verified(z):
                    p, t = z.get('passed'), z.get('total')
                    actual = z.get('actual_input_tokens')
                    low, high = z.get('minimum_input_tokens'), z.get('target_input_tokens')
                    return (z.get('status') in ('PASS', 'FAIL') and type(p) is int
                            and type(t) is int and 0 <= p <= t and t > 0
                            and (z['status'] != 'PASS' or p == t)
                            and all(type(v) is int for v in (actual, low, high))
                            and 0 < low <= actual <= high)
                if (tier != y.get('target_context') or not verified(x) or not verified(y)
                        or x['total'] != y['total'] or x['target_input_tokens'] != y['target_input_tokens']
                        or abs(x['actual_input_tokens'] - y['actual_input_tokens']) > .05 * x['target_input_tokens']
                        or x.get('prompt_sha256') != y.get('prompt_sha256')
                        or not x.get('prompt_sha256')):
                    reasons.append('incomplete_long_context')
                    continue
                directions.append(((y['status'] == 'PASS', y['passed']) > (x['status'] == 'PASS', x['passed']))
                                  - ((y['status'] == 'PASS', y['passed']) < (x['status'] == 'PASS', x['passed'])))
    if reasons:
        verdict = 'not_comparable'
    elif any(d > 0 for d in directions) and any(d < 0 for d in directions):
        verdict = 'tradeoff'
    elif any(d > 0 for d in directions):
        verdict = 'b_quality'
    elif any(d < 0 for d in directions):
        verdict = 'a_quality'
    else:
        verdict = 'equal_quality'
    return {'verdict': verdict, 'reasons': list(dict.fromkeys(reasons)), 'rows': rows}


def rank_queue(items, *, completed):
    """Quality Pareto fronts for a fully comparable queue, never auto-apply.

    items are (name, model summary) pairs from this invocation, not arbitrary
    paths or cached reports. Equal quality and conflicting strengths stay tied.
    """
    records = [{'kind': 'benchmark_v2', 'alias': summary.get('alias'),
                'status': summary.get('status'), 'summary': summary}
               for _, summary in items]
    names = [name for name, _ in items]
    result = {'schema_version': 1, 'policy': 'quality_pareto_v1',
              'status': 'insufficient_evidence', 'fronts': [], 'pairs': [],
              'candidate': None, 'reasons': []}
    if not completed:
        result['reasons'].append('incomplete_queue')
    if len(items) < 2:
        result['reasons'].append('too_few_variants')
    if len(set(names)) != len(names):
        result['reasons'].append('duplicate_variant')
    if result['reasons']:
        return result
    dominates = {i: set() for i in range(len(items))}
    for i, first in enumerate(records):
        for j in range(i + 1, len(records)):
            comparison = compare(first, records[j])
            verdict = comparison['verdict']
            result['pairs'].append({'a': names[i], 'b': names[j], 'verdict': verdict,
                                    'reasons': comparison['reasons']})
            if verdict == 'not_comparable':
                result['reasons'].extend(comparison['reasons'])
            elif verdict == 'a_quality':
                dominates[i].add(j)
            elif verdict == 'b_quality':
                dominates[j].add(i)
    if result['reasons']:
        result['reasons'] = list(dict.fromkeys(result['reasons']))
        return result
    remaining = set(range(len(items)))
    while remaining:
        dominated = set().union(*(dominates[i] & remaining for i in remaining))
        front = sorted(remaining - dominated)
        if not front:
            result['fronts'] = []
            result['reasons'] = ['inconsistent_comparison']
            return result
        result['fronts'].append([names[i] for i in front])
        remaining.difference_update(front)
    if len(result['fronts'][0]) != 1:
        result['status'] = 'tied_or_tradeoff'
        return result
    winner = result['fronts'][0][0]
    suites = _dict(items[names.index(winner)][1].get('suites'))
    if (any(_dict(suites.get(k)).get('status') != 'PASS' for k in ('kotlin_di', *SCORED))
            or _dict(suites.get('vision')).get('status') not in (None, 'NA', 'NOT_REQUESTED', 'PASS')
            or _dict(suites.get('long_context')).get('status') not in (None, 'NOT_REQUESTED', 'PASS')):
        result['status'] = 'quality_leader_with_failures'
        return result
    result['status'] = 'candidate_for_retest'
    result['candidate'] = winner
    return result


def repeated_metrics(rows, *, expected=None):
    """Describe measured samples, not confidence intervals or extrapolations."""
    output = {}
    for key in ('generation_tps', 'prompt_tps', 'vram_peak_mib', 'ram_peak_gib',
                'temperature_peak_c', 'power_avg_w', 'verified_context_tokens'):
        values = [row.get(key) for row in rows]
        values = [v for v in values if type(v) in (int, float) and math.isfinite(v) and v >= 0]
        output[key] = {'n': len(values), 'expected': len(rows) if expected is None else expected,
                       'median': statistics.median(values) if values else None,
                       'min': min(values) if values else None,
                       'max': max(values) if values else None,
                       'stdev': statistics.stdev(values) if len(values) > 1 else None}
    return output


def rank_repeated(items, *, completed, repeats, names):
    """Conservative cross-run dominance. All comparisons must be conclusive."""
    groups = {name: [] for name in names}
    output = {'schema_version': 1, 'policy': 'repeated_quality_pareto_v1',
              'status': 'insufficient_evidence', 'fronts': [], 'candidate': None,
              'pairs': [], 'reasons': [], 'variants': {}}
    for name, summary, metrics in items:
        if name not in groups:
            output['reasons'].append('unknown_variant')
            continue
        groups[name].append((summary, metrics))
    def record(summary):
        return {'kind': 'benchmark_v2', 'alias': summary.get('alias'),
                'status': summary.get('status'), 'summary': summary}
    def all_pass(summary):
        suites = _dict(summary.get('suites'))
        return (all(_dict(suites.get(k)).get('status') == 'PASS' for k in ('kotlin_di', *SCORED))
                and _dict(suites.get('vision')).get('status') in (None, 'NA', 'NOT_REQUESTED', 'PASS')
                and _dict(suites.get('long_context')).get('status') in (None, 'NOT_REQUESTED', 'PASS'))
    if len(groups) != len(names):
        output['reasons'].append('duplicate_variant')
    for name, runs in groups.items():
        successful = [(s, m) for s, m in runs if s.get('status') == 'completed']
        records = [record(s) for s, _ in successful]
        if runs and any(s.get('profile') != runs[0][0].get('profile') for s, _ in runs):
            output['reasons'].append('variant_changed_between_rounds')
        rounds = [s.get('queue_round') for s, _ in runs]
        if any(x is not None for x in rounds) and (any(type(x) is not int or not 1 <= x <= repeats for x in rounds) or len(set(rounds)) != len(rounds)):
            output['reasons'].append('invalid_round_identity')
        verdicts = [compare(a, b) for i, a in enumerate(records) for b in records[i+1:]]
        for verdict in verdicts:
            if verdict['verdict'] == 'not_comparable':
                output['reasons'].extend(verdict['reasons'])
        output['variants'][name] = {
            'runs': len(successful), 'attempted': len(runs), 'expected': repeats,
            'quality_passes': sum(all_pass(s) for s, _ in successful),
            'quality_consistent': (len(successful) == repeats and all(v['verdict'] == 'equal_quality' for v in verdicts)),
            'metrics': repeated_metrics([m for _, m in successful], expected=repeats)}
    if not completed or repeats < 2 or len(groups) < 2 or any(len(g) != repeats for g in groups.values()) or any(v['runs'] != repeats for v in output['variants'].values()):
        output['reasons'].append('incomplete_repetitions')
    if output['reasons']:
        output['reasons'] = list(dict.fromkeys(output['reasons']))
        return output
    dominates = {name: set() for name in groups}
    for i, a in enumerate(names):
        for b in names[i+1:]:
            verdicts = [compare(record(x), record(y)) for x, _ in groups[a] for y, _ in groups[b]]
            values = [v['verdict'] for v in verdicts]
            for v in verdicts:
                if v['verdict'] == 'not_comparable':
                    output['reasons'].extend(v['reasons'])
            counts = {v: values.count(v) for v in sorted(set(values))}
            output['pairs'].append({'a': a, 'b': b, 'verdict_counts': counts})
            # Strict in every cross-pair; a single lucky run cannot dominate.
            if all(v == 'a_quality' for v in values):
                dominates[a].add(b)
            elif all(v == 'b_quality' for v in values):
                dominates[b].add(a)
    if output['reasons']:
        output['reasons'] = list(dict.fromkeys(output['reasons']))
        return output
    remaining = set(names)
    while remaining:
        dominated = set().union(*(dominates[n] & remaining for n in remaining))
        front = [n for n in names if n in remaining and n not in dominated]
        if not front:
            output['fronts'] = []
            output['reasons'] = ['inconsistent_comparison']
            return output
        output['fronts'].append(front)
        remaining.difference_update(front)
    if len(output['fronts'][0]) != 1:
        output['status'] = 'tied_or_tradeoff'
        return output
    winner = output['fronts'][0][0]
    evidence = output['variants'][winner]
    if evidence['quality_passes'] != repeats or not evidence['quality_consistent']:
        output['status'] = 'quality_leader_with_failures'
        return output
    output['status'] = 'stable_quality_candidate'
    output['candidate'] = winner
    return output


# EXP-10d: a separate, read-only decision. Quality ranking remains unchanged.
def _positive(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def _gpu_snapshot(value):
    value = _dict(value)
    used, total = value.get('used_mib'), value.get('total_mib')
    return (isinstance(value.get('uuid'), str) and value['uuid'].startswith('GPU-')
            and _positive(total) and type(used) in (int, float)
            and math.isfinite(used) and 0 <= used <= total)


def _speed_evidence(summary):
    """Uniform end-to-end metric, never a mix of server and wall timing."""
    speed = _dict(_dict(summary.get('suites')).get('speed'))
    args = _dict(_dict(summary.get('comparison_conditions')).get('arguments'))
    expected = args.get('speed_repeats')
    runs = speed.get('runs')
    if (speed.get('status') != 'completed' or type(expected) is not int
            or expected < 1 or not isinstance(runs, list) or len(runs) != expected):
        return None
    evidence = []
    for run in runs:
        run = _dict(run)
        inp, out, elapsed = (run.get(k) for k in ('input_tokens', 'output_tokens', 'elapsed_s'))
        if (run.get('status') != 'OK' or run.get('finish_reason') not in ('stop', 'length')
                or type(inp) is not int or inp <= 0 or type(out) is not int or out <= 0
                or not _positive(elapsed)):
            return None
        evidence.append((inp, out, run['finish_reason'], out / elapsed))
    return evidence


def select_configuration(items, ranking, *, current_gpu, reserve_mib=1024):
    """Choose only stable all-PASS variants that fit measured single-GPU budget.

    A recommendation is a report-time observation, not an allocation guarantee.
    Unknown evidence blocks selection; known quality/resource failures exclude.
    """
    result = {'schema_version': 1, 'policy': 'quality_stability_vram_wall_v1',
              'status': 'insufficient_evidence', 'candidate': None, 'reasons': [],
              'reserve_mib': reserve_mib, 'current_gpu': current_gpu,
              'speed_metric': 'completion_tokens_per_wall_second',
              'speed_margin': 0.05, 'max_speed_ratio': 1.25, 'variants': {}}
    def stop(reason, status='insufficient_evidence'):
        result['reasons'].append(reason)
        result['status'] = status
        return result
    if (ranking.get('policy') != 'repeated_quality_pareto_v1'
            or ranking.get('reasons') or not ranking.get('fronts')):
        return stop('comparable_repetitions_required')
    if not _gpu_snapshot(current_gpu):
        return stop('current_gpu_unavailable')
    if type(reserve_mib) is not int or not 256 <= reserve_mib <= 65536:
        return stop('invalid_reserve')
    available = current_gpu['total_mib'] - reserve_mib
    groups = {name: [] for name in ranking['variants']}
    for name, summary, _ in items:
        if name not in groups:
            return stop('unknown_variant')
        groups[name].append(summary)
    feasible = {}
    workloads = []
    unknown = False
    for name, runs in groups.items():
        quality = ranking['variants'][name]
        row = result['variants'][name] = {'status': 'excluded_quality'}
        if (quality['quality_passes'] != quality['expected'] or not quality['quality_consistent']
                or any(any(_dict(t).get('status') != 'PASS' for t in
                           (_dict(_dict(s.get('suites')).get('long_context')).get('tiers') or []))
                       for s in runs)):
            continue
        projected = []
        required_deltas = []
        speeds = []
        for summary in runs:
            if any(_dict(summary.get('profile')).get(key) is not None for key in
                   ('placement_gpus', 'placement_split_mode', 'placement_tensor_split')):
                row['status'] = 'missing_placement_evidence'
                unknown = True
                break
            process_peak = 0
            device_peak = 0
            if 'gpu_process_telemetry' in summary:
                evidence = _dict(summary['gpu_process_telemetry'])
                devices = _dict(evidence.get('devices'))
                device = _dict(devices.get(current_gpu['uuid']))
                count = evidence.get('samples')
                process_peak, device_peak = device.get('process_peak_mib'), device.get('device_peak_mib')
                if (evidence.get('status') != 'observed' or evidence.get('schema_version') != 1
                        or evidence.get('scope') != 'owned_compute_tree_after_readiness'
                        or evidence.get('inventory_consistent') is not True
                        or evidence.get('truncated') is not False
                        or type(count) is not int or count < 2
                        or evidence.get('valid_samples') != count or device.get('samples') != count
                        or evidence.get('observed_gpu_uuids') != [current_gpu['uuid']]
                        or set(devices) != {current_gpu['uuid']}
                        or device.get('total_mib') != current_gpu['total_mib']
                        or not _positive(process_peak) or process_peak > current_gpu['total_mib']
                        or not _positive(device_peak) or device_peak > current_gpu['total_mib']):
                    row['status'] = 'missing_placement_evidence'
                    unknown = True
                    break
            start = summary.get('gpu_resource_start')
            hw = _dict(summary.get('hardware'))
            peak = _dict(hw.get('vram_mib'))
            total = _dict(hw.get('vram_total_mib'))
            if (not _gpu_snapshot(start) or start['uuid'] != current_gpu['uuid']
                    or start['total_mib'] != current_gpu['total_mib']
                    or type(hw.get('samples')) is not int or hw['samples'] < 2
                    or peak.get('n') != hw['samples'] or total.get('n') != hw['samples']
                    or total.get('min') != start['total_mib'] or total.get('max') != start['total_mib']
                    or not _positive(peak.get('max'))
                    or not start['used_mib'] < peak['max'] <= start['total_mib']):
                row['status'] = 'missing_resource_evidence'
                unknown = True
                break
            # Whole-device samples include background usage. Never subtract a
            # lower current baseline to claim extra memory that wasn't tested.
            # A falling background load can hide model memory in a device delta.
            # Include the independently observed compute peak as a lower bound.
            whole_peak = max(peak['max'], device_peak)
            demand = max(whole_peak - start['used_mib'], process_peak)
            required_deltas.append(demand)
            if 'gpu_process_telemetry' in summary:
                projected.append(max(whole_peak, current_gpu['used_mib'] + demand))
            else:
                projected.append(peak['max'] + max(0, current_gpu['used_mib'] - start['used_mib']))
        if row['status'] in ('missing_resource_evidence', 'missing_placement_evidence'):
            continue
        if not projected:
            return stop('missing_trials')
        row.update(projected_peak_mib=max(projected), headroom_mib=current_gpu['total_mib'] - max(projected),
                   required_delta_mib=int(math.ceil(max(required_deltas))))
        if max(projected) > available:
            row['status'] = 'excluded_vram'
            continue
        for summary in runs:
            speed = _speed_evidence(summary)
            if speed is None:
                row['status'] = 'missing_speed_evidence'
                unknown = True
                break
            speeds.extend(speed)
        if row['status'] == 'missing_speed_evidence':
            continue
        workloads.extend(speeds)
        values = [x[3] for x in speeds]
        row.update(speed_median=statistics.median(values), speed_min=min(values), speed_max=max(values))
        if max(values) / min(values) > result['max_speed_ratio']:
            row['status'] = 'excluded_unstable_speed'
            continue
        row['status'] = 'eligible'
        feasible[name] = row
    if unknown:
        return stop('missing_measurements')
    # Compare workloads before accepting speed-based exclusions as evidence.
    if workloads and (len({x[0] for x in workloads}) != 1 or len({x[2] for x in workloads}) != 1
                      or max(x[1] for x in workloads) > 1.10 * min(x[1] for x in workloads)):
        return stop('different_speed_workload')
    if not feasible:
        return stop('no_eligible_variant', 'no_candidate')
    # Prefer a reproducibly faster variant, not a single lucky median.
    winners = [name for name, row in feasible.items() if all(
        row['speed_min'] > other['speed_max'] * (1 + result['speed_margin'])
        for rival, other in feasible.items() if rival != name)]
    if len(winners) != 1:
        # If all speed medians are within 5%, prefer a meaningful VRAM saving.
        medians = [row['speed_median'] for row in feasible.values()]
        if max(medians) <= min(medians) * (1 + result['speed_margin']):
            winners = [name for name, row in feasible.items() if all(
                row['projected_peak_mib'] + 256 <= other['projected_peak_mib']
                for rival, other in feasible.items() if rival != name)]
    if len(winners) != 1:
        return stop('overlapping_performance', 'tied')
    result['status'] = 'recommended'
    result['candidate'] = winners[0]
    return result

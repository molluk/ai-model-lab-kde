"""Conservative, read-only comparison of Benchmark v2 quality evidence."""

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

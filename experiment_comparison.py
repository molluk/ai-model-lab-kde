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
    if any(not x.get(k) for x in (ba, bb) for k in ('id', 'server_bin', 'version')):
        reasons.append('missing_backend')
    elif ba != bb:
        reasons.append('different_backend')
    elif any(x in str(ba['version']).lower() for x in ('ошибка', 'не удалось', 'strata', 'unknown')):
        reasons.append('missing_backend')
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
    for key in SCORED:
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

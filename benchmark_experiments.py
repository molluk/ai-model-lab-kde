"""Validated, non-persistent Benchmark v2 profile overrides."""
import copy
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

INTS = {'context': (4096, 524288), 'ngl': (0, 999), 'parallel': (1, 64),
        'batch': (1, 65536), 'ubatch': (1, 65536), 'n_cpu_moe': (0, 999)}
CACHE = {'f16', 'q8_0', 'q4_0', 'q4_1', 'q5_0', 'q5_1', 'iq4_nl'}
PLACEMENT_FIELDS = ('placement_gpus', 'placement_split_mode', 'placement_tensor_split')
PLACEMENT_FLAGS = {'--device', '-dev', '--split-mode', '-sm', '--tensor-split', '-ts',
                   '--main-gpu', '-mg', '--fit', '-fit', '--fit-target', '--fit-ctx'}
FIELDS = (*INTS, 'cache_type_k', 'cache_type_v', 'no_kv_offload', *PLACEMENT_FIELDS)
STRATA_FIELDS = ('context', 'parallel', 'strata_kv', 'strata_ple', 'strata_mtp',
                 'strata_effort', 'strata_vision', 'strata_loop', 'strata_vram_reserve',
                 'strata_deterministic')
ALL_FIELDS = tuple(dict.fromkeys((*FIELDS, *STRATA_FIELDS)))
# Common contract for the benchmark writer and the recommendation reader.
PROFILE_SNAPSHOT_FIELDS = ("context", "port", "gpu", "backend", "path", "match", "mmproj",
                           "ngl", "n_cpu_moe", "parallel", "batch", "ubatch", "flash_attn",
                           "no_kv_offload", "cache_type_k", "cache_type_v", "jinja",
                           "reasoning_off", "thinking_off", "image_min_tokens", "sampling",
                           "extra_args", "strata_launch", "strata_api_model", *PLACEMENT_FIELDS)


def report_profile_snapshot(profile):
    return {key: copy.deepcopy(profile.get(key)) for key in PROFILE_SNAPSHOT_FIELDS}


def native(profile):
    return isinstance(profile.get('strata_launch'), dict)


def fields_for(profile):
    return STRATA_FIELDS if native(profile) else FIELDS


def field_value(profile, key):
    if key.startswith('strata_'):
        import backend_manager
        return backend_manager.strata_launch_settings(profile).get(key[7:])
    return profile.get(key)


def field_values(profile):
    return {key: display(field_value(profile, key)) for key in fields_for(profile)}


def changes_between(profile, candidate):
    return parse_fields(profile, field_values(candidate))
FLAGS = {'context': {'-c', '--ctx-size'}, 'ngl': {'-ngl', '--n-gpu-layers', '--gpu-layers'},
         'parallel': {'-np', '--parallel'}, 'batch': {'-b', '--batch-size'},
         'ubatch': {'-ub', '--ubatch-size'}, 'n_cpu_moe': {'--n-cpu-moe', '-ncmoe', '--cpu-moe'},
         'cache_type_k': {'--cache-type-k', '-ctk'}, 'cache_type_v': {'--cache-type-v', '-ctv'},
         'no_kv_offload': {'--no-kv-offload', '-nkvo', '--kv-offload'}}


def fingerprint(profile):
    return hashlib.sha256(json.dumps(profile, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode()).hexdigest()


def display(value):
    if value is None:
        return ''
    if type(value) is bool:
        return 'true' if value else 'false'
    return str(value)


def parse_fields(profile, fields):
    """Blank means inherit; a typed 0 or false is not blank."""
    changes = {}
    for key, text in fields.items():
        if key not in fields_for(profile) or not isinstance(text, str):
            raise ValueError('Unknown experiment field: ' + str(key))
        text = text.strip()
        if not text:
            continue
        if key in INTS or key == 'strata_vram_reserve':
            if not re.fullmatch(r'[0-9]{1,6}', text):
                raise ValueError('Invalid integer: ' + key)
            value = int(text)
        elif key in ('no_kv_offload', 'strata_deterministic'):
            if text.lower() not in ('true', 'false'):
                raise ValueError('Use true or false: ' + key)
            value = text.lower() == 'true'
        else:
            value = text
        original = field_value(profile, key)
        if value != original or type(value) is not type(original):
            changes[key] = value
    return changes


def placement_requested(profile):
    return any(profile.get(key) is not None for key in PLACEMENT_FIELDS)


def placement_spec(profile):
    """An explicit experimental two-CUDA-device plan, not a memory estimate."""
    if not placement_requested(profile):
        return None
    if native(profile):
        raise ValueError('Explicit split is not supported for STRATA')
    gpus, mode, ratios = (profile.get(key) for key in PLACEMENT_FIELDS)
    if not isinstance(gpus, str) or not isinstance(ratios, str) or mode not in ('layer', 'row'):
        raise ValueError('Placement requires GPU UUIDs, split mode and tensor ratios')
    devices = gpus.split(',')
    if (len(devices) != 2 or len(set(devices)) != 2
            or any(not re.fullmatch(r'GPU-[A-Za-z0-9-]{10,80}', uuid) for uuid in devices)):
        raise ValueError('Placement requires two distinct full GPU UUIDs, comma-separated')
    weights = ratios.split(',')
    if len(weights) != 2 or any(not re.fullmatch(r'[1-9][0-9]{0,3}', part) for part in weights):
        raise ValueError('Tensor split requires two positive integer weights (1–9999)')
    if type(profile.get('ngl', 99)) is not int or profile.get('ngl', 99) <= 0:
        raise ValueError('GPU layers must be positive for explicit split')
    extra = profile.get('extra_args') or []
    if isinstance(extra, str):
        extra = shlex.split(extra)
    if (not isinstance(extra, list) or any(not isinstance(arg, str) for arg in extra)
            or any(arg.split('=', 1)[0] in PLACEMENT_FLAGS for arg in extra)):
        raise ValueError('Placement conflicts with extra_args')
    return {'gpu_uuids': devices, 'split_mode': mode, 'tensor_split': weights}


def placement_picker_rows(inventory, names=()):
    """Display only current physical UUIDs; names are supplementary, not identity."""
    if not isinstance(inventory, dict):
        return []
    labels = {row.get('uuid'): row.get('name') for row in names
              if isinstance(row, dict) and isinstance(row.get('uuid'), str)
              and isinstance(row.get('name'), str)}
    rows, indices = [], set()
    for uuid, row in inventory.items():
        if (not isinstance(uuid, str) or not re.fullmatch(r'GPU-[A-Za-z0-9-]{10,80}', uuid)
                or not isinstance(row, dict)):
            return []
        index, used, total = (row.get(k) for k in ('index', 'used_mib', 'total_mib'))
        if (any(type(x) is not int for x in (index, used, total))
                or index < 0 or index in indices or not 0 <= used <= total or total <= 0):
            return []
        indices.add(index)
        rows.append({'uuid': uuid, 'index': index, 'name': labels.get(uuid) or '',
                     'free_mib': total - used, 'total_mib': total})
    return sorted(rows, key=lambda row: row['index'])


def placement_picker_draft(profile, draft, values):
    """Replace only the placement fields of the current experimental draft."""
    if native(profile) or placement_requested(profile):
        raise ValueError('Placement picker requires a normal llama.cpp profile')
    if not isinstance(values, dict) or set(values) != set(PLACEMENT_FIELDS):
        raise ValueError('Invalid placement fields')
    if any(not isinstance(value, str) for value in values.values()):
        raise ValueError('Invalid placement value')
    base = fingerprint(profile)
    if draft is not None and (draft.get('base') != base or draft.get('selection_guard') is not None):
        raise ValueError('Clear stale or recommendation-guarded draft before editing placement')
    updated = copy.deepcopy(draft) if draft is not None else {'base': base, 'fields': field_values(profile)}
    updated['fields'].update(values)
    if any(values.values()):
        changes = parse_fields(profile, updated['fields'])
        apply(profile, changes)
    return updated


def placement_launch(profile, backend, env, inventory, *, run=subprocess.run):
    """Validate current UUIDs and the actual backend CLI before spawning the model."""
    spec = placement_spec(profile)
    if spec is None:
        return env, [], None
    if backend.get('kind') != 'llama':
        raise ValueError('Explicit split requires llama.cpp CUDA backend')
    if not isinstance(inventory, dict) or not all(uuid in inventory for uuid in spec['gpu_uuids']):
        raise ValueError('Requested GPU UUID is missing from current NVIDIA inventory')
    if any(key.startswith('LLAMA_ARG_') for key in env):
        raise ValueError('LLAMA_ARG_* overrides prevent reproducible placement')
    child = dict(env, CUDA_DEVICE_ORDER='PCI_BUS_ID',
                 CUDA_VISIBLE_DEVICES=','.join(spec['gpu_uuids']))

    def probe(flag):
        result = run([backend['server_bin'], flag], env=child, stdin=subprocess.DEVNULL,
                     capture_output=True, text=True, errors='replace', timeout=10, check=False)
        if result.returncode:
            raise ValueError('Placement backend probe failed: ' + flag)
        return (result.stdout or '') + '\n' + (result.stderr or '')

    help_text = probe('--help')
    def supports(flag):
        return re.search(r'(?<![\w-])' + re.escape(flag) + r'(?![\w-])', help_text) is not None
    required = ['--device', '--split-mode', '--tensor-split', '--list-devices']
    if spec['split_mode'] == 'row':
        required.append('--main-gpu')
    if not all(supports(flag) for flag in required):
        raise ValueError('Backend does not advertise all requested placement flags')
    listed = probe('--list-devices')
    if set(re.findall(r'(?m)^\s*(CUDA[0-9]+):', listed)) != {'CUDA0', 'CUDA1'}:
        raise ValueError('Backend did not confirm exactly two visible CUDA devices')
    args = ['--device', 'CUDA0,CUDA1', '--split-mode', spec['split_mode'],
            '--tensor-split', ','.join(spec['tensor_split'])]
    if spec['split_mode'] == 'row':
        args += ['--main-gpu', '0']
    if supports('--fit'):
        args += ['--fit', 'off']
    return child, args, spec


def apply(profile, changes):
    if not isinstance(changes, dict) or set(changes) - set(fields_for(profile)):
        raise ValueError('Unsupported experiment fields')
    if native(profile):
        import backend_manager
        candidate = copy.deepcopy(profile)
        launch = copy.deepcopy(backend_manager.strata_launch_settings(profile))
        for key, value in changes.items():
            if key in ('context', 'parallel'):
                low, high = INTS[key]
                if type(value) is not int or not low <= value <= high:
                    raise ValueError('Invalid experiment value: ' + key)
                candidate[key] = value
            else:
                launch[key[7:]] = value
        candidate['strata_launch'] = launch
        backend_manager.strata_launch_settings(candidate)
        return candidate
    for key, value in changes.items():
        if key in INTS:
            low, high = INTS[key]
            valid = type(value) is int and low <= value <= high
        elif key == 'no_kv_offload':
            valid = type(value) is bool
        elif key in PLACEMENT_FIELDS:
            valid = isinstance(value, str) and 0 < len(value) <= 128
        else:
            valid = isinstance(value, str) and value in CACHE
        if not valid:
            raise ValueError('Invalid experiment value: ' + key)
    candidate = copy.deepcopy(profile)
    candidate.update(changes)
    batch = int(candidate.get('batch', 1024))
    ubatch = int(candidate.get('ubatch', 256))
    if not 1 <= ubatch <= batch <= 65536:
        raise ValueError('Micro batch must not exceed batch')
    extra = candidate.get('extra_args') or []
    if isinstance(extra, str):
        extra = shlex.split(extra)
    if not isinstance(extra, list) or any(not isinstance(x, str) for x in extra):
        raise ValueError('Invalid extra_args')
    used = {x.split('=', 1)[0] for x in extra}
    if any(used & FLAGS.get(key, set()) for key in changes):
        raise ValueError('Experiment conflicts with extra_args; review the profile first')
    placement_spec(candidate)
    return candidate


def prepare(profiles, experiments):
    """Check the exact saved base revision before using a draft in a new runner."""
    if not isinstance(experiments, dict) or len(experiments) > 100:
        raise ValueError('Invalid experiment map')
    selected = {p['id'] for p in profiles}
    if set(experiments) - selected:
        raise ValueError('Experiment refers to an unselected profile')
    result = []
    for profile in profiles:
        entry = experiments.get(profile['id'])
        if entry is None:
            result.append(profile)
            continue
        if not isinstance(entry, dict) or set(entry) != {'base', 'changes'}:
            raise ValueError('Invalid experiment entry')
        if entry['base'] != fingerprint(profile):
            raise ValueError('Saved profile changed: ' + profile['id'])
        if not entry['changes']:
            raise ValueError('Empty experiment: ' + profile['id'])
        result.append(apply(profile, entry['changes']))
    return result


def draft_from_candidate(profile, alias, base, changes):
    """Import validated overrides, not a saved profile or an executable command."""
    if not isinstance(profile, dict) or profile.get('id') != alias:
        raise ValueError('Source model is missing or does not match')
    if base != fingerprint(profile):
        raise ValueError('Saved profile changed: ' + alias)
    if not changes:
        raise ValueError('No experimental changes to import')
    candidate = apply(profile, changes)
    fields = field_values(candidate)
    return {'base': base, 'fields': fields}


def draft_from_report(profile, record):
    """Restore only explicit overrides from a matching Benchmark v2 report."""
    if not isinstance(record, dict) or record.get('kind') != 'benchmark_v2':
        raise ValueError('Select a Benchmark v2 experiment report')
    summary = record.get('summary')
    if not isinstance(summary, dict) or summary.get('alias') != record.get('alias'):
        raise ValueError('Report identity does not match')
    entry = summary.get('experiment')
    if not isinstance(entry, dict) or set(entry) != {'base', 'changes'}:
        raise ValueError('Report has no explicit experiment')
    draft = draft_from_candidate(profile, record['alias'], entry['base'], entry['changes'])
    snapshot = summary.get('profile')
    if not isinstance(snapshot, dict) or any(
            type(field_value(snapshot, key)) is not type(value) or field_value(snapshot, key) != value
            for key, value in entry['changes'].items()):
        raise ValueError('Report parameters do not match experimental overrides')
    return draft




def _valid_gpu_snapshot(value):
    if not isinstance(value, dict):
        return False
    uuid_value = value.get('uuid')
    used, total = value.get('used_mib'), value.get('total_mib')
    return (isinstance(uuid_value, str) and re.fullmatch(r'GPU-[A-Za-z0-9-]{10,80}', uuid_value)
            is not None and type(used) is int and type(total) is int
            and 0 <= used <= total and total > 0)


def gpu_resource_snapshot(expected_uuid):
    """Read one exact NVIDIA device; unknown telemetry remains unknown."""
    if not isinstance(expected_uuid, str) or not re.fullmatch(r'GPU-[A-Za-z0-9-]{10,80}', expected_uuid):
        return None
    command = shutil.which('nvidia-smi')
    if not command:
        return None
    try:
        result = subprocess.run(
            [command, '--id=' + expected_uuid, '--query-gpu=uuid,memory.used,memory.total',
             '--format=csv,noheader,nounits'],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=2, check=True)
        rows = result.stdout.strip().splitlines()
        if len(rows) != 1:
            return None
        uuid_value, used, total = (part.strip() for part in rows[0].split(','))
        snapshot = {'uuid': uuid_value, 'used_mib': int(used), 'total_mib': int(total)}
        return snapshot if _valid_gpu_snapshot(snapshot) and uuid_value == expected_uuid else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def selection_resource_preflight(profile, draft, snapshot):
    """Recheck the measured device demand immediately before saving a recommendation."""
    result = {'status': 'blocked', 'reasons': [], 'current_gpu': snapshot,
              'current_free_mib': None, 'required_delta_mib': None,
              'projected_headroom_mib': None, 'reserve_mib': None,
              'context_status': 'not_tested', 'context_tier': None,
              'configured_context': None, 'verified_context_tokens': None}
    guard = draft.get('selection_guard') if isinstance(draft, dict) else None
    if not isinstance(guard, dict) or guard.get('kind') != 'exp10d':
        result['reasons'].append('missing_selection_guard')
        return result
    try:
        if not isinstance(profile, dict) or draft.get('base') != fingerprint(profile):
            result['reasons'].append('stale_profile')
            return result
        changes = parse_fields(profile, draft.get('fields'))
        candidate = apply(profile, changes) if changes else copy.deepcopy(profile)
        if fingerprint(candidate) != guard.get('candidate_fingerprint'):
            result['reasons'].append('candidate_changed_since_benchmark')
            return result
        context = candidate.get('context')
        original_context = guard.get('configured_context')
        if type(context) is not int or type(original_context) is not int or context > original_context:
            result['reasons'].append('context_exceeds_benchmarked_configuration')
            return result
        result['configured_context'] = context
        context_tier = guard.get('context_tier')
        result['context_tier'] = context_tier if type(context_tier) is int else None
        result['verified_context_tokens'] = (guard.get('verified_context_tokens')
                                             if type(guard.get('verified_context_tokens')) is int else None)
        if type(context_tier) is int and context_tier >= context:
            result['context_status'] = 'verified'
        if not _valid_gpu_snapshot(snapshot):
            result['reasons'].append('gpu_telemetry_unavailable')
            return result
        if (snapshot['uuid'] != guard.get('gpu_uuid')
                or snapshot['total_mib'] != guard.get('gpu_total_mib')):
            result['reasons'].append('gpu_identity_changed')
            return result
        delta = guard.get('required_delta_mib')
        reserve = guard.get('reserve_mib')
        if type(delta) is not int or delta < 0 or type(reserve) is not int or not 256 <= reserve <= 65536:
            result['reasons'].append('invalid_resource_requirement')
            return result
        projected_used = snapshot['used_mib'] + delta
        headroom = snapshot['total_mib'] - projected_used
        result.update(current_free_mib=snapshot['total_mib'] - snapshot['used_mib'],
                      required_delta_mib=delta, projected_headroom_mib=headroom,
                      reserve_mib=reserve)
        if headroom < reserve:
            result['reasons'].append('insufficient_vram')
            return result
        result['status'] = 'ready'
        return result
    except (ValueError, TypeError, KeyError, AttributeError):
        result['reasons'].append('invalid_selection_draft')
        return result


def _safe_report_path(value, root, *, directory=False):
    target = Path(value).expanduser()
    if not target.is_absolute():
        target = root / target
    absolute = target.absolute()
    try:
        relative = absolute.relative_to(root)
    except ValueError as exc:
        raise ValueError('Report path is outside the reports directory') from exc
    cursor = root
    for part in relative.parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise ValueError('Report path must not traverse symlinks')
    resolved = target.resolve(strict=True)
    try:
        common = os.path.commonpath((str(root), str(resolved)))
    except ValueError as exc:
        raise ValueError('Report path is outside the reports directory') from exc
    if common != str(root):
        raise ValueError('Report path is outside the reports directory')
    if directory and not resolved.is_dir():
        raise ValueError('Expected a report directory')
    if not directory and not resolved.is_file():
        raise ValueError('Expected a report file')
    return resolved


def _read_report_json(path, limit=16 * 1024 * 1024):
    if path.stat().st_size > limit:
        raise ValueError('Report is too large to inspect safely')
    with path.open('rb') as stream:
        payload = stream.read(limit + 1)
    if len(payload) > limit:
        raise ValueError('Report is too large to inspect safely')
    try:
        value = json.loads(payload.decode('utf-8'))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError('Invalid report JSON') from exc
    if not isinstance(value, dict):
        raise ValueError('Invalid report structure')
    return value


def validate_queue_evidence(profile, manifest, run_summaries):
    """Recompute repeated quality from all trials, independently of selection."""

    if (not isinstance(profile, dict) or not isinstance(manifest, dict)
            or manifest.get('kind') != 'experiment_queue' or manifest.get('status') != 'completed'):
        raise ValueError('Select a fully completed experiment queue')
    repeats = manifest.get('repeats')
    ranking_saved = manifest.get('ranking')
    if (profile.get('id') != manifest.get('alias')
            or type(repeats) is not int or not 2 <= repeats <= 5
            or not isinstance(ranking_saved, dict)
            or ranking_saved.get('policy') != 'repeated_quality_pareto_v1'
            or ranking_saved.get('reasons')):
        raise ValueError('Queue has no verified repeated quality ranking')
    saved_variants = ranking_saved.get('variants')
    if not isinstance(saved_variants, dict):
        raise ValueError('Queue ranking is malformed')
    names = list(saved_variants)
    items = manifest.get('items')
    if (len(names) < 2 or len(names) > MAX_QUEUE or not isinstance(items, list)
            or len(items) != len(names) * repeats
            or not isinstance(run_summaries, list) or len(run_summaries) != len(items)
            or any(not isinstance(item, dict) or item.get('status') != 'completed' for item in items)):
        raise ValueError('Queue evidence is incomplete')
    seen = set()
    repeated_inputs = []
    variant_entries = {}
    base = fingerprint(profile)
    for item, summary in zip(items, run_summaries):
        if not isinstance(summary, dict):
            raise ValueError('Missing individual benchmark report')
        name, round_number = item.get('name'), item.get('round')
        identity = (name, round_number)
        if (name not in names or type(round_number) is not int or not 1 <= round_number <= repeats
                or identity in seen or summary.get('status') != 'completed'
                or summary.get('alias') != manifest.get('alias')
                or summary.get('queue_variant') != name
                or summary.get('queue_round') != round_number
                or summary.get('queue_repeats') != repeats):
            raise ValueError('Individual report does not match its queue entry')
        seen.add(identity)
        entry = {'base': item.get('base'), 'changes': item.get('changes')}
        conditions = summary.get('comparison_conditions')
        if (entry['base'] != base or not isinstance(entry['changes'], dict)
                or summary.get('experiment') != entry or not isinstance(conditions, dict)
                or conditions.get('base_fingerprint') != base):
            raise ValueError('Trial does not match the saved base and overrides')
        if name in variant_entries and variant_entries[name] != entry:
            raise ValueError('Variant overrides changed between repetitions')
        variant_entries[name] = entry
        expected = apply(profile, entry['changes']) if entry['changes'] else profile
        snapshot = summary.get('profile')
        if (not isinstance(snapshot, dict)
                or fingerprint(report_profile_snapshot(snapshot)) != fingerprint(report_profile_snapshot(expected))):
            raise ValueError('Trial profile snapshot does not match its configuration')
        repeated_inputs.append((name, summary, item.get('metrics') if isinstance(item.get('metrics'), dict) else {}))
    if len(seen) != len(names) * repeats or any(
            sum(1 for name, round_number in seen if name == variant) != repeats for variant in names):
        raise ValueError('Queue rounds are missing or duplicated')
    from experiment_comparison import rank_repeated
    recomputed_ranking = rank_repeated(repeated_inputs, completed=True, repeats=repeats, names=names)
    for key in ('status', 'fronts', 'pairs', 'reasons', 'variants'):
        if recomputed_ranking.get(key) != ranking_saved.get(key):
            raise ValueError('Saved quality ranking does not match individual reports')
    return repeated_inputs, recomputed_ranking


def queue_selection_draft(profile, manifest, run_summaries):
    """Recompute queue ranking and selection before importing its candidate."""
    repeated_inputs, recomputed_ranking = validate_queue_evidence(profile, manifest, run_summaries)
    selection = manifest.get('selection')
    if (not isinstance(selection, dict) or selection.get('status') != 'recommended'
            or selection.get('policy') != 'quality_stability_vram_wall_v1'
            or not isinstance(selection.get('variants'), dict)):
        raise ValueError('Queue has no verified EXP-10d recommendation')
    repeats, items = manifest['repeats'], manifest['items']
    from experiment_comparison import select_configuration
    current_gpu = selection.get('current_gpu')
    reserve = selection.get('reserve_mib')
    recomputed_selection = select_configuration(
        repeated_inputs, recomputed_ranking, current_gpu=current_gpu, reserve_mib=reserve)
    for key in ('status', 'candidate', 'reasons', 'variants'):
        if recomputed_selection.get(key) != selection.get(key):
            raise ValueError('Saved recommendation does not match individual reports')
    alias, candidate_name = manifest.get('alias'), selection.get('candidate')
    entry = selection.get('experiment')
    if (profile.get('id') != alias or not isinstance(candidate_name, str)
            or not isinstance(entry, dict) or set(entry) != {'base', 'changes'}
            or not isinstance(entry.get('changes'), dict) or entry['base'] != fingerprint(profile)):
        raise ValueError('Saved model changed since the recommendation')
    candidate_items = [item for item in items if item.get('name') == candidate_name]
    candidate_summaries = [summary for item, summary in zip(items, run_summaries)
                           if item.get('name') == candidate_name]
    if len(candidate_items) != repeats or len(candidate_summaries) != repeats:
        raise ValueError('Recommended variant has incomplete repetitions')
    if any(item.get('base') != entry['base'] or item.get('changes') != entry['changes']
           for item in candidate_items):
        raise ValueError('Recommended variant overrides do not match queue history')
    candidate = apply(profile, entry['changes']) if entry['changes'] else copy.deepcopy(profile)
    candidate_context = candidate.get('context')
    if type(candidate_context) is not int:
        raise ValueError('Recommended context is invalid')
    context_tiers, actual_contexts = [], []
    for summary in candidate_summaries:
        if summary.get('experiment') != entry or not isinstance(summary.get('profile'), dict):
            raise ValueError('Recommended run does not match its saved overrides')
        snapshot = summary['profile']
        if snapshot.get('context') != candidate_context:
            raise ValueError('Recommended run context does not match the candidate')
        for key, value in entry['changes'].items():
            actual = field_value(snapshot, key)
            if type(actual) is not type(value) or actual != value:
                raise ValueError('Recommended run parameters do not match its overrides')
        suites = summary.get('suites') if isinstance(summary.get('suites'), dict) else {}
        long_context = suites.get('long_context')
        tiers = long_context.get('tiers') if isinstance(long_context, dict) else None
        if not isinstance(tiers, list) or not tiers:
            context_tiers.append(None)
            actual_contexts.append(None)
            continue
        if any(not isinstance(tier, dict) or tier.get('status') != 'PASS'
               for tier in tiers):
            raise ValueError('Recommended variant contains an unpassed long-context tier')
        matching = [tier for tier in tiers
                    if type(tier.get('target_context')) is int
                    and tier['target_context'] >= candidate_context
                    and type(tier.get('actual_input_tokens')) is int
                    and tier['actual_input_tokens'] > 0]
        if not matching:
            context_tiers.append(None)
            actual_contexts.append(None)
        else:
            tier = min(matching, key=lambda value: value['target_context'])
            context_tiers.append(tier['target_context'])
            actual_contexts.append(tier['actual_input_tokens'])
    context_tier = min(context_tiers) if all(type(value) is int for value in context_tiers) else None
    verified_tokens = min(actual_contexts) if all(type(value) is int for value in actual_contexts) else None
    selected_metrics = (selection.get('variants') or {}).get(candidate_name) or {}
    gpu = selection.get('current_gpu')
    required_delta = selected_metrics.get('required_delta_mib')
    if (not _valid_gpu_snapshot(gpu) or type(required_delta) is not int or required_delta < 0
            or type(reserve) is not int or not 256 <= reserve <= 65536):
        raise ValueError('Recommendation lacks a verified GPU resource requirement')
    draft = {'base': entry['base'], 'fields': field_values(candidate),
             'selection_guard': {
                 'kind': 'exp10d', 'candidate': candidate_name,
                 'candidate_fingerprint': fingerprint(candidate),
                 'configured_context': candidate_context,
                 'context_tier': context_tier,
                 'verified_context_tokens': verified_tokens,
                 'gpu_uuid': gpu['uuid'], 'gpu_total_mib': gpu['total_mib'],
                 'required_delta_mib': required_delta, 'reserve_mib': reserve,
                 'queue_started_at': manifest.get('started_at'),
                 'repeats': repeats,
             }}
    return draft


def load_queue_evidence(report_path, reports_root, profiles):
    """Load a queue and all its individual reports without following symlinks."""
    root = Path(reports_root).expanduser().resolve(strict=True)
    selected = Path(report_path).expanduser()
    if selected.is_symlink():
        raise ValueError('Report path must not be a symlink')
    if selected.is_dir():
        selected = selected / 'summary.json'
    queue_summary = _safe_report_path(selected, root)
    if queue_summary.name != 'summary.json':
        raise ValueError('Select an experiment queue summary')
    queue_dir = queue_summary.parent
    manifest = _read_report_json(queue_summary)
    alias = manifest.get('alias')
    if not isinstance(profiles, list):
        raise ValueError('Model profile list is unavailable')
    profile = next((row for row in profiles if isinstance(row, dict) and row.get('id') == alias), None)
    if not profile:
        raise ValueError('Model profile is no longer available')
    items = manifest.get('items')
    if not isinstance(items, list) or not 4 <= len(items) <= MAX_QUEUE * 5:
        raise ValueError('Queue report has an invalid run list')
    if manifest.get('kind') != 'experiment_queue' or manifest.get('status') != 'completed':
        raise ValueError('Select a fully completed experiment queue')
    total_bytes = queue_summary.stat().st_size

    def read_bounded(path):
        nonlocal total_bytes
        total_bytes += path.stat().st_size
        if total_bytes > 64 * 1024 * 1024:
            raise ValueError('Combined queue reports exceed the 64 MiB inspection limit')
        return _read_report_json(path)

    def check_queue_link(record, item):
        reference = record.get('queue_report')
        if not isinstance(reference, str) or _safe_report_path(reference, root, directory=True) != queue_dir:
            raise ValueError('Individual report belongs to another queue')
        if (record.get('queue_variant') != item.get('name')
                or record.get('queue_round') != item.get('round')
                or record.get('queue_repeats') != manifest.get('repeats')
                or record.get('status') != 'completed'):
            raise ValueError('Individual report does not match queue metadata')

    from model_dashboard import overview_rows
    summaries, seen_dirs = [], set()
    for item in items:
        if not isinstance(item, dict) or not item.get('report_dir'):
            raise ValueError('Queue entry has no individual report')
        run_dir = _safe_report_path(item['report_dir'], root, directory=True)
        if run_dir in seen_dirs:
            raise ValueError('Duplicate benchmark directory')
        seen_dirs.add(run_dir)
        # The manifest points to a Benchmark v2 batch directory, not a model
        # passport. Read both copies written by run_experiment_queue.
        batch = read_bounded(_safe_report_path(run_dir / 'summary.json', root))
        check_queue_link(batch, item)
        models = batch.get('models')
        if (batch.get('benchmark') != 'AI Model Lab Benchmark v2'
                or batch.get('selected_profiles') != 1 or batch.get('processed_profiles') != 1
                or not isinstance(models, list) or len(models) != 1
                or not isinstance(models[0], dict)):
            raise ValueError('Queue trial must contain exactly one model')
        embedded = models[0]
        model_dir = _safe_report_path(embedded.get('report_dir', ''), root, directory=True)
        if model_dir.parent != run_dir / 'models':
            raise ValueError('Model report is outside its benchmark run')
        summary = read_bounded(_safe_report_path(model_dir / 'summary.json', root))
        check_queue_link(summary, item)
        if summary != embedded:
            raise ValueError('Batch and model reports disagree')
        if next(overview_rows([summary])) != item.get('metrics'):
            raise ValueError('Queue metrics do not match the model report')
        summaries.append(summary)
    return profile, manifest, summaries


def load_queue_recommendation(report_path, reports_root, profiles):
    profile, manifest, summaries = load_queue_evidence(report_path, reports_root, profiles)
    alias = manifest['alias']
    draft = queue_selection_draft(profile, manifest, summaries)
    snapshot = gpu_resource_snapshot(draft['selection_guard']['gpu_uuid'])
    preflight = selection_resource_preflight(profile, draft, snapshot)
    return {'alias': alias, 'candidate': draft['selection_guard']['candidate'],
            'draft': draft, 'preflight': preflight}


def queue_placement_recheck(profile, manifest, summaries, *, current):
    """Re-derive fixed-UUID advisory from original trials, never from saved peaks alone."""
    import gpu_placement
    inputs, ranking = validate_queue_evidence(profile, manifest, summaries)
    saved = manifest.get('gpu_placement')
    if (not isinstance(saved, dict) or saved.get('schema_version') != 1
            or saved.get('policy') != 'fixed_uuid_observed_demand_v1'
            or saved.get('advisory_only') is not True):
        raise ValueError('Queue has no EXP-10f2a placement evidence')
    reserve = saved.get('reserve_mib')
    selection = manifest.get('selection')
    if (type(reserve) is not int or not 256 <= reserve <= 65536
            or not isinstance(selection, dict) or selection.get('reserve_mib') != reserve):
        raise ValueError('Queue placement reserve is inconsistent')
    historical = gpu_placement.assess_queue(inputs, ranking,
        current=saved.get('current_inventory'), reserve_mib=reserve)
    if historical != saved:
        raise ValueError('Saved placement does not match individual reports')
    result = gpu_placement.assess_queue(inputs, ranking, current=current, reserve_mib=reserve)
    return {'alias': manifest['alias'], 'queue_started_at': manifest.get('started_at'),
            'placement': result}


def load_queue_placement(report_path, reports_root, profiles):
    """Read all trials, then obtain a fresh driver inventory without launching anything."""
    import gpu_telemetry
    profile, manifest, summaries = load_queue_evidence(report_path, reports_root, profiles)
    return queue_placement_recheck(profile, manifest, summaries,
                                   current=gpu_telemetry.inventory_snapshot())


def automatic_draft_decision(current, proposed, original):
    """Never overwrite edits made while a background calculation was running."""
    if current == proposed:
        return 'unchanged'
    if current != original:
        return 'conflict'
    if current is None:
        return 'apply'
    return 'confirm'


def inspect_draft(profile, draft):
    """Pure UI status; never mutate the profile or the draft."""
    if draft is None:
        return 'saved', 0, ''
    if draft['base'] != fingerprint(profile):
        return 'stale', 0, ''
    try:
        changes = parse_fields(profile, draft['fields'])
        if changes:
            apply(profile, changes)
    except (ValueError, TypeError, KeyError) as exc:
        return 'invalid', 0, str(exc)
    return ('modified' if changes else 'saved'), len(changes), ''


MAX_QUEUE = 12


def prepare_queue(profile, entries):
    """Validate the entire queue before launching anything; baseline is explicit."""
    if not isinstance(entries, list) or not 2 <= len(entries) <= MAX_QUEUE:
        raise ValueError('Select 2–12 distinct experiment configurations')
    base = fingerprint(profile)
    names, configs = set(), set()
    prepared = []
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {'name', 'base', 'changes'}:
            raise ValueError('Invalid experiment queue entry')
        name = entry['name']
        if (not isinstance(name, str) or not name.strip() or name != name.strip()
                or len(name) > 80 or any(ord(c) < 32 for c in name)):
            raise ValueError('Invalid experiment name')
        if name.casefold() in names or entry['base'] != base:
            raise ValueError('Duplicate name or stale saved profile: ' + name)
        changes = entry['changes']
        if not isinstance(changes, dict):
            raise ValueError('Invalid experiment overrides')
        candidate = apply(profile, changes) if changes else copy.deepcopy(profile)
        # Compare effective values, not the spelling or order of overrides.
        effective = field_values(candidate)
        signature = fingerprint(effective)
        if signature in configs:
            raise ValueError('Duplicate effective configuration: ' + name)
        names.add(name.casefold())
        configs.add(signature)
        prepared.append((copy.deepcopy(entry), candidate))
    return prepared

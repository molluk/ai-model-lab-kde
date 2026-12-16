"""Validated, non-persistent Benchmark v2 profile overrides."""
import copy
import hashlib
import json
import re
import shlex

INTS = {'context': (4096, 524288), 'ngl': (0, 999), 'parallel': (1, 64),
        'batch': (1, 65536), 'ubatch': (1, 65536), 'n_cpu_moe': (0, 999)}
CACHE = {'f16', 'q8_0', 'q4_0', 'q4_1', 'q5_0', 'q5_1', 'iq4_nl'}
FIELDS = (*INTS, 'cache_type_k', 'cache_type_v', 'no_kv_offload')
STRATA_FIELDS = ('context', 'parallel', 'strata_kv', 'strata_ple', 'strata_mtp',
                 'strata_effort', 'strata_vision', 'strata_loop', 'strata_vram_reserve',
                 'strata_deterministic')
ALL_FIELDS = tuple(dict.fromkeys((*FIELDS, *STRATA_FIELDS)))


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
    if any(used & FLAGS[key] for key in changes):
        raise ValueError('Experiment conflicts with extra_args; review the profile first')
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

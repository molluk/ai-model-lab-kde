"""Agent-facing optimization plans and report inspection; never starts a runtime."""
from __future__ import annotations
import json
import re
import shlex
import sys
from pathlib import Path

import core
import benchmark_experiments as experiments
import backend_manager
import gpu_telemetry


def _profile(alias):
    if not isinstance(alias, str) or not alias or len(alias) > 200:
        raise ValueError('Invalid profile alias')
    profiles = [p for p in core.config().get('models', [])
                if isinstance(p, dict) and p.get('id') == alias]
    if len(profiles) != 1:
        raise ValueError('Expected exactly one saved profile')
    profile = profiles[0]
    kind = backend_manager.resolve(profile=profile)['kind']
    if kind != 'llama' and not (kind == 'strata-cli' and experiments.native(profile)):
        raise ValueError('Only llama.cpp and native STRATA are supported')
    return profile, kind


def inspect(alias):
    profile, kind = _profile(alias)
    return {'alias': alias, 'backend': kind, 'base': experiments.fingerprint(profile),
            'fields': experiments.field_values(profile),
            'gpu_inventory': gpu_telemetry.inventory_snapshot(),
            'ram': core.ram_metrics(),
            'note': 'Current GPU usage includes running models; not a fit prediction.'}


def plan(alias, base, variants, repeats=3, reserve_mib=2048, long_context_max=0):
    profile, _ = _profile(alias)
    if base != experiments.fingerprint(profile):
        raise ValueError('Saved profile changed; inspect again')
    if type(repeats) is not int or not 2 <= repeats <= 5:
        raise ValueError('Require 2–5 full rounds')
    if type(reserve_mib) is not int or not 256 <= reserve_mib <= 65536:
        raise ValueError('Invalid VRAM reserve')
    if not isinstance(variants, list) or not 2 <= len(variants) <= experiments.MAX_QUEUE:
        raise ValueError('Require 2–12 variants including the baseline')
    if type(long_context_max) is not int or long_context_max not in (0, 32768, 65536, 98304, 131072):
        raise ValueError('Unsupported long-context tier')
    entries = []
    for row in variants:
        if not isinstance(row, dict) or set(row) != {'name', 'changes'}:
            raise ValueError('Expected name and typed changes')
        entries.append(dict(row, base=base))
    if sum(row['changes'] == {} for row in entries) != 1:
        raise ValueError('Require exactly one unchanged baseline')
    experiments.prepare_queue(profile, entries)
    argv = [sys.executable, str(Path(__file__).resolve().with_name('benchmark_v2.py')),
            '--profile', alias, '--experiment-queue',
            json.dumps(entries, ensure_ascii=False, separators=(',', ':')),
            '--queue-repeats', str(repeats), '--queue-vram-reserve', str(reserve_mib),
            '--long-context-max', str(long_context_max)]
    return {'status': 'plan_only', 'alias': alias, 'trials': len(entries) * repeats, 'long_context_max': long_context_max,
            'entries': entries, 'argv': argv, 'command': shlex.join(argv),
            'requires_user': 'Review plan, close agent, stop managed models using AI Model Lab, then run command in bash terminal. Do not launch from agent.',
            'note': 'No model settings changed. Offline/static code checks; no generated-code execution or dependency downloads enabled.'}


def reports(alias):
    _profile(alias)
    root = core.REPORTS
    rows = []
    for path in sorted(root.glob('experiment_queue_*/summary.json'), reverse=True)[:100]:
        if path.is_symlink() or path.parent.is_symlink():
            continue
        try:
            if path.stat().st_size > 1024 * 1024:
                continue
            data = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(data, dict) and data.get('kind') == 'experiment_queue' and data.get('alias') == alias:
                rows.append({'id': path.parent.name, 'status': data.get('status'),
                             'repeats': data.get('repeats')})
        except (OSError, ValueError):
            continue
        if len(rows) == 20:
            break
    return rows


def report(alias, report_id):
    _profile(alias)
    if not isinstance(report_id, str) or not re.fullmatch(r'experiment_queue_[0-9]{8}_[0-9]{6}_[a-f0-9]{12}', report_id):
        raise ValueError('Select a queue ID from optimizer_reports')
    folder = core.REPORTS / report_id
    path = folder / 'summary.json'
    if folder.is_symlink() or path.is_symlink() or path.stat().st_size > 1024 * 1024:
        raise ValueError('Invalid report')
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.get('kind') != 'experiment_queue' or data.get('alias') != alias:
        raise ValueError('Report does not match profile')
    items = data.get('items')
    if not isinstance(items, list) or len(items) > 60 or any(not isinstance(i, dict) for i in items):
        raise ValueError('Invalid trial list')
    result = {'id': report_id, 'status': data.get('status'), 'repeats': data.get('repeats'),
              'trials': [{k: i.get(k) for k in ('name', 'round', 'status', 'shutdown_status', 'metrics')} for i in items],
              'selection_verified': False}
    if data.get('status') == 'completed':
        try:
            checked = experiments.load_queue_recommendation(path, core.REPORTS, core.config()['models'])
            result.update(selection_verified=True, candidate=checked['candidate'],
                          preflight=checked['preflight'], changes=checked['draft'].get('changes'))
        except (ValueError, OSError, KeyError, TypeError) as exc:
            result['verification_note'] = str(exc)[:500]
    # Report metrics are observations, never permission to start or save.
    return result

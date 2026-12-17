"""Read-only NVIDIA compute-process observations for an owned benchmark runtime.

Sampling starts after readiness. Per-device values are never pooled; compute
process rows are not a measurement of graphics allocations or future demand.
"""
from __future__ import annotations

import copy
from contextlib import contextmanager
import csv
import io
from pathlib import Path
import re
import shutil
import subprocess
import time
import threading

INTERVAL_S = 5.0
MAX_SAMPLES = 4096
WORKLOAD_STAGES = ('text_4096', 'code_16384', 'vision', 'long_context')
CONTEXT_REQUESTS = ('calibration', '32768', '65536', '98304', '131072')


def _integer(value):
    if not re.fullmatch(r"[0-9]+", value.strip()):
        raise ValueError("Unavailable numeric GPU field")
    return int(value)


def _uuid(value):
    if not re.fullmatch(r"GPU-[A-Za-z0-9-]+", value):
        raise ValueError("Unsupported GPU identifier (including MIG)")
    return value


def parse_inventory(raw):
    devices = {}
    indices = set()
    for row in csv.reader(io.StringIO(raw)):
        if not row:
            continue
        index, uuid, used, total = (part.strip() for part in row)
        index, uuid, used, total = _integer(index), _uuid(uuid), _integer(used), _integer(total)
        if uuid in devices or index in indices or not 0 <= used <= total or total <= 0:
            raise ValueError("Invalid or duplicate GPU inventory")
        indices.add(index)
        devices[uuid] = {"index": index, "used_mib": used, "total_mib": total}
    if not devices:
        raise ValueError("Empty GPU inventory")
    return devices


def parse_compute(raw, devices, owned_pids):
    """Only retain allocations of the confirmed process tree; no foreign PIDs."""
    allocations = {uuid: {} for uuid in devices}
    seen = set()
    for row in csv.reader(io.StringIO(raw)):
        if not row:
            continue
        uuid, pid, memory = (part.strip() for part in row)
        uuid, pid = _uuid(uuid), _integer(pid)
        if uuid not in devices or pid <= 1 or (uuid, pid) in seen:
            raise ValueError("Invalid or duplicate compute process row")
        seen.add((uuid, pid))
        if pid in owned_pids:
            allocations[uuid][pid] = _integer(memory)
    return allocations


def process_tree(root_pid, root_ticks, *, proc=Path("/proc")):
    """Read PID/PPID/start ticks; reject a reused or exited root."""
    if type(root_pid) is not int or root_pid <= 1 or type(root_ticks) is not int or root_ticks <= 0:
        raise ValueError("Missing process identity")
    rows = {}
    for directory in proc.iterdir():
        if not directory.name.isdecimal():
            continue
        try:
            fields = (directory / "stat").read_text().rsplit(") ", 1)[1].split()
            if fields[0] in ("Z", "X", "x"):
                continue
            rows[int(directory.name)] = (int(fields[1]), int(fields[19]))
        except (FileNotFoundError, ProcessLookupError):
            continue
        except (OSError, ValueError, IndexError) as exc:
            raise ValueError("Process tree visibility incomplete") from exc
    if root_pid not in rows or rows[root_pid][1] != root_ticks:
        raise ValueError("Runtime process identity changed")
    found = {root_pid}
    while True:
        children = {pid for pid, (parent, _) in rows.items() if parent in found}
        if children <= found:
            break
        found.update(children)
    return {pid: rows[pid] for pid in found}


def _query(flag):
    command = shutil.which("nvidia-smi")
    if not command:
        raise ValueError("nvidia-smi unavailable")
    return subprocess.run([command, flag, "--format=csv,noheader,nounits"],
                          stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          timeout=2, check=True).stdout


def inventory_snapshot():
    """All physical GPU UUIDs and current whole-device usage, or unknown."""
    try:
        return parse_inventory(_query("--query-gpu=index,uuid,memory.used,memory.total"))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def collect(root_pid, root_ticks, *, engine=None, query=_query, tree=process_tree):
    """Require the same process tree before and after the two driver queries."""
    before = tree(root_pid, root_ticks)
    if engine is not None:
        pid, ticks = engine
        if pid not in before or before[pid][1] != ticks:
            raise ValueError("Verified native engine no longer in runtime tree")
    devices = parse_inventory(query("--query-gpu=index,uuid,memory.used,memory.total"))
    allocations = parse_compute(query("--query-compute-apps=gpu_uuid,pid,used_gpu_memory"),
                                devices, before)
    if tree(root_pid, root_ticks) != before:
        raise ValueError("Runtime process tree changed during sample")
    for uuid, pids in allocations.items():
        total = sum(pids.values())
        if total > devices[uuid]["total_mib"]:
            raise ValueError("Compute allocation exceeds device capacity")
        devices[uuid].update(process_mib=total, processes=[
            {"pid": pid, "ticks": before[pid][1], "used_mib": memory}
            for pid, memory in sorted(pids.items())])
    return devices


class StartupSampler:
    """Whole-device startup samples, separate from owned compute allocations."""
    interval_s = 1.0

    def __init__(self, *, clock=time.monotonic, inventory=inventory_snapshot):
        self.clock, self.inventory = clock, inventory
        self.started = clock()
        self.last = None
        self.samples = []
        self.truncated = False

    def sample(self, phase, *, force=False):
        if phase not in ('before_launch', 'loading', 'ready', 'failed'):
            raise ValueError('Invalid startup sample phase')
        now = self.clock()
        if not force and self.last is not None and now - self.last < self.interval_s:
            return None
        self.last = now
        if len(self.samples) >= MAX_SAMPLES:
            self.truncated = True
            return None
        try:
            devices = self.inventory()
        except (OSError, ValueError, subprocess.SubprocessError):
            devices = None
        row = {'seconds': round(now - self.started, 3), 'phase': phase,
               'devices': copy.deepcopy(devices) if devices else None}
        self.samples.append(row)
        return copy.deepcopy(row['devices'])

    def summary(self):
        valid = [row for row in self.samples if row['devices'] is not None]
        baseline = self.samples[0]['devices'] if self.samples and self.samples[0]['phase'] == 'before_launch' else None
        capacities = {uuid: row['total_mib'] for uuid, row in (baseline or {}).items()}
        consistent = bool(capacities) and all(
            {uuid: device['total_mib'] for uuid, device in row['devices'].items()} == capacities
            for row in valid)
        devices = {}
        for sample in valid:
            for uuid, device in sample['devices'].items():
                entry = devices.setdefault(uuid, {'samples': 0, 'observed_peak_mib': None,
                    'baseline_used_mib': (baseline or {}).get(uuid, {}).get('used_mib')})
                entry['samples'] += 1
                used = device['used_mib']
                if entry['observed_peak_mib'] is None or used > entry['observed_peak_mib']:
                    entry['observed_peak_mib'] = used
        for uuid, entry in devices.items():
            baseline_used = entry['baseline_used_mib']
            entry['observed_delta_mib'] = (max(0, entry['observed_peak_mib'] - baseline_used)
                                           if consistent and baseline_used is not None else None)
        last_phase = self.samples[-1]['phase'] if self.samples else None
        gaps = [right['seconds'] - left['seconds'] for left, right in zip(valid, valid[1:])]
        covered = (consistent and last_phase == 'ready' and len(valid) == len(self.samples)
                   and not self.truncated and any(row['phase'] == 'loading' for row in valid))
        return {'schema_version': 1, 'scope': 'whole_device_startup',
                'status': 'observed' if covered else 'incomplete',
                'ready_observed': last_phase == 'ready' and self.samples[-1]['devices'] is not None,
                'samples': len(self.samples), 'valid_samples': len(valid),
                'inventory_consistent': consistent, 'truncated': self.truncated,
                'max_sample_gap_s': round(max(gaps), 3) if gaps else None,
                'exact_peak_verified': False, 'process_attribution': False, 'devices': devices}


class Sampler:
    def __init__(self, *, clock=time.monotonic, collector=collect):
        self.clock, self.collector = clock, collector
        self.started = clock()
        self.last = None
        self.samples = []
        self.truncated = False
        self._lock = threading.RLock()
        self._active_context = None
        self._seen_context = set()

    def sample(self, root_pid, root_ticks, *, engine=None, force=False, stage=None, phase=None):
        with self._lock:
            context = self._active_context if stage == 'long_context' and phase == 'poll' else None
            return self._sample(root_pid, root_ticks, engine=engine, force=force, stage=stage,
                                phase=phase, context=context, context_phase='poll' if context else None)

    @contextmanager
    def context_request(self, root_pid, root_ticks, label, *, engine=None):
        """Serialize request boundaries with Progress polls of the same sampler."""
        if label not in CONTEXT_REQUESTS:
            raise ValueError('Invalid context request label')
        with self._lock:
            if self._active_context is not None or label in self._seen_context:
                raise ValueError('Overlapping or repeated context request')
            self._seen_context.add(label)
            self._sample(root_pid, root_ticks, engine=engine, force=True,
                         stage='long_context', phase='poll', context=label, context_phase='before')
            self._active_context = label
        try:
            yield
        finally:
            with self._lock:
                self._active_context = None
                self._sample(root_pid, root_ticks, engine=engine, force=True,
                             stage='long_context', phase='poll', context=label, context_phase='after')

    def _sample(self, root_pid, root_ticks, *, engine=None, force=False, stage=None, phase=None,
                context=None, context_phase=None):
        if (stage is None) != (phase is None) or (stage is not None and
                (stage not in WORKLOAD_STAGES or phase not in ('before', 'poll', 'after'))):
            raise ValueError('Invalid workload sample label')
        now = self.clock()
        if not force and self.last is not None and now - self.last < INTERVAL_S:
            return
        self.last = now
        if len(self.samples) >= MAX_SAMPLES:
            self.truncated = True
            return
        row = {"seconds": round(now - self.started, 3), "devices": None}
        if stage is not None:
            row.update(stage=stage, phase=phase)
        if context is not None:
            row.update(context_request=context, context_phase=context_phase)
        try:
            row["devices"] = self.collector(root_pid, root_ticks, engine=engine)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            row["error"] = type(exc).__name__
        self.samples.append(row)

    def summary(self):
        valid = [row["devices"] for row in self.samples if row["devices"] is not None]
        devices = {}
        consistent = bool(valid) and all(
            {u: d["total_mib"] for u, d in sample.items()}
            == {u: d["total_mib"] for u, d in valid[0].items()} for sample in valid)
        for sample in valid:
            for uuid, row in sample.items():
                entry = devices.setdefault(uuid, {"total_mib": row["total_mib"], "samples": 0,
                                                   "process_peak_mib": 0, "device_peak_mib": 0})
                entry["samples"] += 1
                entry["process_peak_mib"] = max(entry["process_peak_mib"], row["process_mib"])
                entry["device_peak_mib"] = max(entry["device_peak_mib"], row["used_mib"])
        observed = sorted(u for u, row in devices.items() if row["process_peak_mib"] > 0)
        complete = (len(valid) >= 2 and len(valid) == len(self.samples) and consistent
                    and not self.truncated and bool(observed))
        return {"schema_version": 1, "scope": "owned_compute_tree_after_readiness",
                "status": "observed" if complete else "incomplete",
                "samples": len(self.samples), "valid_samples": len(valid),
                "inventory_consistent": consistent, "truncated": self.truncated,
                "observed_gpu_uuids": observed, "devices": devices}


    def _scope_summary(self, rows, suite_status, *, phase_key='phase'):
        valid = [r for r in rows if r['devices'] is not None]
        capacities = {u: d['total_mib'] for u, d in valid[0]['devices'].items()} if valid else {}
        consistent = bool(capacities) and all(
            {u: d['total_mib'] for u, d in r['devices'].items()} == capacities for r in valid)
        phases = [r[phase_key] for r in rows]
        bounded = (len(rows) >= 2 and phases[0] == 'before' and phases[-1] == 'after'
                   and phases.count('before') == phases.count('after') == 1)
        polls = sum(r[phase_key] == 'poll' and
                    (phase_key != 'phase' or r.get('context_phase') not in ('before', 'after'))
                    for r in valid)
        devices = {}
        for sample in valid:
            for uuid, d in sample['devices'].items():
                entry = devices.setdefault(uuid, {'total_mib': d['total_mib'], 'samples': 0,
                    'device_peak_mib': 0, 'process_peak_mib': 0})
                entry['samples'] += 1
                entry['device_peak_mib'] = max(entry['device_peak_mib'], d['used_mib'])
                entry['process_peak_mib'] = max(entry['process_peak_mib'], d['process_mib'])
        if consistent and bounded and valid and rows[0]['devices'] is not None:
            for uuid, entry in devices.items():
                start = rows[0]['devices'][uuid]['process_mib']
                entry['before_process_mib'] = start
                entry['observed_process_increase_mib'] = max(0, entry['process_peak_mib'] - start)
        complete = (bounded and consistent and len(valid) == len(rows) and not self.truncated
                    and any(d['process_peak_mib'] > 0 for d in devices.values()))
        status = ('not_sampled' if not rows else 'incomplete' if not complete
                  else 'observed' if polls else 'boundary_only')
        gaps = [b['seconds'] - a['seconds'] for a, b in zip(valid, valid[1:])]
        return {'status': status, 'suite_status': suite_status,
            'samples': len(rows), 'valid_samples': len(valid), 'valid_polls': polls,
            'inventory_consistent': consistent, 'boundaries_present': bounded,
            'max_sample_gap_s': round(max(gaps), 3) if gaps else None, 'devices': devices}

    def workload_summary(self, suites):
        """Separate scoped observations, never extrapolate an exact peak."""
        stages = {}
        for stage in WORKLOAD_STAGES:
            rows = [r for r in self.samples if r.get('stage') == stage]
            suite = suites.get(stage) or {}
            stages[stage] = self._scope_summary(rows, suite.get('status'))
        return {'schema_version': 1, 'scope': 'owned_compute_tree_workload_boundaries_and_polls',
                'exact_peak_verified': False, 'per_tier_attribution': False,
                'truncated': self.truncated, 'stages': stages}

    def context_summary(self, suite, requested_max):
        """One request per calibrated tier; no inference of a different context allocation."""
        cases = {str(row['target_context']): row for row in suite.get('tiers', [])
                 if isinstance(row, dict) and type(row.get('target_context')) is int}
        requests = {}
        for label in CONTEXT_REQUESTS:
            if label != 'calibration' and int(label) > requested_max:
                continue
            rows = [r for r in self.samples if r.get('context_request') == label]
            if label == 'calibration':
                case = suite.get('calibration') or {}
                status = ('CALIBRATED' if case.get('input_tokens') else
                          'UNVERIFIED_USAGE' if case else 'NOT_RECORDED')
                actual = case.get('input_tokens')
            else:
                case = cases.get(label, {})
                status = case.get('status', 'NOT_RECORDED' if rows else 'NOT_RUN')
                actual = case.get('actual_input_tokens')
            requests[label] = dict(self._scope_summary(rows, status, phase_key='context_phase'),
                                   target_context=None if label == 'calibration' else int(label),
                                   actual_input_tokens=actual,
                                   target_input_tokens=case.get('target_input_tokens'))
        return {'schema_version': 1, 'scope': 'owned_compute_tree_context_request_boundaries_and_polls',
                'exact_peak_verified': False, 'independent_cold_starts': False,
                'truncated': self.truncated, 'requests': requests}

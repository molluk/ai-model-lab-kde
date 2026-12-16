"""Read-only NVIDIA compute-process observations for an owned benchmark runtime.

Sampling starts after readiness. Per-device values are never pooled; compute
process rows are not a measurement of graphics allocations or future demand.
"""
from __future__ import annotations

import csv
import io
from pathlib import Path
import re
import shutil
import subprocess
import time

INTERVAL_S = 5.0
MAX_SAMPLES = 4096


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


class Sampler:
    def __init__(self, *, clock=time.monotonic, collector=collect):
        self.clock, self.collector = clock, collector
        self.started = clock()
        self.last = None
        self.samples = []
        self.truncated = False

    def sample(self, root_pid, root_ticks, *, engine=None, force=False):
        now = self.clock()
        if not force and self.last is not None and now - self.last < INTERVAL_S:
            return
        self.last = now
        if len(self.samples) >= MAX_SAMPLES:
            self.truncated = True
            return
        row = {"seconds": round(now - self.started, 3), "devices": None}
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

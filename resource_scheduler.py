"""Conservative single-model admission scheduler for AI Model Lab.

Resource requirements are operator-supplied measured additional allocations,
not inferred from model size or number of agents. Never stops an existing server.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import math
import os
from contextlib import contextmanager
from functools import wraps

import backend_manager
import core
import multi
import skill_manager as sm

GPU_RESERVE_MIB = 1024
RAM_RESERVE_MIB = 4096
TERMINAL = frozenset(("stopped", "completed", "finished", "failed", "cancelled", "archived"))


def _number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def _budget(value):
    if type(value) is not int or not 0 <= value <= 1048576:
        raise ValueError("Memory requirement must be a whole number of MiB")
    return value


def _gpu_rows(metrics):
    return [{"index": r["index"], "name": str(r.get("name", "")),
             "free_mib": r["vram_total"] - r["vram"], "total_mib": r["vram_total"]}
            for r in metrics if type(r.get("index")) is int and _number(r.get("vram")) and
            _number(r.get("vram_total")) and 0 <= r["vram"] <= r["vram_total"] and r["vram_total"] > 0]


def assess(alias, backend, states, sessions, gpus, ram, gpu_index, need_vram, need_ram, *, legacy=False):
    """Pure decision function. Unknown observations block new launches."""
    need_vram, need_ram = _budget(need_vram), _budget(need_ram)
    if not need_vram and not need_ram:
        raise ValueError("Supply measured or conservative additional VRAM/RAM requirements")
    target = states.get(alias, {})
    active = sorted(k for k, s in states.items() if s.get("managed") and s.get("alive"))
    reserved = sorted(k for k, s in states.items() if s.get("launch_pending") or s.get("launch_unconfirmed")
                      or s.get("validation_pending") or s.get("state") == "starting")
    external = sorted(k for k, s in states.items() if s.get("state") == "external")
    blockers = []
    if alias in active and target.get("state") == "running" and target.get("backend_id") == backend:
        if not legacy and not any(k != alias for k in active + reserved + external) and alias not in reserved:
            return {"status": "reuse", "alias": alias, "backend": backend, "blockers": [],
                    "active": active, "reserved": reserved, "external": external,
                    "note": "Reuse the already running model; no allocation or server action."}
    if active or reserved or legacy:
        blockers.append("managed_model_active_or_reserved")
    if external:
        blockers.append("external_endpoint_detected")
    if target.get("state") not in ("stopped", "unstarted"):
        blockers.append("target_not_confirmed_stopped")
    if sessions is None:
        blockers.append("dreamteam_session_status_unknown")
    elif any(r.get("status") not in TERMINAL for r in sessions):
        blockers.append("dreamteam_session_active_or_unknown")
    gpu = next((r for r in gpus if r["index"] == gpu_index), None)
    free_vram = gpu["free_mib"] if gpu else None
    if need_vram:
        if free_vram is None:
            blockers.append("gpu_selection_or_telemetry_unknown")
        elif free_vram < need_vram + GPU_RESERVE_MIB:
            blockers.append("insufficient_vram")
    available = None
    if _number(ram.get("ram_total")) and _number(ram.get("ram")) and ram["ram"] <= ram["ram_total"]:
        available = (ram["ram_total"] - ram["ram"]) * 1024
    if available is None:
        blockers.append("ram_telemetry_unknown")
    elif available < need_ram + RAM_RESERVE_MIB:
        blockers.append("insufficient_ram")
    return {"status": "blocked" if blockers else "ready", "alias": alias, "backend": backend,
            "blockers": blockers, "active": active, "reserved": reserved, "external": external,
            "gpu_index": gpu_index, "free_vram_mib": free_vram, "available_ram_mib": available,
            "required_vram_mib": need_vram, "required_ram_mib": need_ram,
            "vram_reserve_mib": GPU_RESERVE_MIB, "ram_reserve_mib": RAM_RESERVE_MIB,
            "note": "Advisory snapshot, not an OOM guarantee. Other clients may change resource use."}


def _target_gpu(profile, backend, gpus):
    # STRATA runtime profile may choose its own GPU. Only a single detected GPU
    # makes host index unambiguous; never assume a multi-GPU allocation.
    if backend.get("kind") == "strata-cli":
        return gpus[0]["index"] if len(gpus) == 1 else None
    selection = multi.gpu_of(profile)
    if not selection:
        return gpus[0]["index"] if len(gpus) == 1 else None
    if selection.isdigit():
        return int(selection)
    return next((r["index"] for r in multi.gpu_inventory() if r["uuid"] == selection), None)


def sessions():
    """Strict raw session status for admission, without dashboard filtering."""
    try:
        data = sm.request("GET", "/api/sessions").get("sessions")
        if not isinstance(data, list) or any(not isinstance(r, dict) or
                not isinstance(r.get("id"), str) or not r["id"] or
                not isinstance(r.get("status"), str) or not r["status"] for r in data):
            return None
        return data
    except (RuntimeError, ValueError, OSError, AttributeError):
        return None


def validate_gpu_requirement(profile, backend, need_vram):
    """A zero GPU budget is only meaningful for explicitly CPU-only llama.cpp."""
    if _budget(need_vram) == 0 and not (backend.get("kind") == "llama" and
            type(profile.get("ngl")) is int and profile["ngl"] == 0 and
            profile.get("no_kv_offload", True) is True and not profile.get("mmproj")):
        raise ValueError("GPU-backed or unknown profile requires positive VRAM estimate")


def snapshot(alias, need_vram, need_ram):
    multi.validate_alias(alias)
    profile = multi.profile_by_id(alias)
    if not profile:
        raise ValueError("Unknown model profile")
    backend = backend_manager.resolve(profile=profile)
    validate_gpu_requirement(profile, backend, need_vram)
    states = multi.all_states()
    gpus = _gpu_rows(core.all_gpu_metrics())
    records = sessions()
    result = assess(alias, backend["id"], states, records, gpus, core.ram_metrics(),
                    _target_gpu(profile, backend, gpus), need_vram, need_ram,
                    legacy=bool(core.verified("llama")))
    result["profile_hash"] = sm._digest(sm._json_text({"profile": profile, "backend": backend}))
    result["gpus"] = gpus
    result["session_count"] = len(records) if records is not None else None
    return result


@contextmanager
def _admission_lock():
    folder = sm._private_dir("resource-scheduler")
    fd = os.open(folder / ".admission.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Another scheduler admission is in progress") from exc
        yield
    finally:
        os.close(fd)


def exclusive_operation(fn):
    """Share the admission lock with cooperating synthetic benchmark runners."""
    @wraps(fn)
    def wrapped(*args, **kwargs):
        with _admission_lock():
            return fn(*args, **kwargs)
    return wrapped


def launch_checked(alias, need_vram, need_ram, expected_hash):
    """Explicit user action only; serialize admissions from this scheduler."""
    with _admission_lock():
        current = snapshot(alias, need_vram, need_ram)
        if current["profile_hash"] != expected_hash:
            raise RuntimeError("Model profile changed; review the admission plan again")
        if current["status"] == "reuse":
            return {"status": "reuse", "plan": current}
        if current["status"] != "ready":
            raise RuntimeError("Launch blocked: " + ", ".join(current["blockers"]))
        message = multi.launch(alias)
        state = multi.inspect(alias)
        return {"status": state.get("state", "unknown"), "message": message,
                "plan": current}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model", required=True)
    p.add_argument("--vram-mib", type=int, required=True)
    p.add_argument("--ram-mib", type=int, required=True)
    p.add_argument("--launch", action="store_true")
    p.add_argument("--expected-profile-hash")
    args = p.parse_args()
    if args.launch:
        if not args.expected_profile_hash:
            p.error("--launch requires --expected-profile-hash from a reviewed plan")
        result = launch_checked(args.model, args.vram_mib, args.ram_mib, args.expected_profile_hash)
    else:
        result = snapshot(args.model, args.vram_mib, args.ram_mib)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["status"] == "blocked" else 0


if __name__ == "__main__":
    raise SystemExit(main())

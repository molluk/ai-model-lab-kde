"""Explicit, journaled model switching between completed sessions.

No automatic session migration, KV transfer, eviction of external processes,
or rollback launch. The scheduler lock only covers cooperating callers.
"""
from __future__ import annotations

import argparse
import json
import uuid

import backend_manager
import core
import multi
import resource_scheduler as rs
import skill_manager as sm

FORMAT = "ai-model-lab/model-switch-v1"


def config_identity(alias):
    multi.validate_alias(alias)
    profile = multi.profile_by_id(alias)
    if not profile:
        raise ValueError("Unknown model profile: " + alias)
    backend = backend_manager.resolve(profile=profile)
    return profile, backend, sm._digest(sm._json_text({"profile": profile, "backend": backend}))


def sessions():
    # Unlike the dashboard, do not silently filter malformed session records.
    try:
        data = sm.request("GET", "/api/sessions").get("sessions")
        if not isinstance(data, list) or any(not isinstance(r, dict) or not r.get("id") or
                                            not isinstance(r.get("status"), str) for r in data):
            return None
        return data
    except (RuntimeError, ValueError, OSError, AttributeError):
        return None


def plan(source, target, need_vram, need_ram):
    if source == target:
        raise ValueError("Select two different profiles")
    need_vram, need_ram = rs._budget(need_vram), rs._budget(need_ram)
    if not need_vram and not need_ram:
        raise ValueError("Specify measured or conservative target requirements")
    _, sb, source_hash = config_identity(source)
    tp, tb, target_hash = config_identity(target)
    states = multi.all_states()
    src, dst = states.get(source, {}), states.get(target, {})
    identity = multi.stop_identity(src)
    active = sorted(k for k, s in states.items() if s.get("managed") and s.get("alive"))
    blockers = []
    if (not src.get("managed") or not src.get("alive") or src.get("state") != "running" or
            src.get("legacy") or src.get("backend_id") != sb["id"] or not identity):
        blockers.append("source_not_verified_running")
    if src.get("backend_kind") != "strata-cli" and not (
            hasattr(multi.os, "pidfd_open") and hasattr(multi.signal, "pidfd_send_signal")):
        blockers.append("checked_stop_unavailable")
    if active != [source] or core.verified("llama"):
        blockers.append("not_single_managed_source")
    if any(s.get("launch_pending") or s.get("launch_unconfirmed") or s.get("validation_pending") or
           s.get("state") == "starting" for s in states.values()):
        blockers.append("pending_model_lifecycle")
    if any(s.get("state") == "external" for s in states.values()):
        blockers.append("external_endpoint_detected")
    if dst.get("state") not in ("unstarted", "stopped") and not (
            dst.get("state") == "port_conflict" and dst.get("other_alias") == source):
        blockers.append("target_not_confirmed_stopped")
    records = sessions()
    if records is None:
        blockers.append("dreamteam_session_status_unknown")
    elif any(r["status"] not in rs.TERMINAL for r in records):
        blockers.append("dreamteam_session_active_or_unknown")
    gpus = rs._gpu_rows(core.all_gpu_metrics())
    gpu_index = rs._target_gpu(tp, tb, gpus)
    gpu = next((r for r in gpus if r["index"] == gpu_index), None)
    ram = core.ram_metrics()
    if need_vram:
        if gpu is None:
            blockers.append("gpu_selection_or_telemetry_unknown")
        elif gpu["total_mib"] < need_vram + rs.GPU_RESERVE_MIB:
            blockers.append("target_exceeds_total_vram")
    if not rs._number(ram.get("ram_total")):
        blockers.append("ram_telemetry_unknown")
    elif ram["ram_total"] * 1024 < need_ram + rs.RAM_RESERVE_MIB:
        blockers.append("target_exceeds_total_ram")
    fingerprint = {"source": source, "target": target, "source_identity": identity,
                   "source_hash": source_hash, "target_hash": target_hash,
                   "need_vram_mib": need_vram, "need_ram_mib": need_ram}
    return dict(fingerprint, format=FORMAT, fingerprint=sm._digest(sm._json_text(fingerprint)),
                source_backend=sb["id"], target_backend=tb["id"],
                status="blocked" if blockers else "ready_to_stop", blockers=blockers,
                gpu_index=gpu_index, current_free_vram_mib=gpu["free_mib"] if gpu else None,
                note="Actual free memory will be checked again after stopping the source. "
                     "Close all external clients. Session history and backend KV cache are not migrated.")


def execute(source, target, need_vram, need_ram, expected_fingerprint):
    with rs._admission_lock():
        current = plan(source, target, need_vram, need_ram)
        if current["fingerprint"] != expected_fingerprint:
            raise RuntimeError("Switch configuration or source identity changed; review again")
        if current["status"] != "ready_to_stop":
            raise RuntimeError("Switch blocked: " + ", ".join(current["blockers"]))
        transaction = uuid.uuid4().hex
        folder = sm._private_dir("model-switches")
        result = {"format": FORMAT, "id": transaction, "plan": current, "events": []}
        def event(stage, **fields):
            row = {"stage": stage, "time": sm._utc_now(), **fields}
            sm._write_private_json(folder / f"{transaction}-{len(result['events']):02d}.json",
                                   {"format": FORMAT, "id": transaction, "plan": current, "event": row})
            result["events"].append(row)
        event("authorized")
        try:
            event("stopping_source")
            multi.stop(source, expected_identity=current["source_identity"])
            state = multi.inspect(source)
            if state.get("alive") or state.get("state") != "stopped" or multi.launch_reserved(state):
                event("source_stop_unconfirmed")
                return dict(result, status="source_stop_unconfirmed")
            event("source_stopped")
            if config_identity(target)[2] != current["target_hash"]:
                event("target_profile_changed")
                return dict(result, status="blocked_after_stop")
            records = sessions()
            if records is None or any(r["status"] not in rs.TERMINAL for r in records):
                event("sessions_changed")
                return dict(result, status="blocked_after_stop")
            admission = rs.snapshot(target, need_vram, need_ram)
            if admission["profile_hash"] != current["target_hash"] or admission["status"] != "ready":
                event("target_admission_blocked", blockers=admission.get("blockers", []))
                return dict(result, status="blocked_after_stop")
            event("launching_target")
            multi.launch(target)
            state = multi.inspect(target)
            ready = (state.get("managed") and state.get("alive") and state.get("state") == "running"
                     and state.get("backend_id") == current["target_backend"])
            status = "complete" if ready else "target_not_ready"
            event(status, target_state=state.get("state"))
            return dict(result, status=status)
        except Exception as exc:
            event("interrupted", error=type(exc).__name__)
            return dict(result, status="interrupted",
                        note="Inspect both servers before any recovery. No automatic rollback.")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", required=True)
    p.add_argument("--target", required=True)
    p.add_argument("--vram-mib", type=int, required=True)
    p.add_argument("--ram-mib", type=int, required=True)
    p.add_argument("--execute", action="store_true")
    p.add_argument("--expected-fingerprint")
    p.add_argument("--clients-stopped", action="store_true")
    args = p.parse_args()
    if args.execute:
        if not args.expected_fingerprint or not args.clients_stopped:
            p.error("Execution requires reviewed fingerprint and confirmation that other clients stopped")
        result = execute(args.source, args.target, args.vram_mib, args.ram_mib, args.expected_fingerprint)
    else:
        result = plan(args.source, args.target, args.vram_mib, args.ram_mib)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] in ("ready_to_stop", "complete") else 1


if __name__ == "__main__":
    raise SystemExit(main())

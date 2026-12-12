"""Measured, profile-specific resource recommendations; no automatic tuning or eviction."""
from __future__ import annotations

import argparse
import json
import math
import threading
import time
import uuid
from pathlib import Path

import agent_benchmark as ab
import backend_manager as bm
import core
import multi
import resource_scheduler as rs
import skill_manager as sm

FORMAT = "ai-model-lab/resource-calibration-v1"
MAX_RECORDS = 100
SAMPLE_INTERVAL = 1.0
PROMPT = ("Synthetic memory calibration; no tools. Read the following unrelated inventory. "
          + "\n".join(f"Item {i:04d}: archive entry, category {i % 17}." for i in range(256))
          + "\nReply READY.")


def file_stamp(path):
    path = Path(path).resolve(strict=True)
    if not path.is_file():
        raise ValueError("Calibration requires an exact model file")
    st = path.stat()
    return [str(path), st.st_size, st.st_mtime_ns, st.st_ino]


def fingerprint(alias):
    multi.validate_alias(alias)
    p = multi.profile_by_id(alias)
    if not p:
        raise ValueError("Unknown model profile")
    backend = bm.resolve(profile=p)
    kind = backend["kind"]
    if kind == "llama":
        model = core.resolve_gguf(p)
    elif kind == "strata-cli" and p.get("strata_launch") is not None:
        model = bm.strata_model_path(p)
    else:
        raise ValueError("Calibration supports llama.cpp and managed native STRATA launch profiles only")
    if int(p.get("parallel", 1)) != 1:
        raise ValueError("Calibration v1 requires one model slot")
    files = [file_stamp(model), file_stamp(backend["server_bin"])]
    # GGUF shard layout: include all siblings of the same split.
    import re
    split = re.fullmatch(r"(.+)-([0-9]{5})-of-([0-9]{5})\.gguf", model.name)
    if split:
        count = int(split[3])
        if not 1 <= count <= 256:
            raise ValueError("Invalid shard count")
        files += [file_stamp(model.parent / f"{split[1]}-{i:05d}-of-{count:05d}.gguf")
                  for i in range(1, count + 1)]
    if p.get("mmproj"):
        files.append(file_stamp(core.model_root() / p["mmproj"]))
    inventory = multi.gpu_inventory()
    if len(inventory) != 1:
        raise ValueError("Calibration v1 requires exactly one detected NVIDIA GPU")
    gpu = inventory[0]
    # Profile and backend settings are hashed, never stored verbatim.
    profile_hash = sm._digest(sm._json_text({"profile": p, "backend": backend}))
    try:
        driver = Path("/proc/driver/nvidia/version").read_text(encoding="utf-8")
    except OSError:
        driver = None
    key = sm._digest(sm._json_text({"profile_hash": profile_hash, "files": files,
                                   "gpu": gpu, "driver": driver, "ram_total": core.ram_metrics().get("ram_total")}))
    return {"key": key, "profile_hash": profile_hash, "alias": alias, "backend": backend["id"],
            "context": int(p["context"]), "gpu_index": gpu["index"], "gpu_uuid": gpu["uuid"]}


def sample(index):
    gpu = next((g for g in rs._gpu_rows(core.all_gpu_metrics()) if g["index"] == index), None)
    ram = core.ram_metrics()
    if gpu is None or not all(rs._number(ram.get(k)) for k in ("ram", "ram_total", "swap")):
        raise RuntimeError("Incomplete GPU/RAM telemetry")
    if ram["ram"] > ram["ram_total"]:
        raise RuntimeError("Invalid RAM telemetry")
    return {"vram_mib": gpu["total_mib"] - gpu["free_mib"], "ram_mib": ram["ram"] * 1024,
            "swap_mib": ram["swap"] * 1024, "gpu_total_mib": gpu["total_mib"],
            "ram_total_mib": ram["ram_total"] * 1024}


def measure(baseline, samples):
    if len(samples) < 3:
        raise ValueError("Insufficient calibration samples")
    if any(s["gpu_total_mib"] != baseline["gpu_total_mib"] or
           s["ram_total_mib"] != baseline["ram_total_mib"] for s in samples):
        raise ValueError("Hardware capacity changed")
    peaks = {k: max(s[k] for s in samples) for k in ("vram_mib", "ram_mib", "swap_mib")}
    delta = {k: max(0, peaks[k] - baseline[k]) for k in peaks}
    if delta["swap_mib"] > 0:
        raise ValueError("Swap usage increased; calibration is unsuitable for resource recommendations")
    if delta["vram_mib"] <= 0:
        raise ValueError("No positive observed GPU allocation")
    return {"peaks": peaks, "observed_delta": delta, "samples": len(samples),
            "recommended_vram_mib": math.ceil(delta["vram_mib"] * 1.10),
            "recommended_ram_mib": math.ceil(delta["ram_mib"] * 1.10)}


def _folder(key):
    if not isinstance(key, str) or len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
        raise ValueError("Invalid calibration key")
    return sm._private_dir("resource-calibrations", key)


def calibrate(alias, need_vram, need_ram, expected_hash, *, progress=None):
    """Launch once after admission; sample startup and one bounded synthetic request."""
    progress = progress or (lambda _: None)
    with rs._admission_lock():
        identity = fingerprint(alias)
        admission = rs.snapshot(alias, need_vram, need_ram)
        if (admission["profile_hash"] != expected_hash or identity["profile_hash"] != expected_hash
                or admission["status"] != "ready"):
            raise RuntimeError("Calibration requires a reviewed cold-start admission; reuse is not a baseline")
        folder = _folder(identity["key"])
        if len(list(folder.glob("*.json"))) >= MAX_RECORDS:
            raise RuntimeError("Calibration history limit reached")
        baseline = sample(identity["gpu_index"])
        samples, errors = [], []
        stop = threading.Event()
        def sampler():
            while not stop.is_set():
                try:
                    samples.append(sample(identity["gpu_index"]))
                except Exception as exc:
                    errors.append(type(exc).__name__)
                    return
                stop.wait(SAMPLE_INTERVAL)
        worker = threading.Thread(target=sampler, daemon=True)
        worker.start()
        status, reply, failure = "incomplete", {}, None
        try:
            progress("Loading model and sampling host memory")
            multi.launch(alias)
            runtime = ab._identity(alias)
            if runtime["backend"] != identity["backend"] or runtime["context"] != identity["context"]:
                raise RuntimeError("Unexpected backend or configured context")
            startup_sample = sample(identity["gpu_index"])
            samples.append(startup_sample)
            progress("Sampling one synthetic text request")
            reply = ab._chat(runtime["port"], alias, [{"role": "user", "content": PROMPT}], 180, 128)
            if ab._identity(alias) != runtime or fingerprint(alias) != identity:
                raise RuntimeError("Runtime or profile changed")
            final_sample = sample(identity["gpu_index"])
            samples.append(final_sample)
            if type(reply.get("prompt_tokens")) is not int or reply["prompt_tokens"] <= 0:
                raise RuntimeError("Prompt token count unavailable")
            status = "measured"
        except Exception as exc:
            failure = type(exc).__name__
        finally:
            stop.set()
            worker.join()
        result = {"format": FORMAT, "identity": identity, "id": uuid.uuid4().hex,
                  "date": sm._utc_now(), "status": status, "baseline": baseline,
                  "samples": len(samples), "sample_interval_s": SAMPLE_INTERVAL,
                  "prompt_tokens": reply.get("prompt_tokens"), "completion_tokens": reply.get("completion_tokens"),
                  "error": failure, "telemetry_errors": errors,
                  "note": "Host-wide sampled deltas, not isolated allocations or true peaks. "
                          "One short text request; not a full-context, vision or maximum-load guarantee. "
                          "Model remains running. Other clients must remain stopped."}
        if status == "measured" and not errors:
            try:
                result["startup_ready"] = startup_sample
                result["after_request"] = final_sample
                result["measurement"] = measure(baseline, samples)
            except ValueError as exc:
                result.update(status="incomplete", error=str(exc))
        else:
            result["status"] = "incomplete"
        sm._write_private_json(folder / (result["id"] + ".json"), result)
        return result


def recommend(alias):
    identity = fingerprint(alias)
    folder = _folder(identity["key"])
    records = []
    paths = sorted(folder.glob("*.json"))
    if len(paths) > MAX_RECORDS:
        raise ValueError("Calibration history limit exceeded")
    for path in paths:
        sm._record_id(path.stem)
        r = sm._read_private_json(path, 65536)
        if r.get("format") != FORMAT or r.get("identity") != identity or r.get("id") != path.stem:
            raise ValueError("Invalid calibration record")
        if r.get("status") != "measured":
            continue
        if type(r.get("prompt_tokens")) is not int or r["prompt_tokens"] <= 0:
            raise ValueError("Invalid calibration token count")
        m = r.get("measurement", {})
        if not isinstance(m, dict) or not all(type(m.get(k)) is int and 0 <= m[k] <= 1048576
                                              for k in ("recommended_vram_mib", "recommended_ram_mib")):
            raise ValueError("Invalid calibration measurement")
        records.append(r)
    if not records:
        return {"status": "no_measurements", "identity": identity}
    return {"status": "observed", "identity": identity, "runs": len(records),
            "vram_mib": max(r["measurement"]["recommended_vram_mib"] for r in records),
            "ram_mib": max(r["measurement"]["recommended_ram_mib"] for r in records),
            "max_observed_prompt_tokens": max(r["prompt_tokens"] for r in records),
            "sources": [r["id"] for r in records],
            "note": "Max sampled host delta across matching runs + 10%; scheduler reserve is additional. "
                    "No extrapolation to larger context or vision. Review before applying."}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model", required=True)
    p.add_argument("--calibrate", action="store_true")
    p.add_argument("--vram-mib", type=int)
    p.add_argument("--ram-mib", type=int)
    p.add_argument("--expected-profile-hash")
    p.add_argument("--clients-stopped", action="store_true")
    args = p.parse_args()
    if args.calibrate:
        if (args.vram_mib is None or args.ram_mib is None or not args.expected_profile_hash
                or not args.clients_stopped):
            p.error("Calibration requires approved cold-start plan and stopped external clients")
        result = calibrate(args.model, args.vram_mib, args.ram_mib, args.expected_profile_hash)
    else:
        result = recommend(args.model)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] in ("observed", "measured") else 1


if __name__ == "__main__":
    raise SystemExit(main())

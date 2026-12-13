"""Single-flight background snapshots for the GUI, independent of Qt."""
from __future__ import annotations

import queue
import threading
import time


class SnapshotPoller:
    """At most one in-flight collection, including an unread result.

    Workers never access Qt widgets. Shutdown does not wait on monitoring I/O.
    """
    def __init__(self, collect):
        self.collect = collect
        self.results = queue.Queue(maxsize=1)
        self.pending = False
        self.closed = False

    def request(self, *args):
        # request/take/close are called exclusively by the UI thread.
        if self.closed or self.pending:
            return False
        self.pending = True
        def work():
            started = time.monotonic()
            try:
                data = self.collect(*args)
                result = {"data": data, "error": None}
            except Exception as exc:
                result = {"data": None, "error": f"{type(exc).__name__}: {exc}"}
            result["elapsed"] = time.monotonic() - started
            self.results.put_nowait(result)
        try:
            threading.Thread(target=work, name="ai-lab-monitor", daemon=True).start()
        except Exception:
            self.pending = False
            raise
        return True

    def take(self):
        try:
            result = self.results.get_nowait()
        except queue.Empty:
            return None
        self.pending = False
        return None if self.closed else result

    def close(self):
        self.closed = True


def active_states(states):
    return {alias: row for alias, row in states.items()
            if row.get("managed") and row.get("alive")}


def collect_snapshot(selected, builtin_state):
    import core
    import multi
    import custom_services

    errors = {}
    data = {}
    def capture(key, fn):
        try:
            data[key] = fn()
        except Exception as exc:
            errors[key] = f"{type(exc).__name__}: {exc}"

    capture("states", multi.all_states)
    capture("gpus", core.all_gpu_metrics)
    capture("ram", core.ram_metrics)
    def builtins():
        status = core.get_status()
        return {sid: builtin_state(sid, status) for sid in ("webui", "office", "dreamteam", "comfy")}
    capture("builtins", builtins)
    def services():
        return {p["id"]: custom_services.inspect(p["id"]) for p in custom_services.list_profiles()}
    capture("custom", services)
    state = data.get("states", {}).get(selected, {})
    if state.get("backend_kind") == "strata-cli" and state.get("managed") and state.get("alive"):
        capture("telemetry", lambda: {selected: multi.strata_telemetry(state)})
    else:
        data["telemetry"] = {}
    data["errors"] = errors
    return data

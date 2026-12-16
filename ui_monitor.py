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


def read_log_tail(path, cursor=None, *, initial_bytes=50_000, chunk_bytes=32_000, max_backlog=256_000):
    """Read a bounded increment; cursor is immutable and belongs to one view."""
    import codecs
    import os
    import stat

    # O_NONBLOCK prevents a FIFO from stalling the worker before fstat.
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise OSError('Log is not a regular file')
        identity = (str(path), info.st_dev, info.st_ino)
        reset = cursor is None or cursor[:3] != identity or cursor[3] > info.st_size
        offset = max(0, info.st_size - initial_bytes) if reset else cursor[3]
        if info.st_size - offset > max_backlog:
            reset = True
            offset = max(0, info.st_size - initial_bytes)
        decoder = codecs.getincrementaldecoder('utf-8')('replace')
        if not reset:
            decoder.setstate(cursor[4])
        stream.seek(offset)
        data = stream.read(min(chunk_bytes, info.st_size - offset))
        text = decoder.decode(data, final=False)
        return {'cursor': (*identity, stream.tell(), decoder.getstate()),
                'reset': reset, 'text': text, 'start': offset,
                'remaining': max(0, info.st_size - stream.tell())}


def collect_log_tail(generation, alias, state, cursor):
    import multi
    path = multi.log_path(alias, state=state)
    try:
        tail = read_log_tail(path, cursor) if path else None
    except FileNotFoundError:
        tail = None
    return {"generation": generation, "tail": tail}


def custom_service_identity(status):
    """Compare the runtime identity as well as the action shown to the user."""
    return tuple(status.get(key) for key in
                 ('state', 'managed', 'pid', 'ticks', 'owner_id', 'instance_id', 'started_at'))


def service_intent(status, *, custom=False):
    if not custom:
        return {'running': 'stop', 'stopped': 'start'}.get(status)
    if status.get('managed') is True and status.get('state') in ('running', 'starting'):
        return 'stop'
    if status.get('managed') is False and status.get('state') in ('stopped', 'error'):
        return 'start'
    return None


def checked_service_action(displayed, inspect, start, stop, *, custom=False,
                           changed_message='Service state changed; repeat the action.'):
    """Worker-only preflight. Never invert a stale start/stop intent.

    Backend start/stop functions remain responsible for runtime locking and
    ownership verification; this comparison is not an atomic process lease.
    """
    intent = service_intent(displayed, custom=custom)
    if intent is None:
        raise RuntimeError(changed_message)
    current = inspect()
    identity = custom_service_identity if custom else lambda value: value
    if identity(current) != identity(displayed):
        raise RuntimeError(changed_message)
    return (stop if intent == 'stop' else start)()


def model_profile_index(profiles):
    """Preserve the former first-match lookup without a scan per row."""
    result = {}
    for profile in profiles:
        result.setdefault(profile.get('id'), profile)
    return result


def model_row_cells(profile, state, status, color, *, auto='auto', gpu_label='GPU: ',
                    actual_port_label='Actual port', profile_port_label='Profile port'):
    """Immutable display values: text, foreground, tooltip, numeric sort key."""
    live = bool(state.get('managed') and state.get('alive'))
    gpu = str(state.get('gpu') or profile.get('gpu') or auto)
    port = state.get('port') if live else profile.get('port', 8080)
    pid = state.get('pid') if live else None
    foreground = '#e9f0fb' if live else '#8295b1'

    def integer(value, default):
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    return {
        2: (status, color, None, None),
        4: (gpu if len(gpu) < 23 else gpu[:18] + '…', foreground, gpu_label + gpu, None),
        5: (str(port), foreground, actual_port_label if live else profile_port_label,
            integer(port, -1)),
        6: (str(pid) if pid else '—', foreground, None,
            integer(pid or 0, -1) if live else -1),
    }


def model_row_changes(previous, current, sort_column, filter_columns):
    """A tooltip/color-only update must not trigger a sort or filter pass."""
    changed = tuple(column for column, cell in current.items()
                    if previous.get(column) != cell)
    def sort_key(column, cell):
        if cell is None:
            return None
        return cell[3] if column in (3, 5, 6) else cell[0].casefold()

    resort = sort_column in changed and (
        sort_key(sort_column, previous.get(sort_column)) != sort_key(sort_column, current[sort_column]))
    refilter = any(column in filter_columns and (
        column not in previous or previous[column][0] != current[column][0])
        for column in changed)
    return changed, resort, refilter


class CachedSnapshotPoller:
    """TTL wrapper with explicit invalidation of any in-flight result.

    All public calls belong to the UI thread, just like SnapshotPoller.
    The worker only invokes collect; the clock controls retry cadence.
    """
    def __init__(self, collect, *, interval=30, clock=time.monotonic):
        self.poller = SnapshotPoller(collect)
        self.interval = interval
        self.clock = clock
        self.next_due = 0
        self.generation = 0
        self.requested_generation = None

    def invalidate(self):
        self.generation += 1
        self.next_due = 0

    def request(self, *args):
        if self.clock() < self.next_due:
            return False
        if not self.poller.request(*args):
            return False
        self.requested_generation = self.generation
        return True

    def take(self):
        result = self.poller.take()
        if result is None:
            return None
        if self.requested_generation != self.generation:
            return None
        self.next_due = self.clock() + self.interval
        return result

    def close(self):
        self.poller.close()


FULL_LOG_LIMIT = 2_000_000
FULL_LOG_CHUNK = 64_000


def collect_full_log(alias, state, path, cursor):
    """Resolve the initial file in the worker, then follow that exact path."""
    from pathlib import Path
    import multi

    try:
        if path is None:
            path = multi.log_path(alias, state=state)
        if path is None:
            return {"path": None, "tail": None}
        path = str(Path(path).absolute())
        tail = read_log_tail(path, cursor, initial_bytes=FULL_LOG_LIMIT,
                             chunk_bytes=FULL_LOG_CHUNK, max_backlog=FULL_LOG_LIMIT)
        return {"path": path, "tail": tail}
    except FileNotFoundError:
        return {"path": path, "tail": None}


def collect_client_availability():
    """Probe local clients in a worker; distinguish missing from probe errors."""
    import client_launcher

    result = {}
    for client in client_launcher.CLIENTS:
        try:
            client_launcher.find_executable(client)
            result[client] = {'installed': True, 'error': None}
        except FileNotFoundError:
            result[client] = {'installed': False, 'error': None}
        except Exception as exc:
            result[client] = {'installed': None, 'error': f'{type(exc).__name__}: {exc}'}
    return result


def instance_table_rows(states, profiles, *, auto='auto', now=None):
    """Build text cells from a snapshot without filesystem or Qt access."""
    from datetime import datetime

    indexed = model_profile_index(profiles)
    rows = []
    for alias, state in active_states(states).items():
        profile = indexed.get(alias, {})
        uptime = '—'
        try:
            since = datetime.fromisoformat(state.get('started_at') or '')
            current = now if now is not None else datetime.now(since.tzinfo)
            elapsed = max(0, int((current - since).total_seconds()))
            uptime = f'{elapsed // 3600:02}:{(elapsed // 60) % 60:02}:{elapsed % 60:02}'
        except (ValueError, TypeError, OverflowError):
            pass
        fields = (alias, state.get('gpu') or profile.get('gpu') or auto,
                  state.get('port', profile.get('port', 8080)), state.get('state'),
                  state.get('pid') or '—', uptime)
        rows.append(tuple(str(value if value is not None else '—') for value in fields))
    return rows


def benchmark_profile_rows(profiles):
    """Return display-only rows; never expose mutable model definitions to Qt."""
    rows = []
    for profile in profiles:
        if not isinstance(profile, dict) or not profile.get('id'):
            continue
        alias = str(profile['id'])
        try:
            context = f"{int(profile.get('context', 0) or 0) // 1024}K"
        except (ValueError, TypeError, OverflowError):
            context = '—'
        label = (f"{profile.get('name') or alias} · {alias} · "
                 f"{context} · GPU {profile.get('gpu') or 'авто'} · :{profile.get('port', 8080)}")
        rows.append((alias, label))
    return tuple(rows)


def collect_benchmark_profiles():
    """Strict read: a broken config must not look like an empty model list."""
    import json
    import core

    try:
        data = json.loads(core.MODELS.read_text(encoding='utf-8'))
    except FileNotFoundError:
        data = json.loads((core.ROOT / 'models.example.json').read_text(encoding='utf-8'))
    if not isinstance(data, dict) or not isinstance(data.get('models'), list):
        raise ValueError('models.json: expected a models list')
    return benchmark_profile_rows(data['models'])


def collect_runtime_snapshot(selected):
    """Runtime and selected STRATA telemetry; no system GPU or service queries."""
    import multi

    data, errors = {}, {}
    try:
        data['states'] = multi.all_states()
    except Exception as exc:
        errors['states'] = f'{type(exc).__name__}: {exc}'
    state = data.get('states', {}).get(selected, {})
    if state.get('backend_kind') == 'strata-cli' and state.get('managed') and state.get('alive'):
        try:
            data['telemetry'] = {selected: multi.strata_telemetry(state)}
        except Exception as exc:
            errors['telemetry'] = f'{type(exc).__name__}: {exc}'
    else:
        data['telemetry'] = {}
    data['errors'] = errors
    return data


def collect_service_snapshot(builtin_state):
    """Read service profiles and their states together, outside Qt."""
    import core
    import custom_services

    data, errors = {}, {}
    try:
        status = core.get_status()
        data['builtins'] = {sid: builtin_state(sid, status)
                            for sid in ('webui', 'office', 'dreamteam', 'comfy')}
    except Exception as exc:
        errors['builtins'] = f'{type(exc).__name__}: {exc}'
    try:
        profiles = custom_services.list_profiles()
        states = {p['id']: custom_services.inspect(p['id']) for p in profiles}
        data.update(custom_profiles=profiles, custom=states)
    except Exception as exc:
        errors['custom'] = f'{type(exc).__name__}: {exc}'
    data['errors'] = errors
    return data


class MonitorChannel:
    """Independent single-flight lane with start-to-start cadence and invalidation."""
    def __init__(self, collect, *, interval=0, clock=time.monotonic):
        self.poller = SnapshotPoller(collect)
        self.clock = clock
        self.interval = interval
        self.next_due = 0
        self.generation = 0
        self.request_generation = None
        self.pending_since = None

    def request(self, *args):
        now = self.clock()
        if now < self.next_due or not self.poller.request(*args):
            return False
        self.request_generation = self.generation
        self.pending_since = now
        self.next_due = now + self.interval
        return True

    def invalidate(self):
        self.generation += 1
        self.next_due = 0

    def take(self):
        result = self.poller.take()
        if result is None:
            return None
        self.pending_since = None
        return result if self.request_generation == self.generation else None

    def slow(self, threshold=10):
        return self.pending_since is not None and self.clock() - self.pending_since >= threshold

    def close(self):
        self.poller.close()


def monitor_intervals(background):
    """Only presentation polling changes; jobs and server lifecycles do not."""
    return (15000, 1000) if background else (3000, 200)


class ProcessUsageSampler:
    """Read only the current process (Linux); CPU percent is per logical core."""
    def __init__(self, *, clock=time.monotonic, cpu_clock=time.process_time, read_status=None):
        self.clock = clock
        self.cpu_clock = cpu_clock
        self.read_status = read_status or self._read_status
        self.previous = None

    @staticmethod
    def _read_status():
        from pathlib import Path
        return Path('/proc/self/status').read_text(encoding='utf-8')

    def __call__(self):
        fields = dict(line.split(':', 1) for line in self.read_status().splitlines() if ':' in line)
        def memory(key):
            value, unit = fields[key].split()
            if unit != 'kB' or int(value) < 0:
                raise ValueError('Invalid process memory field: ' + key)
            return round(int(value) / 1024, 2)
        rss = memory('VmRSS')
        peak = memory('VmHWM')
        threads = int(fields['Threads'].strip())
        if threads < 1:
            raise ValueError('Invalid process thread count')
        now, cpu = self.clock(), self.cpu_clock()
        percent = None
        if self.previous is not None:
            old_now, old_cpu = self.previous
            if now > old_now and cpu >= old_cpu:
                percent = round((cpu - old_cpu) / (now - old_now) * 100, 2)
        self.previous = (now, cpu)
        return dict(cpu_percent_one_core=percent, rss_mib=rss, peak_rss_mib=peak, threads=threads)


def cpu_counters(text):
    """Linux jiffies; guest/guest_nice are already included in user/nice."""
    counters = {}
    for line in text.splitlines():
        fields = line.split()
        if not fields or not (fields[0] == 'cpu' or
                              fields[0].startswith('cpu') and fields[0][3:].isdecimal()):
            continue
        try:
            ticks = tuple(int(v) for v in fields[1:9])
            if len(ticks) < 4 or any(v < 0 for v in ticks):
                continue
            idle = ticks[3] + (ticks[4] if len(ticks) > 4 else 0)
            counters[fields[0]] = (sum(ticks), idle)
        except ValueError:
            continue
    return counters


def cpu_percent(previous, current):
    if previous is None or current is None:
        return None
    total, idle = (b - a for a, b in zip(previous, current))
    if total <= 0 or not 0 <= idle <= total:
        return None
    return round(100 * (total - idle) / total, 1)


def cpuinfo_frequencies(text):
    values = {}
    for section in text.split('\n\n'):
        fields = dict((k.strip(), v.strip()) for line in section.splitlines()
                      if ':' in line for k, v in [line.split(':', 1)])
        try:
            mhz = float(fields['cpu MHz'])
            if 0 < mhz < 100000:
                values[int(fields['processor'])] = round(mhz, 1)
        except (KeyError, ValueError):
            continue
    return values


class CpuSampler:
    """Single-flight Linux CPU sampler. No subprocesses, no Qt, no GPU polling."""
    HWMON_CPU = {'coretemp', 'k10temp', 'zenpower', 'cpu_thermal'}

    def __init__(self, *, proc=None, sysfs=None, clock=time.monotonic):
        from pathlib import Path
        self.proc = Path(proc or '/proc')
        self.sysfs = Path(sysfs or '/sys')
        self.clock = clock
        self.previous = {}
        self.previous_at = None

    @staticmethod
    def _read(path):
        try:
            return path.read_text(encoding='utf-8').strip()
        except (OSError, UnicodeError):
            return ''

    def temperatures(self):
        sensors = []
        for device in sorted((self.sysfs / 'class/hwmon').glob('hwmon*')):
            driver = self._read(device / 'name')
            if driver not in self.HWMON_CPU:
                continue
            for entry in sorted(device.glob('temp[0-9]*_input')):
                try:
                    temp = int(self._read(entry)) / 1000
                except ValueError:
                    continue
                if not -50 <= temp <= 150:
                    continue
                label = self._read(entry.with_name(entry.name.replace('_input', '_label'))) or entry.stem
                sensors.append({'driver': driver, 'device': device.name, 'label': label, 'celsius': temp})
        return sensors

    def __call__(self):
        now = self.clock()
        current = cpu_counters(self._read(self.proc / 'stat'))
        if 'cpu' not in current:
            self.previous = {}
            self.previous_at = None
            raise ValueError('CPU counters unavailable')
        fallback = cpuinfo_frequencies(self._read(self.proc / 'cpuinfo'))
        cores = []
        for name in sorted((k for k in current if k != 'cpu'), key=lambda k: int(k[3:])):
            index = int(name[3:])
            mhz, source = fallback.get(index), 'proc_cpuinfo'
            raw = self._read(self.sysfs / f'devices/system/cpu/cpu{index}/cpufreq/scaling_cur_freq')
            try:
                khz = int(raw)
                if 0 < khz < 100000000:
                    mhz, source = round(khz / 1000, 1), 'cpufreq'
            except ValueError:
                pass
            cores.append({'index': index, 'util': cpu_percent(self.previous.get(name), current[name]),
                          'mhz': mhz, 'frequency_source': source if mhz is not None else None})
        temps = self.temperatures()
        freqs = [c['mhz'] for c in cores if c['mhz'] is not None]
        data = {'util': cpu_percent(self.previous.get('cpu'), current['cpu']),
                'cores': cores, 'logical_count': len(cores),
                'frequency_avg_mhz': round(sum(freqs) / len(freqs), 1) if freqs else None,
                'temperature_max_c': max((t['celsius'] for t in temps), default=None),
                'temperatures': temps,
                'interval_s': round(now - self.previous_at, 3) if self.previous_at is not None else None}
        self.previous, self.previous_at = current, now
        return data

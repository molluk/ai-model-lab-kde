"""Multiple independent local llama.cpp instances, strictly owned by this application.

Each profile has its own localhost TCP port, CUDA_VISIBLE_DEVICES selection and PID
identity. Never terminate a process that fails the /proc identity checks.
"""
from __future__ import annotations
import contextlib
import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import time
import uuid

import core
import backend_manager
import strata_process

INSTANCES = core.DATA / 'instances'
_CHILDREN = {}  # Hold Popen handles until graceful shutdown; prevents zombies/warnings.


def validate_alias(alias):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}', alias or ''):
        raise ValueError('ID/alias: латиница, цифры, точка, дефис и _ (до 80 символов)')
    return alias


def port_of(profile):
    port = int(profile.get('port', 8080))
    if not 1024 <= port <= 65535:
        raise ValueError('Порт должен быть 1024–65535')
    return port


def gpu_of(profile):
    """Empty means leave CUDA device selection to llama.cpp; UUID/index otherwise."""
    gpu = str(profile.get('gpu', '') or '').strip()
    if gpu and not re.fullmatch(r'(?:\d{1,3}|GPU-[A-Za-z0-9-]{10,80})', gpu):
        raise ValueError('GPU: индекс CUDA (0, 1…) либо полный UUID вида GPU-…')
    return gpu


def profile_by_id(alias):
    return core.model_by_id(alias)


def meta_path(alias):
    return INSTANCES / (validate_alias(alias) + '.json')


@contextlib.contextmanager
def locked():
    core.prepare()
    INSTANCES.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (INSTANCES / '.lock').open('a+b') as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def metadata(alias):
    return core.load_json(meta_path(alias), {}) or {}


def record(alias, **updates):
    with locked():
        prior = metadata(alias)
        prior.update(updates)
        prior['alias'] = alias
        core.atomic_json(meta_path(alias), prior)
    return prior


# A delayed status/stop reply must not overwrite metadata for a newer launch.
_LEASE_KEYS = ("started_at", "launch_id", "boot_id", "backend_id", "backend_kind", "strata_profile",
               "strata_preset", "owner_id", "instance_id", "launch_pending", "launch_unconfirmed")


def same_lease(prior, expected):
    keys = _LEASE_KEYS
    if expected.get("backend_kind") != "strata-cli":
        keys += ("pid", "ticks")
    return all(prior.get(key) == expected.get(key) for key in keys)


def record_if_current(alias, expected, *, require_states=None, **updates):
    with locked():
        prior = metadata(alias)
        if not same_lease(prior, expected):
            return False
        if require_states is not None and prior.get("state") not in require_states:
            return False
        prior.update(updates)
        prior["alias"] = alias
        core.atomic_json(meta_path(alias), prior)
        return True


def strata_stopped(meta, status):
    return (status.get("ok") is True and status.get("state") == "stopped"
            and status.get("profile") == meta.get("strata_profile"))


def launch_reserved(meta):
    # A native launch may outlive its CLI even after an error or timeout.
    return bool(meta.get("launch_pending") or meta.get("launch_unconfirmed") or meta.get("local_launch_pending"))


def owned(meta, status=None):
    """Confirm this app owns the exact process or STRATA runtime instance in metadata."""
    if meta.get("backend_kind") == "strata-cli":
        try:
            profile_id = str(meta["strata_profile"])
            expected_owner = str(meta["owner_id"])
            if not profile_id or not expected_owner:
                return False
            if status is None:
                backend = backend_manager.resolve(backend_id=meta["backend_id"])
                status = backend_manager.strata_cli_runtime_status(backend, profile_id)
            if status.get("profile") != profile_id or status.get("ok") is False:
                return False
            stage = status.get("state")
            if stage not in ("ready", "starting", "failed"):
                return False
            if not re.fullmatch(r"[0-9a-f]{32}", expected_owner):
                return False
            if status.get("owner_id") != expected_owner:
                return False
            expected_instance = meta.get("instance_id")
            actual_instance = status.get("instance_id")
            if expected_instance and actual_instance != expected_instance:
                return False
            if meta.get("strata_preset") and not expected_instance:
                return False
            return True
        except (KeyError, TypeError, ValueError, RuntimeError, OSError):
            return False
    try:
        if not core.record_boot_matches(meta):
            return False
        pid = int(meta['pid'])
        if pid < 2 or int(meta.get('ticks', -1)) != core.start_ticks(pid):
            return False
        if str(Path('/proc').joinpath(str(pid), 'exe').resolve()) != meta.get('exe'):
            return False
        raw = Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
        args = [x.decode(errors='replace') for x in raw if x]
        if meta.get("backend_kind") == "strata":
            return args == meta.get("argv") and "--engine" in args and args[args.index("--engine") + 1] == "strata"
        if '--alias' not in args or args[args.index('--alias') + 1] != meta['alias']:
            return False
        if '--port' not in args or int(args[args.index('--port') + 1]) != int(meta['port']):
            return False
        return True
    except (OSError, IndexError, KeyError, ValueError):
        return False


def inspect(alias):
    """Return normalized state for llama.cpp, legacy STRATA and current STRATA runtime profiles."""
    try:
        validate_alias(alias)
    except (ValueError, TypeError):
        return {"state": "invalid_profile", "managed": False, "alive": False,
                "port": None, "error": "Некорректный ID модели: длина максимум 80 символов"}
    m = metadata(alias)
    try:
        intent = core.pending_launch(meta_path(alias))
    except (OSError, ValueError):
        intent = {'invalid': True}
    if intent:
        profile = profile_by_id(alias) or {}
        return {**m, 'state': 'error', 'managed': False, 'alive': False,
                'local_launch_pending': True, 'port': intent.get('port') or profile.get('port') or m.get('port', 8080),
                'error': 'Неподтверждённый локальный запуск; проверь Runtime Recovery'}
    if core.scope_record_reserved(m):
        return {**m, 'state': 'error', 'managed': False, 'alive': False,
                'local_launch_pending': True,
                'error': 'Резерв scope сохранён; проверь Runtime Recovery'}
    p = profile_by_id(alias) or {'port': m.get('port', 8080)}
    selected_backend = None
    try:
        selected_backend = backend_manager.resolve(profile=p)
        backend_info = {
            'backend_id': selected_backend['id'],
            'backend_name': selected_backend['name'],
            'backend_bin': selected_backend['server_bin'],
        }
    except Exception as exc:
        backend_info = {
            'backend_id': str(p.get('backend') or backend_manager.DEFAULT_BACKEND_ID),
            'backend_error': str(exc),
        }

    metadata_active = bool(
        launch_reserved(m) or m.get("state") in ("running", "starting", "error")
    )
    backend_kind = m.get("backend_kind") if metadata_active else (
        selected_backend or {}
    ).get("kind", m.get("backend_kind", "llama"))
    if backend_kind == "strata-cli" and m.get("launch_pending"):
        launcher_owner = m.get("launch_owner_pid")
        if launcher_owner and core.start_ticks(launcher_owner) != m.get("launch_owner_ticks"):
            if not record_if_current(alias, m, state="error", launch_pending=False,
                                     launch_unconfirmed=bool(m.get("launch_unconfirmed") or not m.get("strata_preset")),
                                     error="Запуск прерван; runtime не принят без подтверждения владельца"):
                return inspect(alias)
            m = metadata(alias)
        else:
            return {**backend_info, **m, 'state': 'starting', 'managed': True,
                    'port': int(m.get('port', port_of(p))), 'alive': False}

    runtime_status = None
    if backend_kind == "strata-cli" and m.get("strata_profile") and metadata_active:
        try:
            runtime_backend = backend_manager.resolve(
                backend_id=m.get("backend_id") or (selected_backend or {}).get("id")
            )
            runtime_status = backend_manager.strata_cli_runtime_status(
                runtime_backend, m["strata_profile"]
            )
            if strata_stopped(m, runtime_status):
                # The detached Python Control launcher may still be preparing
                # a runtime even after the GUI exits or the direct CLI times out.
                # A stopped status alone is not sufficient to release its lease.
                if launch_reserved(m) and m.get("strata_preset"):
                    pending_pids = strata_process.native_launcher_pids(m["strata_preset"])
                    if pending_pids is None or pending_pids or core.port_open(int(m["port"])):
                        return {**backend_info, **m, "state": "error", "managed": False,
                                "alive": False, "runtime_state": "stopped",
                                "launcher_pids": pending_pids,
                                "error": "STRATA: завершение launch не подтверждено; резерв сохранён"}
                if not record_if_current(
                    alias, m, state="stopped", launch_pending=False,
                    launch_unconfirmed=False, validation_pending=False,
                    owner_id="", instance_id="", host_pid=None, pid=None,
                    stopped_at=dt.datetime.now().isoformat(),
                ):
                    return inspect(alias)
                m = metadata(alias)
        except Exception as exc:
            runtime_status = {"state": "error", "error": str(exc)}
    live = owned(m, status=runtime_status) if backend_kind == "strata-cli" else owned(m)

    # Metadata stores the last launch port. For a stopped model, respect the
    # newly edited profile port; for a live process, use its actual launch port.
    port = int(m.get('port', port_of(p))) if live else port_of(p)
    if live:
        if backend_kind == "strata-cli":
            runtime_state = (runtime_status or {}).get("state", "unknown")
            stage = "running" if runtime_state == "ready" else (
                "starting" if runtime_state == "starting" else "error"
            )
            if m.get("validation_pending"):
                stage = "error" if m.get("state") == "error" else "starting"
            return {
                **backend_info, **m, 'state': stage, 'runtime_state': runtime_state,
                'pid': (runtime_status or {}).get("child_pid"),
                'host_pid': (runtime_status or {}).get("host_pid"),
                'runtime_error': (runtime_status or {}).get("error", ""),
                'managed': True, 'port': port, 'alive': True,
            }
        active = core.json_api(f'http://127.0.0.1:{port}/health', timeout=.3)
        running = isinstance(active, dict) and active.get('status') == 'ok'
        if m.get("backend_kind") == "strata":
            try:
                running = backend_manager.ready_for_profile(
                    {**p, 'id': alias, 'port': port, 'context': m['context']},
                    {'kind': 'strata'}, active)
            except (RuntimeError, KeyError, ValueError) as exc:
                return {**backend_info, **m, 'state': 'error', 'error': str(exc),
                        'managed': True, 'port': port, 'alive': True}
        stage = 'running' if running else 'starting'
        return {**backend_info, **m, 'state': stage, 'managed': True, 'port': port, 'alive': True}

    # Legacy v3.1 server remains manageable, but isn't implicitly replaced.
    legacy = core.verified('llama')
    if legacy and legacy.get('alias') == alias:
        return {**backend_info, **legacy, 'state': 'running', 'managed': True, 'legacy': True,
                'port': 8080, 'alive': True}
    if m:
        stage = m.get('state', 'stopped')
        if backend_kind == "strata-cli" and strata_stopped(m, runtime_status or {}):
            stage = "stopped"
        elif stage in ('running', 'starting'):
            stage = 'error'
        elif stage not in ('stopped', 'error'):
            stage = 'stopped'
    else:
        stage = 'unstarted'
    if core.port_open(port):
        if INSTANCES.is_dir():
            for file in INSTANCES.glob('*.json'):
                other = core.load_json(file, {}) or {}
                if other.get('alias') != alias and (
                    owned(other) or launch_reserved(other)
                ) and int(other.get('port', 0)) == port:
                    return {**m, **backend_info, 'state': 'port_conflict',
                            'other_alias': other['alias'], 'managed': False, 'port': port, 'alive': False}
        if legacy and legacy.get('alias') != alias and port == 8080:
            return {**m, **backend_info, 'state': 'port_conflict', 'other_alias': legacy['alias'],
                    'managed': False, 'port': port, 'alive': False}
        return {**m, **backend_info, 'state': 'external', 'managed': False, 'port': port, 'alive': False}
    return {**m, **backend_info, 'state': stage, 'managed': False, 'port': port, 'alive': False}

def all_states():
    profiles = core.config().get('models', [])
    result = {p['id']: inspect(p['id']) for p in profiles}
    if INSTANCES.exists():
        aliases = {path.stem for path in INSTANCES.glob('*.json')}
        aliases.update(path.name[1:-len('.json.launch')] for path in INSTANCES.glob('.*.json.launch'))
        for alias in sorted(aliases):
            if alias not in result:
                result[alias] = inspect(alias)
    return result


def active_instances():
    return {k: v for k, v in all_states().items() if v.get('managed') and v.get('alive')}



def check_local_journals(alias, port):
    # All launch paths call this while holding the shared instances lock.
    # A dead leader does not release the port while workers remain.
    for record in INSTANCES.glob('*.json'):
        previous = core.runtime_record(record)
        if core.scope_record_reserved(previous) and (record.stem == alias or previous.get('port') in (None, port)):
            raise RuntimeError('Scope runtime reservation requires separate recovery')
        if (record.stem == alias or previous.get('port') == port) and not owned(previous):
            core.require_empty_session(previous)
    for journal in INSTANCES.glob('.*.json.launch'):
        name = journal.name[1:-len('.json.launch')]
        validate_alias(name)
        intent = core.pending_launch(meta_path(name))
        if intent and (name == alias or intent.get('port') in (None, port)):
            raise RuntimeError(f'{name}: неподтверждённый запуск; проверь Runtime Recovery')


def _launch_strata_cli(alias, profile, backend, port, gpu, *, cancel_event=None):
    """Start an existing STRATA profile under an owner tied to this AI Model Lab process."""
    if profile.get("strata_launch") is not None:
        return _launch_strata_native(alias, profile, backend, port, gpu, cancel_event=cancel_event)
    if gpu:
        raise ValueError(
            "STRATA CLI использует GPU из сохранённого STRATA runtime-профиля. "
            "Очисти поле GPU в профиле AI Model Lab."
        )
    if core.verified('llama'):
        raise RuntimeError("Сначала останови управляемый llama.cpp server.")
    if core.port_open(port):
        raise RuntimeError(
            f"Порт {port} уже занят. Внешний процесс не перехватываю и не останавливаю."
        )

    profile_id = backend_manager.strata_cli_profile_for_model(profile, backend)
    current = backend_manager.strata_cli_runtime_status(backend, profile_id)
    if current.get("state") in ("ready", "starting"):
        raise RuntimeError(
            f"STRATA profile {profile_id} уже работает ({current.get('state')}). "
            "AI Model Lab не перехватывает внешний runtime."
        )

    core.prepare()
    with locked():
        check_local_journals(alias, port)
        prior = core.runtime_record(meta_path(alias))
        if owned(prior):
            raise RuntimeError("Экземпляр модели уже запущен")
        if launch_reserved(prior):
            raise RuntimeError("Предыдущий запуск STRATA ещё не завершён или не подтверждён; проверь runtime и журнал")
        if core.port_open(port):
            raise RuntimeError(f"Порт {port} уже занят. Чужой процесс не останавливаю.")
        for rec in INSTANCES.glob("*.json"):
            other = core.load_json(rec, {}) or {}
            if rec.stem == alias:
                continue
            same_port = int(other.get("port", 0)) == port
            if same_port and (owned(other) or launch_reserved(other)):
                raise RuntimeError(f"Порт {port} уже назначен экземпляру {rec.stem}")
        log = core.LOGS / f"strata_{alias}_{dt.datetime.now():%Y%m%d_%H%M%S}.log"
        meta = {
            "alias": alias, "port": port, "context": int(profile["context"]),
            "gpu": "", "backend_id": backend["id"], "backend_name": backend["name"],
            "backend_bin": backend["server_bin"], "backend_kind": "strata-cli",
            "strata_profile": profile_id, "log": str(log), "state": "starting",
            "launch_pending": True, "launch_unconfirmed": True, "launch_owner_pid": os.getpid(),
            "launch_owner_ticks": core.start_ticks(os.getpid()),
            "started_at": dt.datetime.now().isoformat(),
        }
        core.atomic_json(meta_path(alias), meta)

    try:
        payload, output, code = backend_manager.strata_cli_runtime_start(
            backend, profile_id, owner_pid=os.getpid(), wait=1800, timeout=1830
        )
        with log.open("ab", buffering=0) as stream:
            stream.write(output.encode("utf-8", errors="replace"))
        stage = payload.get("state")
        if code and stage not in ("ready", "starting"):
            error = payload.get("error") or payload.get("message") or output.strip()[-1200:]
            raise RuntimeError(f"STRATA runtime start завершился с кодом {code}: {error}")
        if stage not in ("ready", "starting"):
            error = payload.get("error") or payload.get("message") or "неизвестное состояние"
            raise RuntimeError(f"STRATA не запустила модель: {error}")
        backend_manager.strata_runtime_identity(payload, profile_id, require_instance=(stage == "ready"))
        if not record_if_current(
            alias, meta, owner_id=payload.get("owner_id"),
            instance_id=payload.get("instance_id"), host_pid=payload.get("host_pid"),
            launch_pending=False, launch_unconfirmed=False,
            state="running" if stage == "ready" else "starting", error="",
        ):
            raise RuntimeError("STRATA: запись запуска была заменена")
        return (
            f"✅ {alias}: STRATA {stage}, runtime={profile_id}, "
            f"GPU из STRATA profile, порт={port}, лог={log}"
        )
    except subprocess.TimeoutExpired as exc:
        partial = exc.stdout or b""
        if isinstance(partial, str):
            partial = partial.encode("utf-8", errors="replace")
        if partial:
            with log.open("ab", buffering=0) as stream:
                stream.write(partial)
        try:
            status = backend_manager.strata_cli_runtime_status(backend, profile_id)
        except Exception:
            status = {}
        stage = status.get("state")
        # A timeout is not evidence that this invocation created the lease.
        # Never adopt a runtime that might have been started by somebody else.
        if (stage in ("ready", "starting") and meta.get("owner_id")
                and status.get("owner_id") == meta["owner_id"]):
            if record_if_current(
                alias, meta, owner_id=status.get("owner_id"), instance_id=status.get("instance_id"),
                host_pid=status.get("host_pid"), launch_pending=False, launch_unconfirmed=False,
                state="running" if stage == "ready" else "starting",
            ):
                return f"{alias}: STRATA ещё загружает модель; runtime={profile_id}, порт={port}, лог={log}"
        record_if_current(alias, meta, state="error", launch_pending=False,
                          error="Тайм-аут ожидания STRATA runtime start")
        raise RuntimeError(f"STRATA runtime start: тайм-аут; проверь журнал {log}") from None
    except Exception as exc:
        record_if_current(alias, meta, state="error", launch_pending=False, error=str(exc))
        raise



def _launch_strata_native(alias, profile, backend, port, gpu, *, cancel_event=None):
    """Create a unique launch preset; only adopt a newly created Control lease."""
    preset = "lab-" + uuid.uuid4().hex
    profile_id = "launch-" + preset
    args = backend_manager.strata_launch_args(profile, preset)
    if gpu:
        verify_gpu_selection(gpu)
    core.prepare()
    with locked():
        check_local_journals(alias, port)
        prior = core.runtime_record(meta_path(alias))
        if owned(prior) or launch_reserved(prior):
            raise RuntimeError("Экземпляр уже запущен, загружается или предыдущий launch не подтверждён; проверь runtime и журнал")
        if core.port_open(port):
            raise RuntimeError(f"Порт {port} занят; чужой процесс не останавливаю")
        for rec in INSTANCES.glob("*.json"):
            other = core.load_json(rec, {}) or {}
            if rec.stem != alias and int(other.get("port", 0)) == port and (
                    launch_reserved(other) or owned(other)):
                raise RuntimeError(f"Порт {port} занят профилем {rec.stem}")
        log = core.LOGS / f"strata_{alias}_{preset}.log"
        meta = {"alias": alias, "port": port, "context": int(profile["context"]),
                "gpu": gpu, "backend_id": backend["id"], "backend_name": backend["name"],
                "backend_bin": backend["server_bin"], "backend_kind": "strata-cli",
                "strata_profile": profile_id, "strata_preset": preset,
                "log": str(log), "state": "starting", "launch_pending": True,
                "launch_owner_pid": os.getpid(), "launch_owner_ticks": core.start_ticks(os.getpid()),
                "started_at": dt.datetime.now().isoformat()}
        core.atomic_json(meta_path(alias), meta)
    try:
        strata_process.check_cancel(cancel_event)
        backend_manager.strata_launch_preflight(backend, args, profile_id,
                                               log_path=log if cancel_event is not None else None,
                                               cancel_event=cancel_event)
        strata_process.check_cancel(cancel_event)
        current = backend_manager.strata_cli_runtime_status(backend, profile_id)
        strata_process.check_cancel(cancel_event)
        if not strata_stopped(meta, current):
            raise RuntimeError("STRATA: выбранный runtime уже существует")
        if core.port_open(port):
            raise RuntimeError(f"Порт {port} занят после preflight")
        with log.open("a", encoding="utf-8") as stream:
            stream.write("STRATA launch: " + json.dumps(args, ensure_ascii=False) + "\n")
        # Persist the reservation BEFORE invoking the detached launcher. A crash,
        # timeout or malformed reply must not permit a duplicate launch on this port.
        if not record_if_current(alias, meta, launch_unconfirmed=True):
            raise RuntimeError("STRATA: запись запуска была заменена")
        meta = {**meta, "launch_unconfirmed": True}
        payload, output, code = backend_manager.strata_cli_call(backend, args, timeout=1830, log_path=log,
                                                               cancel_event=cancel_event)
        if (code or not payload.get("ok") or payload.get("profile") != profile_id
                or payload.get("name") != preset or payload.get("reused") is not False
                or payload.get("serving") is False):
            raise RuntimeError("STRATA: новый runtime не подтверждён: " + output[-1200:])
        status = backend_manager.strata_cli_runtime_status(backend, profile_id)
        owner, instance = backend_manager.strata_runtime_identity(status, profile_id)
        if status.get("state") != "ready":
            raise RuntimeError("STRATA: runtime не готов")
        # Persist identity before HTTP/config validation: even if validation fails,
        # the operator can stop only this exact instance using the Control lease.
        updates = dict(owner_id=owner, instance_id=instance,
                       pid=status.get("child_pid"), host_pid=status.get("host_pid"),
                       state="starting", launch_pending=False, launch_unconfirmed=False,
                       validation_pending=True)
        if not record_if_current(alias, meta, **updates):
            raise RuntimeError("STRATA: запись запуска была заменена")
        meta = {**meta, **updates}
        engine_log = backend_manager.strata_verify_launch_config(profile, backend, profile_id)
        model_id, _ = backend_manager.strata_api_identity(profile, port)
        if not record_if_current(alias, meta, state="running", validation_pending=False,
                                 api_model=model_id, engine_log=engine_log, error=""):
            raise RuntimeError("STRATA: экземпляр остановлен или заменён во время проверки API")
        return f"✅ {alias}: STRATA runtime={profile_id}, порт={port}, лог={engine_log or log}"
    except strata_process.LaunchCancelled as exc:
        # Do not claim that cancelling the direct CLI stopped its detached runtime.
        changed = record_if_current(alias, meta, state="error", launch_pending=False,
                                    error=str(exc))
        if not changed:
            raise RuntimeError("STRATA: launch record changed during cancellation") from exc
        with log.open("a", encoding="utf-8") as stream:
            stream.write("\n[AI Model Lab] Launch cancelled; verify runtime before retry\n")
        return f"{alias}: запуск отменён; состояние runtime требует проверки"
    except Exception as exc:
        record_if_current(alias, meta, state="error", launch_pending=False, error=str(exc))
        try:
            with log.open("a", encoding="utf-8") as stream:
                stream.write("\n[AI Model Lab] Launch failed: " + str(exc) + "\n")
        except OSError:
            pass
        raise RuntimeError(f"{exc}; лог={log}; пресет={preset}") from exc


def launch(alias, *, cancel_event=None):
    validate_alias(alias)
    p = profile_by_id(alias)
    if not p:
        raise ValueError('Неизвестный профиль: ' + alias)
    # Refresh a previous ambiguous native launch; only an exact stopped status
    # can release its reservation. No external runtime is adopted or stopped here.
    if metadata(alias).get("launch_unconfirmed"):
        inspect(alias)
    port = port_of(p)
    gpu = gpu_of(p)
    backend = backend_manager.resolve(profile=p)
    if backend.get("kind") == "strata-cli":
        return _launch_strata_cli(alias, p, backend, port, gpu, cancel_event=cancel_event)
    verify_gpu_selection(gpu)
    cmd = core.server_command(p, backend=backend)
    core.prepare()
    with locked():
        check_local_journals(alias, port)
        prior = core.runtime_record(meta_path(alias))
        if owned(prior) or launch_reserved(prior) or (core.verified('llama') or {}).get('alias') == alias:
            raise RuntimeError('Экземпляр модели уже запущен')
        if core.port_open(port):
            raise RuntimeError(f'Порт {port} уже занят. Выбери другой порт в редакторе модели.')
        # Check every instance record to avoid starting a second owner for the same port.
        for rec in INSTANCES.glob('*.json'):
            other = core.load_json(rec, {}) or {}
            if rec.stem != alias and int(other.get('port', 0)) == port and (owned(other) or launch_reserved(other)):
                raise RuntimeError(f'Порт {port} назначен работающему экземпляру {rec.stem}')
        log = core.LOGS / f'llama_{alias}_{dt.datetime.now():%Y%m%d_%H%M%S}.log'
        env = backend_manager.build_environment(backend, gpu=gpu)
        is_strata = backend.get("kind") == "strata"
        if is_strata:
            env.pop("STRATA_API_KEY", None)
        path = meta_path(alias)
        with log.open('ab', buffering=0) as stream:
            token = core.begin_local_launch(path, port=port)
            try:
                child = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=stream,
                                         stderr=subprocess.STDOUT, start_new_session=True, env=env)
            except OSError:
                core.finish_local_launch(path, token)
                raise
        ticks = None
        for _ in range(200):
            if child.poll() is not None:
                break
            ticks = core.start_ticks(child.pid)
            if ticks is not None and (is_strata or 'llama-server' in core.cmdline(child.pid)):
                break
            time.sleep(.02)
        if child.poll() is not None or ticks is None:
            if child.poll() is not None:
                core.finish_local_launch(path, token)
            raise RuntimeError(f'llama-server не запустился. Лог: {log}')
        meta = {'alias': alias, 'pid': child.pid, 'ticks': ticks,
                'exe': str(Path(f'/proc/{child.pid}/exe').resolve()),
                'gpu': gpu, 'port': port, 'context': int(p['context']),
                'backend_id': backend['id'], 'backend_name': backend['name'],
                'backend_bin': backend['server_bin'],
                'backend_kind': backend.get('kind', 'llama'), 'argv': cmd,
                'log': str(log), 'state': 'starting', 'started_at': dt.datetime.now().isoformat(),
                'launch_id': token}
        meta = core.checkpoint_local_launch(path, token, meta)
        core.atomic_json(path, meta)
        core.finish_local_launch(path, token)
        _CHILDREN[alias] = child
    for _ in range(180):
        if child.poll() is not None:
            record_if_current(alias, meta, require_states=('starting',),
                              state='error', error='Процесс завершился при загрузке')
            raise RuntimeError(f'{alias}: процесс завершился; см. лог: {log}')
        h = core.json_api(f'http://127.0.0.1:{port}/health', timeout=.8)
        try:
            ready = backend_manager.ready_for_profile(p, backend, h)
        except RuntimeError as exc:
            changed = record_if_current(alias, meta, require_states=('starting',),
                                        state='error', error=str(exc))
            if changed and owned(meta):
                child.terminate()
            raise
        if ready:
            if not owned(meta) or not record_if_current(
                    alias, meta, require_states=('starting',), state='running', error=''):
                raise RuntimeError(f'{alias}: экземпляр остановлен или заменён при загрузке')
            return f'✅ {alias} работает: backend={backend["name"]}, GPU={gpu or "авто"}, порт={port}, лог={log}'
        time.sleep(1)
    if not owned(meta) or not same_lease(metadata(alias), meta) or metadata(alias).get('state') == 'stopped':
        raise RuntimeError(f'{alias}: экземпляр остановлен или заменён при загрузке')
    return f'{alias}: сервер ещё загружается; GPU={gpu or "авто"}, порт={port}; лог={log}'


def stop_identity(state):
    """Return a specific owned runtime identity, not an alias-only authorization."""
    if state.get("legacy") or not state.get("managed") or not state.get("alive"):
        return None
    if state.get("backend_kind") == "strata-cli":
        keys = ("backend_id", "strata_profile", "owner_id", "instance_id", "started_at")
        if not all(state.get(k) for k in keys):
            return None
    else:
        keys = ("backend_id", "pid", "ticks", "started_at")
        if not all(state.get(k) for k in keys):
            return None
    return {k: state[k] for k in keys}


def stop(alias, *, expected_identity=None):
    core.require_no_scope_intent(meta_path(alias))
    state = inspect(alias)
    if expected_identity is not None and (not expected_identity or stop_identity(state) != expected_identity
                                          or state.get("state") != "running"):
        raise RuntimeError("Model runtime identity changed; stop cancelled")
    if state.get('legacy'):
        return core.stop('llama')
    if state.get("backend_kind") == "strata-cli":
        if not state.get("managed") or not state.get("alive"):
            return f'{alias}: управляемый STRATA runtime не обнаружен'
        backend = backend_manager.resolve(backend_id=state["backend_id"])
        payload, output, code = backend_manager.strata_cli_runtime_stop(
            backend, state["strata_profile"],
            owner_id=state.get("owner_id"), instance_id=state.get("instance_id"), wait=330,
        )
        log = state.get("log")
        if log:
            try:
                with Path(log).open("ab", buffering=0) as stream:
                    stream.write(output.encode("utf-8", errors="replace"))
            except OSError:
                pass
        if (code or not payload.get("ok") or payload.get("state") != "stopped"
                or payload.get("profile", state["strata_profile"]) != state["strata_profile"]):
            error = payload.get("error") or payload.get("state") or output.strip()[-800:]
            return f'{alias}: STRATA runtime не остановлен: {error}'
        record_if_current(
            alias, state, state="stopped", launch_pending=False,
            launch_unconfirmed=False, validation_pending=False,
            owner_id="", instance_id="", host_pid=None, pid=None,
            stopped_at=dt.datetime.now().isoformat(),
        )
        return f'{alias}: STRATA runtime {state["strata_profile"]} остановлен'
    if not state.get('managed') or not state.get('alive'):
        core.require_empty_session(core.runtime_record(meta_path(alias)))
        return f'{alias}: управляемый запущенный процесс не обнаружен'
    pid = int(state['pid'])
    try:
        # Ordinary UI stop must protect the same exact process as checked switch.
        if not hasattr(os, "pidfd_open") or not hasattr(signal, "pidfd_send_signal"):
            raise RuntimeError("Safe stop requires Linux pidfd support")
        fd = os.pidfd_open(pid)
        try:
            with locked():
                if not same_lease(metadata(alias), state) or not owned(state):
                    raise RuntimeError("Model runtime identity changed; stop cancelled")
                signal.pidfd_send_signal(fd, signal.SIGTERM)
        finally:
            os.close(fd)
    except ProcessLookupError:
        core.require_empty_session(state)
        record_if_current(alias, state, state='stopped')
        return f'{alias}: процесс уже завершился'
    for _ in range(60):
        if not owned(state):
            core.require_empty_session(state)
            with locked():
                child = _CHILDREN.get(alias)
                if child is not None and child.pid == pid and same_lease(metadata(alias), state):
                    _CHILDREN.pop(alias, None)
                else:
                    child = None
            if child is not None:
                try: child.wait(timeout=.3)
                except subprocess.TimeoutExpired: pass
            record_if_current(alias, state, state='stopped', stopped_at=dt.datetime.now().isoformat())
            return f'{alias}: остановлен PID={pid}'
        time.sleep(.2)
    return f'{alias}: отправлен SIGTERM, процесс ещё работает; проверь статус'

def stop_all():
    result = []
    for alias, state in active_instances().items():
        result.append(stop(alias))
    return '\n'.join(result) if result else 'Работающих управляемых моделей нет'


def log_path(alias, *, state=None):
    try:
        validate_alias(alias)
    except (ValueError, TypeError):
        return None
    m = inspect(alias) if state is None else state
    if m.get("state") == "invalid_profile":
        return None
    engine_log = m.get('engine_log')
    path = engine_log if engine_log and Path(engine_log).is_file() else m.get('log')
    if not path:
        matches = sorted(core.LOGS.glob(f'llama_{alias}_*.log'), key=lambda x: x.stat().st_mtime)
        return matches[-1] if matches else None
    return Path(path)


def gpu_inventory():
    """Structured NVIDIA inventory: host index, name, full UUID and total VRAM.

    UUID is the recommended stable identifier for two identical cards. When a
    profile selects one UUID, CUDA_VISIBLE_DEVICES exposes only that physical
    GPU to its llama.cpp child (where it is reindexed to CUDA device 0).
    """
    try:
        r = subprocess.run(['nvidia-smi', '--query-gpu=index,name,uuid,memory.total',
                            '--format=csv,noheader'], capture_output=True, text=True, timeout=3)
        if r.returncode:
            return []
        result = []
        for line in r.stdout.splitlines():
            parts = [v.strip() for v in line.split(',', 3)]
            if len(parts) == 4 and parts[0].isdigit() and parts[2].startswith('GPU-'):
                result.append(dict(index=int(parts[0]), name=parts[1], uuid=parts[2], memory=parts[3]))
        return result
    except (OSError, subprocess.TimeoutExpired):
        return []


def available_gpu_ids():
    return [f"{v['index']}, {v['name']}, {v['uuid']}, {v['memory']}" for v in gpu_inventory()]


def verify_gpu_selection(selection):
    """Validate a configured GPU against the actual NVIDIA inventory.

    Never silently fall back to CPU/another GPU when a particular card was
    explicitly requested. A missing GPU can mean a removed card or stale UUID.
    """
    gpu = gpu_of({'gpu': selection})
    if not gpu:
        return
    inventory = gpu_inventory()
    if not inventory:
        raise RuntimeError('Указан GPU, но nvidia-smi не обнаружил видеокарты. Запуск отменён.')
    allowed = {str(v['index']) for v in inventory} | {v['uuid'] for v in inventory}
    if gpu not in allowed:
        raise RuntimeError(f'GPU {gpu} не обнаружен. Доступны: ' + ', '.join(
            f"{v['index']} ({v['uuid']})" for v in inventory))


def strata_telemetry(state):
    """Linux RSS and NVIDIA compute memory for the confirmed server process tree.

    RSS is a sum, not PSS; shared mappings can be counted more than once.
    Missing/unsupported NVIDIA fields remain None instead of misleading zeroes.
    """
    result = {"ram_mib": None, "vram_mib": None, "gpu": ""}
    # The caller passes the state returned by inspect(), which already checked the lease.
    if not state.get("managed") or not state.get("alive"):
        return result
    try:
        root = int(state["pid"])
        if root < 2:
            return result
        proc = Path("/proc")
        pids = {root}
        queue = [root]
        while queue:
            pid = queue.pop()
            try:
                tasks = list((proc / str(pid) / "task").iterdir())
            except OSError:
                continue
            for task in tasks:
                try:
                    children = (task / "children").read_text().split()
                except OSError:
                    continue
                for child in children:
                    value = int(child)
                    if value not in pids:
                        pids.add(value)
                        queue.append(value)
        rss = []
        for pid in pids:
            try:
                text = (proc / str(pid) / "status").read_text()
                match = re.search(r"^VmRSS:\s+(\d+)\s+kB", text, re.M)
                if match:
                    rss.append(int(match.group(1)) / 1024)
            except OSError:
                continue
        if rss:
            result["ram_mib"] = sum(rss)
        reply = subprocess.run(
            ["nvidia-smi", "--query-compute-apps=pid,gpu_uuid,used_gpu_memory",
             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3)
        if reply.returncode == 0:
            amounts, uuids = [], set()
            for line in reply.stdout.splitlines():
                columns = [part.strip() for part in line.split(",")]
                if len(columns) == 3 and columns[0].isdigit() and int(columns[0]) in pids:
                    uuids.add(columns[1])
                    if columns[2].isdigit():
                        amounts.append(int(columns[2]))
            if amounts:
                result["vram_mib"] = sum(amounts)
            inventory = {item["uuid"]: str(item["index"]) for item in gpu_inventory()}
            result["gpu"] = ", ".join(inventory.get(u, u) for u in sorted(uuids))
    except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired):
        pass
    return result

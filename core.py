#!/usr/bin/env python3
"""Local service controller, stdlib only. Never kills processes by name."""
from __future__ import annotations
import contextlib
import datetime as dt
import fcntl
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import re
import select
import shutil
import signal
import socket
import subprocess
import tempfile
import time
import urllib.request
import uuid

import runtime_isolation
import state_paths

ROOT = Path(__file__).resolve().parent
HOME = Path.home()
STATE_ROOT = state_paths.state_root()
DATA = STATE_ROOT / 'data'
LOGS = DATA / 'logs'
REPORTS = DATA / 'reports'
MODELS = STATE_ROOT / 'models.json'
SETTINGS = STATE_ROOT / 'settings.json'
SERVICES = STATE_ROOT / 'services.json'


def prepare():
    if DATA == STATE_ROOT / 'data':
        state_paths.require_initialized(STATE_ROOT)
    for path in (DATA, LOGS, REPORTS):
        path.mkdir(parents=True, exist_ok=True)
        try: path.chmod(0o700)
        except OSError: pass


def load_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def atomic_json(path, data):
    prepare()
    path = Path(path)
    # A PID-only temporary name collides between GUI worker threads.
    # mkstemp creates a private, unique file on the destination filesystem.
    fd, name = tempfile.mkstemp(prefix='.' + path.name + '.', suffix='.tmp', dir=path.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as out:
            json.dump(data, out, ensure_ascii=False, indent=2)
            out.write('\n')
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def config():
    if MODELS == STATE_ROOT / 'models.json':
        state_paths.require_initialized(STATE_ROOT)
    if MODELS == STATE_ROOT / 'models.json' and (STATE_ROOT / state_paths.MARKER).is_file():
        data = load_json(MODELS)
        if not isinstance(data, dict) or not isinstance(data.get('models'), list):
            raise ValueError(f'Invalid shared model catalogue: {MODELS}')
        return data
    source = MODELS if MODELS.is_file() else ROOT / 'models.example.json'
    return load_json(source, {})


def settings():
    if SETTINGS == STATE_ROOT / 'settings.json':
        state_paths.require_initialized(STATE_ROOT)
    if SETTINGS == STATE_ROOT / 'settings.json' and (STATE_ROOT / state_paths.MARKER).is_file():
        data = load_json(SETTINGS)
        if not isinstance(data, dict):
            raise ValueError(f'Invalid shared settings: {SETTINGS}')
        return data
    source = SETTINGS if SETTINGS.is_file() else ROOT / 'settings.example.json'
    return load_json(source, {})


def model_by_id(alias):
    return next((p for p in config().get('models', []) if p.get('id') == alias), None)


def model_root():
    return Path(os.environ.get('AI_LAB_MODEL_ROOT', config().get('model_root', '/mnt/Games/AI/Censored'))).expanduser()


def resolve_gguf(profile):
    root = model_root()
    override = os.environ.get('AI_LAB_GGUF_' + profile['id'].upper().replace('-', '_'))
    if override:
        target = Path(override).expanduser()
        if not target.is_file(): raise FileNotFoundError(str(target))
        return target.resolve()
    if profile.get('path'):
        path = root / profile['path']
        if path.is_file(): return path.resolve()
    pattern = profile.get('match', '')
    found = [p.resolve() for p in root.rglob('*.gguf') if fnmatch.fnmatch(p.name, pattern)] if root.is_dir() and pattern else []
    if len(found) != 1:
        raise RuntimeError(f"{profile['id']}: найдено {len(found)} файлов по шаблону {pattern}. Укажи точный путь в models.json")
    return found[0]


def server_exe(backend=None):
    """Return the executable for a resolved backend or the legacy upstream default."""
    if backend is None:
        import backend_manager
        backend = backend_manager.resolve()
    return Path(backend['server_bin']).expanduser().resolve()


def server_command(profile, backend=None):
    """Build one model server command for the profile's selected backend."""
    import shlex
    if any(profile.get(key) is not None for key in
           ('placement_gpus', 'placement_split_mode', 'placement_tensor_split')):
        raise ValueError('Explicit GPU placement is experimental only; use Benchmark v2')
    if backend is None:
        import backend_manager
        backend = backend_manager.resolve(profile=profile)
    if backend.get("kind") == "strata":
        import backend_manager
        return backend_manager.strata_command(profile, backend)
    if backend.get("kind") == "strata-cli":
        raise ValueError("STRATA CLI запускается через runtime manager, не через llama-server command builder")
    exe = server_exe(backend)
    if not exe.is_file():
        raise FileNotFoundError(f'Не найден llama-server: {exe}')
    gguf = resolve_gguf(profile)
    context = int(profile['context'])
    if not 4096 <= context <= 524288:
        raise ValueError('Недопустимый context')
    port = int(profile.get('port', 8080))
    if not 1024 <= port <= 65535:
        raise ValueError('Недопустимый порт')
    parallel = int(profile.get('parallel', 1))
    batch = int(profile.get('batch', 1024))
    ubatch = int(profile.get('ubatch', 256))
    ngl = int(profile.get('ngl', 99))
    if not (1 <= parallel <= 64 and 1 <= ubatch <= batch <= 65536 and 0 <= ngl <= 999):
        raise ValueError('Неверные параметры batch/ubatch/parallel/ngl')
    cache_k = str(profile.get('cache_type_k', 'q8_0'))
    cache_v = str(profile.get('cache_type_v', 'q8_0'))
    allowed_cache = {'f16', 'q8_0', 'q4_0', 'q4_1', 'q5_0', 'q5_1', 'iq4_nl'}
    if cache_k not in allowed_cache or cache_v not in allowed_cache:
        raise ValueError('Неверный тип KV cache')
    args = [str(exe), '-m', str(gguf), '-ngl', str(ngl), '-c', str(context),
            '-np', str(parallel), '-b', str(batch), '-ub', str(ubatch)]
    if profile.get('flash_attn', True):
        args += ['-fa', 'on']
    if profile.get('no_kv_offload', True):
        args += ['--no-kv-offload']
    args += ['--cache-type-k', cache_k, '--cache-type-v', cache_v]
    if profile.get('jinja', True):
        args.append('--jinja')
    if profile.get('reasoning_off', True):
        args += ['--reasoning', 'off']
    if profile.get('n_cpu_moe'):
        args += ['--n-cpu-moe', str(int(profile['n_cpu_moe']))]
    if profile.get('mmproj'):
        mm = model_root() / profile['mmproj']
        if not mm.is_file():
            raise FileNotFoundError('Не найден mmproj: ' + str(mm))
        args += ['--mmproj', str(mm)]
    if profile.get('image_min_tokens'):
        args += ['--image-min-tokens', str(int(profile['image_min_tokens']))]
    if profile.get('thinking_off'):
        args += ['--chat-template-kwargs', '{"enable_thinking":false}']
    sampling = {'temp': .7, 'top_p': .8, 'top_k': 20, 'min_p': 0, 'repeat_penalty': 1}
    sampling.update(profile.get('sampling', {}))
    for name, flag in [('temp', '--temp'), ('top_p', '--top-p'), ('top_k', '--top-k'),
                       ('min_p', '--min-p'), ('repeat_penalty', '--repeat-penalty')]:
        args += [flag, str(sampling[name])]
    extra = profile.get('extra_args', [])
    if isinstance(extra, str):
        extra = shlex.split(extra)
    if not isinstance(extra, list) or any(not isinstance(x, str) for x in extra):
        raise ValueError('extra_args должен быть строкой командных аргументов или списком')
    reserved = {'-m', '--model', '--model-path', '-c', '--ctx-size', '--port', '--host',
                '--alias', '-ngl', '--n-gpu-layers'}
    if any(x.split('=', 1)[0] in reserved for x in extra):
        raise ValueError('Переопределять model/context/host/port/alias/ngl через extra_args нельзя')
    args += extra
    args += ['--metrics', '--host', '127.0.0.1', '--port', str(port), '--alias', profile['id']]
    return args


def port_open(port):
    try:
        with socket.create_connection(('127.0.0.1', port), .25): return True
    except OSError: return False


def json_api(url, data=None, timeout=1.5):
    try:
        encoded = json.dumps(data).encode() if data is not None else None
        with urllib.request.urlopen(urllib.request.Request(url, data=encoded, headers={'Content-Type':'application/json'} if encoded else {}), timeout=timeout) as r:
            return json.load(r)
    except (OSError, ValueError): return None


def start_ticks(pid):
    try: return int(Path(f'/proc/{pid}/stat').read_text().rsplit(') ',1)[1].split()[19])
    except (ValueError, OSError, IndexError): return None


def cmdline(pid):
    try: return Path(f'/proc/{pid}/cmdline').read_bytes().replace(b'\0', b' ').decode(errors='replace')
    except OSError: return ''


def pid_file(name):
    return DATA / f'{name}.json'


@contextlib.contextmanager
def runtime_lock(path):
    """Serialize cooperating lifecycle operations for one runtime record."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = path.with_name('.' + path.name + '.lock')
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def runtime_record(path):
    """Do not replace an unreadable or malformed runtime record on start/stop."""
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f'Invalid runtime record: {path}')
    return value


def boot_id():
    try:
        return str(uuid.UUID(Path('/proc/sys/kernel/random/boot_id').read_text().strip()))
    except (OSError, ValueError):
        return None


def launch_journal(path):
    path = Path(path)
    return path.with_name('.' + path.name + '.launch')


def pending_launch(path):
    """Read-only: an intent is resolved only by matching commit or reboot."""
    journal = launch_journal(path)
    intent = runtime_record(journal)
    if not intent and not journal.exists():
        return None
    token = intent.get('launch_id')
    if not isinstance(token, str) or not re.fullmatch(r'[0-9a-f]{32}', token):
        raise ValueError('Invalid local launch journal')
    if 'scope_unit' in intent:
        # Scope intents cannot be resolved by a legacy PID record alone.
        if intent['scope_unit'] != runtime_isolation.runtime_scope_unit(token):
            raise ValueError('Invalid scope launch journal')
        current_boot = boot_id()
        if current_boot and intent.get('boot_id') and current_boot != intent['boot_id']:
            return None
        return intent
    record = runtime_record(path)
    if record.get('launch_id') == token and record.get('pid') and record.get('ticks'):
        return None
    current_boot = boot_id()
    if current_boot and intent.get('boot_id') and current_boot != intent['boot_id']:
        return None
    return intent


def scope_record_reserved(meta):
    """A committed experimental scope is not a legacy PID lease."""
    if 'scope_unit' not in meta:
        return False
    boot = boot_id()
    return not (boot and meta.get('boot_id') and meta['boot_id'] != boot)


def require_no_scope_intent(path):
    intent = pending_launch(path)
    if (intent and 'scope_unit' in intent) or scope_record_reserved(runtime_record(path)):
        raise RuntimeError('Scope launch reservation requires separate recovery')


def runtime_revision(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


def _prepare_launch(path):
    if pending_launch(path):
        raise RuntimeError('Неподтверждённый предыдущий запуск; проверь Runtime Recovery')
    require_empty_session(runtime_record(path))
    return uuid.uuid4().hex


def _launch_intent(path, token, port):
    return {
        'launch_id': token, 'boot_id': boot_id(), 'port': port,
        'prior_revision': runtime_revision(runtime_record(path)),
        'created_at': dt.datetime.now().isoformat(),
        'launcher_pid': os.getpid(), 'launcher_ticks': start_ticks(os.getpid()),
    }


def begin_local_launch(path, *, port=None):
    """Caller holds lifecycle lock. Record intention before Popen."""
    token = _prepare_launch(path)
    atomic_json(launch_journal(path), _launch_intent(path, token, port))
    return token


def begin_scope_launch(path, argv, *, port=None, opted_in=False):
    """Prepare a private scope intent before dispatch; caller holds lifecycle lock.

    Internal experimental API. Does not spawn anything and must not be wired
    into normal launch until the platform and recovery contracts are tested.
    """
    if opted_in is not True:
        raise ValueError('Scope launch requires explicit opt-in')
    if port is not None and (type(port) is not int or not 1024 <= port <= 65535):
        raise ValueError('Invalid scope launch port')
    token = _prepare_launch(path)
    plan = runtime_isolation.runtime_scope_plan(token, argv, opted_in=True)
    intent = _launch_intent(path, token, port)
    if not intent['boot_id']:
        raise RuntimeError('Current boot identity unavailable')
    # No command line or environment in the scope journal.
    atomic_json(launch_journal(path), {**intent, 'scope_unit': plan['unit'], 'scope_phase': 'prepared'})
    return plan


def scope_prepared(intent):
    """Only new, explicitly undispatched journals qualify for cancellation."""
    return (intent.get('scope_phase') == 'prepared'
            and not any(key in intent for key in
                        ('scope_identity', 'scope_invocation', 'candidate', 'dispatch_at')))


def mark_scope_dispatch(path, token):
    """Persist dispatch boundary before handing the command to systemd.

    Caller holds the lifecycle lock. No retry after this boundary.
    This function itself never starts a process.
    """
    intent = pending_launch(path)
    if (not intent or intent.get('launch_id') != token
            or 'scope_unit' not in intent or not scope_prepared(intent)
            or not boot_id() or intent.get('boot_id') != boot_id()
            or core_scope_prior_changed(path, intent)):
        raise RuntimeError('Scope dispatch reservation changed or already dispatched')
    atomic_json(launch_journal(path), {**intent, 'scope_phase': 'dispatching',
                                      'dispatch_at': dt.datetime.now().isoformat()})


def checkpoint_scope_launch(path, token, pid):
    """Persist the observed scope identity, not authorization to adopt it.

    Caller holds lifecycle lock; the PID must come from the future launcher.
    A scope intent remains pending even after this checkpoint.
    """
    intent = pending_launch(path)
    boot = boot_id()
    if (not intent or intent.get('launch_id') != token or not boot
            or intent.get('boot_id') != boot
            or intent.get('scope_unit') != runtime_isolation.runtime_scope_unit(token)
            or intent.get('scope_phase') not in ('dispatching', 'checkpointed')
            or not intent.get('dispatch_at')
            or core_scope_prior_changed(path, intent)):
        raise RuntimeError('Scope launch journal changed or is invalid')
    identity = runtime_isolation.capture_process_scope(pid, intent['scope_unit'])
    if identity['boot_id'] != boot:
        raise RuntimeError('Scope boot identity changed')
    old = intent.get('scope_identity')
    if old is not None and old != identity:
        raise RuntimeError('Scope checkpoint already has a different identity')
    invocation = runtime_isolation.scope_invocation(identity)
    if not invocation:
        raise RuntimeError('Scope systemd invocation cannot be confirmed')
    old_invocation = intent.get('scope_invocation')
    if old_invocation is not None and old_invocation != invocation:
        raise RuntimeError('Scope systemd invocation changed')
    if runtime_isolation.capture_process_scope(pid, intent['scope_unit']) != identity:
        raise RuntimeError('Scope process membership changed')
    if runtime_isolation.scope_invocation(identity) != invocation:
        raise RuntimeError('Scope systemd invocation changed')
    atomic_json(launch_journal(path), {**intent, 'scope_identity': identity,
                'scope_invocation': invocation, 'scope_phase': 'checkpointed'})
    return identity


def scope_runtime_record(intent):
    """Build a deterministic, private scope-only runtime record.

    No PID is advertised to legacy ownership checks. This record retains the
    reservation until a future scope-specific stop/release protocol exists.
    """
    identity = intent.get('scope_identity')
    invocation = intent.get('scope_invocation')
    token = intent.get('launch_id')
    boot = boot_id()
    if (intent.get('scope_phase') != 'checkpointed' or not intent.get('dispatch_at')
            or not boot or intent.get('boot_id') != boot
            or intent.get('scope_unit') != runtime_isolation.runtime_scope_unit(token)
            or not isinstance(identity, dict)
            or identity.get('unit') != intent['scope_unit'] or identity.get('boot_id') != boot
            or not isinstance(invocation, str)
            or not runtime_isolation.LAUNCH_ID_RE.fullmatch(invocation)
            or invocation == '0' * 32):
        raise RuntimeError('Scope checkpoint is incomplete or invalid')
    port = intent.get('port')
    if port is not None and (type(port) is not int or not 1024 <= port <= 65535):
        raise RuntimeError('Invalid scope reservation port')
    return {'launch_id': token, 'boot_id': boot, 'port': port,
            'scope_unit': intent['scope_unit'], 'scope_identity': identity,
            'scope_invocation': invocation, 'scope_phase': 'recorded',
            'state': 'scope_recorded'}


def recorded_scope_state(meta):
    """Diagnostic corroboration, not authorization to manage a scope."""
    identity = meta.get('scope_identity')
    if (not isinstance(identity, dict) or identity.get('unit') != meta.get('scope_unit')
            or identity.get('boot_id') != meta.get('boot_id')):
        return 'unconfirmed'
    state = runtime_isolation.scope_state(identity)
    if state == 'populated':
        invocation = meta.get('scope_invocation')
        if not invocation or runtime_isolation.scope_invocation(identity) != invocation:
            return 'unconfirmed'
    return state


def core_scope_prior_changed(path, intent):
    return runtime_revision(runtime_record(path)) != intent.get('prior_revision')


def checkpoint_local_launch(path, token, candidate):
    """Persist an exact child identity before replacing the final runtime record."""
    journal = launch_journal(path)
    intent = runtime_record(journal)
    boot = boot_id()
    if 'scope_unit' in intent:
        raise RuntimeError('Scope launch requires a separate checkpoint')
    pid = int(candidate['pid'])
    if (intent.get('launch_id') != token or not boot or intent.get('boot_id') != boot
            or candidate.get('launch_id') != token or pid < 2
            or start_ticks(pid) != candidate.get('ticks') or os.getsid(pid) != pid):
        raise RuntimeError('Local launch identity cannot be checkpointed')
    candidate = {**candidate, 'boot_id': boot, 'session_id': pid}
    atomic_json(journal, {**intent, 'candidate': candidate})
    return candidate


def record_boot_matches(meta):
    recorded = meta.get('boot_id')
    return not recorded or recorded == boot_id()


def session_members(session):
    """Snapshot live Linux session members, including reparented workers.

    Do not infer an empty session from an unreadable or malformed proc entry.
    No command lines or environment are read and no signals are sent here.
    """
    if type(session) is not int or session < 2:
        raise ValueError('Invalid runtime session')
    found = []
    for entry in Path('/proc').iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            fields = (entry / 'stat').read_text().rsplit(') ', 1)[1].split()
            if int(fields[3]) == session and fields[0] not in ('Z', 'X', 'x'):
                found.append(int(entry.name))
        except (FileNotFoundError, ProcessLookupError):
            continue
    return sorted(found)


def remaining_session(meta):
    """Only inspect a session proven by a v2 local launch checkpoint.

    Older records lack a boot-bound session identity. Never infer one from an
    unrelated PID or a STRATA Control lease.
    """
    if not meta or meta.get('backend_kind') == 'strata-cli' or not meta.get('boot_id'):
        return []
    boot = boot_id()
    if not boot:
        raise RuntimeError('Current boot identity unavailable')
    if meta['boot_id'] != boot:
        return []
    session = meta.get('session_id', meta.get('pid'))
    if session != meta.get('pid'):
        raise ValueError('Invalid saved session identity')
    return session_members(session)


def require_empty_session(meta):
    if scope_record_reserved(meta):
        raise RuntimeError('Scope runtime reservation requires separate recovery')
    if 'scope_unit' in meta:
        # A scope from an earlier boot has no legacy session to inspect.
        return
    remaining = remaining_session(meta)
    if remaining:
        raise RuntimeError('Runtime session still has live processes: ' +
                           ', '.join(map(str, remaining[:20])))


def finish_local_launch(path, token):
    journal = launch_journal(path)
    intent = runtime_record(journal)
    if intent.get('launch_id') == token:
        if 'scope_unit' in intent:
            raise RuntimeError('Scope launch reservation requires separate recovery')
        journal.unlink(missing_ok=True)


def same_process(left, right):
    return bool(left and right and all(left.get(key) is not None and
                left.get(key) == right.get(key) for key in ('pid', 'ticks', 'exe')))


@contextlib.contextmanager
def process_handle(meta, verify):
    """Pin an exact local process and recheck ownership before sending signals."""
    if not hasattr(os, 'pidfd_open') or not hasattr(signal, 'pidfd_send_signal'):
        raise RuntimeError('Safe stop requires Linux pidfd support')
    fd = os.pidfd_open(int(meta['pid']))
    try:
        if not verify():
            raise RuntimeError('Runtime identity changed; stop cancelled')
        yield fd
    finally:
        os.close(fd)


def process_exited(fd, timeout_ms=0):
    poller = select.poll()
    poller.register(fd, select.POLLIN)
    return any(events & select.POLLIN for _, events in poller.poll(timeout_ms))


def verify_service_record(name, meta):
    if not isinstance(meta, dict) or meta.get('service') != name or not record_boot_matches(meta):
        return None
    try:
        pid = int(meta['pid'])
        if pid < 2 or start_ticks(pid) != int(meta['ticks']): return None
        exe = str(Path(f'/proc/{pid}/exe').resolve())
        if exe != meta.get('exe'): return None
        command = cmdline(pid)
        if name == 'llama' and '--alias ' + str(meta.get('alias')) not in command: return None
        if name == 'office' and 'run.py' not in command: return None
        if name == 'dreamteam' and ('dreamteam' not in command or 'serve' not in command): return None
        if name == 'comfy' and 'main.py' not in command: return None
        return meta
    except (OSError, ValueError, KeyError, TypeError): return None


def verified(name):
    return verify_service_record(name, load_json(pid_file(name)))


def spawn(name, args, cwd=None, **extra):
    prepare()
    path = pid_file(name)
    with runtime_lock(path):
        runtime_record(path)
        if verified(name):
            raise RuntimeError(f'{name}: управляемый процесс уже запущен')
        return _spawn_locked(name, args, cwd, **extra)


def _spawn_locked(name, args, cwd=None, **extra):
    log = LOGS / f'{name}_{dt.datetime.now():%Y%m%d_%H%M%S_%f}.log'
    path = pid_file(name)
    with log.open('ab', buffering=0) as out:
        token = begin_local_launch(path, port={'llama': 8080, 'webui': 3000,
                                                'dreamteam': 8765, 'comfy': 8188}.get(name))
        try:
            p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                 cwd=str(cwd or HOME), start_new_session=True)
        except OSError:
            finish_local_launch(path, token)
            raise
    ticks=None
    # The child may still be between fork() and execve(): wait until its
    # expected argv actually appears, avoiding a stale /proc/exe identity.
    match_arg = {'llama':'llama-server', 'office':'run.py', 'comfy':'main.py'}.get(name,name)
    for i in range(100):
        if p.poll() is not None: break
        ticks = start_ticks(p.pid)
        if ticks is not None and match_arg in cmdline(p.pid): break
        time.sleep(.03)
    else:
        ticks=None
    if ticks is None or p.poll() is not None:
        if p.poll() is not None:
            finish_local_launch(path, token)
        raise RuntimeError(f'{name}: процесс завершился или PID недоступен; см. {log}')
    exe = str(Path(f'/proc/{p.pid}/exe').resolve())
    try:
        candidate = checkpoint_local_launch(path, token, {
            'service':name,'pid':p.pid,'ticks':ticks,'exe':exe,'log':str(log),**extra,
            'launch_id': token})
        atomic_json(path, candidate)
    except Exception:
        # A failed metadata write must not leave this newly created child unmanaged.
        if p.poll() is None:
            try:
                with process_handle({'pid': p.pid}, lambda: start_ticks(p.pid) == ticks) as fd:
                    signal.pidfd_send_signal(fd, signal.SIGTERM)
            except ProcessLookupError:
                pass
        raise
    finish_local_launch(path, token)
    return p, log


def stop(name):
    path = pid_file(name)
    with runtime_lock(path):
        require_no_scope_intent(path)
        saved = runtime_record(path)
        meta = verified(name)
        if not meta:
            require_empty_session(saved)
            return f'{name}: подтверждённого управляемого процесса нет'
        pid = int(meta['pid'])
        try:
            with process_handle(meta, lambda: same_process(verified(name), meta)) as fd:
                # Preserve existing graceful shutdown of dedicated service groups.
                # Group membership is checked again immediately before signaling;
                # pidfd itself only identifies the leader, not the whole group.
                if (name in ('office', 'comfy', 'webui', 'dreamteam')
                        and os.getpgid(pid) == pid and os.getsid(pid) == pid):
                    if process_exited(fd) or not same_process(verified(name), meta):
                        raise RuntimeError('Runtime identity changed; stop cancelled')
                    os.killpg(pid, signal.SIGTERM)
                else:
                    signal.pidfd_send_signal(fd, signal.SIGTERM)
                if not process_exited(fd, 6000):
                    return f'{name}: SIGTERM отправлен, процесс ещё работает. Повторно проверь статус.'
        except ProcessLookupError:
            # A missing original PID is not authorization to remove another lease.
            if start_ticks(pid) == int(meta['ticks']):
                raise
        if same_process(runtime_record(path), meta):
            # The leader may exit before the workers do. Keep the lease until
            # the session is empty; do not signal unverified orphan workers.
            require_empty_session(meta)
            path.unlink(missing_ok=True)
        return f'{name}: остановлен (PID {pid})'


def start_model(alias):
    profile = model_by_id(alias)
    if not profile: raise ValueError('Неизвестная модель: ' + alias)
    import backend_manager
    if backend_manager.resolve(profile=profile).get("kind") in ("strata", "strata-cli"):
        import multi
        return multi.launch(alias)
    current = verified('llama')
    if current: raise RuntimeError(f"Сначала останови управляемый llama: {current.get('alias')}")
    if port_open(8080): raise RuntimeError('Порт 8080 занят другим сервером. Не останавливаю его автоматически.')
    args = server_command(profile)
    p, log = spawn('llama', args, alias=alias, context=profile['context'])
    # Async GUI worker; timeout not too optimistic for slow model load.
    for i in range(180):
        if p.poll() is not None: raise RuntimeError(f'Модель завершилась; журнал: {log}')
        health = json_api('http://127.0.0.1:8080/health', timeout=.7)
        if health and health.get('status') == 'ok':
            props = json_api('http://127.0.0.1:8080/props') or {}
            if props.get('model_alias') and props['model_alias'] != alias:
                raise RuntimeError('Неправильный alias на порту 8080; проверь сервер.')
            return f'✅ {profile["name"]}: готова, контекст {profile["context"]}; лог: {log}'
        time.sleep(1)
    return f'Запуск {alias} продолжается (тайм-аут проверки готовности). Лог: {log}'


def _webui_cli():
    """Return an existing local Open WebUI entry point without downloading anything."""
    candidates = [
        shutil.which('open-webui'),
        HOME / '.local/bin/open-webui',
        HOME / '.local/share/uv/tools/open-webui/bin/open-webui',
    ]
    for candidate in candidates:
        if candidate:
            path = Path(candidate).expanduser()
            if path.is_file() and os.access(path, os.X_OK):
                return str(path)
    return None


def webui_start():
    with runtime_lock(DATA / 'webui-control.json'):
        return _webui_start_locked()


def _webui_start_locked():
    runtime_record(pid_file('webui'))
    if verified('webui'):
        return 'Open WebUI уже работает как управляемый процесс'
    if pending_launch(pid_file('webui')):
        raise RuntimeError('Неподтверждённый предыдущий запуск; проверь Runtime Recovery')
    require_empty_session(runtime_record(pid_file('webui')))
    if port_open(3000):
        return 'Open WebUI уже отвечает на порту 3000 (чужой процесс не перехватывается)'
    service = settings().get('webui_service', 'open-webui.service')
    error = ''
    if shutil.which('systemctl'):
        try:
            proc = subprocess.run(['systemctl','--user','start',service],
                                  capture_output=True,text=True,timeout=30)
            if proc.returncode == 0:
                return f'WebUI: служба {service} запущена'
            error = proc.stderr.strip()
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError('Open WebUI: результат запуска systemd неизвестен; проверь состояние службы перед повтором') from exc
        except OSError as exc:
            error = str(exc)
        # A failed systemctl command can still leave an active or activating unit.
        try:
            state = subprocess.run(['systemctl', '--user', 'show', '--property=ActiveState',
                                    '--value', service], capture_output=True, text=True, timeout=6)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError('Open WebUI: состояние службы systemd неизвестно; повторный запуск отменён') from exc
        except OSError:
            state = None
        if state is not None and state.returncode == 0:
            if state.stdout.strip() in ('active', 'activating', 'reloading', 'deactivating'):
                raise RuntimeError('Open WebUI: служба systemd уже активна или меняет состояние; CLI не запущен')
        if port_open(3000):
            raise RuntimeError('Open WebUI: порт 3000 занят после запуска systemd; CLI не запущен')
    cli = _webui_cli()
    if not cli:
        raise RuntimeError(
            'Не найдены работающая служба systemd --user и исполняемый open-webui. '
            'Установи Open WebUI или укажи действующую службу. '
            'Инструкция: https://docs.openwebui.com/getting-started/quick-start/ '
            + (f'Причина: {error}' if error else '')
        )
    proc, log = spawn('webui', [cli, 'serve', '--host', '127.0.0.1', '--port', '3000'], cwd=HOME)
    if proc.poll() is not None:
        raise RuntimeError(f'Open WebUI немедленно завершился; журнал: {log}')
    return f'Open WebUI запускается как отдельный процесс (PID {proc.pid}); журнал: {log}'


def webui_stop():
    with runtime_lock(DATA / 'webui-control.json'):
        return _webui_stop_locked()


def _webui_stop_locked():
    require_no_scope_intent(pid_file('webui'))
    runtime_record(pid_file('webui'))
    if verified('webui'):
        return stop('webui')
    if not shutil.which('systemctl'):
        return 'WebUI: systemctl отсутствует; чужие процессы не остановлены'
    service = settings().get('webui_service', 'open-webui.service')
    active = subprocess.run(['systemctl','--user','is-active','--quiet',service],
                            capture_output=True, timeout=6)
    if active.returncode != 0:
        return 'WebUI: управляемой активной службы нет; чужие процессы не остановлены'
    proc = subprocess.run(['systemctl','--user','stop',service],
                          capture_output=True,text=True,timeout=30)
    if proc.returncode:
        raise RuntimeError(proc.stderr.strip() or 'Ошибка остановки WebUI')
    return f'WebUI: остановлена служба {service}; сторонние процессы не тронуты'


def office_path():
    return Path(settings().get('office_dir', '~/AI/agent-office')).expanduser()


def office_start():
    if verified('office'): return 'Agent Office уже запущен через AI Lab'
    directory = office_path()
    legacy_pidfile=HOME/'.local/state/agent-office.pid'
    try:
        legacy_pid=int(legacy_pidfile.read_text().strip())
        if legacy_pid>1 and 'run.py' in cmdline(legacy_pid) and Path(f'/proc/{legacy_pid}/cwd').resolve()==directory.resolve():
            return 'Agent Office уже работает (запущен старым лаунчером). AI Lab не перехватывает чужой PID.'
    except (OSError, ValueError): pass
    if not (directory/'run.py').is_file(): raise FileNotFoundError(f'Нет Agent Office run.py: {directory}')
    py = shutil.which('python3') or '/usr/bin/python3'
    proc, log = spawn('office', [py,'run.py'], cwd=directory)
    time.sleep(1.2)
    if proc.poll() is not None: raise RuntimeError(f'Agent Office завершился; журнал: {log}')
    return f'Agent Office: запущен, PID {proc.pid}; журнал: {log}'


def dreamteam_url():
    return 'http://127.0.0.1:8765'


def dreamteam_start():
    import agent_tools
    if verified('dreamteam'):
        return 'DreamTeam already running'
    if port_open(8765):
        raise RuntimeError('Port 8765 is occupied; external process will not be adopted')
    proc, log = spawn('dreamteam', [agent_tools.executable('dreamteam'), 'serve'])
    time.sleep(1.2)
    if proc.poll() is not None:
        raise RuntimeError(f'DreamTeam exited; log: {log}')
    return f'DreamTeam: PID {proc.pid}; log: {log}'


def comfy_path():
    chosen = Path(settings().get('comfy_dir','~/AI/ComfyUI')).expanduser()
    for d in (chosen, HOME/'AI/ComfyUI', Path('/mnt/Games/AI/Censored/Comfyui'), Path('/mnt/Games/AI/Censored/ComfyUI')):
        if (d/'main.py').is_file(): return d
    raise FileNotFoundError('ComfyUI main.py не найден; укажи директорию в настройках')


def comfy_start():
    if verified('comfy'): return 'ComfyUI уже запущен через AI Lab'
    if port_open(8188): raise RuntimeError('Порт 8188 занят другим экземпляром; не запускаю второй')
    folder = comfy_path()
    py = folder/'venv/bin/python'
    if not py.is_file(): raise FileNotFoundError(f'Нет виртуального окружения ComfyUI: {py}')
    proc, log = spawn('comfy',[str(py),'main.py','--listen','127.0.0.1','--port','8188'],cwd=folder)
    time.sleep(1.2)
    if proc.poll() is not None: raise RuntimeError(f'ComfyUI завершился; журнал: {log}')
    return f'ComfyUI: запущен, PID {proc.pid}; журнал: {log}'


def office_url():
    url = settings().get('office_url', '')
    if url.startswith(('http://127.0.0.1:', 'http://localhost:')): return url
    meta = verified('office')
    if meta:
        try: text = Path(meta['log']).read_text(errors='replace')[-24000:]
        except OSError: return ''
        ports = re.findall(r'(?:127\.0\.0\.1|0\.0\.0\.0|localhost):(\d{2,5})', text)
        for port in reversed(ports):
            if int(port) not in (8080,3000,8188) and port_open(int(port)):
                return 'http://127.0.0.1:' + port
    return ''


def get_status():
    props = json_api('http://127.0.0.1:8080/props', timeout=.6) or {}
    ctx = (props.get('default_generation_settings') or {}).get('n_ctx') or props.get('n_ctx')
    office_meta = verified('office')
    return {
        'llama': bool(verified('llama')), 'llama_external': port_open(8080) and not bool(verified('llama')),
        'alias': props.get('model_alias') or (verified('llama') or {}).get('alias') or '', 'ctx':ctx,
        'webui': port_open(3000), 'office':bool(office_meta), 'comfy':port_open(8188),
        'office_url':office_url() if office_meta else (settings().get('office_url') or '')}


def gpu_metrics(gpu_index=None):
    cmd = shutil.which('nvidia-smi')
    if not cmd: return {}
    try:
        index = str(gpu_index if gpu_index is not None and str(gpu_index).strip() else settings().get('gpu_index',0))
        r = subprocess.run([cmd,'--id='+index,'--query-gpu=utilization.gpu,memory.used,memory.total,power.draw,temperature.gpu',
                           '--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=2)
        if r.returncode != 0: return {}
        values = [float(x.strip()) for x in r.stdout.splitlines()[0].split(',')]
        if len(values)!=5: return {}
        return dict(zip(('gpu','vram','vram_total','power','temp'), values))
    except (OSError,ValueError,IndexError,subprocess.TimeoutExpired): return {}


def ram_metrics():
    try:
        lines = Path('/proc/meminfo').read_text().splitlines()
        mem = {k.strip():int(v.strip().split()[0])/(1024**2) for k,v in (l.split(':',1) for l in lines) if k in ('MemTotal','MemAvailable','SwapTotal','SwapFree')}
        return {'ram':mem['MemTotal']-mem['MemAvailable'],'ram_total':mem['MemTotal'],
                'swap':mem['SwapTotal']-mem['SwapFree']}
    except (OSError,ValueError,KeyError): return {}


def pi_config_for(alias):
    pi = load_json(HOME/'.pi/agent/models.json', {})
    return next((x for x in pi.get('providers',{}).get('local-lab',{}).get('models',[]) if x.get('id')==alias), None)


def preflight_android():
    state = get_status()
    if not state.get('alias'): raise RuntimeError('Запусти модель на порту 8080 до начала теста')
    pi = pi_config_for(state['alias'])
    if not pi: raise RuntimeError(f"Модель {state['alias']} отсутствует в Pi local-lab")
    if not isinstance(state.get('ctx'),int): raise RuntimeError('Сервер не сообщает n_ctx')
    if int(pi.get('contextWindow',0)) != int(state['ctx']):
        raise RuntimeError(f"Контекст Pi {pi.get('contextWindow')} не равен серверу {state['ctx']}")
    if int(pi.get('maxTokens',0)) < 512: raise RuntimeError('Слишком мал maxTokens в Pi')
    return state


def discover():
    root=model_root()
    if not root.is_dir(): return []
    return sorted(str(p) for p in root.rglob('*.gguf') if 'mmproj' not in p.name.lower())


def all_gpu_metrics():
    """Query every NVIDIA GPU without assuming there is only one card."""
    cmd = shutil.which('nvidia-smi')
    if not cmd: return []
    try:
        r = subprocess.run([cmd, '--query-gpu=index,name,utilization.gpu,memory.used,memory.total,power.draw,temperature.gpu',
                            '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=3)
        if r.returncode: return []
        results=[]
        for line in r.stdout.splitlines():
            values=[x.strip() for x in line.split(',')]
            if len(values)!=7: continue
            try:
                results.append(dict(index=int(values[0]),name=values[1],gpu=float(values[2]),
                                    vram=float(values[3]),vram_total=float(values[4]),
                                    power=float(values[5]),temp=float(values[6])))
            except ValueError:
                continue
        return results
    except (OSError, subprocess.TimeoutExpired):
        return []


def _age_days(path):
    try:
        return (time.time() - path.stat().st_mtime) / 86400.0
    except OSError:
        return 0.0


def cleanup_artifacts(log_days=0, report_days=0, keep_log_paths=None):
    """Delete old logs/report folders.

    log_days/report_days: 0 disables automatic deletion.
    keep_log_paths: iterable of absolute paths that must never be deleted
    (for example logs of currently running managed instances).
    Returns dict with counters.
    """
    prepare()
    keep = {str(Path(p).resolve()) for p in (keep_log_paths or []) if p}
    stats = {'logs_deleted': 0, 'report_dirs_deleted': 0, 'errors': []}
    try:
        log_days = int(log_days or 0)
        report_days = int(report_days or 0)
    except (TypeError, ValueError):
        log_days = report_days = 0
    if log_days > 0 and LOGS.is_dir():
        for path in LOGS.glob('*.log'):
            try:
                resolved = str(path.resolve())
                if resolved in keep:
                    continue
                if _age_days(path) >= log_days:
                    path.unlink(missing_ok=True)
                    stats['logs_deleted'] += 1
            except OSError as exc:
                stats['errors'].append(f'log {path.name}: {exc}')
    if report_days > 0 and REPORTS.is_dir():
        for summary in REPORTS.glob('*/summary.json'):
            root = summary.parent
            try:
                if _age_days(root) >= report_days:
                    shutil.rmtree(root, ignore_errors=False)
                    stats['report_dirs_deleted'] += 1
            except OSError as exc:
                stats['errors'].append(f'report {root.name}: {exc}')
    return stats


def update_model_client_preference(alias, client):
    """Persist preferred client for a stopped or running profile, without starting it.

    Does not mutate global Pi/OpenCode configuration. The caller keeps its UI
    cache in sync after this function succeeds.
    """
    if client not in ('pi', 'opencode'):
        raise ValueError('Поддерживаются только Pi и OpenCode')
    data = load_json(MODELS)
    if not isinstance(data, dict) or not isinstance(data.get('models'), list):
        raise ValueError('Не найден корректный models.json')
    matches = [p for p in data['models'] if p.get('id') == alias]
    if len(matches) != 1:
        raise ValueError('Не найден уникальный профиль: ' + str(alias))
    matches[0]['preferred_client'] = client
    prepare()
    backups = DATA / 'backups'
    backups.mkdir(parents=True, exist_ok=True)
    if MODELS.is_file():
        filename = 'models_client_' + dt.datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '.json'
        import shutil as _shutil
        _shutil.copy2(MODELS, backups / filename)
    atomic_json(MODELS, data)
    for older in sorted(backups.glob('models_client_*.json'))[:-20]:
        older.unlink(missing_ok=True)
    return data

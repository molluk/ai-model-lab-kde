"""File-backed capture for long-running STRATA CLI commands (Linux)."""
from __future__ import annotations

import os
import re
from pathlib import Path
import subprocess
import tempfile
import time

MAX_STDOUT = 8 * 1024 * 1024


def native_launcher_pids(preset, proc=Path('/proc')):
    """Read-only observation of an exact native launch preset.

    Linux /proc visibility is not an ownership proof. None means an
    indeterminate scan; never signal a PID discovered by this helper.
    """
    if not isinstance(preset, str) or not re.fullmatch(r'lab-[0-9a-f]{32}', preset):
        return None
    found = []
    try:
        for entry in proc.iterdir():
            if not entry.name.isdecimal():
                continue
            try:
                if entry.stat().st_uid != os.getuid():
                    continue
                args = (entry / 'cmdline').read_bytes().split(b'\0')
            except (FileNotFoundError, ProcessLookupError):
                continue
            except OSError:
                return None
            for index, arg in enumerate(args[:-1]):
                if (arg == b'--save-preset' and args[index+1] == preset.encode('ascii')
                        and b'launch' in args[:index]):
                    found.append(int(entry.name))
                    break
        return sorted(found)
    except OSError:
        return None


class LaunchCancelled(RuntimeError):
    """The local CLI operation was cancelled; runtime is not necessarily stopped."""


def check_cancel(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        raise LaunchCancelled('STRATA launch cancelled')


def run_logged(cmd, *, env, timeout, log_path, cancel_event=None):
    """Mirror stdout to the live log, keeping stderr out of the JSON parser.

    Wait for the direct CLI, not EOF from pipes inherited by detached runtimes.
    A timeout terminates only the CLI; runtime ownership remains unresolved.
    """
    if timeout <= 0:
        raise ValueError('STRATA timeout must be positive')
    check_cancel(cancel_event)
    with Path(log_path).open('ab', buffering=0) as log, tempfile.TemporaryFile() as stdout:
        check_cancel(cancel_event)
        start = time.monotonic()
        process = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=stdout,
                                   stderr=log, env=env)
        captured = bytearray()
        truncated = False

        def note(message):
            log.write(('\n[AI Model Lab] ' + message + '\n').encode('utf-8'))

        def drain():
            nonlocal truncated
            # pread does not change the open-file offset shared with the child.
            size = os.fstat(stdout.fileno()).st_size
            while len(captured) < min(size, MAX_STDOUT):
                chunk = os.pread(stdout.fileno(), min(65536, MAX_STDOUT - len(captured)), len(captured))
                if not chunk:
                    break
                captured.extend(chunk)
                log.write(chunk)
            if size > MAX_STDOUT and not truncated:
                truncated = True
                note('CLI stdout exceeds capture limit; response cannot be verified')

        try:
            note(f'STRATA CLI PID={process.pid}; timeout={timeout:g}s')
            next_note = start + 15
            while True:
                drain()
                code = process.poll()
                if code is not None:
                    break
                if cancel_event is not None and cancel_event.is_set():
                    note('Cancellation requested; terminating direct CLI only')
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        note('CLI did not exit after SIGTERM; terminating direct CLI forcibly')
                    raise LaunchCancelled('STRATA launch cancelled; runtime status is unconfirmed')
                now = time.monotonic()
                if now >= start + timeout:
                    note(f'CLI timeout after {timeout:g}s; runtime status is unconfirmed')
                    raise subprocess.TimeoutExpired(cmd, timeout)
                if now >= next_note:
                    note(f'Waiting for CLI ({int(now - start)}s); runtime readiness not yet confirmed')
                    next_note = now + 15
                try:
                    process.wait(timeout=min(1, start + timeout - now))
                except subprocess.TimeoutExpired:
                    pass
            drain()
            note(f'CLI exited: code={code}; elapsed={time.monotonic() - start:.1f}s')
            if truncated:
                raise RuntimeError('STRATA CLI stdout exceeds capture limit; runtime unconfirmed')
            return subprocess.CompletedProcess(cmd, code, captured.decode('utf-8', 'replace'), None)
        finally:
            if process.poll() is None:
                process.kill()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    note('CLI did not exit after timeout; runtime status is unconfirmed')
            drain()

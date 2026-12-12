"""Graceful, verified shutdown of AI Model Lab-owned processes.

Never terminates arbitrary processes found by name/port. All checks are
performed using the existing ownership checks in multi/core/custom_services.
"""
from __future__ import annotations

import shutil
import subprocess

import core
import multi
import custom_services
import runtime_recovery


def _unit_active(name):
    if not shutil.which('systemctl'):
        return False
    unit = str(core.settings().get('webui_service', 'open-webui.service')).strip()
    if not unit:
        return False
    result = subprocess.run(['systemctl', '--user', 'is-active', '--quiet', unit],
                            capture_output=True, timeout=8, check=False)
    return result.returncode == 0


def stop_all_managed():
    """Stop all confirmed managed model and service processes. Return a report.

    The caller must explicitly authorize this operation. Any failures leave the
    GUI open, so the user can inspect errors. External processes remain running.
    """
    completed = []
    failed = []
    external = []

    def attempt(label, stop, is_still_owned):
        try:
            message = stop()
            if is_still_owned():
                failed.append(f'{label}: процесс не остановлен ({message})')
            else:
                completed.append(label)
        except Exception as exc:
            failed.append(f'{label}: {type(exc).__name__}: {exc}')

    def check(label, probe):
        try:
            return probe()
        except Exception as exc:
            failed.append(f'{label}: ошибка проверки состояния: {type(exc).__name__}: {exc}')
            return None

    def custom_ids():
        # Collect orphan records even when the profile inventory cannot be read.
        ids = set()
        profiles = check('Профили сервисов', custom_services.list_profiles)
        if profiles is not None:
            for profile in profiles:
                ids.add(profile['id'])
        def state_ids():
            if not custom_services.STATE_DIR.is_dir():
                return set()
            return {path.stem for path in custom_services.STATE_DIR.glob('*.json')
                    if custom_services.ID_PATTERN.fullmatch(path.stem)}
        records = check('Runtime-записи сервисов', state_ids)
        if records is not None:
            ids.update(records)
        return ids

    # Each independent llama.cpp server belongs to a single alias/port/PID.
    try:
        instances = multi.active_instances()
        aliases = list(instances)
    except Exception as exc:
        aliases = []
        instances = {}
        failed.append(f'Модели: не удалось прочитать список процессов: {exc}')
    for alias in aliases:
        backend = 'STRATA' if instances[alias].get('backend_kind') in ('strata-cli', 'strata') else 'llama.cpp'
        def still_owned(a=alias):
            state = multi.inspect(a)
            return bool(state.get('managed') and state.get('alive'))
        attempt(f'{backend} / {alias}', lambda a=alias: multi.stop(a), still_owned)

    legacy = check('llama.cpp / legacy', lambda: core.verified('llama'))
    if legacy and legacy.get('alias') not in aliases:
        attempt('llama.cpp / legacy', lambda: core.stop('llama'),
                lambda: bool(core.verified('llama')))

    for key, label in [('office', 'Agent Office'), ('comfy', 'ComfyUI'), ('dreamteam', 'DreamTeam')]:
        if check(label, lambda k=key: core.verified(k)):
            attempt(label, lambda k=key: core.stop(k), lambda k=key: bool(core.verified(k)))

    # WebUI may be a verified Lab-owned CLI process or a configured systemd user
    # service. Port 3000 alone is never evidence of ownership.
    try:
        if core.verified('webui'):
            attempt('Open WebUI (managed CLI)', core.webui_stop,
                    lambda: bool(core.verified('webui')))
        elif _unit_active('webui'):
            attempt('Open WebUI (systemd --user)', core.webui_stop,
                    lambda: _unit_active('webui'))
        elif core.port_open(3000):
            external.append('Open WebUI / :3000 (неуправляемый процесс)')
    except Exception as exc:
        failed.append(f'Open WebUI: {type(exc).__name__}: {exc}')

    # Include orphan records for services removed from services.json while
    # still running, as long as their precise process identity is verified.
    for ident in sorted(custom_ids()):
        try:
            if not custom_services.owned(custom_services._metadata(ident)):
                continue
        except Exception as exc:
            failed.append(f'Сервис {ident}: ошибка проверки PID: {exc}')
            continue
        attempt(f'Сервис / {ident}', lambda i=ident: custom_services.stop(i),
                lambda i=ident: custom_services.owned(custom_services._metadata(i)))

    # Verify again after all stop attempts. A process can be started by another
    # cooperating or independent client while this shutdown is in progress.
    # Never retry termination implicitly: report the changed inventory instead.
    def verify_models():
        for alias, state in multi.all_states().items():
            if multi.launch_reserved(state):
                engine = 'Модель' if state.get('local_launch_pending') else 'STRATA'
                failed.append(f'{engine} / {alias}: запуск не подтверждён; проверь runtime и журнал, '
                              'автоматическая остановка без владения запрещена')
            elif state.get('managed') and state.get('alive'):
                failed.append(f'Модель / {alias}: управляемый runtime всё ещё активен')
            elif (state.get('backend_kind') == 'strata-cli' and state.get('owner_id')
                  and state.get('state') != 'stopped'):
                failed.append(f'STRATA / {alias}: остановка runtime не подтверждена')
            if state.get('state') in ('external', 'port_conflict'):
                external.append(f'Модель / {alias} (чужой процесс на порту {state.get("port")})')
    check('Итоговая проверка моделей', verify_models)

    for key, label in [('llama', 'llama.cpp / legacy'), ('office', 'Agent Office'),
                       ('comfy', 'ComfyUI'), ('dreamteam', 'DreamTeam'), ('webui', 'Open WebUI')]:
        if check(label, lambda k=key: core.verified(k)):
            failed.append(f'{label}: управляемый процесс всё ещё активен')
    if check('Open WebUI (systemd --user)', lambda: _unit_active('webui')):
        failed.append('Open WebUI (systemd --user): служба всё ещё активна')

    for ident in sorted(custom_ids()):
        if check(f'Сервис / {ident}', lambda i=ident: custom_services.owned(custom_services._metadata(i))):
            failed.append(f'Сервис / {ident}: управляемый процесс всё ещё активен')

    def verify_comfy_port():
        if core.port_open(8188) and not core.verified('comfy'):
            external.append('ComfyUI / :8188 (неуправляемый процесс)')
    check('ComfyUI / :8188', verify_comfy_port)

    def verify_recovery():
        for row in runtime_recovery.unresolved(runtime_recovery.inventory()):
            failed.append(f"Runtime Recovery / {row['kind']} / {row['id']}: {row['state']}")
    check('Runtime Recovery', verify_recovery)

    return {'success': not failed, 'stopped': completed, 'failed': list(dict.fromkeys(failed)),
            'external': sorted(set(external))}

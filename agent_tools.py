"""Local agent tool integrations. No shell or implicit remote model endpoint."""
from __future__ import annotations
import datetime as dt
import os
from pathlib import Path
import shutil
import subprocess
import core

TOOLS = {'dreamteam': 'DreamTeam', 'skillspector': 'NVIDIA SkillSpector', 'ocr': 'Open Code Review'}


def executable(name):
    if name not in TOOLS:
        raise ValueError('Unknown tool')
    candidates = []
    if name == 'skillspector':
        candidates.append(core.HOME / 'AI/SkillSpector/.venv/bin/skillspector')
    candidates.append(core.HOME / '.local/bin' / name)
    located = shutil.which(name)
    if located:
        candidates.append(Path(located))
    for path in candidates:
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    raise FileNotFoundError(f'{TOOLS[name]}: executable not installed')


def installed(name):
    try:
        executable(name)
        return True
    except FileNotFoundError:
        return False


def _run(argv, *, cwd=None, env=None, timeout=1800):
    core.prepare()
    log = core.LOGS / ('agent_tool_' + dt.datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '.log')
    with log.open('xb') as stream:
        os.chmod(log, 0o600)
        result = subprocess.run(argv, cwd=cwd or core.HOME, env=env, stdin=subprocess.DEVNULL,
                                stdout=stream, stderr=subprocess.STDOUT, timeout=timeout, check=False)
    if result.returncode:
        raise RuntimeError(f'Exit {result.returncode}; log: {log}')
    return f'Log: {log}'


def version(name):
    cmd = [executable(name), 'version' if name == 'ocr' else '--version']
    return _run(cmd, timeout=30)


def install(name):
    if installed(name):
        return f'{TOOLS[name]}: already installed'
    if name == 'dreamteam':
        return _run(['uv', 'tool', 'install', 'git+https://github.com/VictorAboba/DreamTeam.git'])
    if name == 'skillspector':
        return _run(['uv', 'tool', 'install', '--python', '3.13', 'git+https://github.com/NVIDIA/skillspector.git'])
    if name == 'ocr':
        return _run(['npm', 'install', '-g', '--prefix', str(core.HOME / '.local'), '@alibaba-group/open-code-review@1.14.4'])
    raise ValueError('Unknown tool')


def scan(target):
    path = Path(target).expanduser().resolve(strict=True)
    if not (path.is_dir() or path.is_file()):
        raise ValueError('Expected local file or directory')
    core.prepare()
    report = core.LOGS / ('skillspector_' + dt.datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '.json')
    # The scanner may query OSV even in static mode. GUI requires explicit approval.
    return _run([executable('skillspector'), 'scan', str(path), '--no-llm',
                 '--format', 'json', '--output', str(report)]) + f'\nReport: {report}'


def _ocr_env(info):
    # Isolate OCR config from the user's normal OCR provider and MCP settings.
    home = core.DATA / 'ocr_home'
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    cfg = home / '.opencodereview' / 'config.json'
    cfg.parent.mkdir(exist_ok=True, mode=0o700)
    core.atomic_json(cfg, {'provider': 'ai-model-lab-local', 'model': info['alias'],
        'custom_providers': {'ai-model-lab-local': {'url': info['url'], 'protocol': 'openai',
                                                   'model': info['alias'], 'api_key': 'local'}}})
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('OCR_', 'ANTHROPIC_', 'OPENAI_', 'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY', 'XDG_CONFIG_HOME', 'XDG_DATA_HOME'))}
    env.update(HOME=str(home), NO_PROXY='127.0.0.1,localhost,::1', OCR_LLM_URL=info['url'],
               OCR_LLM_MODEL=info['alias'], OCR_LLM_TOKEN='local', OCR_LLM_PROTOCOL='openai')
    return env


def review(alias, directory=None):
    import client_launcher
    info = client_launcher.effective_instance(alias)
    env = _ocr_env(info)
    if directory is None:
        return _run([executable('ocr'), 'llm', 'test'], env=env, timeout=180)
    path = Path(directory).expanduser().resolve(strict=True)
    if not path.is_dir():
        raise ValueError('Expected Git repository directory')
    check = subprocess.run(['git', '-C', str(path), 'rev-parse', '--is-inside-work-tree'],
                           capture_output=True, text=True, timeout=10, check=False)
    if check.returncode or check.stdout.strip() != 'true':
        raise ValueError('Not a Git working tree')
    report = core.LOGS / ('ocr_' + dt.datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '.json')
    return _run([executable('ocr'), 'review', '--provider', 'ai-model-lab-local',
                 '--model', info['alias'], '--format', 'json', '--output', str(report)],
                cwd=path, env=env) + f'\nReport: {report}'

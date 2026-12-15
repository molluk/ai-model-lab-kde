"""Canonical per-user application state; code and data have independent roots."""
from __future__ import annotations

import os
from pathlib import Path

MARKER = '.ai-model-lab-state-v1.json'


def state_root():
    override = os.environ.get('AI_LAB_STATE_DIR')
    if override:
        return Path(override).expanduser().resolve()
    xdg = os.environ.get('XDG_DATA_HOME')
    base = Path(xdg).expanduser() if xdg else Path.home() / '.local/share'
    if not base.is_absolute():
        base = Path.home() / '.local/share'
    return (base / 'ai-model-lab').resolve()


def require_initialized(root):
    """Do not silently fall back to example profiles while migration is pending."""
    if os.environ.get('AI_LAB_STATE_DIR'):
        return
    if not (root / MARKER).is_file():
        raise RuntimeError('AI Model Lab: хранилище не инициализировано. Закрой обе версии и запусти bash install.sh')

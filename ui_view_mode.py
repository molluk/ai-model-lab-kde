"""UI-only preferences: no model settings or runner arguments."""

SIMPLE = 'simple'
EXPERT = 'expert'
MODES = (SIMPLE, EXPERT)
SETTINGS_KEY = 'preview/view_mode'


def normalize(value):
    return value if isinstance(value, str) and value in MODES else SIMPLE


def expert(value):
    return normalize(value) == EXPERT


def apply_disclosures(mode, disclosures):
    """Set presentation controls only; local overrides last until next mode change."""
    expanded = expert(mode)
    for disclosure in disclosures:
        if disclosure.isChecked() != expanded:
            disclosure.setChecked(expanded)

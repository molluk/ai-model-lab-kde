"""Presentation-only helpers for the compact model workspace."""

TECHNICAL_COLUMNS = (3, 4, 5, 6, 7)


def hidden_columns(expert, filters, sort_column):
    """Never hide a column that currently determines filtering or sorting."""
    if expert:
        return ()
    return tuple(column for column in TECHNICAL_COLUMNS
                 if column not in filters and column != sort_column)


def model_status(profile, state, stale=False):
    if not profile:
        return 'no_selection'
    if stale or not isinstance(state, dict):
        return 'unknown'
    status = state.get('state')
    if status == 'running' and not (state.get('managed') is True and state.get('alive') is True):
        return 'unknown'
    if status in ('running', 'starting', 'error', 'external', 'port_conflict',
                  'invalid_profile', 'stopped', 'unstarted'):
        return status
    return 'unknown'

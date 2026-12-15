"""Presentation helpers shared by the benchmark selection and preview routes."""

PAGE_ATTRIBUTES = {'prepare': 'test_prepare_page', 'progress': 'test_progress_page',
                   'classic': 'test_classic_page'}


def selected_aliases(rows):
    """Ignore placeholder rows; selecting a row is not checking it for execution."""
    return [str(alias) for alias, checked in rows if alias and checked is True]


def active_page(running, benchmark_v2):
    """Return the cancellation/progress page only for an active process."""
    if not running:
        return None
    return 'progress' if benchmark_v2 else 'classic'

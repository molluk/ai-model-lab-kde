"""Deterministic, read-only GUI workload plan; no Qt dependency."""
from collections import Counter


class GuiLoadPlan:
    ACTIONS = ('models', 'select', 'services', 'tests', 'models', 'refresh')

    def __init__(self, *, cycles=10):
        if not isinstance(cycles, int) or not 1 <= cycles <= 120:
            raise ValueError('Invalid GUI workload cycle count')
        self.total = len(self.ACTIONS) * cycles
        self.completed = 0
        self.counts = Counter()
        self.skipped = Counter()

    @property
    def next_action(self):
        if self.completed >= self.total:
            return None
        return self.ACTIONS[self.completed % len(self.ACTIONS)]

    def complete(self, action, *, executed=True):
        if action is None or action != self.next_action:
            raise ValueError('Unexpected GUI workload step')
        self.completed += 1
        (self.counts if executed else self.skipped)[action] += 1

    def summary(self):
        return dict(planned=self.total, completed=self.completed,
                    executed=dict(self.counts), skipped=dict(self.skipped))

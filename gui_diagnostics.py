"""Bounded, UI-thread-only timing diagnostics; no disk or network I/O."""
from collections import deque
import math
import time


class GuiDiagnostics:
    def __init__(self, *, interval=0.25, clock=time.monotonic, sample_limit=240, event_limit=100):
        if interval <= 0 or sample_limit < 1 or event_limit < 1:
            raise ValueError('Invalid diagnostic limits')
        self.interval = interval
        self.clock = clock
        self.sample_limit = sample_limit
        self.events = deque(maxlen=event_limit)
        self.capture = None
        self.reset()

    def reset(self):
        self.started = self.last_pulse = self.clock()
        self.metrics = {}
        self.events.clear()

    def record(self, name, seconds, *, threshold=0.05):
        milliseconds = max(0.0, seconds * 1000)
        metric = self.metrics.get(name)
        if metric is None:
            metric = dict(count=0, slow_count=0, max_ms=0.0,
                          samples=deque(maxlen=self.sample_limit))
            self.metrics[name] = metric
        metric['count'] += 1
        metric['max_ms'] = max(metric['max_ms'], milliseconds)
        metric['samples'].append(milliseconds)
        if milliseconds >= threshold * 1000:
            metric['slow_count'] += 1
            self.events.append(dict(metric=name, elapsed_s=round(self.clock() - self.started, 3),
                                    duration_ms=round(milliseconds, 2)))
        if self.capture is not None:
            self.capture.record(name, seconds, threshold=threshold)
        return milliseconds

    def pulse(self):
        now = self.clock()
        delay = max(0.0, now - self.last_pulse - self.interval)
        self.last_pulse = now
        return self.record('gui.event_loop_delay', delay, threshold=0.1)

    def measure(self, name, fn, *args, **kwargs):
        started = self.clock()
        try:
            return fn(*args, **kwargs)
        finally:
            self.record(name, self.clock() - started)

    def snapshot(self):
        metrics = {}
        for name, metric in self.metrics.items():
            samples = sorted(metric['samples'])
            metrics[name] = dict(count=metric['count'], slow_count=metric['slow_count'],
                                 last_ms=round(metric['samples'][-1], 2),
                                 max_ms=round(metric['max_ms'], 2),
                                 recent_p95_ms=round(samples[math.ceil(len(samples) * .95) - 1], 2),
                                 recent_samples=len(samples))
        return dict(elapsed_s=round(self.clock() - self.started, 3),
                    heartbeat_ms=round(self.interval * 1000), metrics=metrics,
                    recent_slow_events=list(self.events))

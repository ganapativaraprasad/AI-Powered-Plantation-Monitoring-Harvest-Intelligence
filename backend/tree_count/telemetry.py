"""Numeric diagnostics for one attempt at a tree-count image."""

from contextlib import contextmanager
from time import perf_counter


class AnalysisStopped(Exception):
    pass


class TreeTelemetry:
    def __init__(self, on_stage, on_retry=None, *, stop=None):
        self.on_stage = on_stage
        self.on_retry = on_retry or (lambda *_: None)
        self.region = None
        self.started = perf_counter()
        self.durations = {}
        self.requests = []
        self.resumed_stages = []
        self.stop = stop

    def check_stop(self):
        if self.stop is not None and self.stop.is_set():
            raise AnalysisStopped

    @contextmanager
    def time(self, name):
        started = perf_counter()
        try:
            yield
        finally:
            self.durations[name] = self.durations.get(name, 0) + perf_counter() - started

    @contextmanager
    def phase(self, name, label):
        self.check_stop()
        self.on_stage(label)
        with self.time(name):
            yield

    def snapshot(self):
        def tokens(field):
            values = [row[field] for row in self.requests if field in row]
            return sum(values) if values else None

        return {
            "total_seconds": round(perf_counter() - self.started, 6),
            "durations_seconds": {name: round(value, 6) for name, value in self.durations.items()},
            "api_request_count": len(self.requests),
            "retry_count": sum(row["attempt"] > 1 for row in self.requests),
            "retry_wait_seconds": round(sum(row.get("retry_wait_seconds", 0) for row in self.requests), 6),
            "input_tokens": tokens("input_tokens"),
            "output_tokens": tokens("output_tokens"),
            "requests": self.requests,
            "resumed_stages": self.resumed_stages,
        }

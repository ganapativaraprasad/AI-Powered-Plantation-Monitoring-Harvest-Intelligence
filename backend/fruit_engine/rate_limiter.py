"""In-process configurable sliding limits for generated requests."""

from collections import deque
from threading import Event, Lock
from time import monotonic


class Cancelled(Exception):
    pass


class LocalLimit(Exception):
    def __init__(self, message: str, kind: str = "local_limit"):
        super().__init__(message)
        self.kind = kind


class RateLimiter:
    def __init__(self, clock=monotonic):
        self.clock = clock
        self.history = {}
        self.lock = Lock()

    def acquire(
        self, key: str, tokens: int, limits: tuple[int, int, int], stop: Event,
        max_wait: float | None = None,
    ) -> tuple[str, float]:
        deadline = self.clock() + max_wait if max_wait is not None else None
        rpm, tpm, daily = limits
        if tokens > tpm:
            raise LocalLimit("Estimated input exceeds the local tokens-per-minute setting.", "request")
        while not stop.is_set():
            with self.lock:
                now = self.clock()
                events = self.history.setdefault(key, deque())
                while events and events[0][0] <= now - 86400:
                    events.popleft()
                if len(events) >= daily:
                    raise LocalLimit("The local 24-hour request limit was reached for this model.")
                recent = [(timestamp, count) for timestamp, count in events if timestamp > now - 60]
                if len(recent) < rpm and sum(count for _, count in recent) + tokens <= tpm:
                    events.append((now, tokens))
                    return key, now
                wait = recent[0][0] + 60 - now
            if deadline is not None and self.clock() + wait > deadline:
                raise LocalLimit("Gemini request queue is busy. Retry this image shortly.", "busy")
            stop.wait(max(0.01, wait))
        raise Cancelled("Cancelled before the next Gemini request.")

    def reconcile(self, reservation: tuple[str, float], actual: int | None) -> None:
        if actual is None:
            return
        key, stamp = reservation
        with self.lock:
            for index, (timestamp, _) in enumerate(self.history[key]):
                if timestamp == stamp:
                    self.history[key][index] = (timestamp, actual)
                    break

    def usage(self, model: str) -> tuple[int, int, int]:
        now = self.clock()
        with self.lock:
            events = list(self.history.get(model, ()))
        recent = [tokens for stamp, tokens in events if stamp > now - 60]
        return len(recent), sum(recent), sum(stamp > now - 86400 for stamp, _ in events)


LIMITER = RateLimiter()

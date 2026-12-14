"""Reuse transport within a batch and retain validated V5 stages for a short retry window."""

from collections import OrderedDict
from hashlib import sha256
from io import BytesIO
from threading import Lock
from time import monotonic

from .gemini import GeminiFailure
from .pipeline import ImageScan
from .tree_counting import TreeCounter


class ScanCheckpoints:
    def __init__(self, ttl=900, limit=32):
        self._ttl = ttl
        self._limit = limit
        self._items = OrderedDict()
        self._lock = Lock()

    def _expire(self, now):
        for key in [key for key, (deadline, _) in self._items.items() if deadline <= now]:
            del self._items[key]

    def take(self, key):
        with self._lock:
            now = monotonic()
            self._expire(now)
            item = self._items.pop(key, None)
        return item if item else (now + self._ttl, ImageScan())

    def save(self, key, deadline, scan):
        with self._lock:
            now = monotonic()
            self._expire(now)
            self._items.pop(key, None)
            if deadline <= now:
                return
            self._items[key] = deadline, scan
            while len(self._items) > self._limit:
                self._items.popitem(last=False)

    def discard(self, key):
        with self._lock:
            self._items.pop(key, None)


class TreeBatch:
    def __init__(self, api_key, checkpoints):
        self._key = api_key
        self._checkpoints = checkpoints
        self._counter = None
        self._last_key = None

    def close(self):
        if self._counter is not None:
            self._counter.close()

    def committed(self):
        if self._last_key is not None:
            self._checkpoints.discard(self._last_key)

    def predict(self, survey_id, image, content, *, actor_id=None, telemetry=None):
        self._last_key = None
        digest = sha256(content).hexdigest()
        if digest != image["digest"]:
            raise ValueError("Stored tree image digest mismatch.")
        if self._counter is None:
            self._counter = TreeCounter(api_key=self._key)
        counter = self._counter
        # This store belongs to one configured provider and its credential. Tree
        # requests use fixed image settings and V5 verification is always enabled.
        key = (survey_id, actor_id, image["_id"], image.get("grid_id"), digest,
               counter.model, counter.active_version, counter.palms_only)
        deadline, scan = self._checkpoints.take(key) if actor_id is not None else (None, ImageScan())
        progress = scan.overview_progress
        if telemetry is not None:
            telemetry.resumed_stages.extend(name for name, value in (
                ("crown_detection", progress.detection),
                ("species_classification", progress.classification),
                ("selective_verification", progress.verification),
            ) if value is not None)
        try:
            return counter.predict(BytesIO(content), image["name"], scan=scan,
                                   telemetry=telemetry, annotate_partial=False)
        except GeminiFailure as failure:
            if scan.overview_failure is not None:
                raise GeminiFailure(f"Tree count stopped during {progress.pending_stage}. {failure}",
                                    stop_batch=failure.stop_batch) from None
            raise
        finally:
            if deadline is not None and progress.detection is not None:
                self._checkpoints.save(key, deadline, scan)
                self._last_key = key

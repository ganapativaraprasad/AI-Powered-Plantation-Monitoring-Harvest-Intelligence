"""Reuse transport within a batch and retain validated stages and regions for a short retry window."""

from collections import OrderedDict
from hashlib import sha256
from io import BytesIO
from threading import Lock
from time import monotonic

from .gemini import DEFAULT_MODEL, GeminiFailure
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
    def __init__(self, api_key, checkpoints, *, model=None, scan_mode="regional", palms_only=False,
                 verify=True, verification_model=None, preferred_verifier=None,
                 request_limiter=None, request_limits=None, interactive=False, fallback_model=None):
        self._key = api_key
        self._checkpoints = checkpoints
        self.verification_enabled = verify
        self.verification_model = (verification_model or preferred_verifier) if verify else None
        self._options = {"model": model or DEFAULT_MODEL, "prompt_version": "v6" if scan_mode == "regional" else "v5",
                         "palms_only": palms_only, "verify": verify, "verification_model": verification_model,
                         "preferred_verifier": preferred_verifier, "request_limiter": request_limiter,
                         "request_limits": request_limits,
                         "interactive": interactive, "fallback_model": fallback_model}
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
            self._counter = TreeCounter(api_key=self._key, **self._options)
        counter = self._counter
        # This store belongs to one configured provider and its credential. Tree
        # Retry checkpoints must also match the selected analysis and verification settings.
        key = (survey_id, actor_id, image["_id"], image.get("grid_id"), digest,
               counter.model, counter.active_version, counter.palms_only, counter.verify,
               counter.verification_model, counter.preferred_verifier, counter.fallback_model)
        deadline, scan = self._checkpoints.take(key) if actor_id is not None else (None, ImageScan())
        if telemetry is not None:
            telemetry.resumed_stages.extend(name for name, attribute in (
                ("crown_detection", "detection"),
                ("species_classification", "classification"),
                ("selective_verification", "verification"),
            ) if any(getattr(progress, attribute) is not None for progress in scan.stages()))
        try:
            return counter.predict(BytesIO(content), image["name"], scan=scan,
                                   telemetry=telemetry, annotate_partial=False)
        except GeminiFailure as failure:
            if scan.overview_failure is not None:
                raise GeminiFailure(f"Tree count stopped during {scan.progress.pending_stage}. {failure}",
                                    stop_batch=failure.stop_batch) from None
            raise
        finally:
            if deadline is not None and any(progress.detection is not None for progress in scan.stages()):
                self._checkpoints.save(key, deadline, scan)
                self._last_key = key

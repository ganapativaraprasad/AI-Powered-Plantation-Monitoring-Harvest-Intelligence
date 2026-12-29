"""Tree counting and species identification for applications without Streamlit."""

from pathlib import Path
from typing import BinaryIO

from .gemini import DEFAULT_MODEL, GeminiAnalyzer, read_prompt
from .pipeline import ImageScan, analyze_image
from .schema import TreeDetections, TreeDetectionsWithCrownCenters
from .v5 import V5Progress, run_v5


DEFAULT_PROMPT_VERSION = "v6"
PROMPT_VERSIONS = (DEFAULT_PROMPT_VERSION, "v5", "v4", "v3", "v2", "v1")


class TreeCounter(GeminiAnalyzer):
    """Count visible crowns and return a prediction dictionary and annotated JPEG bytes."""

    def __init__(self, *, api_key, model=DEFAULT_MODEL,
                 palms_only=False, prompt_version=DEFAULT_PROMPT_VERSION, on_retry=None,
                 verify=True, verification_model=None, preferred_verifier=None,
                 request_limiter=None, request_limits=None, interactive=False, fallback_model=None):
        if prompt_version not in PROMPT_VERSIONS:
            raise ValueError(f"Unknown tree prompt version: {prompt_version}")
        super().__init__(model, api_key, on_retry=on_retry,
                         verification_model=verification_model if verify else None,
                         preferred_verifier=preferred_verifier if verify else None,
                         request_limiter=request_limiter, request_limits=request_limits,
                         interactive=interactive, fallback_model=fallback_model)
        self.verify = verify
        self.palms_only = palms_only
        self.active_version = prompt_version

    def analyze(self, image_bytes: bytes, *, progress=None, region_context=None) -> TreeDetections:
        if self.active_version in {"v5", "v6"}:
            state = progress if progress is not None else V5Progress()
            detection_context = species_context = None
            if self.active_version == "v6":
                detection_context = "\n\n".join(part for part in (read_prompt("detect_v6.txt"), region_context) if part)
                species_context = read_prompt("classify_v6.txt")
            return run_v5(self._generate, read_prompt, image_bytes, state, palms_only=self.palms_only,
                          detection_context=detection_context, species_context=species_context, verify=self.verify)
        prompt = read_prompt(f"tree_only_{self.active_version}.txt")
        if self.palms_only:
            prompt += "\n\n" + read_prompt("palm_scope_v1.txt")
        response_model = TreeDetectionsWithCrownCenters if self.active_version == "v4" else TreeDetections
        return self._generate(image_bytes, prompt, response_model)

    def predict(self, source: Path | BinaryIO, name: str, *, scan: ImageScan | None = None,
                telemetry=None, annotate_partial=True):
        """Use a fresh scan per image and configuration. Reuse it to resume a failed stage or region."""
        if scan is None:
            scan = ImageScan()
        self.telemetry = telemetry
        self._preferred_verifier_used = False
        self.active_model = self.model
        self.serving_models = scan.serving_models
        try:
            return analyze_image(source, name, self, 0.7, palms_only=self.palms_only, scan=scan,
                                 telemetry=telemetry, annotate_partial=annotate_partial)
        finally:
            self.telemetry = None

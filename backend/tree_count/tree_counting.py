"""Tree counting and species identification for applications without Streamlit."""

from pathlib import Path
from typing import BinaryIO

from .gemini import DEFAULT_MODEL, GeminiAnalyzer, read_prompt
from .pipeline import ImageScan, analyze_image
from .schema import TreeDetections, TreeDetectionsWithCrownCenters
from .v5 import V5Progress, run_v5


DEFAULT_PROMPT_VERSION = "v5"
PROMPT_VERSIONS = (DEFAULT_PROMPT_VERSION, "v4", "v3", "v2", "v1")


class TreeCounter(GeminiAnalyzer):
    """Run an overview scan and return a prediction dictionary and annotated JPEG bytes."""

    def __init__(self, *, api_key, model=DEFAULT_MODEL,
                 palms_only=False, prompt_version=DEFAULT_PROMPT_VERSION, on_retry=None):
        if prompt_version not in PROMPT_VERSIONS:
            raise ValueError(f"Unknown tree prompt version: {prompt_version}")
        super().__init__(model, api_key, on_retry=on_retry)
        self.palms_only = palms_only
        self.active_version = prompt_version

    def analyze(self, image_bytes: bytes, *, progress=None) -> TreeDetections:
        if self.active_version == "v5":
            state = progress if progress is not None else V5Progress()
            return run_v5(self._generate, read_prompt, image_bytes, state, palms_only=self.palms_only)
        prompt = read_prompt(f"tree_only_{self.active_version}.txt")
        if self.palms_only:
            prompt += "\n\n" + read_prompt("palm_scope_v1.txt")
        response_model = TreeDetectionsWithCrownCenters if self.active_version == "v4" else TreeDetections
        return self._generate(image_bytes, prompt, response_model)

    def predict(self, source: Path | BinaryIO, name: str, *, scan: ImageScan | None = None,
                telemetry=None, annotate_partial=True):
        """Use a fresh scan per image and configuration. Reuse it to resume a failed V5 stage."""
        self.telemetry = telemetry
        try:
            return analyze_image(source, name, self, 0.7, palms_only=self.palms_only, scan=scan,
                                 telemetry=telemetry, annotate_partial=annotate_partial)
        finally:
            self.telemetry = None

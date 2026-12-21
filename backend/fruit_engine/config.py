"""Local settings and Gemini model capabilities."""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

from research_service import STANDARD

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_PATH = PROJECT_ROOT / "backend" / ".env"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
BASE_LEVELS = ("low", "medium", "high")
MODELS = {
    "gemini-4-hydrogen": ("Gemini 4 Hydrogen", (*BASE_LEVELS, "xhigh"), 5, 20),
    "gemini-3.8-flash": ("Gemini 3.8 Flash", BASE_LEVELS, 5, 20),
    "gemini-3.6-flash": ("Gemini 3.6 Flash", ("minimal", *BASE_LEVELS), 5, 20),
    DEFAULT_MODEL: ("Gemini 3.5 Flash Lite", ("minimal", *BASE_LEVELS), 15, 500),
    "gemini-3.1-flash-lite": ("Gemini 3.1 Flash Lite", ("minimal", *BASE_LEVELS), 15, 500),
}
BENCHMARK_MODELS = tuple(MODELS)[:3]
MEDIA_LEVELS = ("default", "low", "medium", "high")
PROFILES = ("Standard", "Accuracy-focused", "Deep Analysis")
PARTS_PER_REQUEST = 12
INLINE_LIMIT = 18 * 1024**2


@dataclass(frozen=True)
class Settings:
    api_key: str = field(default="", repr=False)
    model: str = DEFAULT_MODEL
    fallback_model: str = "gemini-3.8-flash"
    thinking: str = "high"
    media: str = "high"
    max_images: int = 20
    max_mb: int = 20
    max_megapixels: int = 48
    max_side: int = 4096
    retries: int = 2
    rpm: int = 0
    tpm: int = 250_000
    rpd: int = 0
    reference_directory: Path = PROJECT_ROOT / "references"
    dataset_artifacts: Path = PROJECT_ROOT / "prepared" / "local-ffb-pilot"
    allow_sawit_references: bool = False
    sawit_directory: Path | None = None
    tuned_receipt: Path = Path(__file__).with_name("gemini_tuning") / "tuned_endpoint.json"

    @classmethod
    def load(cls) -> "Settings":
        values = dotenv_values(ENV_PATH)
        legacy_values = dotenv_values(PROJECT_ROOT / ".env")

        def setting(name: str, default: str) -> str:
            return (os.getenv(name) or values.get(name) or legacy_values.get(name) or default).strip()

        def number(name: str, default: int, lower: int, upper: int) -> int:
            try:
                return max(lower, min(upper, int(setting(name, str(default)))))
            except ValueError:
                return default

        sawit_dir = setting('PALM_SAWIT_DIRECTORY', '')
        media = setting("GEMINI_MEDIA_RESOLUTION", "high").lower()
        return cls(
            api_key=setting("GEMINI_API_KEY", ""),
            model=setting("GEMINI_MODEL", DEFAULT_MODEL),
            fallback_model=setting("GEMINI_FALLBACK_MODEL", "gemini-3.8-flash"),
            thinking=setting("GEMINI_THINKING_LEVEL", "high").lower(),
            media=media if media in MEDIA_LEVELS else "high",
            max_images=number("MAX_UPLOAD_IMAGES", 20, 1, 50),
            max_mb=number("MAX_IMAGE_SIZE_MB", 20, 1, 100),
            max_megapixels=number("MAX_IMAGE_MEGAPIXELS", 48, 1, 80),
            max_side=number("MAX_ANALYSIS_SIDE", 4096, 1024, 8192),
            retries=number("MAX_RETRIES", 2, 0, 5),
            rpm=number("GEMINI_RPM", 0, 0, 1000),
            tpm=number("GEMINI_TPM", 250_000, 1_000, 10_000_000),
            rpd=number("GEMINI_RPD", 0, 0, 100_000),
            reference_directory=PROJECT_ROOT / setting("PALM_REFERENCE_DIRECTORY", str(cls.reference_directory)),
            dataset_artifacts=PROJECT_ROOT / setting("PALM_DATASET_ARTIFACTS", str(cls.dataset_artifacts)),
            sawit_directory=PROJECT_ROOT / sawit_dir if sawit_dir else None,
            allow_sawit_references=setting('PALM_ALLOW_SAWIT_REFERENCES', '').lower() in {'true', '1', 'yes'},
            tuned_receipt=PROJECT_ROOT / setting("PALM_TUNED_RECEIPT", str(cls.tuned_receipt)),
        )

    def limits(self, model: str) -> tuple[int, int, int]:
        _, _, rpm, rpd = MODELS.get(model, (model, (), 5, 20))
        return self.rpm or rpm, self.tpm, self.rpd or rpd


@dataclass(frozen=True)
class AnalysisOptions:
    model: str
    profile: str
    thinking: str
    media: str
    crop_mode: str = "Off"
    roi: tuple[int, int, int, int] | None = None
    verify: bool = False
    customization: str = STANDARD
    tuned_endpoint: str | None = None
    verification_model: str | None = None
    split_bunches: bool = True
    auto_references: bool = True
    isolate_roi: bool = False
    fallback_model: str | None = None

    @property
    def thinking_parameter(self) -> str | None:
        if self.tuned_endpoint and self.model == "gemini-3.8-flash":
            return "low"
        levels = MODELS.get(self.model, (self.model, (), 5, 20))[1]
        return self.thinking if self.thinking in levels else None

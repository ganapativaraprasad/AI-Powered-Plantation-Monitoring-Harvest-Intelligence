"""Transport adapter. All Gemini prompts, models, and validation live in fruit_engine."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from threading import Event, Lock
from time import monotonic
import sys

ENGINE = Path(__file__).resolve().parents[1] / "fruit_engine"
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))

from analysis_pipeline import Target, Task, analyze
from config import MODELS, AnalysisOptions, Settings
from evaluation_service import LABELS, evaluate, evaluate_harvest_time
from gemini_service import AnalysisError, generation_models
from harvest_time import HarvestContext
from image_service import validate_upload
from research_service import FEW_SHOT, GROUNDED, STANDARD
from reference_service import reference_catalog


class FruitEngine:
    def __init__(self):
        self._model_lock = Lock()
        self._model_access = None

    def settings(self):
        return Settings.load()

    def _listed_models(self, settings):
        fingerprint = sha256(settings.api_key.encode()).digest()
        with self._model_lock:
            cached = self._model_access
            if cached and cached[0] == fingerprint and cached[1] > monotonic():
                return cached[2]
            try:
                listed = generation_models(settings)
            except AnalysisError as error:
                if error.kind == "transient" and cached and cached[0] == fingerprint:
                    return cached[2]
                raise
            self._model_access = (fingerprint, monotonic() + 600, listed)
            return listed

    def models(self, check=False, *, settings=None):
        settings = settings or self.settings()
        listed = self._listed_models(settings) if check else None
        available = [model for model in MODELS if listed is not None and model in listed]
        preferred = (settings.model, settings.fallback_model, *available)
        default = settings.model if listed is None else next((model for model in preferred if model in available), None)
        return {"default": default, "configured_default": settings.model, "models": [
            {"id": key, "name": entry[0], "available": key in listed if listed is not None else None}
            for key, entry in MODELS.items()
        ]}

    def resolve_config(self, config):
        settings = self.settings()
        catalog = self.models(check=True)
        available = {item["id"] for item in catalog["models"] if item["available"]}
        model = config.model or catalog["default"]
        if not available:
            raise AnalysisError("This Gemini project lists no supported fruit-analysis models.", "model")
        if model not in available:
            raise AnalysisError("The selected Gemini model is unavailable for this key. Choose a model listed for this project.", "model")
        if config.verification_model and config.verification_model not in available:
            raise AnalysisError("The verification model is unavailable for this key. Choose another model or use the primary model.", "model")
        # The model list is account-specific. Prefer a lightweight alternative
        # for the interactive profile, then the configured fallback.
        alternatives = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite",
                        settings.fallback_model, "gemini-3.6-flash")
        fallback = next((item for item in alternatives if item != model and item in available), None)
        return config.model_copy(update={"model": model, "fallback_model": fallback})

    def validate(self, content, name):
        return validate_upload(content, name, self.settings())

    def analyze(self, images, config, capture_date, progress=None, *, stop=None):
        settings = self.settings()
        options = AnalysisOptions(config.model or settings.model, config.profile, config.thinking, config.media,
                                  crop_mode=config.crop_mode, roi=config.roi, verify=config.verify,
                                  customization=config.customization, verification_model=config.verification_model, isolate_roi=config.isolate_roi,
                                  auto_references=config.profile != "Standard" or config.customization == FEW_SHOT,
                                  fallback_model=config.fallback_model if config.profile == "Standard" else None)
        context = HarvestContext.model_validate(config.harvest_context or {})
        if not context.capture_date and capture_date:
            context = context.model_copy(update={"capture_date": capture_date})
        if options.profile == "Standard":
            settings = replace(settings, retries=0, max_side=min(settings.max_side, 2048))
        catalog = tuple(reference_catalog(settings)) if options.customization != STANDARD and options.auto_references else ()
        task = Task(Target(tuple(images)), options, harvest_context=context,
                    analysis_mode=config.mode, reference_catalog=catalog, progress=progress)
        return analyze(task, settings, stop if stop is not None else Event()).as_record()


class StoredEvaluation:
    def __init__(self, row):
        from types import SimpleNamespace
        from schemas import FruitAnalysis

        self.record = row["record"]
        self.image_id = row["_id"]
        self.assessment = FruitAnalysis.model_validate(self.record["assessment"]) if self.record.get("assessment") else None
        self.options = SimpleNamespace(**self.record["options"])
        self.error = self.record.get("error")
        self.error_kind = self.record.get("error_kind")
        self.requires_review = self.record.get("requires_review", False)
        self.requests = [SimpleNamespace(**item) for item in self.record.get("requests", ())]
        self.seconds = self.record.get("seconds", 0)
        intel = self.record.get("fruit_intelligence") or {}
        from datetime import date
        from harvest_time import HarvestEstimate
        self.fruit_intelligence = SimpleNamespace(
            capture_date=date.fromisoformat(intel["capture_date"]) if intel.get("capture_date") else None,
            harvest_time=HarvestEstimate.model_validate(intel["harvest_time"]) if intel.get("harvest_time") else None,
        )

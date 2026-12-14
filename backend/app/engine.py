"""Transport adapter. All Gemini prompts, models, and validation live in fruit_engine."""
from pathlib import Path
from threading import Event
import sys

ENGINE = Path(__file__).resolve().parents[1] / "fruit_engine"
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))

from analysis_pipeline import Target, Task, analyze
from config import MODELS, AnalysisOptions, Settings
from evaluation_service import LABELS, evaluate, evaluate_harvest_time
from gemini_service import generation_models
from harvest_time import HarvestContext
from image_service import validate_upload
from research_service import FEW_SHOT, GROUNDED, STANDARD
from reference_service import reference_catalog


class FruitEngine:
    def settings(self):
        return Settings.load()

    def models(self, check=False):
        settings = self.settings()
        listed = generation_models(settings) if check else None
        return {"default": settings.model, "models": [{"id": key, "name": entry[0],
                "available": key in listed if listed is not None else None} for key, entry in MODELS.items()]}

    def validate(self, content, name):
        return validate_upload(content, name, self.settings())

    def analyze(self, images, config, capture_date):
        settings = self.settings()
        options = AnalysisOptions(config.model or settings.model, config.profile, config.thinking, config.media,
                                  crop_mode=config.crop_mode, roi=config.roi, verify=config.verify,
                                  customization=config.customization, verification_model=config.verification_model, isolate_roi=config.isolate_roi)
        context = HarvestContext.model_validate(config.harvest_context or {})
        if not context.capture_date and capture_date:
            context = context.model_copy(update={"capture_date": capture_date})
        catalog = tuple(reference_catalog(settings)) if options.customization != STANDARD else ()
        task = Task(Target(tuple(images)), options, harvest_context=context,
                    analysis_mode=config.mode, reference_catalog=catalog)
        return analyze(task, settings, Event()).as_record()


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

"""Tree counting providers and their survey result contract."""
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from typing import ContextManager, Literal, Protocol

from pydantic import BaseModel, Field


class TreeResult(BaseModel):
    survey_id: str
    image_id: str
    analysis_status: Literal["completed", "partial"] = "completed"
    total_tree_count: int = Field(ge=0)
    tree_counts_by_type: dict[str, int] = Field(default_factory=dict)
    annotated_image_url: str | None = None
    model_version: str | None = None
    is_mock: bool
    annotation_jpeg: bytes | None = Field(default=None, exclude=True, repr=False)


class GeminiTreeResult(TreeResult):
    prompt_version: str
    serving_models: list[str] = Field(default_factory=list)
    overview_review: dict[str, str] | None = None
    partial_tree_count: int
    uncertain_detection_count: int
    duplicate_tree_count: int
    annotation_style_version: int
    scan_regions: int = 1
    tree_scope: str = "all"
    verification_enabled: bool = True
    verification_model: str | None = None
    trees: list[dict]


class TreeBatchProvider(Protocol):
    def analyze(self, survey_id: str, image: dict, content: bytes, **kwargs) -> TreeResult: ...
    def committed(self) -> None: ...


class TreeProvider(Protocol):
    name: str
    configuration_error: str | None
    def batch(self, **options) -> ContextManager[TreeBatchProvider]: ...


class MockTreeProvider:
    name = "mock"
    configuration_error = None

    def batch(self, **options):
        return nullcontext(self)

    def committed(self):
        pass

    def analyze(self, survey_id: str, image: dict, content: bytes, **kwargs) -> TreeResult:
        return TreeResult(survey_id=survey_id, image_id=image["_id"],
                          total_tree_count=100 + int(image["digest"][:4], 16) % 90,
                          model_version="mock-1", is_mock=True)


class GeminiTreeProvider:
    name = "gemini"
    missing_key_message = "Set GEMINI_API_KEY in backend/.env or the server environment to enable tree counting."

    def __init__(self, api_key: str, *, preferred_verifier: str = ""):
        from backend.fruit_engine.rate_limiter import RateLimiter
        from backend.tree_count.batch import ScanCheckpoints
        from .engine import MODELS, FruitEngine

        self._api_key = api_key
        self._checkpoints = ScanCheckpoints()
        self._request_limiter = RateLimiter()
        self._request_limits = {model: (max(1, rpm * 4 // 5), 250_000, daily)
                                for model, (_, _, rpm, daily) in MODELS.items()}
        self._preferred_verifier = preferred_verifier if preferred_verifier in MODELS else None
        # Model discovery must use the tree provider credential, including separate tree projects.
        self._model_catalog = FruitEngine()

    @property
    def configuration_error(self):
        return self.missing_key_message if self._api_key in {"", "your_api_key_here"} else None

    def models(self, check=False):
        from backend.tree_count.gemini import DEFAULT_MODEL

        settings = replace(self._model_catalog.settings(), api_key=self._api_key, model=DEFAULT_MODEL)
        catalog = self._model_catalog.models(check, settings=settings)
        catalog["preferred_verification_model"] = self._preferred_verifier
        return catalog

    def resolve_config(self, config):
        from .engine import AnalysisError

        explicit_verifier = config.verification_model if config.verify and config.verification_model != "primary" else None
        if not config.model and not explicit_verifier:
            return config
        catalog = self.models(check=True)
        available = {item["id"] for item in catalog["models"] if item["available"]}
        model = config.model or catalog["default"]
        if model not in available:
            raise AnalysisError("The selected Gemini model is unavailable for this key. Choose a model listed for this project.", "model")
        if explicit_verifier and explicit_verifier not in available:
            raise AnalysisError("The verification model is unavailable for this key. Choose another model or use the primary model.", "model")
        return config.model_copy(update={"model": model})

    @contextmanager
    def batch(self, *, verification_model=None, **options):
        from backend.tree_count.batch import TreeBatch

        preferred = self._preferred_verifier if not verification_model else None
        fallback = self._model_catalog.settings().fallback_model
        batch = TreeBatch(self._api_key, self._checkpoints, **options,
                          verification_model=None if verification_model == "primary" else verification_model,
                          preferred_verifier=preferred, request_limiter=self._request_limiter,
                          request_limits=self._request_limits, interactive=True, fallback_model=fallback)
        try:
            yield GeminiBatchAdapter(batch)
        finally:
            batch.close()

    def analyze(self, survey_id: str, image: dict, content: bytes) -> TreeResult:
        with self.batch() as batch:
            return batch.analyze(survey_id, image, content)


class GeminiBatchAdapter:
    def __init__(self, batch):
        self._batch = batch

    def committed(self):
        self._batch.committed()

    def analyze(self, survey_id: str, image: dict, content: bytes, **kwargs) -> TreeResult:
        from backend.tree_count.pipeline import ANNOTATION_STYLE_VERSION
        from backend.tree_count.schema import Species

        prediction, annotation = self._batch.predict(survey_id, image, content, **kwargs)
        counts = prediction["counts"]
        serving_models = prediction["serving_models"]
        return GeminiTreeResult(
            survey_id=survey_id,
            image_id=image["_id"],
            analysis_status="partial" if prediction["status"] == "partial" else "completed",
            overview_review=prediction.get("overview_review"),
            total_tree_count=counts["total"],
            tree_counts_by_type={species.value: counts[species.value] for species in Species},
            model_version=serving_models[0] if len(serving_models) == 1 else prediction["model"],
            serving_models=serving_models,
            prompt_version=prediction["prompt_version"],
            partial_tree_count=counts["partial"],
            uncertain_detection_count=counts["uncertain_detection"],
            duplicate_tree_count=prediction["duplicates_removed"]["trees"],
            scan_regions=prediction["scan_regions"],
            tree_scope=prediction["tree_scope"],
            verification_enabled=self._batch.verification_enabled,
            verification_model=self._batch.verification_model,
            trees=prediction["trees"],
            annotation_jpeg=annotation,
            annotation_style_version=ANNOTATION_STYLE_VERSION,
            is_mock=False,
        )


def provider_for(name, api_key="", *, preferred_verifier="") -> TreeProvider | None:
    if name == "mock":
        return MockTreeProvider()
    if name == "gemini":
        return GeminiTreeProvider(api_key, preferred_verifier=preferred_verifier)
    if name == "disabled":
        return None
    raise ValueError("Unknown TREE_COUNT_PROVIDER")

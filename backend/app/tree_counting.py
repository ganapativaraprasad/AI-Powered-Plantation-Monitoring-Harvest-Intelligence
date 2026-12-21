"""Tree counting providers and their survey result contract."""
from contextlib import contextmanager, nullcontext
from typing import ContextManager, Literal, Protocol

from pydantic import BaseModel, Field


class TreeResult(BaseModel):
    survey_id: str
    image_id: str
    analysis_status: Literal["completed"] = "completed"
    total_tree_count: int = Field(ge=0)
    tree_counts_by_type: dict[str, int] = Field(default_factory=dict)
    annotated_image_url: str | None = None
    model_version: str | None = None
    is_mock: bool
    annotation_jpeg: bytes | None = Field(default=None, exclude=True, repr=False)


class GeminiTreeResult(TreeResult):
    prompt_version: str
    partial_tree_count: int
    uncertain_detection_count: int
    duplicate_tree_count: int
    trees: list[dict]


class TreeBatchProvider(Protocol):
    def analyze(self, survey_id: str, image: dict, content: bytes, **kwargs) -> TreeResult: ...
    def committed(self) -> None: ...


class TreeProvider(Protocol):
    name: str
    configuration_error: str | None
    def batch(self) -> ContextManager[TreeBatchProvider]: ...


class MockTreeProvider:
    name = "mock"
    configuration_error = None

    def batch(self):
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

    def __init__(self, api_key: str):
        from backend.tree_count.batch import ScanCheckpoints

        self._api_key = api_key
        self._checkpoints = ScanCheckpoints()

    @property
    def configuration_error(self):
        return self.missing_key_message if self._api_key in {"", "your_api_key_here"} else None

    @contextmanager
    def batch(self):
        from backend.tree_count.batch import TreeBatch

        batch = TreeBatch(self._api_key, self._checkpoints)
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
        from backend.tree_count.schema import Species

        prediction, annotation = self._batch.predict(survey_id, image, content, **kwargs)
        counts = prediction["counts"]
        return GeminiTreeResult(
            survey_id=survey_id,
            image_id=image["_id"],
            total_tree_count=counts["total"],
            tree_counts_by_type={species.value: counts[species.value] for species in Species},
            model_version=prediction["model"],
            prompt_version=prediction["prompt_version"],
            partial_tree_count=counts["partial"],
            uncertain_detection_count=counts["uncertain_detection"],
            duplicate_tree_count=prediction["duplicates_removed"]["trees"],
            trees=prediction["trees"],
            annotation_jpeg=annotation,
            is_mock=False,
        )


def provider_for(name, api_key="") -> TreeProvider | None:
    if name == "mock":
        return MockTreeProvider()
    if name == "gemini":
        return GeminiTreeProvider(api_key)
    if name == "disabled":
        return None
    raise ValueError("Unknown TREE_COUNT_PROVIDER")

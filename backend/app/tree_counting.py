"""Replace this provider to integrate independently developed tree counting."""
from typing import Literal, Protocol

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


class TreeProvider(Protocol):
    name: str
    def analyze(self, survey_id: str, image: dict, content: bytes) -> TreeResult: ...


class MockTreeProvider:
    name = "mock"

    def analyze(self, survey_id: str, image: dict, content: bytes) -> TreeResult:
        return TreeResult(survey_id=survey_id, image_id=image["_id"],
                          total_tree_count=100 + int(image["digest"][:4], 16) % 90,
                          model_version="mock-1", is_mock=True)


def provider_for(name):
    if name == "mock":
        return MockTreeProvider()
    if name == "disabled":
        return None
    raise ValueError("Unknown TREE_COUNT_PROVIDER")

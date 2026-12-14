from enum import Enum
from typing import Annotated, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator


class Species(str, Enum):
    OIL_PALM = "oil_palm"
    COCONUT = "coconut"
    OTHER_PALM = "other_palm"
    BANANA = "banana"
    MANGO = "mango"
    OTHER = "other"
    UNCERTAIN = "uncertain"


PALM_SPECIES = {Species.OIL_PALM, Species.COCONUT, Species.OTHER_PALM}
SPECIES_NAMES = {
    Species.OIL_PALM: "Oil palm",
    Species.COCONUT: "Coconut",
    Species.OTHER_PALM: "Other palm",
    Species.BANANA: "Banana",
    Species.MANGO: "Mango",
    Species.OTHER: "Other tree",
    Species.UNCERTAIN: "Uncertain species",
}


Coordinate = Annotated[int, Field(strict=True, ge=0, le=1000)]


class Detection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    box_2d: Annotated[list[Coordinate], Field(
        min_length=4, max_length=4,
        description="[ymin, xmin, ymax, xmax] normalized to 0–1000.",
    )]

    @model_validator(mode="after")
    def check_box(self):
        top, left, bottom, right = self.box_2d
        if top >= bottom or left >= right:
            raise ValueError("Box must have positive height and width.")
        return self


class TreeDetection(Detection):
    species: Species
    partially_visible: bool
    uncertain_detection: bool = Field(description="True if the object may not be a tree.")


class TreeDetectionWithCrownCenter(TreeDetection):
    crown_center_2d: Annotated[list[Coordinate], Field(min_length=2, max_length=2)] | None = Field(
        description="[y, x] of the visually supported crown centre on the 0–1000 scale, or null."
    )

    @field_validator("crown_center_2d", mode="wrap")
    @classmethod
    def discard_invalid_center(cls, value, validate):
        try:
            return validate(value)
        except ValidationError:
            return None

    @model_validator(mode="after")
    def check_center_in_box(self):
        if self.crown_center_2d is not None:
            y, x = self.crown_center_2d
            top, left, bottom, right = self.box_2d
            if self.uncertain_detection or not (top <= y <= bottom and left <= x <= right):
                self.crown_center_2d = None
        return self


class TreeDetections(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trees: list[TreeDetection]


class TreeDetectionsWithCrownCenters(TreeDetections):
    trees: list[TreeDetectionWithCrownCenter]


class Analyzer(Protocol):
    model: str

    def analyze(self, image_bytes: bytes) -> TreeDetections: ...

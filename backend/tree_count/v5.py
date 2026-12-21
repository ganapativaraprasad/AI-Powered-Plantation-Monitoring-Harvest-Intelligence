"""Gemini V5 stage orchestration. Geometry stays fixed after detection."""

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from .schema import Detection, Species, TreeDetectionWithCrownCenter, TreeDetectionsWithCrownCenters


KNOWLEDGE_DIRECTORY = Path(__file__).resolve().parent / "knowledge"


class CrownGeometry(Detection):
    crown_center_2d: Annotated[list[int], Field(min_length=2, max_length=2)] | None
    partially_visible: bool
    uncertain_detection: bool
    palm_form: bool

    def to_tree(self):
        return TreeDetectionWithCrownCenter.model_validate({
            **self.model_dump(exclude={"palm_form"}),
            "species": Species.OTHER_PALM if self.palm_form else Species.UNCERTAIN,
        })


class Crowns(BaseModel):
    model_config = ConfigDict(extra="forbid")
    crowns: list[CrownGeometry]


class SpeciesClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int
    species: Species
    needs_verification: bool


class SpeciesClassifications(BaseModel):
    model_config = ConfigDict(extra="forbid")
    labels: list[SpeciesClassification]


class Verification(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int
    species: Species


class Verifications(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decisions: list[Verification]


@dataclass
class V5Progress:
    detection: Crowns | None = None
    classification: SpeciesClassifications | None = None
    verification: Verifications | None = None
    analysis: TreeDetectionsWithCrownCenters | None = None
    pending_stage: str | None = None


@lru_cache(maxsize=None)
def knowledge(topic):
    return (KNOWLEDGE_DIRECTORY / f"{topic}.md").read_text(encoding="utf-8").strip()


def checked_labels(items, allowed):
    result = {}
    repeated = set()
    for item in items:
        if item.id in result:
            repeated.add(item.id)
        if item.id in allowed:
            result[item.id] = item
    return {key: value for key, value in result.items() if key not in repeated}


def run_v5(generate, read_prompt, image, state, *, palms_only, detection_context=None, species_context=None, verify=True):
    scope = read_prompt("palm_scope_v1.txt") if palms_only else "Include distinct banana plants and other visible trees."
    if state.detection is None:
        state.pending_stage = "crown detection"
        prompt = [read_prompt("detect_v5.txt"), knowledge("crowns"), scope]
        if detection_context:
            prompt.append(detection_context)
        state.detection = generate(image, "\n\n".join(prompt), Crowns, stage=state.pending_stage)
    crowns = {index: crown.to_tree() for index, crown in enumerate(state.detection.crowns, 1)}
    requested = {key: tree for key, tree in crowns.items() if not tree.uncertain_detection}
    payload = {key: {"box_2d": tree.box_2d, "crown_center_2d": tree.crown_center_2d}
               for key, tree in requested.items()}
    state.analysis = TreeDetectionsWithCrownCenters(trees=list(crowns.values()))
    if not requested:
        state.pending_stage = None
        return state.analysis

    species_notes = [knowledge("palms")]
    if not palms_only:
        species_notes.append(knowledge("mixed"))
    if species_context:
        species_notes.append(species_context)
    if state.classification is None:
        state.pending_stage = "species classification"
        prompt = [read_prompt("classify_trees_v5.txt"), scope, *species_notes, json.dumps(payload)]
        state.classification = generate(image, "\n\n".join(prompt), SpeciesClassifications,
                                        stage=state.pending_stage)
    labels = checked_labels(state.classification.labels, requested)
    review = {}
    for key, tree in requested.items():
        label = labels.get(key)
        if label is None:
            review[key] = {**payload[key], "proposed_species": None}
            continue
        if label.needs_verification or label.species in {Species.UNCERTAIN, Species.OTHER_PALM}:
            review[key] = {**payload[key], "proposed_species": label.species.value}
            if label.species == Species.OTHER_PALM:
                crowns[key] = tree.model_copy(update={"species": Species.OTHER_PALM})
        else:
            crowns[key] = tree.model_copy(update={"species": label.species})
    state.analysis = TreeDetectionsWithCrownCenters(trees=list(crowns.values()))
    if review and verify:
        if state.verification is None:
            state.pending_stage = "ambiguous species verification"
            prompt = [read_prompt("verify_v5.txt"), scope, *species_notes, json.dumps(review)]
            state.verification = generate(image, "\n\n".join(prompt), Verifications, stage=state.pending_stage)
        for key, decision in checked_labels(state.verification.decisions, review).items():
            species = decision.species
            if species is Species.UNCERTAIN and crowns[key].species is Species.OTHER_PALM:
                species = Species.OTHER_PALM
            crowns[key] = crowns[key].model_copy(update={"species": species})
        state.analysis = TreeDetectionsWithCrownCenters(trees=list(crowns.values()))
    state.pending_stage = None
    return state.analysis

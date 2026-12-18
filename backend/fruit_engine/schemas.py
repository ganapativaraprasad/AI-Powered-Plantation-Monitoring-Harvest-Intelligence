"""Structured visual evidence and classifications returned by Gemini."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ResponseModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Observation(ResponseModel):
    evidence_id: str
    source_id: str
    region: str
    feature: Literal[
        "colour", "texture", "structure", "stalk_connection", "severed_stalk", "detached_bunch",
        "empty_socket", "detached_whole_fruitlet", "attached_fruitlet_cavity",
        "gnawing", "exposed_tissue", "exposed_kernel", "crack", "bruise",
        "fungal_like_growth", "discoloration", "deterioration", "other",
    ]
    observation: str
    inferred_cause: str | None


class ImageEvidence(ResponseModel):
    image_id: str
    filename: str
    image_quality: Literal["good", "poor", "unusable"]
    image_quality_issues: list[str]
    cavity_status: Literal["none_visible", "empty_attachment_sites", "damage_within_fruitlets", "both", "uncertain"]
    cavity_evidence: list[str]
    observations: list[Observation]


class FruitRegion(ResponseModel):
    source_id: str
    box_2d: tuple[int, int, int, int]


class FruitAnalysis(ResponseModel):
    bunch_regions: list[FruitRegion] = Field(default_factory=list)
    inspection_regions: list[FruitRegion] = Field(default_factory=list)
    image_id: str
    filename: str
    fruit_identification: Literal["oil palm", "other fruit", "unknown"]
    subject_type: Literal["single_fruit", "fruit_bunch", "multiple_bunches", "collage", "flower", "unrelated", "unknown"]
    image_quality: Literal["good", "poor", "unusable"]
    image_quality_issues: list[str]
    image_analysis_limitations: list[str]
    same_subject: Literal["confirmed", "different_subjects", "uncertain", "not_applicable"]
    research_classification: Literal["Unripe", "Underripe", "Ripe", "Flower", "Abnormal", "unknown"] = "unknown"
    research_evidence: list[str] = Field(default_factory=list)
    reference_images_used: list[str] = Field(default_factory=list)
    research_supported_observations: list[str] = Field(default_factory=list)
    classification_limitations: list[str] = Field(default_factory=list)

    fruit_visibility: Literal["adequate", "partial", "insufficient", "unknown"] = "unknown"
    fruit_surface_condition: str = "unknown"
    fruit_discoloration: str = "unknown"
    health_evidence: list[str] = Field(default_factory=list)
    development_stage: Literal["flowering", "fruit_development", "unknown"] = "unknown"
    fruit_colour: str = "unknown"
    ripening_condition: Literal["typical", "early_suspected", "irregular_suspected", "unknown"] = "unknown"
    ripening_context_evidence: str | None = None
    bbc_maturity_category: Literal["B1", "B2", "B3", "B4", "unknown"] = "unknown"
    bbc_evidence: list[str] = Field(default_factory=list)
    bbc_reference_ids: list[str] = Field(default_factory=list)
    outdoor_classification: Literal["Damaged", "Empty", "Overripe", "Ripe", "Unripe", "unknown"] = "unknown"
    ordinal_classification: Literal["Immature", "Partially Ripe", "Fully Ripe", "Overripe", "Decayed", "unknown"] = "unknown"
    maturity_assessment_limitations: list[str] = Field(default_factory=list)
    fungal_symptoms: str = "unknown"
    fruit_rot_symptoms: str = "unknown"
    visible_damage_types: list[str] = Field(default_factory=list)
    recommended_inspection: list[str] = Field(default_factory=list)
    harvest_readiness_limitations: list[str] = Field(default_factory=list)
    recommended_harvest_action: str = "unknown"
    kernel_condition: str = "unknown"
    internal_tissue_damage: str = "unknown"

    visible_fruit_health: Literal["apparently healthy", "abnormal", "unhealthy", "unknown"]
    visible_abnormalities: list[str]
    disease_symptoms: str
    suspected_disease: str | None
    disease_evidence: list[str]
    pest_damage: str
    suspected_pest_type: str | None
    pest_damage_evidence: list[str]
    physical_damage: str
    physical_damage_evidence: list[str]
    severity: Literal["none", "mild", "moderate", "severe", "unknown"]
    severity_evidence: list[str]

    maturity_stage: Literal["unripe", "underripe", "ripe", "overripe", "unknown", "not_applicable"]
    maturity_evidence: list[str]
    natural_fruit_detachment: Literal["visible", "none_visible", "unknown"]
    natural_detachment_evidence: list[str]
    harvest_status: Literal["attached_to_tree", "already_harvested", "unknown"]
    harvest_status_evidence: list[str]
    harvest_readiness: Literal["ready", "potentially_ready", "not_ready", "requires_inspection", "not_applicable", "unknown"]
    harvest_readiness_evidence: list[str]

    internal_seed_visibility: Literal["exposed", "not_exposed", "unknown"]
    internal_seed_health: str
    visible_internal_abnormalities: list[str]
    internal_assessment_limitations: list[str]

    evidence_by_image: list[ImageEvidence]
    conflicting_observations: list[str]
    assessment_uncertainty: Literal["low", "moderate", "high", "insufficient_evidence"]
    requires_expert_review: bool
    additional_images_required: bool
    recommended_image_views: list[str]
    detailed_observations: list[str]
    recommendations: list[str]


def subject_status(report: FruitAnalysis) -> str:
    if report.image_quality == "unusable":
        return "insufficient_image_quality"
    if report.subject_type == "unrelated" or report.fruit_identification == "other fruit":
        return "no_identifiable_oil_palm_fruit"
    if report.subject_type == "flower" and report.fruit_identification == "oil palm":
        return "flower"
    if report.fruit_visibility == "insufficient" or report.subject_type == "unknown" or report.fruit_identification == "unknown":
        return "insufficient_evidence"
    return "assessed"


def withhold_unsupported_findings(report: FruitAnalysis) -> FruitAnalysis:
    status = subject_status(report)
    if status in {"assessed", "flower"}:
        return report
    # Rebuild the schema without retaining positive grades or free-text clinical claims.
    retained = {"image_id", "filename", "fruit_identification", "subject_type", "image_quality",
                "image_quality_issues", "fruit_visibility", "same_subject"}
    values = {name: getattr(report, name) for name in retained}
    for name, field in FruitAnalysis.model_fields.items():
        if name in retained:
            continue
        if not field.is_required():
            values[name] = field.get_default(call_default_factory=True)
        elif isinstance(getattr(report, name), list):
            values[name] = []
        else:
            values[name] = "unknown"
    views = [view.model_copy(update={"observations": [], "cavity_status": "uncertain", "cavity_evidence": []})
             for view in report.evidence_by_image]
    values.update(evidence_by_image=views, recommended_image_views=["A focused whole-bunch view in even light."],
                  suspected_disease=None, suspected_pest_type=None,
                  assessment_uncertainty="insufficient_evidence", requires_expert_review=True,
                  additional_images_required=True, recommendations=["Provide a clear view of an oil palm fruit bunch."],
                  classification_limitations=[status.replace("_", " ")])
    return FruitAnalysis.model_validate(values)


EVIDENCE_FIELDS = (
    "disease_evidence", "pest_damage_evidence", "physical_damage_evidence",
    "severity_evidence", "maturity_evidence", "natural_detachment_evidence",
    "harvest_status_evidence", "harvest_readiness_evidence", "health_evidence", "bbc_evidence",
)
ASSESSMENT_FIELDS = (
    "fruit_identification", "visible_fruit_health", "maturity_stage", "harvest_status",
    "harvest_readiness", "natural_fruit_detachment", "severity",
)

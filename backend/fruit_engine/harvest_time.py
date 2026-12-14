"""Evidence-gated, deterministic harvest timing. This module never calls Gemini."""

from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from schemas import FruitAnalysis
from bbc_service import BBC_HORIZONS, validated_bbc

Stage = Literal["unripe", "underripe", "ripe", "overripe", "unknown"]
Anchor = Literal["flowering", "pollination", "previous_observation"]


class HarvestContext(BaseModel):
    fruit_bunch_id: str | None = None
    tree_id: str | None = None
    section_id: str | None = None
    area_id: str | None = None
    capture_date: date | None = None
    fruit_variety: str | None = None
    flowering_date: date | None = None
    pollination_date: date | None = None
    previous_observation_date: date | None = None
    previous_maturity_stage: Stage | None = None
    same_bunch_history_verified: bool = False
    local_harvest_grading_criteria: str | None = None
    grading_criteria_verified: bool = False
    expert_source: str | None = None
    expert_confirmed: bool = False
    verified_ready_on: date | None = None
    duration_anchor: Anchor | None = None
    duration_min_days: int | None = Field(None, ge=0)
    duration_max_days: int | None = Field(None, ge=0)
    field_reinspection_date: date | None = None


def context_issues(context: HarvestContext, analysis_date: date, *, has_history: bool = False) -> list[str]:
    issues = []
    capture = context.capture_date
    date_limit = capture or analysis_date
    for field in ("capture_date", "flowering_date", "pollination_date", "previous_observation_date", "verified_ready_on"):
        value = getattr(context, field)
        if value and value > date_limit:
            issues.append(f"{field.replace('_', ' ').capitalize()} is after the assessment date.")
    if capture and capture > analysis_date and "Capture date is after the assessment date." not in issues:
        issues.append("Capture date cannot be in the future.")
    if context.previous_observation_date and capture and context.previous_observation_date >= capture:
        issues.append("Previous observation must be earlier than the current capture date.")
    if context.flowering_date and context.pollination_date and context.flowering_date > context.pollination_date:
        issues.append("Flowering cannot be dated after pollination.")
    if context.field_reinspection_date and context.field_reinspection_date < analysis_date:
        issues.append("The planned reinspection date has already passed.")
    if has_history and not (
        context.same_bunch_history_verified and context.fruit_bunch_id and capture
        and context.previous_observation_date
    ):
        issues.append("Historical images require a confirmed matching bunch ID and both observation dates.")
    durations = (context.duration_min_days, context.duration_max_days)
    if context.duration_anchor or any(value is not None for value in durations):
        if not context.duration_anchor or any(value is None for value in durations):
            issues.append("Complete the expert duration anchor and both day bounds.")
        elif durations[0] > durations[1]:
            issues.append("The minimum duration cannot exceed the maximum.")
        elif not getattr(context, context.duration_anchor + "_date"):
            issues.append("Enter the date corresponding to the expert duration anchor.")
    if context.duration_anchor == "previous_observation" and not (
        context.fruit_bunch_id and context.same_bunch_history_verified
        and context.previous_maturity_stage not in (None, "unknown")
    ):
        issues.append("Historical timing needs the same verified bunch and a documented previous stage.")
    if (context.duration_anchor or context.verified_ready_on) and not (
        context.expert_confirmed and context.expert_source and context.expert_source.strip()
    ):
        issues.append("Document the expert or verified rule and confirm it applies to this bunch.")
    return issues


def has_finding(value: str | None) -> bool:
    return bool(value and value.strip().lower().rstrip(".") not in {"none", "none visible", "unknown", "not applicable"})


def attention_categories(report: FruitAnalysis | None, flags: list[str]) -> list[str]:
    if not report:
        return ["Insufficient visual evidence"]
    if report.harvest_status == "already_harvested":
        uncertain_harvest = False
    else:
        uncertain_harvest = report.subject_type != "flower" and report.harvest_status == "unknown"
    reasons = [
        label for condition, label in (
            (has_finding(report.pest_damage) or bool(report.suspected_pest_type), "Pest signs"),
            (has_finding(report.disease_symptoms) or has_finding(report.fungal_symptoms)
             or has_finding(report.fruit_rot_symptoms) or bool(report.suspected_disease), "Disease symptoms"),
            (has_finding(report.physical_damage) or bool(report.visible_abnormalities)
             or bool(report.visible_damage_types) or report.visible_fruit_health in {"abnormal", "unhealthy"}, "Physical or visible abnormalities"),
            (report.ripening_condition in {"early_suspected", "irregular_suspected"}, "Suspected early or irregular ripening"),
            (report.subject_type != "flower" and report.maturity_stage == "unknown", "Uncertain maturity"),
            (uncertain_harvest, "Uncertain harvest attachment"),
            (report.image_quality != "good", "Poor image quality"),
            (report.assessment_uncertainty == "insufficient_evidence" or report.fruit_visibility == "insufficient", "Insufficient visual evidence"),
            (bool(flags or report.conflicting_observations), "Validation or conflicting findings"),
        ) if condition
    ]
    return reasons


class HarvestEstimate(BaseModel):
    status: Literal["estimated", "broad_horizon", "insufficient_evidence", "not_applicable"]
    method: Literal["field_readiness", "field_duration", "historical_progression", "bbc", "unknown"] = "unknown"
    bbc_maturity_category: str = "unknown"
    broad_horizon: str | None = None
    conditional_on_attachment: bool = False
    estimated_days_to_harvest: int | None = Field(None, ge=0)
    estimated_days_min: int | None = Field(None, ge=0)
    estimated_days_max: int | None = Field(None, ge=0)
    suggested_harvest_date: date | None = None
    harvest_window_start: date | None = None
    harvest_window_end: date | None = None
    recommended_reinspection_date: date | None = None
    estimated_maturity_progression: str | None = None
    harvest_estimation_basis: str
    harvest_estimation_uncertainty: Literal["low", "moderate", "high", "unknown", "not_applicable"]
    harvest_estimation_limitations: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_consistency(self):
        numbers = (self.estimated_days_min, self.estimated_days_to_harvest, self.estimated_days_max)
        dates = (self.harvest_window_start, self.suggested_harvest_date, self.harvest_window_end)
        if self.status == "estimated":
            if (any(value is None for value in (*numbers, *dates))
                    or not numbers[0] <= numbers[1] <= numbers[2]
                    or not dates[0] <= dates[1] <= dates[2]):
                raise ValueError("Estimated days and dates must have ordered, complete bounds.")
        elif any(value is not None for value in (*numbers, *dates)):
            raise ValueError("Unsupported and not-applicable estimates must leave days and dates null.")
        return self


def estimate_harvest(
    report: FruitAnalysis | None, context: HarvestContext, analysis_date: date, *, flags: list[str], review: bool,
    references: list[dict] | None = None,
) -> HarvestEstimate:
    next_inspection = context.field_reinspection_date or analysis_date
    if next_inspection < analysis_date:
        next_inspection = analysis_date

    bbc = validated_bbc(report, references or [])
    conditional = bool(report and report.harvest_status == "unknown")
    timing_flags = [flag for flag in flags if not any(note in flag for note in (
        "Unknown harvest status permits", "Harvest status evidence includes",
        "Low uncertainty is unsupported when attachment", "Maturity needs evidence beyond colour",
    ))]
    critical_reasons = {"Pest signs", "Disease symptoms", "Physical or visible abnormalities",
                        "Suspected early or irregular ripening", "Insufficient visual evidence"}
    blocked = bool(report and (timing_flags or report.conflicting_observations
                               or critical_reasons.intersection(attention_categories(report, []))))

    def unknown(*reasons: str) -> HarvestEstimate:
        if bbc != "unknown" and not blocked:
            return HarvestEstimate(
                status="broad_horizon", method="bbc", bbc_maturity_category=bbc, broad_horizon=BBC_HORIZONS[bbc],
                conditional_on_attachment=conditional, recommended_reinspection_date=next_inspection,
                harvest_estimation_basis="Visual comparison with permitted SawitMVC BBC references.",
                harvest_estimation_uncertainty="high",
                harvest_estimation_limitations=["BBC classes describe approximate months. Confirm readiness in the field."],
            )
        return HarvestEstimate(
            status="insufficient_evidence", recommended_reinspection_date=next_inspection,
            harvest_estimation_basis="Field inspection or a documented applicable expert rule is needed.",
            harvest_estimation_uncertainty="unknown", harvest_estimation_limitations=list(reasons),
        )

    if not report:
        return unknown("There is no completed visual assessment.")
    if report.harvest_status == "already_harvested" or report.subject_type == "flower":
        return HarvestEstimate(status="not_applicable", harvest_estimation_basis=(
            "The bunch has already been harvested." if report.harvest_status == "already_harvested"
            else "The subject is a flowering structure."
        ), harvest_estimation_uncertainty="not_applicable")
    if report.fruit_identification != "oil palm" or report.subject_type not in {"fruit_bunch", "single_fruit"}:
        return unknown("A single identifiable oil palm fruit or bunch is required.")
    scoped_review = review and not conditional and not (flags and not timing_flags)
    if (blocked or scoped_review or report.image_quality == "unusable" or report.fruit_visibility == "insufficient"
            or report.same_subject in {"different_subjects", "uncertain"}):
        return unknown("Resolve the visual or review findings before using a harvest estimate.")
    issues = context_issues(context, analysis_date)
    if issues:
        return unknown(*issues)
    capture = context.capture_date
    if capture is None:
        return unknown("Enter the actual image capture date. The analysis date was not used as a substitute.")
    if context.verified_ready_on == capture:
        if conditional or flags or review:
            return unknown("Same-day readiness requires confirmed attachment and resolution of review flags.")
        if capture < analysis_date:
            return unknown("The readiness record is from an earlier day. Obtain a current same-bunch check.")
        if report.harvest_readiness == "not_ready" or report.maturity_stage in {"unripe", "underripe"}:
            return unknown("The verified readiness entry conflicts with the visual maturity assessment.")
        return HarvestEstimate(
            status="estimated", method="field_readiness", bbc_maturity_category=bbc, estimated_days_to_harvest=0, estimated_days_min=0, estimated_days_max=0,
            suggested_harvest_date=capture, harvest_window_start=capture, harvest_window_end=capture,
            estimated_maturity_progression="Readiness documented on the capture date.",
            harvest_estimation_basis=f"Same-day expert readiness record: {context.expert_source}",
            harvest_estimation_uncertainty="low",
            harvest_estimation_limitations=["Preliminary timing record. Harvest approval is separate."],
        )
    if context.verified_ready_on and context.verified_ready_on != capture:
        return unknown("The readiness check does not match the capture date. Obtain a current same-bunch check.")
    if not context.duration_anchor:
        return unknown("Supply an applicable expert-verified duration range or eligible BBC comparison images.")
    anchor = getattr(context, context.duration_anchor + "_date")
    try:
        lower = max(capture + timedelta(days=1), anchor + timedelta(days=context.duration_min_days))
        upper = anchor + timedelta(days=context.duration_max_days)
    except OverflowError:
        return unknown("The supplied duration falls outside the supported calendar.")
    if upper <= capture or upper < analysis_date:
        return unknown("The expert window ends on or before the capture date, or has passed. Reinspect the bunch.")
    midpoint = lower + timedelta(days=(upper - lower).days // 2)
    day_bounds = ((lower - capture).days, (midpoint - capture).days, (upper - capture).days)
    progression = (
        f"Previous recorded stage: {context.previous_maturity_stage}. Current visual stage: {report.maturity_stage}."
        if context.previous_maturity_stage and context.same_bunch_history_verified
        else "Projected from the documented duration range."
    )
    return HarvestEstimate(
        status="estimated", method="historical_progression" if context.duration_anchor == "previous_observation" else "field_duration",
        bbc_maturity_category=bbc, conditional_on_attachment=conditional, estimated_days_min=day_bounds[0], estimated_days_to_harvest=day_bounds[1],
        estimated_days_max=day_bounds[2], harvest_window_start=lower, suggested_harvest_date=midpoint,
        harvest_window_end=upper, recommended_reinspection_date=context.field_reinspection_date or max(analysis_date, lower),
        estimated_maturity_progression=progression, harvest_estimation_uncertainty="high" if conditional or report.maturity_stage == "unknown" else "moderate",
        harvest_estimation_basis=f"Expert duration from {context.duration_anchor.replace('_', ' ')} on {anchor.isoformat()}: {context.expert_source}",
        harvest_estimation_limitations=["Days are measured from the capture date. The suggested date is the midpoint of the window.",
                                        "Confirm readiness in the field. The estimate is preliminary."],
    )

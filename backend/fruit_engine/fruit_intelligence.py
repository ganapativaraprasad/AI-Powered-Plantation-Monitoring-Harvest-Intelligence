"""Application-owned fruit check and review outputs."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from harvest_time import HarvestContext, HarvestEstimate, attention_categories, estimate_harvest
from schemas import FruitAnalysis


class ReviewMetadata(BaseModel):
    supervisor_verification_status: Literal["not_reviewed"] = "not_reviewed"
    supervisor_notes: str | None = None
    verified_by: str | None = None
    verified_at: datetime | None = None
    proposed_harvest_date: date | None = None
    manager_decision: Literal["pending"] = "pending"
    manager_comments: str | None = None
    approved_harvest_date: date | None = None
    recheck_requested: bool = False


class FruitIntelligence(BaseModel):
    fruit_bunch_id: str
    capture_date: date | None
    analysis_date: date
    fruit_condition: Literal["Good", "OK", "Needs Attention", "Unknown"]
    fruit_check: str
    damage_severity: str
    harvest_suitability: str
    harvest_candidate_status: str
    ai_review_status: Literal["Ready", "Check", "Under Review", "Not Ready", "Not Applicable", "Unknown"]
    attention_required: bool
    attention_reasons: list[str]
    attention_category: list[str]
    attention_priority: Literal["high", "medium", "none"]
    requires_expert_review: bool
    requires_recheck: bool
    recheck_reasons: list[str]
    harvest_time: HarvestEstimate
    review_metadata: ReviewMetadata = Field(default_factory=ReviewMetadata)


def derive_intelligence(
    report: FruitAnalysis | None, context: HarvestContext, target_id: str,
    analysis_date: date, flags: list[str], references: list[dict] | None = None,
) -> FruitIntelligence:
    reasons = attention_categories(report, flags)
    symptoms = {"Pest signs", "Disease symptoms"}
    severe = bool(report and report.severity in {"moderate", "severe"})
    physical = "Physical or visible abnormalities" in reasons
    minor = bool(report and physical and report.visible_fruit_health == "abnormal" and report.severity == "mild"
                 and report.severity_evidence and report.physical_damage_evidence
                 and not (flags or report.requires_expert_review or report.conflicting_observations))
    health_issue = severe or bool(symptoms.intersection(reasons)) or (physical and not minor)
    insufficient = bool(not report or report.fruit_identification != "oil palm" or report.subject_type == "flower"
                        or report.image_quality == "unusable" or report.fruit_visibility == "insufficient"
                        or report.same_subject in {"different_subjects", "uncertain"})
    expert = bool(flags or health_issue or "Suspected early or irregular ripening" in reasons
                  or (report and (report.requires_expert_review or report.conflicting_observations)))
    if expert and not reasons:
        reasons.append("Expert inspection requested")
    if insufficient:
        condition = "Unknown"
    elif health_issue:
        condition = "Needs Attention"
    elif minor:
        condition = "OK"
    elif (report.visible_fruit_health == "apparently healthy" and report.fruit_visibility == "adequate"
          and report.image_quality == "good" and report.health_evidence
          and not any("health" in issue.lower() or "evidence points outside" in issue.lower() for issue in flags)):
        condition = "Good"
    else:
        condition = "Unknown"

    status = "Unknown"
    suitability = "Unknown"
    if report:
        if report.harvest_status == "already_harvested" or report.subject_type == "flower":
            status = suitability = "Not Applicable"
        elif expert:
            status, suitability = "Under Review", "Inspect before planning harvest"
        elif insufficient or report.harvest_status == "unknown" or report.maturity_stage == "unknown" or report.harvest_readiness in {"requires_inspection", "unknown", "potentially_ready"}:
            status, suitability = "Check", "Field check needed"
        elif report.harvest_readiness == "not_ready":
            status = suitability = "Not Ready"
        elif report.harvest_readiness == "ready" and report.harvest_status == "attached_to_tree":
            status, suitability = "Ready", "Preliminary harvest candidate"
    review_status = "Under Review" if report and expert else status
    estimate = estimate_harvest(report, context, analysis_date, flags=flags, review=expert, references=references)
    recheck = (
        status in {"Check", "Under Review"} or expert
        or bool(report and report.additional_images_required)
        or bool(report and estimate.status == "insufficient_evidence")
    )
    recheck_reasons = reasons.copy() if recheck else []
    if estimate.status == "insufficient_evidence" and recheck:
        recheck_reasons.extend(estimate.harvest_estimation_limitations)
    return FruitIntelligence(
        fruit_bunch_id=context.fruit_bunch_id or target_id,
        capture_date=context.capture_date,
        analysis_date=analysis_date,
        fruit_condition=condition,
        fruit_check=condition,
        damage_severity=report.severity if report else "unknown",
        harvest_suitability=suitability,
        harvest_candidate_status=status,
        ai_review_status=review_status,
        attention_required=bool(reasons or expert or recheck),
        attention_reasons=reasons or (recheck_reasons if recheck else []),
        attention_category=reasons,
        attention_priority="high" if severe or flags else "medium" if reasons or recheck else "none",
        requires_expert_review=expert,
        requires_recheck=recheck,
        recheck_reasons=list(dict.fromkeys(recheck_reasons)),
        harvest_time=estimate,
    )

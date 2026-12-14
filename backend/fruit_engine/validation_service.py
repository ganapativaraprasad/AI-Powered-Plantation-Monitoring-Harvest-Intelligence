"""Logical validation flags kept alongside the original model response."""

from field_validation import physical_status
from image_service import Media, UploadedImage
from schemas import EVIDENCE_FIELDS, FruitAnalysis

ABSENT_FINDINGS = {"unknown", "none visible"}
APPROVAL = {"ready", "potentially_ready"}
ABNORMAL_FEATURES = {
    "attached_fruitlet_cavity", "gnawing", "crack", "bruise",
    "fungal_like_growth", "deterioration",
}


def validate_analysis(
    report: FruitAnalysis, result_id: str, filename: str,
    images: tuple[UploadedImage, ...], media: list[Media],
) -> list[str]:
    issues = []
    expected = {image.image_id: image.filename for image in images}
    source_parents = {part.source_id: part.image_id for part in media}
    if (report.image_id, report.filename) != (result_id, filename):
        issues.append("The report identity does not match the selected target.")
    if len(report.evidence_by_image) != len(images) or {
        row.image_id: row.filename for row in report.evidence_by_image
    } != expected:
        issues.append("Per-image evidence must cover each selected target exactly once.")

    observations = {}
    for row in report.evidence_by_image:
        view_evidence = {item.evidence_id: item for item in row.observations}
        cavity_features = {
            view_evidence[key].feature for key in row.cavity_evidence if key in view_evidence
        }
        if set(row.cavity_evidence).difference(view_evidence):
            issues.append(f"{row.image_id} cavity evidence must reference observations from that image.")
        needs_socket = row.cavity_status in {"empty_attachment_sites", "both"}
        needs_damage = row.cavity_status in {"damage_within_fruitlets", "both"}
        if needs_socket and "empty_socket" not in cavity_features:
            issues.append(f"{row.image_id} needs cited attachment-site evidence.")
        if needs_damage and "attached_fruitlet_cavity" not in cavity_features:
            issues.append(f"{row.image_id} needs cited damage within a fruitlet.")
        if row.cavity_status == "both":
            regions = {
                (view_evidence[key].source_id, view_evidence[key].region.strip().lower())
                for key in row.cavity_evidence if key in view_evidence
            }
            if len(regions) < 2:
                issues.append(f"{row.image_id} needs distinct regions to support both kinds of openings.")
        if row.cavity_status == "uncertain" and not (
            report.requires_expert_review and report.additional_images_required
        ):
            issues.append(f"{row.image_id} ambiguous cavities require expert review and a closer view.")
        for evidence in row.observations:
            if not evidence.region.strip() or not evidence.observation.strip():
                issues.append("An observation lacks a description or visible region.")
            if source_parents.get(evidence.source_id) != row.image_id:
                issues.append(f"Evidence {evidence.evidence_id} points outside its parent image.")
            if not evidence.evidence_id or evidence.evidence_id in observations:
                issues.append("Evidence IDs must be unique and nonempty.")
            observations[evidence.evidence_id] = evidence.feature
    for field in EVIDENCE_FIELDS:
        if set(getattr(report, field)).difference(observations):
            issues.append(f"{field.replace('_', ' ').capitalize()} includes an unknown evidence ID.")

    blocked = (
        report.fruit_identification != "oil palm"
        or report.image_quality == "unusable"
        or report.fruit_visibility == "insufficient"
        or report.subject_type == "flower"
        or report.same_subject in {"different_subjects", "uncertain"}
        or report.subject_type in {"multiple_bunches", "collage"}
    )
    findings = (report.disease_symptoms, report.pest_damage, report.physical_damage)
    symptoms = {value.strip().lower().rstrip(".") for value in findings}
    reported_abnormal = bool(report.visible_abnormalities or symptoms - ABSENT_FINDINGS)
    abnormal = reported_abnormal or bool(ABNORMAL_FEATURES.intersection(observations.values()))
    if blocked and (
        any(value != "unknown" for value in (
            report.visible_fruit_health, report.harvest_status, report.natural_fruit_detachment, report.severity,
            report.internal_seed_health, report.internal_seed_visibility,
        ))
        or report.maturity_stage not in ({"unknown", "not_applicable"} if report.subject_type == "flower" else {"unknown"})
        or report.harvest_readiness not in ({"unknown", "not_applicable"} if report.subject_type == "flower" else {"unknown"})
        or report.suspected_disease or report.suspected_pest_type or report.visible_abnormalities
        or symptoms != {"unknown"}
        or report.visible_internal_abnormalities
        or any(getattr(report, field) for field in EVIDENCE_FIELDS)
    ):
        issues.append("Unusable, unrelated or ungroupable input must withhold consolidated assessments.")

    if (report.harvest_status == "already_harvested" and report.harvest_readiness != "not_applicable") or (
        report.harvest_readiness == "not_applicable" and report.harvest_status != "already_harvested" and report.subject_type != "flower"
    ):
        issues.append("Already harvested fruit must have not-applicable readiness. Flowering can also be not applicable.")
    if report.harvest_status == "unknown" and report.harvest_readiness not in {"unknown", "requires_inspection"} and not (
        report.subject_type == "flower" and report.harvest_readiness == "not_applicable"
    ):
        issues.append("Unknown harvest status permits only unknown readiness or inspection.")
    if report.harvest_readiness in APPROVAL and report.maturity_stage in {"unripe", "underripe"}:
        issues.append("Immature fruit conflicts with harvest readiness.")
    if report.harvest_status == "attached_to_tree" and not any(
        observations.get(key) == "stalk_connection" for key in report.harvest_status_evidence
    ):
        issues.append("Attached-to-tree status needs a cited visible stalk connection.")
    if report.harvest_readiness in APPROVAL and not report.harvest_readiness_evidence:
        issues.append("Harvest readiness lacks cited evidence.")
    if report.harvest_readiness in APPROVAL and report.severity in {"moderate", "severe"}:
        issues.append("Significant damage requires inspection before harvest approval.")
    status_features = {observations.get(key) for key in report.harvest_status_evidence}
    if (
        (report.harvest_status == "already_harvested" and "stalk_connection" in status_features)
        or (report.harvest_status == "attached_to_tree" and "severed_stalk" in status_features)
    ):
        issues.append("Harvest status conflicts with its cited stalk evidence.")
    if report.harvest_status == "already_harvested" and not status_features & {"severed_stalk", "structure", "detached_bunch"}:
        issues.append("Harvest status lacks cited separation evidence.")
    if report.harvest_status in {"attached_to_tree", "already_harvested"} and status_features and physical_status(report) == "unknown":
        issues.append("Harvest status lacks unambiguous continuity or separation evidence.")
    if report.harvest_status != "unknown" and not report.harvest_status_evidence:
        issues.append("Harvest status lacks cited evidence.")
    if report.maturity_stage == "not_applicable" and report.subject_type != "flower":
        issues.append("Not-applicable fruit maturity requires a flowering subject.")
    if report.maturity_stage not in {"unknown", "not_applicable"} and (
        not report.maturity_evidence
        or not {observations.get(key) for key in report.maturity_evidence}
        & {'structure', 'texture', 'detached_whole_fruitlet'}
    ):
        issues.append("Maturity needs evidence beyond colour and damage.")
    if report.visible_fruit_health == "apparently healthy" and abnormal:
        issues.append("Reported visible abnormalities conflict with apparently healthy fruit.")
    if report.visible_fruit_health in {"abnormal", "unhealthy"} and not abnormal:
        issues.append("Abnormal or unhealthy fruit needs an observable abnormality.")
    if report.severity in {"mild", "moderate", "severe"} and (not abnormal or not report.severity_evidence):
        issues.append("Positive severity needs a cited visible abnormality.")
    if report.severity == "none" and abnormal:
        issues.append("Severity none conflicts with a visible abnormality.")
    for finding, evidence, label in (
        (report.disease_symptoms, report.disease_evidence, "Disease symptoms"),
        (report.pest_damage, report.pest_damage_evidence, "Pest damage"),
        (report.physical_damage, report.physical_damage_evidence, "Physical damage"),
    ):
        if finding.strip().lower().rstrip(".") not in ABSENT_FINDINGS and not evidence:
            issues.append(f"{label} needs cited visible evidence.")
    if any(value.strip().lower().rstrip(".") not in ABSENT_FINDINGS | {""}
           for value in (report.fungal_symptoms, report.fruit_rot_symptoms)) and not (
        report.disease_evidence or report.physical_damage_evidence
    ):
        issues.append("Fungal or rot symptoms need cited visible evidence.")
    if report.physical_damage_evidence and all(
        observations.get(key) in {"severed_stalk", "empty_socket", "detached_whole_fruitlet"}
        for key in report.physical_damage_evidence
    ):
        issues.append("Normal detachment and a severed stalk do not support a damage finding.")
    for cause, evidence, label in (
        (report.suspected_disease, report.disease_evidence, "Disease"),
        (report.suspected_pest_type, report.pest_damage_evidence, "Pest"),
    ):
        if cause and not evidence:
            issues.append(f"{label} suspicion needs cited visual evidence.")

    if report.natural_fruit_detachment == "visible" and (
        not report.natural_detachment_evidence or any(
            observations.get(key) not in {"empty_socket", "detached_whole_fruitlet"}
            for key in report.natural_detachment_evidence
        )
    ):
        issues.append("Natural detachment requires empty sockets or whole detached fruitlets as evidence.")
    if (
        report.natural_fruit_detachment == "visible"
        and any(row.cavity_status == "uncertain" for row in report.evidence_by_image)
        and not any(
            observations.get(key) == "detached_whole_fruitlet" for key in report.natural_detachment_evidence
        )
    ):
        issues.append("Ambiguous openings alone cannot establish natural fruitlet detachment.")
    if any(row.cavity_status == "empty_attachment_sites" for row in report.evidence_by_image) and (
        "detached_whole_fruitlet" not in observations.values()
    ):
        issues.append(
            "Open sites are not corroborated by visible whole detached fruitlets. "
            "Inspect the openings for retained fruitlet walls or exposed tissue before accepting shedding or harvest readiness."
        )
    if any(observations.get(key) == "attached_fruitlet_cavity" for key in report.natural_detachment_evidence):
        issues.append("A cavity within an attached fruitlet is not natural detachment.")
    category = report.research_classification
    if set(report.research_evidence) - observations.keys():
        issues.append("Research evidence refers to unknown target observations.")
    if category != "unknown" and not report.research_evidence:
        issues.append("The research class needs cited target evidence.")
    if category != "unknown" and (report.fruit_identification != "oil palm" or report.image_quality == "unusable"
                                  or report.same_subject in {"different_subjects", "uncertain"}):
        issues.append("Unrelated, unusable or ungroupable input cannot have a definite research class.")
    if category == "Flower" and report.subject_type != "flower":
        issues.append("A Flower research class needs a flowering subject.")
    if category in {"Unripe", "Underripe", "Ripe"} and report.maturity_stage not in {category.lower(), "unknown"}:
        issues.append("The research maturity class conflicts with the separate maturity stage.")
    if category == "Abnormal" and not reported_abnormal:
        issues.append("An Abnormal research class needs a visible abnormal finding.")
    cavity = "attached_fruitlet_cavity" in observations.values()
    if cavity and not blocked and not reported_abnormal:
        issues.append("An attached-fruitlet cavity requires an abnormal finding.")
    if cavity and report.harvest_readiness in APPROVAL:
        issues.append("A visible attached-fruitlet cavity requires inspection before harvest approval.")
    if report.internal_seed_visibility != "exposed" and (
        report.internal_seed_health.lower().rstrip(".") != "unknown" or report.visible_internal_abnormalities
    ):
        issues.append("Unexposed kernel health and abnormalities cannot be assessed.")
    if report.internal_seed_visibility == "exposed" and "exposed_kernel" not in observations.values():
        issues.append("An exposed kernel needs directly cited visual evidence.")
    if report.internal_seed_visibility != "exposed" and any(
        value.strip().lower().rstrip(".") != "unknown"
        for value in (report.kernel_condition, report.internal_tissue_damage)
    ):
        issues.append("Kernel condition and internal tissue damage require direct exposure.")
    if report.development_stage == "flowering" and report.subject_type != "flower":
        issues.append("A flowering stage needs a flowering subject.")
    if report.fruit_visibility in {"adequate", "partial"} and report.visible_fruit_health != "unknown" and not report.health_evidence:
        issues.append("A definite visible health assessment needs cited observations.")
    if report.ripening_condition in {"early_suspected", "irregular_suspected"} and not report.ripening_context_evidence:
        issues.append("Suspected irregular ripening needs supporting field context.")
    if report.assessment_uncertainty == "low" and report.fruit_visibility == "insufficient":
        issues.append("Low uncertainty is unsupported when fruit visibility is insufficient.")
    if report.assessment_uncertainty == "low" and report.fruit_visibility in {"adequate", "partial"} and (
        (report.subject_type != "flower" and report.harvest_status == "unknown")
        or report.conflicting_observations or any(row.cavity_status == "uncertain" for row in report.evidence_by_image)
    ):
        issues.append("Low uncertainty is unsupported when attachment or material observations are unresolved.")
    if report.conflicting_observations and (
        not report.requires_expert_review or not report.recommendations or report.harvest_readiness in APPROVAL
    ):
        issues.append("Conflicting findings require expert inspection before approval.")
    if report.same_subject in {"uncertain", "different_subjects"} and not report.requires_expert_review:
        issues.append("Grouping uncertainty requires review.")
    if (len(images) == 1) != (report.same_subject == "not_applicable"):
        issues.append("Same-subject classification must reflect the number of selected target images.")
    if report.additional_images_required and not report.recommended_image_views:
        issues.append("Additional-image requests need recommended views.")
    if not report.recommendations:
        issues.append("Provide a recommendation suited to the findings.")
    return list(dict.fromkeys(issues))

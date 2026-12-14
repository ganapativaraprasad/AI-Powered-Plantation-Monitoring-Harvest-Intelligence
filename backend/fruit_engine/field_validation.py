"""Field-specific interpretation of visual evidence and review messages."""

import re

from harvest_time import has_finding

NEGATED = re.compile(r"\b(?:obscured|hidden|not visible|not shown|not clear|cannot|uncertain|out of frame|cut off by the frame|no clear|no visible|appears to|seems to)\b", re.I)
CUT = re.compile(r"\b(?:clean(?:ly)?[ -]cut|severed|cut face|cut surface|cut end|cut stalk|cross.section)\b", re.I)


def physical_status(report) -> str:
    if (not report or report.fruit_identification != "oil palm" or report.image_quality == "unusable"
            or report.fruit_visibility == "insufficient" or report.subject_type in {"multiple_bunches", "collage", "unrelated", "flower"}
            or report.same_subject in {"different_subjects", "uncertain"}):
        return "unknown"
    cited = set(report.harvest_status_evidence)
    observations = [obs for view in report.evidence_by_image for obs in view.observations
                    if obs.evidence_id in cited and (obs.source_id == view.image_id or obs.source_id.startswith(view.image_id + '-'))
                    and not NEGATED.search(obs.observation)]
    attached = any(obs.feature == "stalk_connection" and not CUT.search(obs.observation) for obs in observations)
    severed = any(obs.feature == "detached_bunch" or (
        obs.feature in {"severed_stalk", "stalk_connection"} and CUT.search(obs.observation)
    ) for obs in observations)
    if attached == severed:
        return "unknown"
    return "attached_to_tree" if attached else "already_harvested"


def domain_flags(flags):
    domains = {"subject": [], "harvest_status": [], "harvest_readiness": [], "maturity": [],
               "health": [], "postharvest_quality": [], "internal_seed": [], "evidence": []}
    for flag in dict.fromkeys(flags):
        msg = flag.lower()
        if "timing" in msg or "ready requires" in msg or "readiness" in msg or "harvest approval" in msg:
            key = "harvest_readiness"
        elif any(word in msg for word in ("stalk", "harvest status", "attachment or material")):
            key = "harvest_status"
        elif any(word in msg for word in ("maturity", "ripening", "bbc")):
            key = "maturity"
        elif any(word in msg for word in ("kernel", "internal", "seed")):
            key = "internal_seed"
        elif any(word in msg for word in ("cavity", "cavities", "detachment", "socket", "health", "damage", "severity", "fungal", "rot")):
            key = "health"
        elif any(word in msg for word in ("subject", "ungroupable", "region")):
            key = "subject"
        else:
            key = "evidence"
        domains[key].append(flag)
    return domains


def fungal_maturity_obscured(report, flags) -> bool:
    return (
        (has_finding(report.fungal_symptoms) or has_finding(report.fruit_rot_symptoms)
         or any(obs.feature in {"fungal_like_growth", "deterioration"}
                for view in report.evidence_by_image for obs in view.observations))
        and (report.severity in {"moderate", "severe"} or bool(domain_flags(flags)["maturity"]))
    )


def visible_cavity_summary(*reports) -> str | None:
    views = [view for report in reports if report for view in report.evidence_by_image]
    if any(obs.feature in {'attached_fruitlet_cavity', 'gnawing'} and not NEGATED.search(obs.observation)
           for view in views for obs in view.observations):
        return 'Visible or suspected fruitlet tissue loss. Inspect retained walls and edges; cause unconfirmed.'
    if any(view.cavity_status in {'empty_attachment_sites', 'uncertain', 'both', 'damage_within_fruitlets'} for view in views):
        return 'Openings need inspection to distinguish damaged fruitlets from empty attachment sites.'
    return None


def checked_detachment(report) -> str:
    if not report or report.subject_type in {"multiple_bunches", "collage"}:
        return "unknown"
    if report.natural_fruit_detachment != "visible":
        return report.natural_fruit_detachment
    cited = set(report.natural_detachment_evidence)
    if any(obs.feature == "detached_whole_fruitlet" and obs.evidence_id in cited
           for view in report.evidence_by_image for obs in view.observations):
        return "visible"
    return "unknown"

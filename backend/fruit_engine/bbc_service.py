"""Gate BBC horizons on permitted reference provenance and current-image evidence."""

BBC_HORIZONS = {"B1": "Within about one month", "B2": "About two months",
                "B3": "About three months", "B4": "About four months"}
SAWIT_SOURCES = {"10.5281/zenodo.20336323", "https://doi.org/10.5281/zenodo.20336323",
                 "https://zenodo.org/records/20336323"}


def bbc_reference(entry: dict) -> bool:
    return (
        entry.get("taxonomy") == "bbc" and entry.get("label") in BBC_HORIZONS
        and entry.get("source_document") in SAWIT_SOURCES and entry.get("verified") is True
        and entry.get("split") == "train" and entry.get("use_permitted") is True
    )


def validated_bbc(report, references: list[dict]) -> str:
    if (not report or report.bbc_maturity_category not in BBC_HORIZONS
            or report.fruit_identification != "oil palm" or report.subject_type != "fruit_bunch"
            or report.harvest_status == "already_harvested" or report.fruit_visibility != "adequate"
            or report.image_quality != "good" or report.same_subject in {"uncertain", "different_subjects"}):
        return "unknown"
    trusted = {row["source_id"] for row in references if bbc_reference(row.get("provenance") or {})
               and row["label"] == report.bbc_maturity_category}
    evidence = {item.evidence_id: item.feature for view in report.evidence_by_image for item in view.observations}
    cited = set(report.bbc_evidence)
    if (
        report.bbc_reference_ids and set(report.bbc_reference_ids) <= trusted
        and set(report.bbc_reference_ids) <= set(report.reference_images_used)
        and cited <= evidence.keys()
        and {evidence[key] for key in cited} & {"structure", "texture", "detached_whole_fruitlet"}
    ):
        return report.bbc_maturity_category
    return "unknown"

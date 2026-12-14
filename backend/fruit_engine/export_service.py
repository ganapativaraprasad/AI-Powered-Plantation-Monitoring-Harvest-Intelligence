"""Portable analysis, evaluation and benchmark exports."""

import csv
import json
from io import StringIO

from analysis_pipeline import Result
from schemas import FruitAnalysis


def result_row(result: Result) -> dict:
    report = result.assessment
    fields = (
        "research_classification", "fruit_identification", "visible_fruit_health", "maturity_stage", "harvest_status",
        "harvest_readiness", "disease_symptoms", "pest_damage", "physical_damage",
        "severity", "natural_fruit_detachment",
    )
    values = {name: getattr(report, name, "") for name in fields}
    intel = result.fruit_intelligence
    timing = intel.harvest_time
    return {
        "image_id": result.image_id, "filename": result.filename, **values,
        "fruit_bunch_id": intel.fruit_bunch_id, "fruit_condition": intel.fruit_condition,
        "capture_date": intel.capture_date.isoformat() if intel.capture_date else None,
        "analysis_date": intel.analysis_date.isoformat(),
        "estimated_days_to_harvest": timing.estimated_days_to_harvest,
        "suggested_harvest_date": timing.suggested_harvest_date.isoformat() if timing.suggested_harvest_date else None,
        "harvest_window_start": timing.harvest_window_start.isoformat() if timing.harvest_window_start else None,
        "harvest_window_end": timing.harvest_window_end.isoformat() if timing.harvest_window_end else None,
        "attention_required": intel.attention_required, "ai_review_status": intel.ai_review_status,
        "harvest_disposition": result.harvest_disposition, "validated_maturity": result.maturity_summary,
        "validated_harvest_status": result.validated_harvest_status,
        'validated_detachment': result.validated_detachment, 'postharvest_quality': result.postharvest_quality,
        'parent_image_id': (result.source_region or {}).get('parent_image_id'),
        "status": "Failed" if result.error else "Review" if result.requires_review else "Complete",
        "customization_method": result.options.customization,
        "base_model_version": result.base_model_version,
        "tuned_model_endpoint": result.options.tuned_endpoint,
        "knowledge_base_version": result.knowledge_base_version,
        "requested_model": result.options.tuned_endpoint or result.options.model, "serving_model": result.serving_model or "Unavailable",
        "profile": result.options.profile, "prompt_version": result.prompt_version,
        "analysis_mode": result.analysis_mode,
        "timestamp": result.timestamp, "expert_review": result.requires_review, "seconds": round(result.seconds, 2),
    }


def csv_export(results: list[Result]) -> str:
    if not results:
        return ""
    def with_children(items):
        for item in items:
            yield item
            yield from with_children(item.individual_bunches)

    with StringIO(newline="") as output:
        rows = [
            {
                **result_row(result), "error": result.error or "",
                "validation_flags": json.dumps(result.flags, ensure_ascii=False),
                "evidence": json.dumps(
                    [item.model_dump() for item in result.assessment.evidence_by_image]
                    if result.assessment else [], ensure_ascii=False,
                ),
                "research_evidence": json.dumps(result.assessment.research_evidence if result.assessment else []),
                "reference_images_used": json.dumps(result.assessment.reference_images_used if result.assessment else []),
                "research_supported_observations": json.dumps(result.assessment.research_supported_observations if result.assessment else [], ensure_ascii=False),
                "classification_limitations": json.dumps(result.assessment.classification_limitations if result.assessment else [], ensure_ascii=False),
                "source_images": json.dumps(result.image_ids),
                "crops": json.dumps(result.crops),
                **intelligence_columns(result),
            }
            for result in with_children(results)
        ]
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            # Prevent formula interpretation when a CSV is opened in a spreadsheet.
            writer.writerow({
                key: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value
                for key, value in row.items()
            })
        return output.getvalue()


def json_export(value) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False)

def intelligence_columns(result: Result) -> dict:
    assessment = result.assessment.model_dump(mode="json") if result.assessment else {}
    record = result.as_record()
    intelligence = record["fruit_intelligence"]
    timing = intelligence.pop("harvest_time")
    values = {**{name: assessment.get(name) for name in FruitAnalysis.model_fields},
              **record["harvest_context"], **intelligence, **timing,
              "pest_evidence": record["evidence_links"].get("pest_evidence", []),
              "harvest_evidence": record["evidence_links"].get("harvest_evidence", []),
              "prompt_module_versions": record["prompt_module_versions"],
              "reference_images_supplied": record["reference_images_supplied"],
              "historical_images": record["historical_images"],
              "evidence_sources": record["evidence_sources"],
              "request_metrics": [{key: value for key, value in row.items() if key != "raw_json"}
                                  for row in record["requests"]]}
    values["harvest_estimation_status"] = values.pop("status")
    # Keep old columns, including the run status and direct Gemini outputs.
    old_keys = set(result_row(result)) | {"error", "validation_flags", "evidence", "source_images", "crops"}
    return {key: json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value
            for key, value in values.items() if key not in old_keys}

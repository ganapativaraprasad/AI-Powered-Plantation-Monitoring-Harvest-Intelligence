"""Metrics for model predictions with independently verified labels."""

from collections import Counter
from datetime import date
from math import sqrt

from analysis_pipeline import Result
from research_service import CLASSES

LABELS = {
    "research_classification": CLASSES,
    "bbc_maturity_category": ("B1", "B2", "B3", "B4"),
    "outdoor_classification": ("Damaged", "Empty", "Overripe", "Ripe", "Unripe"),
    "ordinal_classification": ("Immature", "Partially Ripe", "Fully Ripe", "Overripe", "Decayed"),
    "fruit_identification": ("oil palm", "other fruit"),
    "visible_fruit_health": ("apparently healthy", "abnormal", "unhealthy"),
    "maturity_stage": ("unripe", "underripe", "ripe", "overripe"),
    "pest_damage": ("present", "absent"),
    "disease_symptoms": ("present", "absent"),
    "harvest_status": ("attached_to_tree", "already_harvested"),
    "harvest_readiness": ("ready", "potentially_ready", "not_ready", "requires_inspection", "not_applicable"),
}


def prediction(result: Result, field: str) -> str:
    if result.error or not result.assessment:
        return "unknown"
    if field == "bbc_maturity_category":
        return result.fruit_intelligence.harvest_time.bbc_maturity_category
    value = getattr(result.assessment, field)
    if field in {"pest_damage", "disease_symptoms"}:
        finding = value.strip().lower().rstrip(".")
        if finding in {"none", "none visible"}:
            return "absent"
        return "unknown" if finding in {"", "unknown", "not applicable"} else "present"
    return value if value in LABELS[field] else "unknown"


def ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def evaluate(results: list[Result], labels: dict[str, dict[str, str]], field: str) -> dict:
    classes = LABELS[field]
    measured = [result for result in results if labels.get(result.image_id, {}).get(field) in classes]
    rows = [
        {"image_id": result.image_id, "expected": labels[result.image_id][field],
         "predicted": prediction(result, field), "requires_expert_review": result.requires_review,
         "failed": bool(result.error)}
        for result in measured
    ]
    counts = Counter((row["expected"], row["predicted"]) for row in rows)
    labelled = len(rows)
    classified = sum(row["predicted"] != "unknown" for row in rows)
    correct = sum(counts[name, name] for name in classes)
    per_class = []
    for name in classes:
        support = sum(counts[name, predicted] for predicted in (*classes, "unknown"))
        predicted_positive = sum(counts[expected, name] for expected in classes)
        tp = counts[name, name]
        fp, fn = predicted_positive - tp, support - tp
        tn = labelled - tp - fp - fn
        unknown = counts[name, "unknown"]
        if not (support or predicted_positive):
            continue
        recall = ratio(tp, support)
        per_class.append({
            "label": name, "support": support, "precision": ratio(tp, predicted_positive), "recall": recall,
            "f1": ratio(2 * tp, 2 * tp + fp + fn), "true_positives": tp, "true_negatives": tn,
            "false_positives": fp, "false_negatives": fn, "unknown": unknown,
            "recall_including_unknown": recall,
            "false_negative_rate": ratio(fn, support), "false_positive_rate": ratio(fp, fp + tn),
        })

    macro = {}
    for metric in ("precision", "recall", "f1"):
        values = [row[metric] for row in per_class if row[metric] is not None]
        macro[f"macro_{metric}"] = ratio(sum(values), len(values))
    abnormal_class = {"research_classification": "Abnormal", "visible_fruit_health": "abnormal"}.get(field)
    abnormal_flags = None
    if field == "research_classification":
        abnormal_flags = sum(
            result.assessment is not None and labels[result.image_id][field] == "Abnormal"
            and (result.assessment.visible_fruit_health == "apparently healthy"
                 or result.assessment.research_classification == "Ripe")
            for result in measured
        )
    token_counts = [
        sum(log.total_tokens or 0 for log in result.requests)
        for result in measured if any(log.total_tokens is not None for log in result.requests)
    ]
    return {
        "field": field, "verified_count": labelled, "classified": classified,
        "attempted_targets": len(results), "completed_targets": sum(bool(r.assessment and not r.error) for r in results),
        "accuracy_on_classified": ratio(correct, classified),
        "accuracy_across_verified": ratio(correct, labelled),
        "failed_requests_by_target": sum(bool(r.error) for r in measured),
        "failed_targets": sum(bool(r.error) for r in results),
        "api_failure_rate": ratio(sum(r.error_kind in {"auth", "quota", "model", "transient", "request"} for r in results), len(results)),
        **macro,
        "abnormal_recall": next((row["recall"] for row in per_class if row["label"] == abnormal_class), None),
        "abnormal_reported_as_healthy_or_ripe": abnormal_flags,
        "coverage": ratio(classified, labelled), "unknown_rate": ratio(labelled - classified, labelled),
        "expert_review_rate": ratio(sum(row["requires_expert_review"] for row in rows), labelled),
        "average_seconds": ratio(sum(r.seconds for r in measured), labelled),
        "average_tokens": ratio(sum(token_counts), len(token_counts)),
        "confusion_matrix": [
            {"expected": expected, "predicted": predicted, "count": count}
            for (expected, predicted), count in sorted(counts.items())
        ],
        "per_class": per_class, "comparisons": rows,
    }


def evaluate_harvest_time(results: list[Result], actual_dates: dict[str, date]) -> dict:
    eligible = 0
    pairs = []
    for result in results:
        intel = result.fruit_intelligence
        observed_date = actual_dates.get(result.image_id)
        if not intel.capture_date or not observed_date or observed_date < intel.capture_date:
            continue
        eligible += 1
        forecast = intel.harvest_time
        if forecast.status != "estimated" or forecast.conditional_on_attachment:
            continue
        actual_days = (observed_date - intel.capture_date).days
        pairs.append({"image_id": result.image_id, "capture_date": intel.capture_date.isoformat(),
                      "observed_date": observed_date.isoformat(), "actual_harvest_date": observed_date.isoformat(),
                      "actual_days": actual_days, "estimated_days": forecast.estimated_days_to_harvest,
                      "error_days": forecast.estimated_days_to_harvest - actual_days,
                      "inside_window": forecast.harvest_window_start <= observed_date <= forecast.harvest_window_end,
                      "window_width_days": (forecast.harvest_window_end - forecast.harvest_window_start).days})
    count = len(pairs)
    return {"count": count, "labelled_dates": eligible, "forecast_coverage": ratio(count, eligible),
            "mae_days": ratio(sum(abs(row["error_days"]) for row in pairs), count),
            "rmse_days": sqrt(sum(row["error_days"] ** 2 for row in pairs) / count) if count else None,
            "window_coverage": ratio(sum(row["inside_window"] for row in pairs), count),
            "mean_window_width_days": ratio(sum(row["window_width_days"] for row in pairs), count),
            "paired_results": pairs}

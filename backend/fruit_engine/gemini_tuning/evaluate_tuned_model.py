"""Compare enabled Gemini customization methods against held-out expert labels."""

import argparse
import json
from dataclasses import replace
from pathlib import Path
from threading import Event

from analysis_pipeline import Reference, Target, Task, analyze
from config import AnalysisOptions, Settings
from evaluation_service import evaluate
from image_service import validate_upload
from research_service import CLASSES, FEW_SHOT, GROUNDED, STANDARD, TUNED, tuned_receipt, verified_reference_files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--model", default="gemini-3.8-flash")
    parser.add_argument("--per-class", type=int, default=1)
    parser.add_argument("--few-shot", action="store_true")
    parser.add_argument("--tuned", action="store_true")
    parser.add_argument("--run-live", action="store_true", help="Send Gemini API requests")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if not 1 <= args.per_class <= 50:
        parser.error("Select between 1 and 50 held-out crops per class.")
    if args.out.exists():
        parser.error("Select a new output filename.")
    settings = Settings.load()
    receipt = tuned_receipt(settings.tuned_receipt) if args.tuned else None
    if args.tuned and (not receipt or receipt["base_model"] != args.model):
        parser.error("A successful tuning receipt matching the selected base model is required.")
    dataset = args.dataset.resolve()
    manifest = json.loads((dataset / "manifest.json").read_text(encoding="utf-8"))
    chosen = []
    for label in CLASSES:
        chosen.extend(
            [row for row in manifest if row["label"] == label and row["split"] == "test"
             and row["verified"] is True][:args.per_class]
        )
    if not chosen:
        parser.error("The manifest has no expert-labelled test examples.")
    refs = ()
    if args.few_shot:
        candidates = list(verified_reference_files(dataset))
        refs_list = []
        recent = {row.get("source_sha256") for row in chosen}
        groups = {row["group_id"] for row in chosen if row.get("group_id")}
        # Keep the list fixed across all targets. It is never chosen using held-out labels.
        for label in ("Abnormal", "Flower", "Underripe", "Ripe"):
            item = next(((row, path) for row, path in candidates if row["label"] == label
                         and row.get("source_sha256") not in recent and row.get("group_id") not in groups), None)
            if item:
                row, path = item
                refs_list.append(Reference(validate_upload(path.read_bytes(), path.name, settings), label,
                                           "Verified training annotation", row))
        refs = tuple(refs_list)
        if not refs:
            parser.error("No verified, disjoint training references found.")
    methods = [STANDARD, GROUNDED] + ([FEW_SHOT] if refs else []) + ([TUNED] if receipt else [])
    print(f"{len(chosen)} held-out crops × {len(methods)} methods = {len(chosen) * len(methods)} primary requests.")
    if not args.run_live:
        return

    options = AnalysisOptions(args.model, "Accuracy-focused", "high", "high")
    labels = {}
    results = {method: [] for method in methods}
    for row in chosen:
        path = (dataset / row["file"]).resolve()
        if not path.is_relative_to(dataset):
            parser.error("A manifest image path escapes the dataset directory.")
        image = validate_upload(path.read_bytes(), path.name, settings)
        labels[image.image_id] = {"research_classification": row["label"]}
        for method in methods:
            endpoint = receipt["endpoint"] if method == TUNED else None
            task = Task(Target((image,)), replace(options, customization=method, tuned_endpoint=endpoint),
                        refs if method == FEW_SHOT else ())
            results[method].append(analyze(task, settings, Event()))
    data = {
        "source": "https://doi.org/10.57760/SCIENCEDB.12647", "labels": labels,
        "methods": {method: {
            "evaluation": evaluate(items, labels, "research_classification"),
            "reports": [item.as_record() for item in items],
        } for method, items in results.items()},
    }
    with args.out.open("x", encoding="utf-8") as output:
        json.dump(data, output, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    main()

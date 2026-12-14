"""Prepare a local licensed, training-only reference library without running Gemini."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

from config import Settings
from labelled_dataset import FORMATS_UI, prepare_units, read_dataset

TAXONOMIES = {"bbc": "bbc_maturity_category", "research": "research_classification",
              "outdoor": "outdoor_classification", "ordinal": "ordinal_classification"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("location", type=Path)
    parser.add_argument("--format", choices=FORMATS_UI, required=True)
    parser.add_argument("--taxonomy", choices=TAXONOMIES, required=True)
    parser.add_argument("--class-order", help="Original comma-separated YOLO class names.", default="")
    parser.add_argument("--source", required=True)
    parser.add_argument("--license", required=True)
    parser.add_argument("--attribution", required=True)
    parser.add_argument("--confirmed-permission-and-labels", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=12)
    args = parser.parse_args()
    if not args.confirmed_permission_and_labels or args.out.exists() or not 1 <= args.limit <= 50:
        parser.error("Confirm permission and label provenance, choose a new output directory, and limit to 1–50 crops.")
    if args.taxonomy == "bbc":
        from bbc_service import SAWIT_SOURCES
        if args.source not in SAWIT_SOURCES:
            parser.error("Use the verified SawitMVC record URL or DOI for this BBC library.")
    try:
        names = tuple(n.strip() for n in args.class_order.split(",") if n.strip())
        units = read_dataset(args.location, args.format, TAXONOMIES[args.taxonomy], names)
        selected, skipped = prepare_units(units, "train", args.limit, Settings.load())
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))
    if not selected:
        parser.error("No safe, verified training examples were found.")
    (args.out / "images").mkdir(parents=True)
    rows = []
    for image, unit in selected:
        output = f"images/{image.filename}"
        (args.out / output).write_bytes(image.original)
        rows.append({
            "file": output, "label": unit.label, "original_label": unit.label,
            "taxonomy": args.taxonomy, "split": "train", "verified": True, "use_permitted": True,
            "source_document": args.source, "license": args.license, "attribution": args.attribution,
            "source_image_id": str(unit.path.relative_to(args.location.resolve() if args.location.is_dir()
                                                         else args.location.resolve().parent)),
            "source_sha256": unit.parent_digest or sha256(unit.path.read_bytes()).hexdigest(),
            "group_id": unit.group, "source_box": unit.box, "bbox_normalized": unit.normalized,
        })
    (args.out / "reference_manifest.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print(f"Saved {len(rows)} training references. Exclusions: {skipped}.")


if __name__ == "__main__":
    main()

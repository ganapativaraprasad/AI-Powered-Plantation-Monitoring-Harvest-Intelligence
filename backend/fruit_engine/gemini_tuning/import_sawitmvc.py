"""Import fruit crops from the official flat SawitMVC layout. No model is run."""

import argparse
import csv
import json
from collections import Counter
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from PIL import Image

LABELS = ("B1", "B2", "B3", "B4")
SPLITS = {"train": "train", "val": "validation", "test": "test"}


def annotated_crop(root: Path, ground_truth: dict, bunch: dict):
    label = bunch["class"]
    for appearance in bunch["appearances"]:
        view = ground_truth["images"][appearance["side"]]
        filename = view["filename"]
        if filename != Path(filename).name or Path(filename).suffix.lower() != ".jpg":
            raise ValueError("Invalid image filename in SawitMVC annotations.")
        index = int(appearance["box_index"])
        lines = (root / "labels" / Path(filename).with_suffix(".txt")).read_text(encoding="utf-8-sig").splitlines()
        if not 0 <= index < len(lines):
            raise ValueError("Bounding box index is outside its source annotation.")
        class_id, cx, cy, width, height = lines[index].split()
        if not 0 <= int(class_id) < len(LABELS) or LABELS[int(class_id)] != label:
            raise ValueError("SawitMVC text and JSON labels disagree.")
        cx, cy, width, height = map(float, (cx, cy, width, height))
        if not (0 <= cx <= 1 and 0 <= cy <= 1 and 0 < width <= 1 and 0 < height <= 1):
            raise ValueError("Invalid normalized bunch annotation.")
        data = (root / "images" / filename).read_bytes()
        with Image.open(BytesIO(data)) as photo:
            w, h = photo.size
            box = (max(0, round((cx-width/2)*w)), max(0, round((cy-height/2)*h)),
                   min(w, round((cx+width/2)*w)), min(h, round((cy+height/2)*h)))
            if min(box[2]-box[0], box[3]-box[1]) >= 48:
                return photo.convert("RGB").crop(box), filename, sha256(data).hexdigest(), box, index
    return None


def import_sawit(root: Path, output: Path, per_class: int) -> list[dict]:
    with (root / "split_manifest.csv").open(newline="", encoding="utf-8-sig") as file:
        rows = list(csv.DictReader(file))
    tree_ids = [row["tree_id"] for row in rows]
    if len(set(tree_ids)) != len(tree_ids) or any(not item or Path(item).name != item for item in tree_ids):
        raise ValueError("SawitMVC group IDs must be unique, plain names.")
    if output.exists():
        raise ValueError("Use a new output directory.")
    output.mkdir(parents=True)
    (output / "crops").mkdir()
    records = []
    counts = Counter()
    for row in rows:
        tree, source_split = row["tree_id"], row["new_split"]
        split = SPLITS[source_split]
        with (root / "json" / f"{tree}.json").open(encoding="utf-8-sig") as file:
            gt = json.load(file)
        if gt["split"] != source_split or gt["tree_id"] != tree:
            raise ValueError("SawitMVC split manifest and group annotation disagree.")
        for bunch in gt["bunches"]:
            label = bunch["class"]
            if label not in LABELS or counts[split, label] >= per_class:
                continue
            cropped = annotated_crop(root, gt, bunch)
            if not cropped:
                continue
            photo, source, digest, box, index = cropped
            neutral = sha256(f"{tree}:{bunch['bunch_id']}".encode()).hexdigest()[:18]
            relative = f"crops/{neutral}.jpg"
            photo.save(output / relative, quality=96)
            records.append(dict(file=relative, label=label, original_label=label, taxonomy="bbc", split=split,
                published_split=source_split, source_document="https://zenodo.org/records/20336323",
                source_image_id=source, source_sha256=digest, group_id=tree, bunch_id=bunch["bunch_id"],
                source_box=box, annotation_index=index, verified=True, use_permitted=False,
                license="CC BY-NC 4.0", attribution="Indriani et al., ULM DS Lab, SawitMVC"))
            counts[split, label] += 1
            break
    for filename, subset in (("catalog.json", records),
                             ("reference_manifest.json", [row for row in records if row["split"] == "train"])):
        (output / filename).write_text(json.dumps(subset, indent=2), encoding="utf-8")
    with (output / "evaluation.csv").open("w", newline="", encoding="utf-8") as file:
        names = ("file", "split", "label", "verified", "group_id", "source_sha256", "source_image_id", "license")
        writer = csv.DictWriter(file, names, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--per-class", type=int, default=2)
    args = parser.parse_args()
    if not 1 <= args.per_class <= 100:
        parser.error("Per-class cap must be between 1 and 100.")
    try:
        records = import_sawit(args.root, args.out, args.per_class)
    except (OSError, ValueError, KeyError, IndexError) as error:
        parser.error(str(error))
    print(f"Prepared {len(records)} attributed crops. Gemini use remains disabled.")


if __name__ == "__main__":
    main()

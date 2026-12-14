"""Read an existing YOLO-format dataset and prepare a local Gemini pilot."""

import argparse
import ast
import json
import math
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

from gemini_tuning.dataset import audit, fingerprint, load_groups, normalize, write_pilot
from research_service import CLASSES

FOLDERS = {"train": "train", "validation": "valid", "test": "test"}
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


def category_names(root: Path) -> list[str]:
    lines = (root / "data.yaml").read_text(encoding="utf-8-sig").splitlines()
    entries = dict(line.partition(":")[::2] for line in lines if line and not line[0].isspace() and ":" in line)
    literal = ast.literal_eval(entries["names"].strip())
    if isinstance(literal, dict) and set(literal) == set(range(len(literal))):
        literal = [literal[i] for i in range(len(literal))]
    if not isinstance(literal, list) or not all(isinstance(name, str) for name in literal):
        raise ValueError("data.yaml must declare an inline list or indexed dictionary of class names.")
    names = [normalize(name) for name in literal]
    if set(names) != set(CLASSES) or len(names) != len(CLASSES) or int(entries["nc"]) != len(names):
        raise ValueError("data.yaml must declare the five distinct research classes.")
    return names


def label_box(line: str, size: tuple[int, int], category_count: int) -> tuple[int, list[float]]:
    category, sx, sy, sw, sh = line.split()
    x, y, w, h = map(float, (sx, sy, sw, sh))
    i = int(category)
    if i not in range(category_count) or not all(math.isfinite(v) and 0 <= v <= 1 for v in (x, y, w, h)) or w == 0 or h == 0:
        raise ValueError("Invalid class or normalized box.")
    width, height = size
    left, top = x - w / 2, y - h / 2
    right, bottom = x + w / 2, y + h / 2
    if min(left, top) < -0.001 or max(right, bottom) > 1.001:
        raise ValueError("Bounding box extends outside the image.")
    left, top = max(0, left), max(0, top)
    return i, [left * width, top * height, (min(1, right) - left) * width, (min(1, bottom) - top) * height]


def read_pair(pair, identify: bool):
    image, label = pair
    if not label:
        return "missing_label_file", None
    if image.is_symlink() or label.is_symlink():
        return "linked_image_or_label", None
    try:
        data = image.read_bytes()
        with Image.open(BytesIO(data)) as source:
            size = source.size
            source.verify()
        if identify:
            with Image.open(BytesIO(data)) as source:
                mark = (sha256(data).hexdigest(), fingerprint(ImageOps.exif_transpose(source)))
        else:
            mark = None
        return None, (size, label.read_text(encoding="utf-8-sig").splitlines(), mark)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return "unreadable_image_or_label", None


def scan(root: Path, inspected: dict | None = None, progress=None):
    names = category_names(root)
    collections, roots, overview = {}, {}, {}
    gallery = []
    for split, folder in FOLDERS.items():
        base = root / folder
        roots[split] = base / "images"
        images = sorted(path for path in roots[split].iterdir() if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES)
        labels = {path.stem: path for path in (base / "labels").glob("*.txt") if path.is_file()}
        items, annotations = [], []
        problems, boxes, labeled_images = Counter(), Counter(), Counter()
        problems["orphan_label_file"] = len(labels.keys() - {path.stem for path in images})
        pairs = ((image, labels.get(image.stem)) for image in images)
        with ThreadPoolExecutor(max_workers=16) as pool:
            reads = list(pool.map(lambda pair: read_pair(pair, inspected is not None), pairs))
        for index, (image, (problem, raw)) in enumerate(zip(images, reads), 1):
            if problem:
                problems[problem] += 1
                continue
            size, lines, mark = raw
            if inspected is not None:
                inspected[split, image.name] = mark
            items.append({"id": index, "file_name": image.name, "width": size[0], "height": size[1]})
            image_boxes = []
            for line in lines:
                if not line.strip():
                    continue
                try:
                    category, box = label_box(line, size, len(names))
                except (ValueError, OverflowError):
                    problems["invalid_label_row"] += 1
                    continue
                boxes[names[category]] += 1
                annotations.append({
                    "id": len(annotations) + 1, "image_id": index, "category_id": category, "bbox": box,
                })
                image_boxes.append([category, *[round(value, 2) for value in box]])
            if not image_boxes:
                problems["images_without_boxes"] += 1
                continue
            labeled_images.update({names[box[0]] for box in image_boxes})
            gallery.append({"split": split, "filename": image.name, "size": size, "boxes": image_boxes})
        collections[split] = {
            "images": items, "annotations": annotations,
            "categories": [{"id": i, "name": name} for i, name in enumerate(names)],
        }
        overview[split] = {"image_files": len(images), "label_files": len(labels), "box_counts": dict(boxes),
                           "images_by_class": dict(labeled_images), "problems": {k: v for k, v in problems.items() if v}}
        if progress:
            progress(f"Read {len(images):,} {split} images and {len(annotations):,} boxes.")
    return collections, roots, {"classes": names, "overview": overview, "gallery": gallery, "source_directory": str(root)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--groups", type=Path)
    parser.add_argument("--gcs-prefix", help="Create Gemini JSONL only when a real destination is supplied")
    args = parser.parse_args()
    inspected = {}
    dataset, roots, catalog = scan(args.root.resolve(), inspected, lambda message: print(message, flush=True))
    print("Checking cross-split overlaps and preparing pilot crops.", flush=True)
    items, report = audit(dataset, roots, load_groups(args.groups), inspected=inspected)
    report["local_export"] = {"format": "YOLO bounding-box labels", "source_directory": catalog["source_directory"],
                              "archive_identity_verified": False}
    report["source_overview"] = catalog["overview"]
    for split in report["splits"].values():
        split["source_image_count"] = split.pop("reported_in_coco_images")
        split["source_annotation_count"] = split.pop("reported_in_coco_annotations")
    provenance = {
        "source_document": "User-supplied preprocessed-ffb export",
        "candidate_source": "https://doi.org/10.57760/SCIENCEDB.12647",
        "license": None, "verified": False, "attribution": None,
    }
    write_pilot(items, report, args.out, args.gcs_prefix, {"train": 30, "validation": 8, "test": 5},
                provenance=provenance)
    (args.out / "dataset_catalog.json").write_text(json.dumps(catalog, separators=(",", ":")), encoding="utf-8")
    print(json.dumps(catalog["overview"], indent=2))
    print(f"Dataset catalog and local pilot written to {args.out}")


if __name__ == "__main__":
    main()

"""Audit expert COCO data and prepare a small managed tuning pilot."""

import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from random import Random

from PIL import Image, ImageOps, ImageStat

from research_service import CLASSES

SOURCE = "https://doi.org/10.57760/SCIENCEDB.12647"
SPLITS = ("test", "validation", "train")  # Protect the holdout first.
INSTRUCTION = (
    'Classify the one visible oil palm subject using the study labels Unripe, Underripe, Ripe, Flower, Abnormal. '
    'Return JSON of the form {"research_classification":"label"}.'
)


@dataclass(frozen=True)
class Item:
    split: str
    file: Path
    image_id: int
    annotation_id: int
    label: str
    box: tuple[int, int, int, int]
    size: tuple[int, int]
    digest: str
    group: str | None
    oriented: bool


def normalize(name: str) -> str:
    value = "".join(c for c in name.lower() if c.isalpha())
    names = {"unripe": "Unripe", "underripe": "Underripe", "ripe": "Ripe",
             "flower": "Flower", "flowering": "Flower", "abnormal": "Abnormal"}
    if value not in names:
        raise ValueError(f"Unexpected COCO category: {name!r}")
    return names[value]


def dhash(image: Image.Image) -> int:
    gray = ImageOps.grayscale(image).resize((9, 8), Image.Resampling.LANCZOS)
    pixels = list(gray.tobytes())
    return sum(
        (pixels[y * 9 + x] > pixels[y * 9 + x + 1]) << (y * 8 + x)
        for x in range(8) for y in range(8)
    )


def fingerprint(image: Image.Image):
    return dhash(image), tuple(ImageStat.Stat(image.convert("RGB").resize((8, 8))).mean)


class NearIndex:
    def __init__(self):
        self.bins = defaultdict(list)

    @staticmethod
    def keys(value):
        return [(i, (value >> (i * 16)) & 65535) for i in range(4)]

    def matches(self, fingerprint):
        value, colour = fingerprint
        return any(
            (value ^ other).bit_count() <= 3 and max(abs(a - b) for a, b in zip(colour, colors)) <= 15
            for key in self.keys(value) for other, colors in self.bins[key]
        )

    def add(self, fingerprint):
        for key in self.keys(fingerprint[0]):
            self.bins[key].append(fingerprint)


def load_groups(csv_path: Path | None) -> dict:
    if not csv_path:
        return {}
    with csv_path.open(newline="", encoding="utf-8-sig") as stream:
        rows = list(csv.DictReader(stream))
    groups = {}
    for row in rows:
        key = (row["split"], row["file_name"])
        value = row["group_id"].strip()
        if not value or (key in groups and groups[key] != value):
            raise ValueError(f"Invalid or conflicting group assignment: {key}")
        groups[key] = value
    return groups


def audit(annotations, roots, groups, *, inspected=None):
    result = {split: [] for split in SPLITS}
    summaries = {}
    exact = {}
    groups_seen = {}
    near = NearIndex()
    for split in SPLITS:
        source = annotations[split]
        coco = source if isinstance(source, dict) else json.loads(source.read_text(encoding="utf-8-sig"))
        categories = {entry["id"]: normalize(entry["name"]) for entry in coco["categories"]}
        if len(categories) != len(coco["categories"]) or len(set(categories.values())) != len(categories):
            raise ValueError(f"Duplicate category mapping in {split}")
        by_image = defaultdict(list)
        for ann in coco["annotations"]:
            if ann["category_id"] not in categories:
                raise ValueError(f"Unknown category in {split}: {ann['category_id']}")
            by_image[ann["image_id"]].append(ann)
        ids = {entry["id"] for entry in coco["images"]}
        if len(ids) != len(coco["images"]) or by_image.keys() - ids:
            raise ValueError(f"Duplicate image IDs or orphan annotations in {split}")
        ann_ids = {entry["id"] for entry in coco["annotations"]}
        if len(ann_ids) != len(coco["annotations"]):
            raise ValueError(f"Duplicate annotation IDs in {split}")
        problems = Counter()
        examples = defaultdict(list)
        split_fingerprints = []

        def problem(kind, name):
            problems[kind] += 1
            if len(examples[kind]) < 12:
                examples[kind].append(name)

        root = roots[split].resolve()
        for row in sorted(coco["images"], key=lambda item: item["file_name"]):
            name = row["file_name"]
            size = (row["width"], row["height"])
            cached = inspected.get((split, name)) if inspected is not None else None
            if cached is not None and Path(name).name == name:
                path, oriented = root / name, False
                digest, mark = cached
            else:
                path = (root / name).resolve()
                if not path.is_relative_to(root) or not path.is_file():
                    problem("invalid_or_missing_path", name)
                    continue
                try:
                    data = path.read_bytes()
                    digest = sha256(data).hexdigest()
                    with Image.open(path) as src:
                        src.verify()
                    with Image.open(path) as src:
                        display = ImageOps.exif_transpose(src)
                        if size not in (src.size, display.size):
                            problem("dimension_mismatch", name)
                            continue
                        mark = fingerprint(display)
                        oriented = size != src.size
                except (OSError, ValueError, Image.DecompressionBombError):
                    problem("corrupt_image", name)
                    continue
            group = groups.get((split, name))
            if groups and not group:
                problem("missing_group_mapping", name)
                continue
            if group and group in groups_seen and groups_seen[group] != split:
                problem("cross_split_source_group", name)
                continue
            if digest in exact:
                problem("same_split_exact_duplicate" if exact[digest] == split else "cross_split_exact_duplicate", name)
                continue
            if near.matches(mark):
                problem("cross_split_near_duplicate", name)
                continue
            valid = []
            for ann in by_image[row["id"]]:
                if ann.get("iscrowd"):
                    problem("crowd_annotation_omitted", name)
                    continue
                try:
                    x, y, w, h = map(float, ann["bbox"])
                    if w <= 0 or h <= 0 or not all(map(math.isfinite, (x, y, w, h))):
                        raise ValueError
                    box = (max(0, math.floor(x)), max(0, math.floor(y)),
                           min(size[0], math.ceil(x + w)), min(size[1], math.ceil(y + h)))
                    if box[2] - box[0] < 16 or box[3] - box[1] < 16:
                        raise ValueError
                except (KeyError, ValueError, TypeError):
                    problem("invalid_or_tiny_box", name)
                    continue
                valid.append(Item(split, path, row["id"], ann["id"], categories[ann["category_id"]],
                                  box, size, digest, group, oriented))
            if not valid:
                continue
            result[split].extend(valid)
            exact[digest] = split
            if group:
                groups_seen[group] = split
            split_fingerprints.append(mark)
        for mark in split_fingerprints:
            near.add(mark)
        summaries[split] = {
            "reported_in_coco_images": len(coco["images"]), "reported_in_coco_annotations": len(coco["annotations"]),
            "raw_category_mapping": categories,
            "raw_annotations_by_class": dict(Counter(categories[a["category_id"]] for a in coco["annotations"])),
            "eligible_images": len({item.digest for item in result[split]}),
            "eligible_annotations_by_class": dict(Counter(item.label for item in result[split])),
            "excluded": dict(problems), "example_exclusions": dict(examples),
        }
    return result, {"source": SOURCE, "source_groups_supplied": bool(groups),
                    "split_priority": SPLITS, "splits": summaries}


def select(items, limit, seed):
    per_class = defaultdict(list)
    for item in items:
        per_class[item.label].append(item)
    chooser = Random(seed)
    for label in CLASSES:
        choices = per_class[label]
        chooser.shuffle(choices)
        groups = set()
        count = 0
        for item in choices:
            group = item.group or item.digest
            if group in groups:
                continue
            yield item
            groups.add(group)
            count += 1
            if count == limit:
                break


def record(uri: str, mime: str, label: str) -> dict:
    return {
        "contents": [
            {"role": "user", "parts": [{"fileData": {"mimeType": mime, "fileUri": uri}}, {"text": INSTRUCTION}]},
            {"role": "model", "parts": [{"text": json.dumps({"research_classification": label})}]},
        ],
        "generationConfig": {"mediaResolution": "MEDIA_RESOLUTION_HIGH"},
    }


def write_pilot(items, audit_report, output: Path, gcs: str | None, limits: dict, provenance=None):
    if gcs is not None and (not gcs.startswith("gs://") or not gcs[5:].strip("/")):
        raise ValueError("Use a Cloud Storage prefix (gs://bucket/path), even for dry preparation.")
    if output.exists() and any(output.iterdir()):
        raise ValueError("Select an empty output directory to avoid overwriting a prior dataset.")
    output.mkdir(parents=True, exist_ok=True)
    references = []
    manifest = []
    for split in SPLITS:
        records = []
        for item in select(items[split], limits[split], 12647):
            rel = Path("images") / split / item.label.lower() / f"{item.digest[:12]}-{item.annotation_id}.png"
            dest = output / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            with Image.open(item.file) as source:
                if item.oriented:
                    crop = ImageOps.exif_transpose(source).crop(item.box)
                else:
                    crop = ImageOps.exif_transpose(source.crop(item.box))
                crop.save(dest, "PNG", icc_profile=source.info.get("icc_profile"))
            mime = "image/png"
            if dest.stat().st_size > 20_000_000:
                dest.unlink()
                raise ValueError(f"Crop {rel} exceeds the documented 20 MB tuning image limit.")
            entry = {
                "file": rel.as_posix(), "label": item.label, "split": split, "verified": True,
                "source_document": SOURCE, "license": "CC BY 4.0",
                "reference_id": f"SCIDB12647-{item.digest[:12]}-{item.annotation_id}",
                "attribution": "Suharjito, Martinus Grady Naftali and Gregory Hugo, Science Data Bank V3",
                "source_image_id": item.image_id, "annotation_id": item.annotation_id,
                "source_file": item.file.name, "source_sha256": item.digest,
                "group_id": item.group, "bbox_xyxy": item.box, "transform": "cropped from annotated source",
            }
            if provenance is not None:
                entry.update(provenance)
            manifest.append(entry)
            if gcs and split != "test":
                records.append(record(f"{gcs.rstrip('/')}/{rel.as_posix()}", mime, item.label))
            if split == "train":
                references.append(entry)
        if gcs and split != "test":
            (output / f"{split}.jsonl").write_text(
                "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in records), encoding="utf-8"
            )
    for name, data in (("dataset_audit.json", audit_report), ("manifest.json", manifest),
                       ("reference_manifest.json", references)):
        (output / name).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def common_parser(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--root", type=Path, help="Extracted COCO dataset with train, validation/valid and test folders")
    for split in SPLITS:
        parser.add_argument(f"--{split}", type=Path, help="Explicit COCO JSON for this split")
        parser.add_argument(f"--{split}-images", type=Path, help="Defaults to the COCO file directory")
    parser.add_argument("--groups", type=Path, help="CSV with split,file_name,group_id columns")
    return parser


def coco_split_paths(args):
    files = {}
    roots = {}
    for split in SPLITS:
        path = getattr(args, split)
        images = getattr(args, f"{split}_images")
        if path is None and args.root:
            names = ("validation", "valid", "val") if split == "validation" else (split,)
            candidates = [file for name in names for file in (args.root / name).glob("*.json") if file.is_file()]
            if len(candidates) != 1:
                raise ValueError(f"Expected exactly one COCO JSON under the {split} split. Pass --{split} explicitly.")
            path = candidates[0]
        if path is None or not path.is_file():
            raise ValueError(f"Supply a local COCO JSON with --{split} or specify --root.")
        files[split] = path
        roots[split] = images or (path.parent / "images" if (path.parent / "images").is_dir() else path.parent)
        if not roots[split].is_dir():
            raise ValueError(f"The image directory for {split} does not exist.")
    return files, roots


def audit_from(args):
    files, roots = coco_split_paths(args)
    return audit(files, roots, load_groups(args.groups))

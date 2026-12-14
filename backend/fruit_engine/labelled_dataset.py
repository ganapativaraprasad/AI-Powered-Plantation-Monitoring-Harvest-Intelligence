"""Load labelled fruit regions and prepare a blind, grouped evaluation sample."""

import csv
import json
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from math import ceil, floor
from pathlib import Path

from PIL import Image, ImageOps

from evaluation_service import LABELS
from gemini_tuning.dataset import NearIndex, fingerprint
from image_service import FORMATS, validate_upload

SPLITS = {"train": "train", "reference": "train", "valid": "validation",
          "validation": "validation", "val": "validation", "test": "test"}
FORMATS_UI = ("CSV manifest", "COCO folders", "YOLO boxes", "Class folders")


@dataclass(frozen=True)
class Unit:
    path: Path
    split: str
    label: str
    group: str | None = None
    box: tuple[float, float, float, float] | None = None
    normalized: bool = False
    parent_digest: str | None = None


def safe_path(base: Path, name: str) -> Path:
    result = (base / name).resolve()
    if not result.is_relative_to(base.resolve()) or not result.is_file():
        raise ValueError(f"Missing or out-of-root dataset file: {Path(name).name}")
    return result


def read_dataset(location: Path, kind: str, task: str, class_names: tuple[str, ...] = ()) -> list[Unit]:
    location = location.resolve()
    names = {name.lower().replace("_", " "): name for name in LABELS[task]}
    data = []

    def register(path, split, label, group=None, box=None, normalized=False, parent_digest=None):
        split = SPLITS.get(split.strip().lower())
        if not split:
            raise ValueError("Every annotated item needs a train, validation or test split.")
        known = names.get(label.strip().lower().replace("_", " "))
        if known:
            data.append(Unit(path, split, known, group or None, box, normalized, parent_digest or None))

    if kind == "CSV manifest":
        with location.open(newline="", encoding="utf-8-sig") as stream:
            reader = csv.DictReader(stream)
            if not {"file", "split", "label", "verified"} <= set(reader.fieldnames or ()):
                raise ValueError("CSV requires file, split, label and verified columns.")
            for row in reader:
                if row["verified"].strip().lower() not in {"true", "1", "yes"}:
                    continue
                box = tuple(float(row[key]) for key in ("x", "y", "width", "height")) if row.get("x") else None
                register(safe_path(location.parent, row["file"]), row["split"], row["label"], row.get("group_id"),
                         box, parent_digest=row.get("source_sha256"))
        return data

    if not location.is_dir():
        raise ValueError("Select a local extracted dataset directory.")
    for folder in sorted(location.iterdir()):
        if not folder.is_dir() or folder.name.lower() not in SPLITS:
            continue
        split = folder.name
        if kind == "Class folders":
            for path in sorted(folder.glob("*/*")):
                if path.suffix.lower() in FORMATS and path.is_file():
                    register(safe_path(folder, str(path.relative_to(folder))), split, path.parent.name)
        elif kind == "COCO folders":
            manifests = sorted(folder.glob("*.json"))
            if len(manifests) != 1:
                raise ValueError(f"{split} must contain one COCO JSON annotation file.")
            doc = json.loads(manifests[0].read_text(encoding="utf-8"))
            images = {item["id"]: item for item in doc["images"]}
            categories = {item["id"]: item["name"] for item in doc["categories"]}
            for annotation in doc["annotations"]:
                if annotation.get("iscrowd"):
                    continue
                item = images[annotation["image_id"]]
                relative = item["file_name"]
                base = folder if (folder / relative).is_file() else folder / "images"
                register(safe_path(base, relative), split, categories[annotation["category_id"]],
                         item.get("group_id") or item.get("video_id"), tuple(annotation["bbox"]))
        elif kind == "YOLO boxes":
            images, labels = folder / "images", folder / "labels"
            if not class_names or not images.is_dir() or not labels.is_dir():
                raise ValueError("YOLO import needs its original class order and per-split images/ and labels/ folders.")
            for img in sorted(images.rglob("*")):
                if not img.is_file() or img.suffix.lower() not in FORMATS:
                    continue
                annotation = labels / img.relative_to(images).with_suffix(".txt")
                if not annotation.is_file():
                    continue
                for line in annotation.read_text(encoding="utf-8-sig").splitlines():
                    if not line.strip():
                        continue
                    cls, cx, cy, w, h = line.split()
                    index = int(cls)
                    if not 0 <= index < len(class_names):
                        raise ValueError("YOLO class ID is outside the confirmed source class order.")
                    cx, cy, w, h = map(float, (cx, cy, w, h))
                    register(safe_path(images, str(img.relative_to(images))), split, class_names[index], None,
                             (cx - w/2, cy - h/2, w, h), True)
    return data


def prepare_units(units: list[Unit], split: str, limit: int, settings, references=()):
    """Use deterministic class-balanced sampling, with split and reference leakage checks."""
    identity_splits = defaultdict(set)
    for unit in units:
        for identity in (unit.group, unit.parent_digest, str(unit.path)):
            if identity:
                identity_splits[identity].add(unit.split)

    # Check source hashes across declared partitions, including same pixels under different names.
    # The NearIndex compares inexpensive perceptual fingerprints without pairwise image scans.
    def source_signature(path):
        body = path.read_bytes()
        with Image.open(BytesIO(body)) as image:
            mark = fingerprint(image)
        return sha256(body).hexdigest(), mark

    other_paths = {unit.path for unit in units if unit.split != split}
    opposite_digests, opposite_near = set(), NearIndex()
    skipped = Counter()
    for path in sorted(other_paths):
        try:
            digest, mark = source_signature(path)
        except (OSError, ValueError):
            skipped["unreadable source"] += 1
            continue
        opposite_digests.add(digest)
        opposite_near.add(mark)
    reference_hashes, reference_near = set(), NearIndex()
    for ref in references:
        reference_hashes.add(ref.image.digest)
        if ref.provenance and ref.provenance.get("source_sha256"):
            reference_hashes.add(ref.provenance["source_sha256"])
        with Image.open(BytesIO(ref.image.original)) as image:
            reference_near.add(fingerprint(image))

    groups = defaultdict(deque)
    for unit in sorted((u for u in units if u.split == split), key=lambda u: (u.path, str(u.box))):
        groups[unit.label].append(unit)
    seen = set()
    result = []
    while len(result) < limit and any(groups.values()):
        for label in sorted(groups):
            if len(result) >= limit or not groups[label]:
                continue
            unit = groups[label].popleft()
            if any(len(identity_splits.get(key, ())) > 1 for key in (unit.group, unit.parent_digest, str(unit.path))):
                skipped["cross-split identity"] += 1
                continue
            try:
                digest, mark = source_signature(unit.path)
                if ({digest, unit.parent_digest} & (opposite_digests | reference_hashes)
                        or opposite_near.matches(mark) or reference_near.matches(mark)):
                    skipped["cross-split or reference duplicate"] += 1
                    continue
                with Image.open(unit.path) as image:
                    if unit.box:
                        x, y, width, height = unit.box
                        rx, ry = image.size if unit.normalized else (1, 1)
                        left, top, right, bottom = (round(value, 8) for value in (
                            x * rx, y * ry, (x + width) * rx, (y + height) * ry,
                        ))
                        box = (max(0, floor(left)), max(0, floor(top)),
                               min(image.width, ceil(right)), min(image.height, ceil(bottom)))
                        if box[2] <= box[0] or box[3] <= box[1]:
                            skipped["invalid box"] += 1
                            continue
                        image = image.crop(box)
                    else:
                        image = ImageOps.exif_transpose(image)
                    out = BytesIO()
                    image.convert("RGB").save(out, format="PNG")
                name = "fruit-sample-" + sha256(out.getbuffer()).hexdigest()[:16] + ".png"
                image = validate_upload(out.getvalue(), name, settings)
                if image.digest in seen or reference_near.matches(fingerprint(Image.open(BytesIO(image.original)))):
                    skipped["duplicate target crop"] += 1
                    continue
                seen.add(image.digest)
                result.append((image, unit))
            except (OSError, ValueError, OverflowError):
                skipped["unusable input"] += 1
    return result, dict(skipped)

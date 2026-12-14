import io
import math
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter
from typing import BinaryIO

import cv2
import numpy as np
from PIL import Image, ImageOps

from .gemini import GeminiFailure
from .schema import (
    Analyzer, PALM_SPECIES, SPECIES_NAMES, Species, TreeDetectionWithCrownCenter, TreeDetections,
)
from .v5 import V5Progress


COUNT_FIELDS = ("total", *(species.value for species in Species), "partial", "uncertain_detection")
TREE_COLOURS = {
    Species.OIL_PALM: (110, 255, 95),
    Species.COCONUT: (80, 225, 255),
    Species.OTHER_PALM: (175, 245, 45),
    Species.BANANA: (255, 135, 235),
    Species.MANGO: (70, 145, 255),
    Species.OTHER: (240, 200, 205),
    Species.UNCERTAIN: (255, 255, 255),
}


class InvalidImage(Exception):
    pass


@dataclass
class ImageScan:
    overview: tuple[TreeDetections, tuple[int, int]] | None = None
    overview_progress: V5Progress = field(default_factory=V5Progress)
    overview_failure: GeminiFailure | None = None


def open_image(source: Path | BinaryIO):
    try:
        with Image.open(source) as original:
            return ImageOps.exif_transpose(original).convert("RGB")
    except (OSError, ValueError, Image.DecompressionBombError):
        raise InvalidImage("Unreadable, damaged, or oversized image.") from None


def iou(first, second):
    a, b, c, d = first
    e, f, g, h = second
    intersection = max(0, min(c, g) - max(a, e)) * max(0, min(d, h) - max(b, f))
    return intersection / ((c - a) * (d - b) + (g - e) * (h - f) - intersection)


def boxes_overlap(first, second, threshold):
    return iou(first.box_2d, second.box_2d) >= threshold


def deduplicate(objects, threshold, duplicate=boxes_overlap):
    kept = []
    for detection in objects:
        if not any(duplicate(detection, other, threshold) for other in kept):
            kept.append(detection)
    return sorted(kept, key=lambda detection: detection.box_2d[:2])


def count_trees(trees):
    counts = dict.fromkeys(COUNT_FIELDS, 0)
    for tree in trees:
        if tree.uncertain_detection:
            counts["uncertain_detection"] += 1
            continue
        counts["total"] += 1
        counts[tree.species.value] += 1
        counts["partial"] += int(tree.partially_visible)
    return counts


def pixel_box(box, width, height):
    top, left, bottom, right = box
    return [
        math.floor(left * width / 1000),
        math.floor(top * height / 1000),
        min(width - 1, math.ceil(right * width / 1000) - 1),
        min(height - 1, math.ceil(bottom * height / 1000) - 1),
    ]


def draw_detection(canvas, record, colour, label):
    left, top, right, bottom = record["box_px"]
    scale = max(0.45, min(canvas.shape[:2]) / 900)
    thickness = max(1, round(scale * 2))
    cv2.rectangle(canvas, (left, top), (right, bottom), colour, thickness)
    label_width = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, scale, thickness)[0][0]
    origin = (max(0, min(left, canvas.shape[1] - label_width - 2)), max(18, top - 5))
    cv2.putText(canvas, label, origin, cv2.FONT_HERSHEY_SIMPLEX,
                scale, (0, 0, 0), thickness + 2, cv2.LINE_AA)
    cv2.putText(canvas, label, origin, cv2.FONT_HERSHEY_SIMPLEX,
                scale, colour, thickness, cv2.LINE_AA)


def encode_image(image, max_side=2048):
    resized = image
    if max_side is not None and max(image.size) > max_side:
        resized = image.copy()
        resized.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    with io.BytesIO() as encoded:
        # Paste onto a fresh image so metadata from the source cannot be submitted.
        clean_image = Image.new("RGB", resized.size)
        clean_image.paste(resized)
        clean_image.save(encoded, format="JPEG", quality=92)
        return encoded.getvalue(), resized.size


def crown_center(tree):
    return tree.crown_center_2d if isinstance(tree, TreeDetectionWithCrownCenter) else None


def tree_priority(tree):
    uncertain_species = tree.species in {Species.UNCERTAIN, Species.OTHER_PALM}
    return tree.uncertain_detection, uncertain_species, tree.partially_visible, crown_center(tree) is None


def duplicate_tree(first, second, threshold):
    a, b = crown_center(first), crown_center(second)
    if a is None or b is None:
        return boxes_overlap(first, second, threshold)
    overlap = iou(first.box_2d, second.box_2d)
    if overlap < threshold:
        return False
    for axis in range(2):
        span = min(first.box_2d[axis + 2] - first.box_2d[axis],
                   second.box_2d[axis + 2] - second.box_2d[axis])
        if abs(a[axis] - b[axis]) > max(2, 0.15 * span):
            return False
    return True


def analyze_image(
    source: Path | BinaryIO, name: str, analyzer: Analyzer, duplicate_iou: float,
    *, palms_only=False, max_side=2048, scan=None, telemetry=None, annotate_partial=True,
):
    started = perf_counter()
    if scan is None:
        scan = ImageScan()
    version = getattr(analyzer, "active_version", None)
    v5 = version == "v5"
    scan.overview_failure = None
    with telemetry.phase("image_preprocessing", "image preprocessing") if telemetry else nullcontext():
        image = open_image(source)
        if scan.overview is None:
            encoded, submitted_size = encode_image(image, max_side=max_side)
    if scan.overview is None:
        try:
            analysis = (analyzer.analyze(encoded, progress=scan.overview_progress)
                        if v5 else analyzer.analyze(encoded))
            scan.overview = analysis, submitted_size
        except GeminiFailure as error:
            provisional = scan.overview_progress.analysis
            if not v5 or provisional is None:
                raise
            scan.overview_failure = error
            if not annotate_partial:
                raise
            analysis = provisional
    else:
        analysis, submitted_size = scan.overview
    with telemetry.phase("result_preparation", "preparing results") if telemetry else nullcontext():
        allowed_species = PALM_SPECIES if palms_only else set(Species)
        full_trees = [tree for tree in analysis.trees if tree.species in allowed_species]
        trees = deduplicate(sorted(full_trees, key=tree_priority), duplicate_iou, duplicate_tree)
        duplicates = len(full_trees) - len(trees)
        with telemetry.time("annotation_generation") if telemetry else nullcontext():
            tree_records, jpeg = annotate(image, trees)
    prediction = {
        "image": name,
        "status": "partial" if scan.overview_failure else "ok",
        "model": analyzer.model,
        "prompt_version": version if isinstance(version, str) else None,
        "analysis_method": ("Staged crown detection, species classification and selective verification"
                            if v5 else "Combined crown and species scan"),
        "image_size": list(image.size),
        "submitted_size": list(submitted_size),
        "tree_scope": "palms" if palms_only else "all",
        "counts": count_trees(trees),
        "duplicates_removed": {"trees": duplicates},
        "duplicate_iou_threshold": duplicate_iou,
        "trees": tree_records,
        "annotated_image": f"{name}.annotated.jpg",
        "elapsed_seconds": round(perf_counter() - started, 3),
    }
    if scan.overview_failure is not None:
        prediction["overview_review"] = {
            "pending_stage": scan.overview_progress.pending_stage,
            "error": str(scan.overview_failure),
        }
    return prediction, jpeg.tobytes()


def annotate(image, trees):
    canvas = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)
    tree_records = []
    for index, tree in enumerate(trees, start=1):
        record = tree.model_dump(mode="json")
        record.update(id=f"T{index}", box_px=pixel_box(tree.box_2d, *image.size))
        tree_records.append(record)
        label = f"{record['id']} {SPECIES_NAMES[tree.species]}"
        if tree.uncertain_detection:
            label += " (?)"
        elif tree.partially_visible:
            label += " (partial)"
        draw_detection(canvas, record, TREE_COLOURS[tree.species], label)
    success, jpeg = cv2.imencode(".jpg", canvas)
    if not success:
        raise OSError("Could not encode annotation.")
    return tree_records, jpeg

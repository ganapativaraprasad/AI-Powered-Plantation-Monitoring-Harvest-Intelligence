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

from .gemini import TRANSIENT_HTTP, GeminiFailure, read_prompt
from .schema import (
    Analyzer, PALM_SPECIES, SPECIES_NAMES, Species, TreeDetectionWithCrownCenter, TreeDetections,
    TreeDetectionsWithCrownCenters,
)
from .v5 import V5Progress


COUNT_FIELDS = ("total", *(species.value for species in Species), "partial", "uncertain_detection")
ANNOTATION_STYLE_VERSION = 2
TREE_COLOURS = {
    # OpenCV uses BGR. Use saturated colors with a dark outline over foliage.
    Species.OIL_PALM: (20, 235, 255),
    Species.COCONUT: (255, 210, 0),
    Species.OTHER_PALM: (255, 55, 245),
    Species.BANANA: (25, 110, 255),
    Species.MANGO: (65, 65, 255),
    Species.OTHER: (255, 125, 125),
    Species.UNCERTAIN: (255, 255, 255),
}


class InvalidImage(Exception):
    pass


@dataclass
class ImageScan:
    overview: tuple[TreeDetections, tuple[int, int]] | None = None
    overview_progress: V5Progress = field(default_factory=V5Progress)
    overview_failure: GeminiFailure | None = None
    region_progress: dict[int, V5Progress] = field(default_factory=dict)
    active_region: int | None = None
    regional_duplicates: int = 0
    region_count: int = 1
    serving_models: list[str] = field(default_factory=list)

    @property
    def progress(self):
        return self.region_progress.get(self.active_region, self.overview_progress)

    def stages(self):
        return [self.overview_progress, *self.region_progress.values()]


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
    short_side = min(canvas.shape[:2])
    scale = max(.45, min(2.0, short_side / 1300))
    label_width = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, scale, 1)[0][0]
    if label_width > right - left and label_width:
        scale = max(.45, scale * (right - left) / label_width)
    thickness = max(2, round(short_side / 500))
    box_thickness = max(3, round(short_side / 350))
    cv2.rectangle(canvas, (left, top), (right, bottom), (0, 0, 0), box_thickness + 4, cv2.LINE_AA)
    cv2.rectangle(canvas, (left, top), (right, bottom), (255, 255, 255), box_thickness, cv2.LINE_AA)
    center = record.get("crown_center_2d")
    if center is not None:
        y, x = center
        point = (min(canvas.shape[1] - 1, round(x * canvas.shape[1] / 1000)),
                 min(canvas.shape[0] - 1, round(y * canvas.shape[0] / 1000)))
        radius = max(5, round(short_side / 250))
        cv2.circle(canvas, point, radius + max(2, thickness // 2), (0, 0, 0), -1, cv2.LINE_AA)
        cv2.circle(canvas, point, radius, colour, -1, cv2.LINE_AA)
    label_width = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, scale, thickness)[0][0]
    origin = (max(0, min(left, canvas.shape[1] - label_width - 2)), max(12, top - 3))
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


@dataclass(frozen=True)
class ScanRegion:
    # Pillow coordinates: left, top, right, bottom. Core regions partition the full image.
    core: tuple[int, int, int, int]
    crop: tuple[int, int, int, int]

    def context(self):
        left, top, right, bottom = self.crop
        cx1, cy1, cx2, cy2 = self.core
        core = [round(1000 * (cy1 - top) / (bottom - top)),
                round(1000 * (cx1 - left) / (right - left)),
                round(1000 * (cy2 - top) / (bottom - top)),
                round(1000 * (cx2 - left) / (right - left))]
        return (f"This is a crop of a larger plantation. The primary inspection region is {core} "
                "in local [ymin,xmin,ymax,xmax] coordinates. Inspect every part of it; "
                "the surrounding strips provide context for crowns crossing the boundary. "
                "Use coordinates relative to this crop, never the full photograph. "
                "Report supported crowns throughout the crop; software assigns each to one region.")


def partition_regions(size, columns, rows):
    width, height = size
    regions = []
    for row in range(rows):
        for column in range(columns):
            left, right = column * width // columns, (column + 1) * width // columns
            top, bottom = row * height // rows, (row + 1) * height // rows
            margin_x, margin_y = math.ceil((right - left) * .25), math.ceil((bottom - top) * .25)
            regions.append(ScanRegion((left, top, right, bottom),
                                      (max(0, left - margin_x), max(0, top - margin_y),
                                       min(width, right + margin_x), min(height, bottom + margin_y))))
    return regions


def scan_regions(size):
    width, height = size
    # Split large scenes into a bounded grid. Inspect native crop detail independently.
    columns = min(3, max(1, math.ceil(width / 768))) if width > 1000 else 1
    rows = min(3, max(1, math.ceil(height / 768))) if height > 1000 else 1
    return partition_regions(size, columns, rows)


def recovery_regions(image, trees):
    # Uncovered, textured green areas flag places worth a closer visual inspection.
    # The mask only chooses crops; it never generates or estimates tree counts.
    preview = image.copy()
    preview.thumbnail((768, 768), Image.Resampling.LANCZOS)
    rgb = np.asarray(preview)
    height, width = rgb.shape[:2]
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    green = ((hsv[:, :, 0] >= 24) & (hsv[:, :, 0] <= 100) &
             (hsv[:, :, 1] >= 35) & (hsv[:, :, 2] >= 40))
    edges = cv2.Canny(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY), 100, 180) > 0
    covered = np.zeros((height, width), dtype=bool)
    for tree in trees:
        if tree.uncertain_detection:
            continue
        left, top, right, bottom = pixel_box(tree.box_2d, width, height)
        covered[top:bottom + 1, left:right + 1] = True
    uninspected = green & ~covered
    columns = min(6, max(1, math.ceil(image.width / 450)))
    rows = min(6, max(1, math.ceil(image.height / 450)))
    ranked = []
    for order, region in enumerate(partition_regions(image.size, columns, rows)):
        left, top, right, bottom = region.core
        sample = np.s_[top * height // image.height:bottom * height // image.height,
                       left * width // image.width:right * width // image.width]
        green_area = uninspected[sample]
        if not green_area.size or green_area.mean() < .20:
            continue
        score = (green_area & edges[sample]).mean()
        if score >= .07:
            ranked.append((float(score), order, region))
    return [region for _, _, region in sorted(ranked, key=lambda item: (-item[0], item[1]))[:8]]


def map_region_tree(tree, region, size):
    width, height = size
    left, top, right, bottom = region.crop
    crop_width, crop_height = right - left, bottom - top
    ymin, xmin, ymax, xmax = tree.box_2d
    center = crown_center(tree)
    y, x = center if center is not None else ((ymin + ymax) / 2, (xmin + xmax) / 2)
    px, py = left + x * crop_width / 1000, top + y * crop_height / 1000
    core_left, core_top, core_right, core_bottom = region.core
    # A crown belongs to exactly one core, including crowns centred on an image edge.
    if not (core_left <= px < core_right or px == width == core_right):
        return None
    if not (core_top <= py < core_bottom or py == height == core_bottom):
        return None
    box = [max(0, math.floor(1000 * (top + ymin * crop_height / 1000) / height)),
           max(0, math.floor(1000 * (left + xmin * crop_width / 1000) / width)),
           min(1000, math.ceil(1000 * (top + ymax * crop_height / 1000) / height)),
           min(1000, math.ceil(1000 * (left + xmax * crop_width / 1000) / width))]
    mapped_center = [round(1000 * py / height), round(1000 * px / width)] if center is not None else None
    return tree.model_copy(update={"box_2d": box, "crown_center_2d": mapped_center})


def scan_region(image, analyzer, scan, region, index, max_side, *, recovery=False):
    scan.active_region = index
    progress = scan.region_progress.setdefault(index, V5Progress())
    if progress.analysis is not None and progress.pending_stage is None:
        analysis = progress.analysis
    else:
        encoded, _ = encode_image(image.crop(region.crop), max_side=max_side)
        context = region.context()
        if recovery:
            context += "\n\n" + read_prompt("recover_v6.txt")
        analysis = analyzer.analyze(encoded, progress=progress, region_context=context)
    local = []
    for tree in analysis.trees:
        if recovery and (tree.uncertain_detection or crown_center(tree) is None):
            continue
        mapped = map_region_tree(tree, region, image.size)
        if mapped is not None:
            local.append(mapped)
    unique = deduplicate(sorted(local, key=tree_priority), .7, duplicate_tree)
    return unique, len(local) - len(unique)


def merge_region_candidates(candidates):
    # Independent crops can place the same hub just to either side of a core boundary.
    # Allow looser box overlap across different crop scales, but still require close centres.
    kept = []
    duplicates = 0
    for tree, region in sorted(candidates, key=lambda item: tree_priority(item[0])):
        if any(other_region != region and duplicate_tree(tree, other, .25 if crown_center(tree) is not None and crown_center(other) is not None else .7)
               for other, other_region in kept):
            duplicates += 1
        else:
            kept.append((tree, region))
    return kept, duplicates


def recover_uncovered_trees(image, analyzer, scan, base_candidates, max_side, primary_count):
    regions = recovery_regions(image, [tree for tree, _ in base_candidates])
    candidates = list(base_candidates)
    duplicates = 0
    for index, region in enumerate(regions, start=primary_count):
        if getattr(analyzer, "telemetry", None):
            analyzer.telemetry.region = (index - primary_count, len(regions), True)
        trees, removed = scan_region(image, analyzer, scan, region, index, max_side, recovery=True)
        duplicates += removed
        candidates.extend((tree, index) for tree in trees)
    kept, removed = merge_region_candidates(candidates)
    return kept, duplicates + removed, len(regions)


def analyze_regions(image, analyzer, scan, max_side):
    regions = scan_regions(image.size)
    if len(regions) == 1:
        encoded, submitted_size = encode_image(image, max_side=max_side)
        return analyzer.analyze(encoded, progress=scan.overview_progress), submitted_size, 1
    candidates = []
    duplicates = 0
    for index, region in enumerate(regions):
        if getattr(analyzer, "telemetry", None):
            analyzer.telemetry.region = (index, len(regions), False)
        trees, removed = scan_region(image, analyzer, scan, region, index, max_side)
        duplicates += removed
        candidates.extend((tree, index) for tree in trees)
    kept, removed = merge_region_candidates(candidates)
    duplicates += removed
    kept, removed, refined_count = recover_uncovered_trees(image, analyzer, scan, kept, max_side, len(regions))
    scan.active_region = None
    scan.regional_duplicates = duplicates + removed
    return TreeDetectionsWithCrownCenters(trees=[tree for tree, _ in kept]), image.size, len(regions) + refined_count


def analyze_image(
    source: Path | BinaryIO, name: str, analyzer: Analyzer, duplicate_iou: float,
    *, palms_only=False, max_side=2048, scan=None, telemetry=None, annotate_partial=True,
):
    started = perf_counter()
    if scan is None:
        scan = ImageScan()
    version = getattr(analyzer, "active_version", None)
    staged = version in {"v5", "v6"}
    scan.overview_failure = None
    with telemetry.phase("image_preprocessing", "image preprocessing") if telemetry else nullcontext():
        image = open_image(source)
        if scan.overview is None and version != "v6":
            encoded, submitted_size = encode_image(image, max_side=max_side)
    if scan.overview is None:
        try:
            if version == "v6":
                analysis, submitted_size, scan.region_count = analyze_regions(image, analyzer, scan, max_side)
            else:
                analysis = (analyzer.analyze(encoded, progress=scan.overview_progress)
                            if staged else analyzer.analyze(encoded))
            scan.overview = analysis, submitted_size
        except GeminiFailure as error:
            scan.overview_failure = error
            # A regional failure must not be presented as the complete image count.
            provisional = scan.overview_progress.analysis
            recoverable = error.http_status in TRANSIENT_HTTP | {429}
            if not staged or provisional is None or scan.region_progress or (not annotate_partial and not recoverable):
                raise
            analysis = provisional
            submitted_size = image.size if version == "v6" else submitted_size
    else:
        analysis, submitted_size = scan.overview
    with telemetry.phase("result_preparation", "preparing results") if telemetry else nullcontext():
        allowed_species = PALM_SPECIES if palms_only else set(Species)
        full_trees = [tree for tree in analysis.trees if tree.species in allowed_species]
        trees = deduplicate(sorted(full_trees, key=tree_priority), duplicate_iou, duplicate_tree)
        duplicates = scan.regional_duplicates + len(full_trees) - len(trees)
        with telemetry.time("annotation_generation") if telemetry else nullcontext():
            tree_records, jpeg = annotate(image, trees)
    prediction = {
        "image": name,
        "status": "partial" if scan.overview_failure else "ok",
        "model": analyzer.model,
        "serving_models": list(scan.serving_models),
        "prompt_version": version if isinstance(version, str) else None,
        "analysis_method": ("Overlapping regional crown detection and species classification" if version == "v6" and scan.region_count > 1
                            else "Staged crown detection, species classification and selective verification"
                            if staged else "Combined crown and species scan"),
        "scan_regions": scan.region_count,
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
            "pending_stage": scan.progress.pending_stage,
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

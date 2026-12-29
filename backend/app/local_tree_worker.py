"""Run the installed palm detector and species classifier in a local worker."""
import json
from math import sqrt
from pathlib import Path
from statistics import median
import sys


BASE_SPECIES_HEAD = Path("weights/bioclip-aerial-head.pt")
MIXED_SPECIES_HEAD = Path("weights/bioclip-mixed-crowns.pt")
SPECIES_ENCODER = Path("weights/bioclip-vit-b16.bin")
CONFIDENT_CROWN_SCORE = 0.40
SMALL_CROWN_FRACTION = 0.45
PROGRESS = (
    ("detecting", "crown detection"),
    ("classifying", "species classification"),
    ("annotating", "preparing results"),
)


def species_head(checkout: Path) -> Path:
    mixed_head = checkout / MIXED_SPECIES_HEAD
    return mixed_head if mixed_head.is_file() else checkout / BASE_SPECIES_HEAD


def load_species_classifier(checkout: Path):
    from palm_detection.bioclip_species import BioClipCrownClassifier, OIL_ASSIST_CONFIG

    head = species_head(checkout)
    mixed_species = head == checkout / MIXED_SPECIES_HEAD
    assist = OIL_ASSIST_CONFIG if not mixed_species and OIL_ASSIST_CONFIG.is_file() else None
    classifier = BioClipCrownClassifier(checkout / SPECIES_ENCODER, head, oil_assist=assist)
    if mixed_species and not getattr(classifier, "two_crown_views", False):
        raise RuntimeError("The mixed-crown checkpoint requires a palm-detection checkout with two-view species support.")
    return classifier


def crown_size(palm):
    x1, y1, x2, y2 = palm["xyxy"]
    return sqrt((x2 - x1) * (y2 - y1))


def review_dense_canopy(image, prediction, classifier):
    """Flag weak edge detections and conflicting species in overlapping crowns."""
    from palm_detection.bioclip_species import update_counts

    candidates = sorted(prediction["palms"], key=lambda palm: palm["xyxy"][1] + palm["xyxy"][3])
    proposals = prediction["review_proposals"]
    for number, palm in enumerate(candidates + proposals, 1):
        palm["marker_id"] = number
    for palm in proposals:
        palm["review_reason"] = "possible_missed_crown"

    height, width = image.shape[:2]
    short_side = min(height, width)
    strong_sizes = [crown_size(palm) for palm in candidates if palm["score"] >= CONFIDENT_CROWN_SCORE]
    # A few large outliers should not set the size of an ordinary crown.
    small_crown = SMALL_CROWN_FRACTION * median(strong_sizes) if len(strong_sizes) >= 4 else 0
    counted, clipped = [], []
    for palm in candidates:
        x1, y1, x2, y2 = palm["xyxy"]
        x, y = (x1 + x2) / 2, (y1 + y2) / 2
        border_distance = min(x, width - x, y, height - y)
        touches_edge = min(x1, width - x2, y1, height - y2) < 0.01 * short_side
        clipped_edge_crown = palm["score"] < 0.20 and touches_edge and border_distance < 0.05 * short_side
        small_edge_crown = (palm["score"] < CONFIDENT_CROWN_SCORE and border_distance < 0.08 * short_side
                            and crown_size(palm) < small_crown)
        if clipped_edge_crown or small_edge_crown:
            palm["review_reason"] = "weak_edge_detection"
            clipped.append(palm)
        else:
            counted.append(palm)

    if not getattr(classifier, "two_crown_views", False):
        review_legacy_species(image, counted, classifier)
    update_counts(prediction, counted + prediction["excluded_detections"] + proposals)
    prediction["review_proposals"].extend(clipped)


def review_legacy_species(image, counted, classifier):
    from palm_detection.bioclip_species import CLOSE_UP_SPECIES_SCALE
    from palm_detection.crown_species import SPECIES

    # The legacy head only uses one crop for confident oil-palm labels.
    borderline_oil = [palm for palm in counted
                      if palm["species"] == "oil_palm" and palm["species_score"] < 0.94]
    if borderline_oil:
        coconut = SPECIES.index("coconut")
        upright, rotated = [
            classifier.probabilities(
                classifier.features(image, borderline_oil, scale=CLOSE_UP_SPECIES_SCALE, rotate=rotate)
            )[:, coconut]
            for rotate in (False, True)
        ]
        for palm, first, second in zip(borderline_oil, upright, rotated, strict=True):
            if min(first, second) >= 0.75 and max(first, second) >= 0.90:
                palm["species"] = "uncertain"
                palm["species_decision"] = "tight_crop_disagreement"
                palm["review_reason"] = "species_disagreement"


def load_models(checkout: Path, work: Path, bundle: Path):
    sys.path.insert(0, str(checkout))
    from palm_detection.inference import load_bundle

    config, detector = load_bundle(checkout / bundle)
    detector.overrides.update(project=str(work / "runs"), exist_ok=True)
    return config, detector, load_species_classifier(checkout)


def analyze_image(work: Path, config, detector, classifier) -> int:
    import cv2
    import numpy as np
    from PIL import Image, ImageOps
    from palm_detection.bioclip_species import draw_centers, label_result
    from palm_detection.consensus import search_crowns
    from palm_detection.inference import count_palms, prepare_inference_image, resize_image

    try:
        with Image.open(work / "upload", formats=("JPEG", "PNG", "WEBP")) as original:
            if original.width * original.height > 50_000_000:
                return 2
            rgb = np.asarray(ImageOps.exif_transpose(original).convert("RGB"))
    except (OSError, ValueError, Image.DecompressionBombError):
        return 2
    image = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    (work / "detecting").touch()
    prediction, boxes = count_palms(image, "survey upload", config, detector, mode="auto")
    if not prediction["detection_limit_reached"]:
        dense = prediction["profile"] == "dense_canopy"
        if dense:
            working = prepare_inference_image(image, config["prepared_max_side"])
            height, width = image.shape[:2]
            scale = np.array([width / working.shape[1], height / working.shape[0]] * 2)
            proposed, scores, _ = search_crowns(working, detector, "cpu", boxes / scale)
            prediction["search_proposals"] = [
                {"xyxy": box.round(2).tolist(), "score": round(float(score), 4), "source": "search"}
                for box, score in zip(proposed * scale, scores, strict=True)
            ]
        (work / "classifying").touch()
        label_result(image, prediction, classifier)
        if dense:
            review_dense_canopy(image, prediction, classifier)

        (work / "annotating").touch()
        preview = resize_image(image, 1920)
        scale = (preview.shape[1] / image.shape[1], preview.shape[0] / image.shape[0])
        # draw_centers uses the search marker color for all pending crowns.
        pending = [{**palm, "source": "search"} for palm in prediction["review_proposals"]]
        markers = [{**palm, "xyxy": [v * scale[i % 2] for i, v in enumerate(palm["xyxy"])]}
                   for palm in prediction["palms"] + pending]
        if not cv2.imwrite(str(work / "annotation.jpg"), draw_centers(preview, markers)):
            raise OSError("Could not encode the tree annotation")
    (work / "result.json").write_text(json.dumps(prediction), encoding="utf-8")
    return 0


def serve(checkout: Path, work: Path, bundle: Path):
    models = load_models(checkout, work, bundle)
    print("Local palm models are ready.", flush=True)
    for line in sys.stdin.buffer:
        request = Path(json.loads(line))
        status = analyze_image(request, *models)
        (request / ("invalid_image" if status == 2 else "complete")).touch()


if __name__ == "__main__":
    checkout, work, bundle = map(Path, sys.argv[1:])
    serve(checkout, work, bundle)

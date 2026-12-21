"""Process a single survey image using the installed palm-detection checkout."""
from pathlib import Path
import json
import sys


def review_dense_canopy(image, prediction, classifier):
    """Flag weak edge detections and conflicting species in overlapping crowns."""
    from palm_detection.bioclip_species import CLOSE_UP_SPECIES_SCALE, update_counts
    from palm_detection.crown_species import SPECIES

    candidates = sorted(prediction["palms"], key=lambda palm: palm["xyxy"][1] + palm["xyxy"][3])
    proposals = prediction["review_proposals"]
    for number, palm in enumerate(candidates + proposals, 1):
        palm["marker_id"] = number
    for palm in proposals:
        palm["review_reason"] = "possible_missed_crown"

    height, width = image.shape[:2]
    edge = 0.05 * min(height, width)
    counted, clipped = [], []
    for palm in candidates:
        x1, y1, x2, y2 = palm["xyxy"]
        x, y = (x1 + x2) / 2, (y1 + y2) / 2
        touches_edge = min(x1, width - x2, y1, height - y2) < edge / 5
        if palm["score"] < 0.20 and touches_edge and min(x, width - x, y, height - y) < edge:
            palm["review_reason"] = "weak_edge_detection"
            clipped.append(palm)
        else:
            counted.append(palm)

    # The wider crop can contain neighboring fronds. Keep confident labels and
    # flag a disagreement when both tighter views favor coconut and one is strong.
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
    update_counts(prediction, counted + prediction["excluded_detections"] + proposals)
    prediction["review_proposals"].extend(clipped)


def main(checkout: Path, work: Path, bundle: Path) -> int:
    sys.path.insert(0, str(checkout))

    import cv2
    import numpy as np
    from PIL import Image, ImageOps
    from palm_detection.bioclip_species import (
        BioClipCrownClassifier, DEFAULT_HEAD, DEFAULT_WEIGHTS, OIL_ASSIST_CONFIG, draw_centers, label_result,
    )
    from palm_detection.consensus import search_crowns
    from palm_detection.inference import count_palms, load_bundle, prepare_inference_image, resize_image

    try:
        with Image.open(work / "upload", formats=("JPEG", "PNG", "WEBP")) as original:
            if original.width * original.height > 50_000_000:
                return 2
            rgb = np.asarray(ImageOps.exif_transpose(original).convert("RGB"))
    except (OSError, ValueError, Image.DecompressionBombError):
        return 2
    image = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    config, detector = load_bundle(checkout / bundle)
    detector.overrides.update(project=str(work / "runs"), exist_ok=True)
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
        assist = OIL_ASSIST_CONFIG if OIL_ASSIST_CONFIG.is_file() else None
        classifier = BioClipCrownClassifier(DEFAULT_WEIGHTS, DEFAULT_HEAD, oil_assist=assist)
        label_result(image, prediction, classifier)
        if dense:
            review_dense_canopy(image, prediction, classifier)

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


if __name__ == "__main__":
    raise SystemExit(main(*(Path(arg) for arg in sys.argv[1:])))

"""Select permitted, independently labelled examples without promoting holdouts."""

import json
from io import BytesIO
from pathlib import Path

from PIL import Image

from bbc_service import bbc_reference
from image_service import validate_upload
from research_service import verified_reference_files


def sawit_root(settings):
    return settings.sawit_directory or settings.dataset_artifacts.parent / 'sawitmvc-sample'


def reference_catalog(settings):
    directories = (settings.reference_directory, settings.dataset_artifacts.parent / "outdoor-agml",
                   settings.dataset_artifacts.parent / "ordinal-palm")
    seen = set()
    for directory in dict.fromkeys(directories):
        for row, path in verified_reference_files(directory):
            if path in seen or not (row.get("license") and row.get("verified") and row.get("split") == "train"):
                continue
            seen.add(path)
            yield row, path
    if settings.allow_sawit_references:
        root = sawit_root(settings)
        manifest = root / 'reference_manifest.json'
        if manifest.is_file():
            for row in json.loads(manifest.read_text(encoding='utf-8')):
                approved = row | {'use_permitted': True}
                path = (root / row['file']).resolve()
                if bbc_reference(approved) and path.is_relative_to(root.resolve()) and path.is_file():
                    yield approved, path


def select_examples(catalog, targets, signals=None):
    from gemini_tuning.dataset import NearIndex, fingerprint

    licensed = [example for example in catalog if example[0].get('split') == 'train' and example[0].get('verified') is True
                and (example[0].get('use_permitted') is True or
                     str(example[0].get('license')).strip().lower() in {'cc by 4.0', 'cc-by-4.0'})]
    near, digests = NearIndex(), {item.digest for item in targets}
    for item in targets:
        with Image.open(BytesIO(item.original)) as image:
            near.add(fingerprint(image))
    features = {obs.feature for row in signals.evidence_by_image for obs in row.observations} if signals else set()
    if signals and (features & {"attached_fruitlet_cavity", "gnawing", "empty_socket"} or
                    any(row.cavity_status != "none_visible" for row in signals.evidence_by_image)):
        order = ("Rodent-damaged fruit", "Insect-damaged fruit", "Natural fruitlet detachment", "Damaged", "Abnormal", "Ripe")
    elif signals and (features & {"fungal_like_growth", "deterioration"}):
        order = ("Fungal infection", "Bunch rot", "Decayed", "Damaged", "Ripe", "Overripe")
    elif signals and signals.harvest_status == "already_harvested":
        order = ("Harvested fruit", "Ripe", "Empty", "Damaged")
    elif any(bbc_reference(row) for row, _ in licensed):
        order = ("B1", "B2", "B3", "B4")
    else:
        order = ("Damaged", "Unripe", "Ripe", "Overripe", "Abnormal")
    return licensed, order, near, digests


def load_examples(catalog, targets, settings, signals=None):
    from analysis_pipeline import Reference
    from gemini_tuning.dataset import fingerprint

    rows, order, near, digests = select_examples(catalog, targets, signals)
    examples = []
    for label in order:
        for meta, path in rows:
            if meta["label"] != label or meta.get("source_sha256") in digests:
                continue
            try:
                photo = validate_upload(Path(path).read_bytes(), path.name, settings)
                with Image.open(BytesIO(photo.original)) as image:
                    similar = near.matches(fingerprint(image))
                if photo.digest in digests or similar:
                    continue
            except (OSError, ValueError):
                continue
            examples.append(Reference(photo, label, "Verified training comparison", meta))
            digests.add(photo.digest)
            break
        if len(examples) == 4:
            break
    return tuple(examples)

"""Compact research context and local, verified reference-pool access."""

import json
from bbc_service import bbc_reference
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).parent / "knowledge"
STANDARD = "Standard Gemini"
GROUNDED = "Research-Enhanced Gemini"
FEW_SHOT = "Few-Shot Gemini"
TUNED = "Fine-Tuned Gemini"
METHODS = (STANDARD, GROUNDED, FEW_SHOT)
CLASSES = ("Unripe", "Underripe", "Ripe", "Flower", "Abnormal")


@lru_cache
def read_knowledge(name: str) -> dict:
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def research_context() -> str:
    paper = read_knowledge("oil_palm_research.json")
    rules = read_knowledge("classification_rules.json")
    classes = "\n".join(
        f"{row['label']} ({row['source']}): {row['definition']} {row['example']} {row['confusions']}"
        for row in paper["classes"]
    )
    return "\n".join([
        f"Research source: {paper['authors']}, DOI {paper['doi']}.",
        classes, *paper["limitations"], *rules["classification"], *rules["references"],
        *(f"Field guidance ({row['source']}): {row['rule']} {row['limitation']}"
          for row in read_knowledge('agricultural_rules.json')['rules'] if row['status'] == 'source-reviewed'),
    ])


RESEARCH_OUTPUT = """
Return research_classification as Unripe, Underripe, Ripe, Flower, Abnormal,
or unknown. Research class and app health, maturity and harvest fields are
separate. Flower is not a fruit maturity class: withhold fruit-specific
predictions for a visible inflorescence without developed bunches. For
multiple incompatible classes, return unknown for the consolidated class.
Use research_evidence for target observation IDs that support the class.
Use research_supported_observations only for source-backed comparisons and
classification_limitations for unresolved evidence or domain limits.
Use reference_images_used only for supplied REF IDs actually used as
comparisons. Never cite reference images as target evidence.
"""


def verified_reference_files(directory: Path):
    """Read a converter-generated manifest; reject test, unverified and escaping paths."""
    manifest = directory / "reference_manifest.json"
    if not manifest.is_file():
        return
    for entry in json.loads(manifest.read_text(encoding="utf-8")):
        if entry.get("split") != "train" or entry.get("verified") is not True:
            continue
        if entry.get("taxonomy") == "bbc" and not bbc_reference(entry):
            continue
        if entry.get("label") not in CLASSES and entry.get("use_permitted") is not True:
            continue
        path = (directory / entry["file"]).resolve()
        if path.is_relative_to(directory.resolve()) and path.is_file():
            yield entry, path

def tuned_receipt(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        endpoint = data["endpoint"]
        match = re.fullmatch(r"projects/[a-zA-Z0-9_-]+/locations/(us|eu)/endpoints/[0-9]+", endpoint)
        if data["state"] == "JOB_STATE_SUCCEEDED" and data["base_model"] == "gemini-3.8-flash" and match:
            return data
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None

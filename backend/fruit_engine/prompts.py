"""Load independently versioned runtime instructions for each Gemini request."""

from pathlib import Path

PROMPT_VERSION = "6.3.0"
_ROOT = Path(__file__).with_name("runtime_prompts")
_CORE = {
    "subject_identification": "1.2.0", "visual_evidence": "1.1.0", "fruit_health": "2.1.0",
    "maturity_classification": "1.1.0", "pest_damage": "1.0.0", "disease_symptoms": "1.0.0",
    "harvest_readiness": "2.1.0", "harvest_timing": "1.0.0", "internal_seed_health": "1.0.0",
}
_OPTIONAL = {"bbc_timing": "1.0.0", "independent_verification": "1.1.0", "reference_selection": "1.0.0",
             "outdoor_grade": "1.1.0"}
_TITLES = {"fruit_health": "Fruit assessment", "harvest_readiness": "Harvest assessment"}


def prompt_versions() -> dict[str, str]:
    return _CORE | _OPTIONAL


def instruction(name: str) -> str:
    version = prompt_versions()[name]
    title = _TITLES.get(name, name.replace("_", " ").capitalize())
    return f"{title} (v{version})\n{(_ROOT / (name + '.md')).read_text(encoding='utf-8').strip()}"


def taxonomy_prompt(task: str | None) -> str:
    return instruction("outdoor_grade") if task == "outdoor_classification" else ""


def system_prompt(research_contract: str, grounding: str = "", *, verifying=False, references=False, bbc=False) -> str:
    names = [*_CORE]
    if references:
        names.append("reference_selection")
    if bbc:
        names.append("bbc_timing")
    if verifying:
        names.append("independent_verification")
    return "\n\n".join(part for part in (
        "Inspect visible oil-palm fruit and return JSON conforming to the supplied schema.",
        *(instruction(name) for name in names), research_contract.strip(), grounding,
    ) if part)

# Modular prompt upgrade checklist

This upgrade applies the eight supplied specifications in their numbered order. The existing [fruit-only screen traceability](fruit_intelligence_traceability.md) maps the Plantation Intelligence guide to the app. The research paper supplies five visual classes and scope limits. The field workflow supplies the date-entry and reinspection requirements. The illustrative 18-day mock value is excluded from prediction rules.

| Specification | Before | Implemented and verified |
| --- | --- | --- |
| 00 Start here | Existing Gemini, Streamlit and CPU image preparation | In-place upgrade with existing credentials, configuration and upload path. |
| 01 Fruit scope and schema | Structured visual findings, raw output and deterministic timing | Explicit flowering maturity state, per-result analysis mode and prompt versions, and fruit condition rules that separate health findings from maturity uncertainty. |
| 02 Model and pipeline | Static selector and three image modes | Account-backed listing and actual serving model display. Independent batch defaults for uploads. Selected region and optional overlap remain available. Verified current and historical views use separate evidence channels. |
| 03 Fruit instruction | Combined visual and harvest instruction | Versioned visual module checks the anatomy of openings, source identity, alternate interpretations, separate maturity and health, and kernel exposure. |
| 04 Harvest instruction | Timing in Python; model readiness could claim ready without a grading record | Versioned harvest module and backend readiness gate. Estimated days and dates remain Python outputs supported by applicable field evidence. |
| 05 Dashboard | Result cards alongside evidence and model controls | Fruit Details and Harvest Details cards, grouped-view previews, selectable batch comparison table, separate collapsed evidence and diagnostics, and a dedicated Model Performance tab. |
| 06 Dataset and evaluation | COCO split import, local-format catalog, verified labels and basic metrics | Local COCO root import, macro metrics, abnormal recall, explicit Unknown confusion column, and failed-target totals. Readiness and actual-harvest timing outcomes are measured separately. |
| 07 Acceptance | 40 offline tests before this change | 44 tests now pass. Streamlit verified the cards, serving model, no-estimate state, empty performance state and verified fixture metrics. |

## Verification on December 11, 2026

- The local Streamlit health endpoint returned `ok` on port 8501.
- The developer API listed Gemini 4 Hydrogen, 3.8 Flash, 3.6 Flash, 3.5 Flash-Lite and 3.1 Flash-Lite for generation. The list establishes account-visible IDs. Each model's actual image request and quota remain separate checks.
- Gemini 3.5 Flash-Lite accepted the two instruction modules and the structured image schema with high thinking and high media resolution. It returned `already_harvested`, with both readiness and estimated time shown as `not_applicable`. The response took 14.89 seconds and reported 7,007 total tokens for this single fixture. Validation flagged inconsistent cavity evidence, weak maturity support, and normal detachment or cut-stalk evidence cited as damage. The app preserved the response and review findings. [Public harvested-photo fixture](https://commons.wikimedia.org/wiki/File:Palm_Fruit_Bunches.jpg)
- Gemini 4 Hydrogen's explicit request timed out at about 91 seconds. The app reported the failure without substituting another model.
- The official V3 archive still needs a verified local copy and provenance. The supplied local export has unverified source identity and does not provide verified pest, kernel or longitudinal labels. The import fixture verifies the path and format flow. No held-out field accuracy, comparative model ranking or harvest-timing error has been established. No training ran. [Official dataset record](https://doi.org/10.57760/SCIENCEDB.12647) · [Research paper](https://doi.org/10.1038/s41597-025-05227-x)

## Files changed

| Area | Files |
| --- | --- |
| Runtime modules | `runtime_prompts/fruit_health.md`, `runtime_prompts/harvest_readiness.md`, `prompts.py` |
| Gemini and backend | `analysis_pipeline.py`, `gemini_service.py`, `schemas.py`, `validation_service.py`, `fruit_intelligence.py`, `export_service.py` |
| Dashboard and evaluation | `app.py`, `fruit_ui.py`, `performance_ui.py`, `evaluation_service.py` |
| Dataset import | `gemini_tuning/dataset.py`, `gemini_tuning/validate_dataset.py`, `gemini_tuning/prepare_dataset.py` |
| Tests | `tests/test_performance.py`, `tests/test_fruit_intelligence.py`, `tests/test_research.py`, `tests/test_workflow.py` |
| Documentation | `README.md`, `docs/modular_prompt_upgrade.md` |

Reproduce the deterministic checks with `python -B -m unittest discover -s tests` using the project virtual environment. Open the README for the exact Streamlit startup and dataset import commands.

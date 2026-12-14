# Fruit Intelligence V5 verification

## Implementation

- The fruit, harvest and BBC prompts are modular. Prompt 5.1.0 adds a task-specific Outdoor grading module after a five-example V5.0.0 check exposed a bias toward Ripe. Normal image analysis keeps the fruit and harvest instructions separate from development specifications.
- Result cards use validated maturity and harvest status. Colour-only maturity can remain provisional. Unknown attachment prevents unconditional harvest readiness. Independently verified field timing can still appear with a condition. BBC horizons require permitted training references, matching source IDs and current-image evidence. Exact days and window endpoints remain null for a BBC-only estimate.
- The app supports local COCO boxes, YOLO-format text boxes, verified CSV labels and split/class folders. The Model Performance form prepares neutral target filenames, keeps labels local, groups results by model and setup, and saves a checkpoint for each attempted target. Saved development metrics have a separate section.
- [Harvest rules](08_BBC_HARVEST_ESTIMATION.md) · [Agricultural knowledge](09_AGRICULTURAL_KNOWLEDGE.md) · [Reference selection](10_REFERENCE_IMAGE_SELECTION.md) · [Imported evaluation](11_AUTOMATED_DATASET_EVALUATION.md)

## Observed image regressions

| Input | Gemini 3.5 Flash-Lite result |
| --- | --- |
| User image t8.jpeg, matched against the exported image ID | Unripe (provisional). Attachment unknown. Final readiness requires inspection. No numeric timing. |
| User image t5.jpg, matched against the exported image ID | Ripe (provisional). Attachment unknown. Final readiness requires inspection. No numeric timing. Invalid evidence IDs were flagged. |
| Published feeding-damage example, Figure 3 | After a temporary API error, both primary and independent runs described visible feeding damage and reported unhealthy fruit. The passes differed on attachment and detachment and had evidence limitations. The app retained the disagreements and required inspection. |

The public feeding-damage photograph was an image regression fixture. It was excluded from metric calculations and reference libraries. [Published example](https://theplanter.com.my/wp-content/uploads/2022/09/Application-Methods-of-Coumatetralyl-Baits-to-Control-Rattus-rattus-diardii-in-High-Infestation-Areas-March-2021.pdf#page=4)

## Measured development checks

The five independently labelled examples came from the Outdoor mirror's published training split, with one example per class. Their source row IDs were separate from the ten reference samples and perceptual similarity checks screened obvious duplicates. The protocol did not establish source-bunch independence. Prompts did not contain their ground truth and supplied no reference images. The second run reused all five images after prompt refinement and cannot estimate held-out accuracy.

| Model and prompt | Correct / evaluated | Accuracy | Macro F1 | Coverage |
| --- | ---: | ---: | ---: | ---: |
| Gemini 3.5 Flash-Lite / 5.0.0 | 2 / 5 | 40% | 28.0% | 100% |
| Gemini 3.5 Flash-Lite / 5.1.0 | 3 / 5 | 60% | 53.3% | 100% |

Version 5.1.0 corrected Empty and Overripe on the five development images. It called the Damaged example Overripe and regressed on the Unripe example, calling it Damaged. The sample is too small and reused for deciding which Gemini model is best. [Outdoor source and label provenance](https://pubmed.ncbi.nlm.nih.gov/39071971/)

The account listed Gemini 4 Hydrogen, Gemini 3.8 Flash, Gemini 3.6 Flash, Gemini 3.5 Flash-Lite and Gemini 3.1 Flash-Lite for generation. High thinking and high media resolution were used in the live runs. A generation listing alone does not guarantee successful multimodal handling or available quota. In the matched two-image Damaged/Ripe check, 3.5 Flash-Lite scored 1/2 and 3.6 Flash scored 0/2 with one abstention. Hydrogen reached quota and 3.8 Flash returned a temporary service error on the first image, so their remaining requests were skipped.

## Dataset access and limits

| Source | Obtained and usable |
| --- | --- |
| Outdoor Oil Palm Fruit Ripeness | Ten attributed training references and five separate exploratory images from the CC BY 4.0 mirror. The original large archive and its official holdout were not downloaded. |
| SawitMVC | Verified 2.42 GB archive metadata and CC BY-NC 4.0 licence. The archive was not imported. All four BBC classes passed offline fixtures. Independent live BBC performance requires permitted reference and validation images. |
| Ordinal Ripeness | Verified CC BY 4.0 record and published archive checksum. The file service presented a browser challenge; the archive was not obtained. |
| ScienceDB five-class research | Existing reference rules and import paths were retained. The local preprocessed export remains distinct from a verified official release. |

Exact-day error remains unevaluated without verified outcome dates and supported forecasts. No training or external model was added.

## Tests and paths

49 automated tests passed, covering raw response retention, conditional date arithmetic, BBC horizons, annotation crops, independent label checks and checkpoint restoration. Streamlit smoke testing verified the harvest fields, provisional status, inspection disposition and dataset evaluation form. The local health endpoint returned `ok`.

| Area | Updated paths |
| --- | --- |
| Prompts and knowledge | `prompts.py`, `runtime_prompts/fruit_health.md`, `runtime_prompts/harvest_readiness.md`, `runtime_prompts/bbc_timing.md`, `runtime_prompts/outdoor_grade.md`, `knowledge/agricultural_rules.json`, `research_service.py` |
| Analysis and reporting | `analysis_pipeline.py`, `bbc_service.py`, `schemas.py`, `validation_service.py`, `harvest_time.py`, `fruit_intelligence.py`, `export_service.py` |
| UI and evaluation | `app.py`, `fruit_ui.py`, `performance_ui.py`, `evaluation_service.py`, `labelled_dataset.py`, `dataset_eval_ui.py`, `gemini_tuning/prepare_references.py` |
| Verification | `tests/test_v5.py`, `tests/test_fruit_intelligence.py`, `evaluation/results/v5_outdoor_pilot.json`, `evaluation/results/v51_outdoor_development.json`, `evaluation/results/v51_outdoor_model_checks.json` |
| Operator docs | `README.md`, `docs/08_BBC_HARVEST_ESTIMATION.md`, `docs/09_AGRICULTURAL_KNOWLEDGE.md`, `docs/10_REFERENCE_IMAGE_SELECTION.md`, `docs/11_AUTOMATED_DATASET_EVALUATION.md`, `docs/v5_verification.md`, `.gitignore` |

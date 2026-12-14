# Fruit Intelligence V6

## Changes

V5 used the same harvest/readiness state to drive unrelated review and treated any stalk conflict as physical uncertainty. For the supplied T2 result, E4 described a visible cut face. E5 described the same cut with an incorrect connection tag. V6 validates the visual statement behind each cited observation. A visible cut supports an already-harvested status and keeps readiness and timing not applicable. Postharvest health review and disputed maturity remain separate.

The backend replays weak colour-based calls as provisional, withholds maturity where substantial fungal/rot evidence obscures intact indicators, and withholds natural-detachment claims that lack evidence of fully detached fruitlets. It preserves raw text, validation reasons grouped by field, and primary and independent responses. A clean cut does not imply physical damage. No dates are generated from RGB alone.

The V6 prompt files have independent versions and concise responsibilities. The main image request includes subject, visual evidence, fruit health, maturity, pests, disease, harvest status/readiness, time limits and internal seed. BBC, reference comparisons, independent verification and dataset-specific grades load only when relevant. Verification sees the original and targeted or overlapping detail crops, with no prior classification in a single-view request. An optional verification model uses its own requested and reported serving IDs.

For distinguishable multiple bunches in one photo, the pipeline checks original-image source ID, normalized bounds, pixel size and overlap, then runs a separate assessment per valid crop. Crops keep an original source image ID and pixel rectangle. Scene-level maturity is withheld. Collage panels are not automatically split into separate physical bunches. If automatic localization fails, the manual mode isolates the selected region. Independent evaluations continue to operate on pre-cropped, labelled regions rather than splitting evaluation targets.

## Datasets and measured performance

| Source | V6 availability and use |
| --- | --- |
| SawitMVC | Staged 16 independently labelled crops from the authors' mirror. Eight training, four validation, four test. Each partition covers B1, B2, B3 and B4. Crop boxes were checked against the published YOLO-format text and per-bunch JSON annotations. Published split assignments and group IDs are preserved. The CC BY-NC 4.0 material is disabled for Gemini reference and preset evaluation use until applicable permission is confirmed. No BBC model accuracy is claimed. [Official record](https://zenodo.org/records/20336323) · [Authors' mirror](https://huggingface.co/datasets/ULM-DS-Lab/SawitMVC) |
| Outdoor ripeness | Ten previously acquired independently labelled CC BY 4.0 training references remain eligible. V6 records exact IDs by request. A new official-archive sample was not retrieved because the metadata request timed out. The tiny V5.1 development results remain labelled as development history. [Outdoor dataset](https://huggingface.co/datasets/Project-AgML/oil_palm_fruit_ripeness_classification) |
| Ordinal ripeness | CC BY 4.0 metadata verified earlier. The archive download was blocked by the provider's browser challenge. No ordinal photographs are claimed as integrated. [Ordinal record](https://data.mendeley.com/datasets/424y96m6sw/1) |
| ScienceDB research data | The five-class COCO importer and reference labels remain supported. The distinct local preprocessed export still lacks official archive identity and independent provenance. Its generic abnormal labels are not pest/fungal ground truth. [Official dataset record](https://doi.org/10.57760/SCIENCEDB.12647) |

Model Performance supports COCO, YOLO-format text, verified CSV and class folders. Unknown predictions remain in coverage and recall. MAE/RMSE remain unevaluated without verified readiness outcomes and valid exact-day estimates. The seven supplied images are qualitative regressions. A model ranking requires independent held-out health and maturity labels. No training ran.

The Gemini account listed 3.1 Flash-Lite, 3.5 Flash-Lite, 3.6 Flash, 3.8 Flash and 4 Hydrogen for generation. Generation metadata does not guarantee service availability on a given multimodal request. No model is silently substituted.

## Verification files

- `evaluation/results/v6_v5_export_replay.json` contains the seven earlier exports replayed through V6 checks without a new Gemini request.
- `evaluation/results/v6_supplied_regressions.jsonl` records primary and independent requests when available, exact reference IDs, crop coordinates, and raw output for the seven hash-matched original photographs.
- `evaluation/results/v6_stronger_model_checks.jsonl` records explicitly requested Gemini 3.6 Flash attempts on the supplied qualitative sample.

## Observed December 11 verification

| Case | Live V6 observation |
| --- | --- |
| T1 | Gemini 3.5 Flash-Lite returned provisional ripe, attached and requires inspection. No harvest date or unconditional approval. |
| T2 | Gemini 3.5 Flash-Lite returned already harvested. Readiness and timing were both not applicable, with postharvest inspection flagged separately. |
| T3 | Gemini 3.5 Flash-Lite marked the scene as multiple bunches, withheld consolidated maturity and generated two validated region requests. Both region analyses encountered a temporary service error. No confirmed damage finding. |
| T4 | Gemini 3.6 Flash returned white/grey fungal-like growth and unknown maturity. Its output does not establish a pathogen. Flash-Lite encountered temporary errors. |
| T7 | Gemini 3.6 Flash reported retained fruitlet walls, circular tissue loss and missing mesocarp. Validated detachment was unknown and readiness required inspection. The collage was not counted as separate bunches. Flash-Lite encountered temporary errors. |
| T8-A | Both live Flash-Lite attempts failed with temporary service errors. Replaying the earlier export yielded provisional unripe with unknown attachment and requires inspection. |
| T8-B | Full-scene requests on Flash-Lite and 3.6 Flash and two explicit manual crop requests on Flash-Lite failed with temporary service errors. The old consolidated maturity was withheld on replay. Separate bounded region analysis is covered by deterministic tests. |

References genuinely reached successful Gemini requests. Flash-Lite used four licensed examples on T1 and T3 and five **unique** examples across T2's stages. Gemini 3.6 Flash used four on T4 and T7. Up to four references are sent per request. These were general labelled fruit-grade examples. The app has no independently verified reference images for rodent species, insect species or confirmed fungal disease.

Gemini 3.6 Flash succeeded on T4 and T7 and returned service errors on T2 and T8-B. The differences in availability and lack of verified field labels prevent a model ranking. No exact harvest window had sufficient evidence in these photographs.

55 automated tests passed. The Streamlit smoke verified the dashboard and region/reference controls. The staged SawitMVC import was checked separately for crop and published group provenance. `evaluation/results/v6_targeted_retries.jsonl` preserves the smaller-input and manual T8-B retries.

## Modified files

- Runtime: `prompts.py`, `runtime_prompts/{subject_identification,visual_evidence,fruit_health,maturity_classification,pest_damage,disease_symptoms,harvest_readiness,harvest_timing,internal_seed_health,independent_verification,reference_selection}.md`.
- Pipeline and validation: `analysis_pipeline.py`, `schemas.py`, `gemini_service.py`, `field_validation.py`, `validation_service.py`, `region_service.py`, `reference_service.py`, `export_service.py`, `config.py`, `gemini_tuning/import_sawitmvc.py`.
- UI and evaluation: `app.py`, `dataset_eval_ui.py`, `performance_ui.py`.
- Tests and operations: `tests/test_v6.py`, `tests/test_workflow.py`, `README.md`, `.env.example`, this document and the V6 verification outputs.
- Dataset sample: `prepared/sawitmvc-sample` includes attribution, provenance, crop files and published partition labels.

## Start the app

```powershell
Set-Location -LiteralPath 'C:\Users\prasa\OneDrive\Desktop\projects\Palm tree'
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
```

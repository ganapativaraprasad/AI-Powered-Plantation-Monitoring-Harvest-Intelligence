# Fruit Intelligence implementation and traceability

The Plantation Intelligence UI Mock Screens Flow Guide provides fruit workflow requirements. The oil palm research paper provides visual classification context. Screen figures such as 18 days are illustrative and supply no timing thresholds.

## Fruit-only requirements

| Document | PDF page | Screen or figure | Fruit requirement | Previous implementation | Implementation |
| --- | --- | --- | --- | --- | --- |
| Plantation Intelligence UI Mock Screens Flow Guide | 4–5 | Supervisor Overview | Show fruit check and readiness | Findings cards and preliminary readiness | Condition and harvest readiness cards with evidence and review status |
| Same guide | 6–7 | Area context and Close View Upload | Upload clear close views and retain date and location references | Image upload, previews and selectable crops | Optional bunch, tree, section, area and capture-date entries per target |
| Same guide | 8 | Processing | Show real image processing progress | Request and batch progress | Retained with request estimates that account for historical media and separate verification passes |
| Same guide | 9 | Fruit analysis result | Show fruit condition, estimated days remaining and attention | Detailed health and maturity cards | Fruit condition, Ready in about, suggested window and attention cards |
| Same guide | 10 | Fruit results and review | Explain health, early ripening and pest signs, surface cases for review | Health, pest evidence and review flags | Independent summaries, verified-context gate for early ripening, and review status |
| Same guide | 12 | Harvest status | Show Ready for Harvest, Under Review and Not Ready | Model readiness plus validated disposition | Application-owned candidate statuses with Check, Not Applicable and Unknown where needed |
| Same guide | 14 | Fruit Check summary | Group findings and show reinspection | Evidence, image suggestions and recommendations | Review card with recheck reason, inspection action and reinspection date |
| Same guide | 15 | Suggested harvest time | Show a date range separate from the reinspection date | No timing calculation | Verified rule or verified readiness date yields deterministic days and calendar dates |
| Same guide | 16 | Planned and approved harvest | Keep planning and final approval separate | Preliminary readiness only | Read-only future review metadata in the reports, with proposed and approved dates initially empty |
| Oil palm research paper | 1–2, Fig. 1 | Dataset classes | Recognize Unripe, Underripe, Ripe, Flower and Abnormal | Research-Enhanced Gemini, classification rules and verified few-shot examples | Expanded guidance keeps research classes, fruit health, visible development and maturity separate |
| Oil palm research paper | 4, Fig. 4 and 7 | Image scale and collection scope | Account for layout, visibility and field collection limits | Quality checks, crops and evidence per image | Explicit visibility and uncertainty fields. Limited evidence triggers inspection or an unknown assessment |

Closely related fruit outputs are an individual report and batch comparison, CSV/JSON exports, image and crop provenance, and raw Gemini responses with model, tokens, timing, retries and validation warnings. The workflow supports single images, views of one bunch, and independent batches.

## Previous and new fields

| Area | Retained | Added or extended |
| --- | --- | --- |
| Identification and visibility | Image ID, filename, species, subject type, image quality, quality issues, limitations | Bunch ID, fruit visibility, capture and analysis dates, optional field location IDs and previous-view provenance |
| Exterior assessment | Visible health, abnormalities, physical damage, severity and evidence | Fruit condition and fruit check, surface condition, discoloration, health evidence, damage types, fungal and rot observations, suggested inspection, and attention reasons and priority |
| Development and maturity | Maturity, research class, detachment and cited observations | Development stage, colour description, ripening condition and its field basis, maturity limitations |
| Harvest readiness | Attachment, readiness, evidence and backend disposition | Requires inspection as a structured readiness value, suitability, preliminary candidate status, harvest action and limitations |
| Timing | — | Days remaining, lower and upper bounds, suggested date, window start and end, reinspection date, progression, basis, uncertainty and limitations |
| Internal assessment | Exposure, internal health, visible abnormalities and limitations | Kernel condition and visible internal-tissue damage |
| Review | Expert review flags, multiple-image conflicts and recommendations | AI review status, recheck reasons and inactive supervisor/manager fields for future integration |
| Evaluation and export | Labelled classification metrics, report exports and request telemetry | Verified actual harvest dates, paired MAE/RMSE in days, all new fruit outputs in CSV and JSON |

## Application rules

- **Good** requires apparently healthy fruit, adequate visibility, good image quality and no validation flags. **OK** describes an apparently healthy visible surface with weaker coverage, quality or unresolved validation. **Needs Attention** reflects visible abnormalities, pest signs, disease symptoms, supported suspect ripening or moderate to severe damage. **Unknown** covers inadequate fruit visibility, uncertain identity, flowering structures and undetermined health. These labels are independent of maturity, and visible surface assessment cannot establish absence of hidden disease.
- A model prediction of early or irregular ripening requires verified criteria, dated same-bunch history, or a comparable verified observation. Abnormal cavities and ambiguous empty sites trigger inspection when the distinction from fruitlet detachment is unsupported. Severity applies to visible abnormalities. A clean stalk cut alone does not support a damage finding. Unexposed kernels stay unknown.
- The estimate uses the recorded capture date and a documented expert-verified readiness record or duration interval anchored to flowering, pollination or an earlier documented stage of the same bunch. Python derives the date range, its midpoint and days remaining. Dates can be withheld when inputs conflict, dates have passed, or a candidate needs inspection. A same-day zero requires an explicit matching readiness record. A ripe image by itself leaves timing unknown. Harvested fruit and flowering structures show Not Applicable.
- Planned reinspection can be supplied by the user. When an unresolved finding needs inspection and there is no documented reinspection date, the app recommends inspection on the assessment date. This is an action to verify evidence, with no implied biological growth interval.
- The AI review status is preliminary. Supervisor fields are initially `not_reviewed` or null. Manager decision is initially `pending` with no approved date. These fields are generated by the app and kept outside Gemini's prediction schema.

## Verification and data still needed

The local suite passed 40 tests, including harvest-time evidence gates, exact calendar arithmetic, already-harvested and ambiguous inputs, retained raw output, independent maturity and health results, kernel exposure, suspected feeding cavities, multi-view evidence and date-paired metrics. These tests use generated images and deterministic model fixtures.

The supplied YOLOv8 export is imported using a configurable directory argument and displayed from `PALM_DATASET_ARTIFACTS`. Its local audit found 12,569 images and 21,825 labelled boxes. Split and count differences prevent treating it as a verified copy of the official release or as a source-independent validation set. The pilot uses the supplied class labels and contains 215 crops. Commercial field accuracy requires independently verified maturity and health labels, images with confirmed damage causes, evidence of grouping by tree and recording session, longitudinal bunch observations by variety and site, and actual harvest dates with local grading records. Report MAE and RMSE only for paired forecasts with verified outcomes. Google-managed fine-tuning has not been run.

### Streamlit and live Gemini checks

The local Streamlit health endpoint responded successfully. A fixture-driven Streamlit test rendered the result cards, the insufficient-evidence state and the export controls, then saved field observations for the selected target.

The API model listing included Gemini 4 Hydrogen and Gemini 3.5 Flash-Lite for generation. The live tests selected the stated models explicitly and used high thinking and high media resolution. Account availability and the selected settings remain independent of the model listing.

| Public fixture | Live observation on December 10, 2026 |
| --- | --- |
| Harvested palm bunch pile | Gemini 3.5 Flash-Lite returned already harvested. The app displayed Not Applicable for readiness and timing. Validation flagged thin maturity evidence, ambiguous detachment evidence and missing cited health evidence. |
| On-palm fruit photograph | Gemini 3.5 Flash-Lite and Gemini 3.8 Flash returned a temporary service error. Gemini 4 Hydrogen hit quota. |
| Published old feeding damage, Figure 3 | The same service and quota errors blocked a current response. The automated regression covers cavities within retained fruitlets and ambiguous sockets separately. Live performance on this fixture and the remaining requested classes is unverified for this version. |

These outcomes provide no field accuracy score. [On-palm fruit photograph](https://commons.wikimedia.org/wiki/File:Ripe_Oil_Palm_Fruits_on_a_Palm_Tree_(Elaeis_guineensis).jpg) · [Harvested bunch pile](https://commons.wikimedia.org/wiki/File:Palm_Fruit_Bunches.jpg) · [Published feeding-damage image](https://theplanter.com.my/wp-content/uploads/2022/09/Application-Methods-of-Coumatetralyl-Baits-to-Control-Rattus-rattus-diardii-in-High-Infestation-Areas-March-2021.pdf#page=4)

## Implementation files

- New modules: `harvest_time.py`, `fruit_intelligence.py`, `fruit_ui.py`.
- Updated application modules: `app.py`, `analysis_pipeline.py`, `prompts.py`, `schemas.py`, `validation_service.py`, `evaluation_service.py`, `export_service.py`.
- Updated source context: `knowledge/oil_palm_research.json`.
- Tests: new `tests/test_fruit_intelligence.py` and updated `tests/test_research.py`, `tests/test_workflow.py`.
- Operator documentation: `README.md` and this traceability guide.

Research sources: [Suharjito et al., Scientific Data, 2025](https://doi.org/10.1038/s41597-025-05227-x) and [Science Data Bank dataset record](https://doi.org/10.57760/SCIENCEDB.12647).

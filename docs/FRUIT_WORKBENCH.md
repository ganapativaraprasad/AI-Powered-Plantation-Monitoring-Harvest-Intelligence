# Oil Palm Fruit Intelligence

A local Streamlit R&D dashboard for inspecting visible oil palm fruit evidence with Gemini. Confirm agricultural findings against expert observations and local grading criteria.

## Run on Windows

Use Python 3.11 or later. The existing Palm tree installation already has a virtual environment. For a fresh installation, run:

```powershell
# Start in the repository root.
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
if (-not (Test-Path -LiteralPath backend/.env)) { Copy-Item backend/.env.example backend/.env }
```

Set your Gemini Developer API key in the ignored `backend/.env` file on fresh installations. Start the app from PowerShell.

```powershell
# Start in the repository root.
.\.venv\Scripts\python.exe -m streamlit run backend/fruit_engine/app.py --server.address 127.0.0.1
```

Open [http://127.0.0.1:8501](http://127.0.0.1:8501).

## Configure

The default request model is Gemini 4 Hydrogen (`gemini-4-hydrogen`). The model selector also offers Gemini 3.8 Flash, 3.6 Flash, 3.5 Flash-Lite, and 3.1 Flash-Lite. Use **Advanced Gemini settings → Check Gemini model access** to refresh the account's generation listing. Successful image analysis provides separate confirmation for that model and its applied settings. Each report records the requested model and the API-reported serving model when available. [Gemini models](https://aistudio.google.com/docs/models/gemini-4-hydrogen)

| Setting | Default |
| --- | --- |
| `GEMINI_MODEL` | `gemini-4-hydrogen` |
| `GEMINI_FALLBACK_MODEL` | `gemini-3.8-flash` |
| `GEMINI_THINKING_LEVEL` | `high` for the accuracy-focused profile |
| `GEMINI_MEDIA_RESOLUTION` | `high` |
| `MAX_UPLOAD_IMAGES`, `MAX_IMAGE_SIZE_MB` | 20 images, 20 MB per image |
| `MAX_IMAGE_MEGAPIXELS`, `MAX_ANALYSIS_SIDE` | 48 MP input, 4,096 px analysis edge |
| `MAX_RETRIES` | 2 transient retries |
| `GEMINI_RPM`, `GEMINI_RPD` | Model-specific local defaults unless overridden |
| `GEMINI_TPM` | 250,000 estimated input tokens per minute |

Environment variables take precedence over `backend/.env`. Existing root `.env` values are used as a fallback. The backlog runs serially. Limits in the dashboard are editable local guardrails, and usage only covers requests made by the current app process. Estimated input tokens are reconciled with reported prompt tokens when available. Availability and quota remain account-dependent.

## Analyze

1. Upload one or more JPEG, PNG, or WebP images. The app retains originals in the current browser session, validates their contents, and shows a quality preview. Preprocessing uses Pillow for orientation and image statistics. Low edge detail, brightness, and resolution are approximate quality indicators. Gemini assesses subject visibility.
2. Pick single image, multiple views of one bunch, or independent batch. Use the image gallery and selection to control which files are analyzed. Exact duplicate files are identified by SHA-256.
3. Pick a profile. Standard defaults to one pass and medium thinking. Accuracy-focused defaults to high thinking and high media resolution where supported. Enable inspection crops for a focused check when you need more detail. Deep uses the model's highest documented thinking level, overlapping crops by default, and an independent second pass. Editable crop percentages apply to every selected target in that run. Full images accompany crops; every crop maps to its parent and original pixel coordinates.
4. Optionally upload and select up to four expert-verified reference examples per request. The app labels reference evidence separately and retains the selected reference records with the result.
5. Start analysis. One small multi-view group shares a request. Large groups are split, with a synthesis pass based on the preserved view evidence. Large request payloads use the Gemini Files API. The app attempts cleanup after each request; Files API assets expire server-side. Inline payload size and token estimates are conservative. [Gemini Files API](https://aistudio.google.com/docs/files)
6. Review results for evidence IDs, source regions, conflicting observations, limitations, per-request timing and usage, and raw responses. Invalid or contradictory model output is preserved with validation flags. The separate harvest disposition requires inspection when a positive readiness prediction is flagged for review. Cancel stops queued work and waiting retries; an in-flight call may finish. Retry failed items from Results using the current sidebar settings.

## Fruit Intelligence

Use **Analyze** to upload your images and choose one image, several views of the same bunch, or independent batch. Expand **Field observations and harvest timing** to save context separately for each target. Capture date, bunch ID and location references are optional. To use dated history, verify the bunch ID and enter both observation dates. A timing rule requires its source, the applicable anchor date, both day bounds and field confirmation. You can also record a verified ready-on date from the assessment day.

Open **Results** for the condition, maturity, harvest readiness, **Ready in about**, suggested date range and inspection cards. The result details include per-image and crop evidence, limitations and the raw Gemini response. Download either one result or the batch as CSV or JSON. The batch comparison shows each target's identifier, status, condition, stage, days or uncertainty, window, attention and validation flags.

When timing evidence is missing, the cards show **Insufficient evidence to estimate** and may request a recheck. Dates and days come from field records and a deterministic calculation. A ripe assessment alone cannot establish remaining days. Harvested fruit shows **Not applicable** for timing. Review status is preliminary. Future approval fields are read-only and empty until a workflow is implemented.

Runtime prompts are maintained separately in [Fruit assessment](../backend/fruit_engine/runtime_prompts/fruit_health.md) and [Harvest assessment](../backend/fruit_engine/runtime_prompts/harvest_readiness.md). The app runs both in one structured Gemini request and versions them independently in exports. For the screen requirements and field rules, see [Fruit Intelligence traceability](fruit_intelligence_traceability.md). For this upgrade's verification, see [Modular prompt upgrade checklist](modular_prompt_upgrade.md).

## V6 fruit evidence and individual bunches

V6 adds localized bunch analysis, targeted second-pass close-ups, optional separate verification-model selection, field-specific review and automatic selection of permitted training references. Use **Advanced Gemini settings → Selected region → Analyze only the selected bunch region** if automatic localization cannot confidently separate the subjects. The app records original-image IDs and pixel rectangles in its JSON and exports child bunches as separate CSV rows. See [V6 verification and dataset status](v6_verification.md).

The staged SawitMVC sample uses publisher splits and the label files. To import a local copy of the official flat layout, run `.\.venv\Scripts\python.exe -m backend.gemini_tuning.import_sawitmvc --root 'C:\path\to\extracted\SawitMVC' --out 'prepared\sawitmvc-local'`. It is disabled for API reference and preset evaluation use by default. Set `PALM_SAWIT_DIRECTORY` to the output directory if you import another copy. Set `PALM_ALLOW_SAWIT_REFERENCES=true` only after confirming the licence or rights-holder permission applies. To evaluate other independently labelled data, use **Model Performance → Run an imported dataset evaluation**.

## V5 evaluation and harvest timing

See [V5 implementation and observed checks](v5_verification.md), [BBC estimation](08_BBC_HARVEST_ESTIMATION.md), [agricultural sources](09_AGRICULTURAL_KNOWLEDGE.md), [reference preparation](10_REFERENCE_IMAGE_SELECTION.md) and [automatic dataset evaluation](11_AUTOMATED_DATASET_EVALUATION.md).

## Evaluate and export

In **Model Performance**, select a session or benchmark run, model settings and task. Save independent expert labels or verified outcomes. Overall accuracy and class recall include unknown predictions and failed attempts as misses when labels exist. Covered-only accuracy and coverage are shown separately. Undefined class metrics display N/A and are omitted from the corresponding macro average. Timing metrics prefer field-confirmed readiness dates. Actual harvest dates have a separate outcome selector so harvest delays cannot silently count as readiness error. Run matched model comparisons under **Research tools → Benchmark**.

Results and benchmark exports include CSV and JSON. JSON includes raw responses and request telemetry. Evaluation and benchmark comparison have separate JSON exports. The reports are local to the browser session until downloaded.

## Tests

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s backend/fruit_engine/tests -v
```

Unit tests use synthetic images and deterministic Gemini responses to check application behaviour. Live smoke tests establish API compatibility and do not establish agricultural accuracy. Field inspection is required when harvest context is ambiguous, suspected feeding cavities or visible disease symptoms are present, or views disagree. An intact fruit image cannot establish internal kernel health or seed viability. Live testing found that a model could still mistake old feeding damage for normal empty sites; uncorroborated socket interpretations are now flagged for expert review. An independent pass can disagree and does not replace an inspection.

## Research customization

Choose **Research-Enhanced Gemini** in the sidebar to use concise, source-cited guidance from Suharjito et al. (2025). The model picker and image analysis modes are independent of this selector. Standard Gemini uses the same output schema and visual inspection prompt for a controlled comparison. Few-Shot Gemini adds selected expert-labelled images alongside the research context. The **Benchmark** tab compares methods with identical target images and a shared base model where possible. Enter independent labels in **Model Performance**. Unknown or failed predictions remain visible in the coverage and full verified accuracy metrics. The Abnormal recall calculation includes unknowns as misses.

The five research labels are Unripe, Underripe, Ripe, Flower, and Abnormal. Overripe remains an application-only maturity category. The paper provides no detailed disease, pest or kernel labels and no precise maturity thresholds. The [research notes](../backend/fruit_engine/knowledge/research_context.md) document Figure 1, field constraints and source attribution. The article is CC BY-NC-ND 4.0. Cropped article figures are not distributed or used as API examples.

### Obtain and audit the licensed dataset

The [official Science Data Bank V3 record](https://www.scidb.cn/en/detail?dataSetId=1ffae2c01b1b4af681e26eee2a23fdaa) lists an approximately 881 MB package. [DataCite](https://api.datacite.org/dois/10.57760/sciencedb.12647) identifies the dataset license as CC BY 4.0. The repository returned a permission-denied response to anonymous file access in this environment. The paper counts remain publication figures until the archive is available, extracted and audited.

For an extracted dataset with split folders, use the directory directly. `--root` expects one COCO JSON in each split folder (`train`, `validation` or `valid`, and `test`). Keep the dataset license/source record and verify the audit before using labels as ground truth.

```powershell
.\.venv\Scripts\python.exe -m backend.gemini_tuning.validate_dataset --root 'C:\path\to\extracted-v3'
.\.venv\Scripts\python.exe -m backend.gemini_tuning.prepare_dataset --root 'C:\path\to\extracted-v3' --out 'prepared\official-v3-pilot'
```

Use the COCO JSON and image directories for each split for layouts that need explicit overrides. The script defaults each image directory to the corresponding JSON directory. Pass `--train-images`, `--validation-images`, or `--test-images` for separate image directories. If source video/tree metadata is supplied, pass `--groups` with a CSV containing `split,file_name,group_id`. This rejects incomplete mappings and overlapping groups. Without provenance, exact image hashing and a local difference-hash comparison reduce leakage, while source-video independence remains unverified. The audit reports original and eligible image and annotation counts separately.

```powershell
.\.venv\Scripts\python.exe -m backend.gemini_tuning.validate_dataset --train 'dataset\train\_annotations.coco.json' --validation 'dataset\valid\_annotations.coco.json' --test 'dataset\test\_annotations.coco.json'
.\.venv\Scripts\python.exe -m backend.gemini_tuning.prepare_dataset --train 'dataset\train\_annotations.coco.json' --validation 'dataset\valid\_annotations.coco.json' --test 'dataset\test\_annotations.coco.json' --out 'prepared\palm-pilot' --gcs-prefix 'gs://YOUR_BUCKET/palm-pilot'
```

These commands run locally on CPU. The pilot saves individual expert-annotated crops with source image and box provenance, train/validation JSONL, a test manifest, and a strictly training-split reference manifest. Training targets consist of the original five classes only. The converter does not manufacture disease, health, pest, kernel or harvest labels. Scan the audit for class coverage and inspect the crops before considering paid tuning. This reader expects COCO JSON, so an archive in another format first needs an expert-label-preserving COCO export.

To use the prepared licensed references in Streamlit, set `PALM_REFERENCE_DIRECTORY=prepared/palm-pilot` in `backend/.env` and select examples under **Analyze**. For an independently verified benchmark, preview the request count and then run the holdout comparison with the desired modes:

```powershell
.\.venv\Scripts\python.exe -m backend.gemini_tuning.evaluate_tuned_model --dataset 'prepared\palm-pilot' --model gemini-3.8-flash --few-shot --per-class 1 --out 'holdout-comparison.json'
.\.venv\Scripts\python.exe -m backend.gemini_tuning.evaluate_tuned_model --dataset 'prepared\palm-pilot' --model gemini-3.8-flash --few-shot --per-class 1 --out 'holdout-comparison.json' --run-live
```

### Google-managed supervised tuning

Google Cloud documents image supervised tuning for `gemini-3.8-flash`. The Gemini Developer API key used for current inference does not authorize a project-scoped Cloud tuning job. The managed path requires a Google Cloud project with billing and the Vertex AI API enabled, Application Default Credentials, a permitted GCS bucket and a US or EU multi-region tuning location. Grant the submitting identity Vertex AI permissions to create/read tuning jobs, normally Vertex AI User, and the uploader object creation permissions on the bucket. Ensure the tuning service agent can read the training input objects. Cross-project buckets or customer-managed service accounts may require additional IAM (including the documented Token Creator grant on a custom service account). The tuned prediction identity needs endpoint prediction permission.

Google's image tuning documentation lists a 20 MB limit per image and up to 30 images per example. The supervised tuning overview lists a 1 GB JSONL limit and its example recommends 100–500 examples for a pilot. As checked December 10, 2026, Google's public pricing table lists Gemini 3.8 Flash supervised tuning at US$0.01 per 1,000 training tokens. Training tokens are multiplied by epochs, and storage and tuned inference have separate pricing. Check the live pricing page and the project quota before approving any spend. [Google Cloud image tuning](https://docs.cloud.google.com/gemini/platform/models/capabilities/tuning/image) · [Tuning workflow](https://docs.cloud.google.com/gemini/platform/models/capabilities/tuning/supervised-tuning/use) · [Pricing](https://cloud.google.com/model-garden/pricing#model_tuning)

The following workflow requires an existing approved project and bucket. The create command shown is a preview. Submission requires the owner's approval and the explicit `--approved-submit` flag.

```powershell
gcloud auth application-default login
gcloud auth application-default set-quota-project YOUR_PROJECT
gcloud storage rsync --recursive 'prepared/palm-pilot/images/train' 'gs://YOUR_BUCKET/palm-pilot/images/train'
gcloud storage rsync --recursive 'prepared/palm-pilot/images/validation' 'gs://YOUR_BUCKET/palm-pilot/images/validation'
gcloud storage cp 'prepared/palm-pilot/train.jsonl' 'prepared/palm-pilot/validation.jsonl' 'gs://YOUR_BUCKET/palm-pilot/'
.\.venv\Scripts\python.exe -m backend.gemini_tuning.create_tuning_job --project YOUR_PROJECT --location us create --train gs://YOUR_BUCKET/palm-pilot/train.jsonl --validation gs://YOUR_BUCKET/palm-pilot/validation.jsonl
.\.venv\Scripts\python.exe -m backend.gemini_tuning.create_tuning_job --project YOUR_PROJECT --location us status --job projects/YOUR_PROJECT/locations/us/tuningJobs/JOB_ID --receipt backend/fruit_engine/gemini_tuning/tuned_endpoint.json
```

The status command writes an endpoint receipt only after Google returns a successful job. Streamlit offers **Fine-Tuned Gemini** when this receipt exists. Add `--tuned` to the holdout command to include the matching tuned endpoint. The tuned route currently accepts inline media only. Reduce crops, image scale or the view group if its payload exceeds the inline limit. Managed job submission, endpoint deployment and live endpoint compatibility still require approved cloud access.

## Dataset dashboard for the local export

The **Dataset** tab under **Research tools** displays image and object counts, split counts, class distribution, bounding-box previews, and an audit download. Use the gallery's split and class filters to review annotations. The **Object annotations** count includes every valid box, while **Images containing the class** counts an image once per class.

The supplied `preprocessed-ffb/yolov8` folder uses normalized text box coordinates and a class index in `data.yaml`. The importer reads those files with Python and Pillow. It writes a separate local catalog and pilot, preserving the source files. This folder's split counts differ from the paper. Archive identity, source-video grouping and label provenance remain unverified, and the resulting manifest records that status.

To import the same source into a fresh destination:

```powershell
.\.venv\Scripts\python.exe -m backend.gemini_tuning.import_yolo 'C:\Users\prasa\Downloads\preprocessed-ffb\yolov8' --out 'prepared\local-ffb-pilot'
```

Set `PALM_DATASET_ARTIFACTS` for a different output directory. If trusted source-video metadata is available, add `--groups` with the documented split, filename, and group columns. The local pilot creates crops and manifests. An explicitly selected GCS destination via `--gcs-prefix` also writes Gemini JSONL. Dataset verification and permission to share the export are separate from formatting it. Managed training still requires an approved Cloud project and job submission.

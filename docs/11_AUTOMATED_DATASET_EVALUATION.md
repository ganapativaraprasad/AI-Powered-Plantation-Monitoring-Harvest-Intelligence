# Automated dataset evaluation

In **Model Performance**, open **Run an imported dataset evaluation**. Supply a local extracted COCO, YOLO-format or class-folder directory, or an independently verified CSV manifest. Select task, validation or test split, models, prompt version and sample limit. The installed Gemini settings apply to each model. Candidate images and references are held fixed for comparison.

- CSV requires `file,split,label,verified`. Optional columns include `group_id,source_sha256,x,y,width,height`. Image paths are relative to the CSV folder. The box is in source pixels.
- COCO expects exactly one JSON per split directory and source images alongside it or in `images/`. Boxes are treated as individual fruit units. Group/video IDs in COCO image rows are honored.
- YOLO-format import reads per-split `images/` and `labels/` folders and requires original class names in numerical ID order. It parses annotation text only.
- Class folders use `split/class/image`. Only names supported by the chosen task are eligible.
- Source-path, group, SHA-256 and perceptual checks reduce leakage wherever provenance permits. Parent IDs can be carried in the CSV. Cross-view and cross-site independence remain unverified without matching provenance.
- Evaluation crops have neutral identifiers and filenames. Ground-truth labels stay local. Result checkpoints are written atomically per image and model under `evaluation/checkpoints/`. Resubmit the same dataset sample and inference setup to resume. Select **Retry failed examples from a previous run** to retry failures explicitly.

The dashboard reports sample distribution, macro and per-class metrics, coverage, false negatives and API failures from independent labels. Scores with no data remain unevaluated. Conditional forecasts and BBC classes are excluded from exact-day MAE/RMSE. The available version selector reflects the installed V5 prompt. Earlier prompts are not mixed into this benchmark.

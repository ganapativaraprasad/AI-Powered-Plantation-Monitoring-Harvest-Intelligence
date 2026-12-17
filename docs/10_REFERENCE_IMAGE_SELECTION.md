# Reference images and licences

The reference picker accepts verified uploaded examples and training-only libraries. Choose a category preset for up to four distinct labels, or select individual examples. The result shows how many were supplied in a completed Gemini request. Each dataset crop records original label, source ID, dataset, split, licence and verification status.

The Outdoor AgML source contributed ten CC BY 4.0 reference images, two each for Damaged, Empty, Overripe, Ripe and Unripe, from the published training split. They are stored at `prepared/outdoor-agml` with attribution. Outdoor labels stay independent of BBC and ScienceDB research labels. [Outdoor dataset card](https://huggingface.co/datasets/Project-AgML/oil_palm_fruit_ripeness_classification)

The SawitMVC archive is 2,424,693,849 bytes and the record specifies CC BY-NC 4.0. It was not imported into the app. Confirm authorized usage and rights before preparing references, including permission for commercial use when applicable. Keep independently designated training and holdout partitions. The CLI accepts dataset sources with explicit split folders and optional signed-off provenance. [SawitMVC dataset record](https://zenodo.org/records/20336323) · [NLM rights record](https://datasetcatalog.nlm.nih.gov/dataset?q=0002974458)

For confirmed local datasets, `python -m backend.gemini_tuning.prepare_references --help` shows the import options. Use only the original class order for YOLO-format annotations and keep held-out records outside reference libraries. A folder containing only one flat class partition needs a documented split before use in evaluation.

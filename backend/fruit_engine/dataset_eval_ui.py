"""Prepare and resume blind labelled evaluation runs in Streamlit."""

import json
from collections import Counter
from dataclasses import asdict, fields, replace
from functools import partial
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import streamlit as st

from analysis_pipeline import Result, Target, Task
from bbc_service import bbc_reference
from config import MODELS, AnalysisOptions
from evaluation_service import LABELS
from gemini_service import RequestLog
from harvest_time import HarvestContext
from labelled_dataset import FORMATS_UI, prepare_units, read_dataset
from prompts import PROMPT_VERSION
from research_service import FEW_SHOT, GROUNDED
from reference_service import load_examples, reference_catalog, sawit_root
from schemas import FruitAnalysis

CHECKPOINTS = Path(__file__).resolve().parents[2] / "evaluation" / "checkpoints"


def save_result(directory: Path, _task: Task, result: Result) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    name = sha256(f"{result.image_id}/{result.options.model}".encode()).hexdigest()
    final = directory / f"{name}.json"
    temp = directory / f'{name}-{uuid4().hex}.tmp'
    temp.write_text(json.dumps(result.as_record(), ensure_ascii=False), encoding="utf-8")
    temp.replace(final)


def restore_results(directory: Path) -> dict:
    result = {}
    for file in sorted(directory.glob("*.json")):
        data = json.loads(file.read_text(encoding="utf-8"))
        if data["prompt_version"] != PROMPT_VERSION:
            continue
        data["options"] = AnalysisOptions(**data["options"])
        data["harvest_context"] = HarvestContext.model_validate(data["harvest_context"])
        data["requests"] = [RequestLog(**row) for row in data["requests"]]
        for key in ("assessment", "verification"):
            data[key] = FruitAnalysis.model_validate(data[key]) if data[key] else None
        row = Result(**{f.name: data[f.name] for f in fields(Result) if f.name in data})
        result[(row.image_id, row.options.model, row.options.customization)] = row
    return result


def dataset_evaluation(state, settings, options, refs, active, start_job):
    with st.expander("Run an imported dataset evaluation"):
        with st.form("labelled-eval"):
            sawit = sawit_root(settings) / 'evaluation.csv'
            presets = ('Local files', 'SawitMVC staged sample') if sawit.is_file() else ('Local files',)
            dataset = st.selectbox('Dataset source', presets)
            location = st.text_input('Local dataset folder or CSV manifest', disabled=dataset != 'Local files')
            kind = st.selectbox("Annotation format", FORMATS_UI)
            task = st.selectbox("Dataset task", list(LABELS), format_func=lambda name: name.replace("_", " ").capitalize())
            names = st.text_input("YOLO class order, comma separated", help="Copy the original class names in numeric ID order.")
            split = st.selectbox("Evaluation split", ("test", "validation"))
            models = st.multiselect("Evaluation models", tuple(MODELS),
                                    default=[options.model] if options.model in MODELS else [])
            st.selectbox("Prompt version", (PROMPT_VERSION,))
            st.caption("Models use the same images, references, crops, thinking and media settings. Only the installed prompt version is selectable.")
            number = st.number_input("Maximum sample count", 1, 50, 5)
            use_refs = st.checkbox("Use the selected verified training reference images", value=options.customization == FEW_SHOT)
            confirmed = st.checkbox("I verified label provenance, split assignments and permission to use this dataset with Gemini")
            rerun_failed = st.checkbox("Retry failed examples from a previous run")
            clicked = st.form_submit_button("Start or resume evaluation", disabled=active)
        if not clicked:
            return
        if dataset == 'SawitMVC staged sample':
            if not settings.allow_sawit_references:
                st.warning('SawitMVC use is disabled. Confirm applicable permission before enabling it as described in the README.')
                return
            location, kind, task = str(sawit), 'CSV manifest', 'bbc_maturity_category'
        if not confirmed or not location.strip() or not models:
            st.warning("Enter a dataset, choose models, and confirm independent labels and usage permission.")
            return
        fixed_refs = (load_examples(tuple((row, path) for row, path in reference_catalog(settings) if bbc_reference(row)),
                                    (), settings) if dataset == 'SawitMVC staged sample' else tuple(refs) if use_refs else ())
        if (use_refs or dataset == 'SawitMVC staged sample') and (not fixed_refs or any(not ref.provenance or ref.provenance.get("split") != "train"
                                              or ref.provenance.get("verified") is not True for ref in fixed_refs)):
            st.error("Evaluation references must come from the verified training library.")
            return
        if task == "bbc_maturity_category" and not any(bbc_reference(ref.provenance) for ref in fixed_refs):
            st.warning("BBC evaluation needs permitted, separate BBC training examples. Select them before running.")
            return
        try:
            units = read_dataset(Path(location.strip()), kind, task, tuple(n.strip() for n in names.split(",") if n.strip()))
            chosen, skipped = prepare_units(units, split, int(number), settings, fixed_refs)
            if not chosen:
                st.error("No eligible, independently labelled samples were found for this task and split.")
                return
            options = replace(options, profile="Dataset evaluation", verify=False, tuned_endpoint=None,
                              customization=FEW_SHOT if fixed_refs else GROUNDED)
            request_spec = {
                "task": task, "split": split, "prompt": PROMPT_VERSION,
                "options": asdict(replace(options, model="matched benchmark")),
                "refs": [(ref.image.digest, ref.label, ref.provenance) for ref in fixed_refs],
                "samples": [(image.image_id, unit.label) for image, unit in chosen],
            }
            key = sha256(json.dumps(request_spec, sort_keys=True).encode()).hexdigest()[:14]
            run_id = f"{split}-{key}"
            directory = CHECKPOINTS / key
            records = restore_results(directory)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            st.error(f"Unable to prepare the dataset: {exc}")
            return
        labels = {image.image_id: {task: unit.label} for image, unit in chosen}
        info = {"dataset": Path(location).name, "split": split, "task": task,
                "sample_distribution": dict(Counter(unit.label for _, unit in chosen)),
                "skipped": skipped, "prompt_version": PROMPT_VERSION}
        state.setdefault("dataset_evaluation", {})[run_id] = {"labels": labels, **info}
        state["benchmarks"][run_id] = records
        st.session_state["labelled_performance_run"] = f"Benchmark · {run_id}"
        tasks = []
        for model in models:
            variant = replace(options, model=model)
            if options.thinking != "default" and variant.thinking_parameter is None:
                st.error(f"{model} does not support the selected thinking level. Choose a comparable shared setting.")
                return
            for image, _ in chosen:
                prior = records.get((image.image_id, model, options.customization))
                if not prior or (rerun_failed and prior.error):
                    tasks.append(Task(Target((image,)), variant, fixed_refs, analysis_mode="Dataset region",
                                      evaluation_task=task))
        if tasks:
            start_job(state, tasks, settings, benchmark=True, run_id=run_id,
                      checkpoint=partial(save_result, directory))
        else:
            st.success("All selected models already have saved results for this sample.")

"""Streamlit dashboard for the local oil palm R&D workflow."""

from base64 import b64encode
from dataclasses import replace
from queue import Empty

import streamlit as st

from analysis_pipeline import (
    MODES, AnalysisJob, Reference, Result, Task, estimated_requests, make_targets,
)
from config import BENCHMARK_MODELS, MEDIA_LEVELS, MODELS, PROFILES, AnalysisOptions, Settings
from dataset_dashboard import show_dataset
from evaluation_service import LABELS, evaluate, prediction
from gemini_service import AnalysisError, generation_models
from performance_ui import performance_tab
from dataset_eval_ui import dataset_evaluation
from fruit_ui import field_context_editor, format_date, timing_labels
from export_service import csv_export, json_export, result_row
from image_service import UploadedImage, prepare_media, validate_upload
from reference_service import reference_catalog
from region_service import isolate_bunch
from rate_limiter import LIMITER
from research_service import CLASSES, FEW_SHOT, GROUNDED, METHODS, STANDARD, TUNED, read_knowledge, tuned_receipt, verified_reference_files

TITLE = "AI-Powered Oil Palm Fruit Health Analysis"
REFERENCE_LABELS = (*CLASSES,
    "Healthy unripe fruit", "Healthy ripe fruit", "Overripe fruit", "Natural fruitlet detachment",
    "Rodent-damaged fruit", "Insect-damaged fruit", "Fungal infection", "Bunch rot",
    "Physical damage", "Harvested fruit", "Fruit attached to the palm",
)
FILTERS = {
    "Healthy": lambda a, r: a.visible_fruit_health == "apparently healthy" and not r.flags,
    "Unhealthy": lambda a, r: a.visible_fruit_health == "unhealthy",
    "Abnormal": lambda a, r: a.visible_fruit_health == "abnormal",
    "Uncertain": lambda a, r: bool(r.flags) or a.visible_fruit_health == "unknown" or a.assessment_uncertainty in {"high", "insufficient_evidence"},
    "Ripe": lambda a, r: a.maturity_stage == "ripe",
    "Unripe": lambda a, r: a.maturity_stage == "unripe",
    "Disease symptoms": lambda a, r: prediction(r, "disease_symptoms") == "present",
    "Pest damage": lambda a, r: prediction(r, "pest_damage") == "present",
    "Expert review": lambda a, r: r.requires_review,
    "Failed": lambda a, r: bool(r.error),
}
COLORS = {
    "apparently healthy": "green", "abnormal": "orange", "unhealthy": "red", "unknown": "gray",
    "unripe": "blue", "underripe": "orange", "ripe": "green", "overripe": "red",
    "ready": "green", "potentially_ready": "orange", "not_ready": "gray",
    "requires_inspection": "orange", "not_applicable": "gray",
    "none": "gray", "mild": "yellow", "moderate": "orange", "severe": "red",
}


def display(value: str) -> str:
    return value.replace("_", " ").capitalize()


def thumbnail(image: UploadedImage) -> str:
    return "data:image/jpeg;base64," + b64encode(image.preview).decode()


def initialize() -> dict:
    if "palm_v2" not in st.session_state:
        st.session_state.palm_v2 = {
            "images": {}, "references": {}, "results": {}, "failures": {}, "benchmarks": {},
            "labels": {}, "job": None, "upload_version": 0, "messages": {},
        }
        st.session_state.pop("analysis_result", None)
    return st.session_state.palm_v2


def ingest(state: dict, key: str, collection: str, settings: Settings) -> None:
    if state["job"] and not state["job"].finished:
        return
    messages = []
    items = state[collection]
    for upload in st.session_state[key] or []:
        try:
            item = validate_upload(upload.getvalue(), upload.name, settings)
            if item.image_id in items:
                messages.append(f"{upload.name}: exact duplicate of {items[item.image_id].filename}.")
            elif len(items) >= settings.max_images:
                messages.append(f"{upload.name}: reached the {settings.max_images}-image limit.")
            else:
                items[item.image_id] = item
        except ValueError as exc:
            messages.append(f"{upload.name}: {exc}")
    state["messages"][collection] = messages


def remove(state: dict, collection: str, image_id: str) -> None:
    state[collection].pop(image_id, None)
    for key in ("target_selection", "reference_selection"):
        if key in st.session_state:
            st.session_state[key] = [value for value in st.session_state[key] if value != image_id]
    state["messages"][collection] = []


def clear_targets(state: dict) -> None:
    state["images"].clear()
    state["upload_version"] += 1
    state["messages"]["images"] = []
    st.session_state["target_selection"] = []
    state.pop("field_context", None)


def sidebar(settings: Settings) -> tuple[Settings, AnalysisOptions, str, bool]:
    with st.sidebar:
        st.header("Analysis configuration")
        receipt = tuned_receipt(settings.tuned_receipt)
        method = st.selectbox("Customization", (*METHODS, TUNED) if receipt else METHODS, index=1)
        endpoint = receipt["endpoint"] if method == TUNED and receipt else None
        ids = list(MODELS)
        if settings.model not in ids:
            ids.insert(0, settings.model)
        if settings.fallback_model not in ids:
            ids.append(settings.fallback_model)
        selectable = [receipt["base_model"]] if endpoint else ids
        model = st.selectbox(
            "Gemini model", selectable, index=0 if endpoint else ids.index(settings.model),
            format_func=lambda key: MODELS.get(key, (key, (), 0, 0))[0], disabled=bool(endpoint),
        )
        listed = st.session_state.get('palm_generation_models')
        if endpoint:
            st.caption(f"Managed endpoint · {endpoint}")
        else:
            if listed is not None:
                st.caption("Listed for generation" if model in listed else "Model absent from this account's generation list")
        mode = st.selectbox("Analysis mode", MODES, index=2)
        with st.expander("Advanced Gemini settings"):
            if st.button("Check Gemini model access", disabled=bool(st.session_state.palm_v2['job'] and not st.session_state.palm_v2['job'].finished)):
                try:
                    available = generation_models(settings)
                except AnalysisError as exc:
                    st.error(str(exc))
                else:
                    st.session_state.palm_generation_models = available
                    st.success(f"{sum(key in available for key in ids)} configured models listed for generation.")
            st.caption("The account listing verifies generation access metadata. A successful analysis verifies image and settings support.")
            profile = st.selectbox("Profile", PROFILES, index=1)
            levels = MODELS.get(model, (model, (), 0, 0))[1]
            preferred = levels[-1] if profile == "Deep Analysis" and levels else (
                "medium" if profile == "Standard" else settings.thinking
            )
            efforts = ("default", *levels)
            thinking = st.selectbox(
                "Thinking effort", efforts, index=efforts.index(preferred) if preferred in efforts else 0,
                key=f"thinking-{model}-{profile}", disabled=profile == "Deep Analysis" or not levels,
            )
            media_levels = MEDIA_LEVELS if model in MODELS else ("default",)
            preferred_media = "high" if profile in {"Standard", "Deep Analysis"} else settings.media
            media = st.selectbox(
                "Media resolution", media_levels,
                index=media_levels.index(preferred_media) if preferred_media in media_levels else 0,
                key=f"media-{profile}-{model}",
            )
            crop_mode = st.selectbox(
                "Detailed crop inspection", ("Off", "Selected region", "Overlapping regions"),
                index=2 if profile == "Deep Analysis" else 0, key=f"crop-{profile}",
            )
            roi = None
            if crop_mode == "Selected region":
                x0, x1 = st.slider("Horizontal crop (%)", 0, 100, (20, 80))
                y0, y1 = st.slider("Vertical crop (%)", 0, 100, (20, 80))
                roi = (x0, y0, x1, y1)
            verify = st.checkbox(
                "Independent verification", value=profile != "Standard",
                disabled=profile in {"Standard", "Deep Analysis"}, key=f"verify-{profile}",
                help="Always runs in Deep Analysis, or checks flagged and uncertain cases when enabled.",
            )
            verification_choices = tuple(key for key in ids if key in MODELS and (listed is None or key in listed)) if not endpoint else ()
            verification_model = st.selectbox('Verification model', (None, *verification_choices),
                                              format_func=lambda key: key or 'Use the primary model', disabled=not verify)
            split_bunches = st.checkbox('Analyze distinct bunch regions separately', value=True)
            auto_references = st.checkbox('Automatically select verified reference images', value=True, disabled=bool(endpoint or method == STANDARD))
            isolate_roi = crop_mode == 'Selected region' and st.checkbox('Analyze only the selected bunch region')
            few_shot = method == FEW_SHOT or st.checkbox("Select reference images for benchmarking")
            if endpoint:
                st.caption("Managed 3.8 Flash uses low thinking for the tuned task.")
            with st.expander("Processing and quota settings"):
                max_images = st.number_input("Maximum images", 1, 50, settings.max_images)
                max_mb = st.number_input("Maximum MB per image", 1, 100, settings.max_mb)
                max_side = st.number_input("Maximum analysis edge (px)", 1024, 8192, settings.max_side, step=256)
                st.caption(f"Source image limit · {settings.max_megapixels} megapixels")
                default_rpm, default_tpm, default_rpd = settings.limits(model)
                rpm = st.number_input("Requests per minute", 0, 1000, 0, key=f"rpm-{model}")
                tpm = st.number_input("Estimated tokens per minute", 1000, 10_000_000, default_tpm, step=1000)
                rpd = st.number_input("Requests per rolling 24 hours", 0, 100_000, 0, key=f"rpd-{model}")
                st.caption(f"Model defaults · {default_rpm} requests/min, {default_rpd} requests/24 h. Zero keeps the model defaults.")
                minute, tokens, day = LIMITER.usage(model)
                st.caption(f"Local usage · {minute} requests and ~{tokens:,} input tokens in the last minute · {day} requests in 24 h.")
        configured = replace(
            settings, max_images=int(max_images), max_mb=int(max_mb), max_side=int(max_side),
            rpm=int(rpm) or settings.rpm, rpd=int(rpd) or settings.rpd, tpm=int(tpm),
        )
        return configured, AnalysisOptions(model, profile, thinking, media, crop_mode, roi, verify, method, endpoint,
                                           verification_model, split_bunches, auto_references, isolate_roi), mode, few_shot


def upload_box(state: dict, collection: str, version: int, settings: Settings, active: bool) -> None:
    key = f"{collection}-upload-{version}-{settings.max_mb}"
    st.file_uploader(
        "Upload target images" if collection == "images" else "Upload expert examples",
        type=["jpg", "jpeg", "png", "webp"], accept_multiple_files=True,
        max_upload_size=settings.max_mb, key=key, disabled=active,
        on_change=ingest, args=(state, key, collection, settings),
        help=f"Up to {settings.max_images} still images, {settings.max_mb} MB per file.",
    )
    for message in state["messages"].get(collection, ()):
        st.warning(message)


def reference_picker(
    state: dict, few_shot: bool, settings: Settings, active: bool,
) -> tuple[tuple[Reference, ...], bool]:
    if not few_shot:
        return (), True
    with st.expander("Expert-labelled reference images", expanded=True):
        upload_box(state, "references", 0, settings, active)
        catalog = list(reference_catalog(settings))
        taxonomies = sorted({entry.get('taxonomy', 'research') for entry, _ in catalog})
        automatic = st.selectbox('Reference library preset', ('Manual selection', *taxonomies), disabled=active)
        preset = []
        if automatic != 'Manual selection':
            per_label = {}
            for index, (entry, _) in enumerate(catalog):
                if entry.get('taxonomy', 'research') == automatic:
                    per_label.setdefault(entry['label'], index)
            order = ('B1', 'B2', 'B3', 'B4') if automatic == 'bbc' else (
                'Damaged', 'Unripe', 'Ripe', 'Overripe', 'Abnormal', 'Decayed', *per_label,
            )
            preset = list(dict.fromkeys(per_label[label] for label in order if label in per_label))[:4]
        selected_catalog = st.multiselect("Licensed dataset examples", list(range(len(catalog))),
                                         format_func=lambda index: f"{catalog[index][0]['label']} · {catalog[index][0]['file']}",
                                         max_selections=4, disabled=active or bool(preset)) if catalog else []
        if preset:
            selected_catalog = preset
            st.caption('Selected library labels · ' + ', '.join(catalog[index][0]['label'] for index in preset))
        refs = state["references"]
        selected = st.multiselect(
            "Reference examples to include", list(refs), format_func=lambda key: refs[key].filename,
            max_selections=4, key="reference_selection", disabled=active,
        )
        verified = []
        for image_id in selected:
            ref = refs[image_id]
            cols = st.columns([1, 3])
            cols[0].image(ref.preview)
            with cols[1]:
                st.text(ref.filename)
                label = st.selectbox("Expert-confirmed label", REFERENCE_LABELS, index=None, key=f"ref-label-{image_id}", disabled=active)
                notes = st.text_input("Visible characteristics", key=f"ref-notes-{image_id}", disabled=active)
                confirm = st.checkbox("This label has been verified by an expert", key=f"ref-confirm-{image_id}", disabled=active)
                st.button("Remove reference", key=f"ref-remove-{image_id}", disabled=active,
                          on_click=remove, args=(state, "references", image_id))
            if label and confirm:
                verified.append(Reference(ref, label, notes))
        valid = len(verified) == len(selected)
        for index in selected_catalog:
            entry, path = catalog[index]
            try:
                with path.open("rb") as file:
                    image = validate_upload(file.read(settings.max_mb * 1024**2 + 1), path.name, settings)
                verified.append(Reference(image, entry["label"], "Expert-labelled dataset crop", entry))
            except (ValueError, OSError) as exc:
                st.warning(f"Reference {path.name}: {exc}")
                valid = False
        if len(verified) > 4:
            st.warning("Select no more than four total reference examples.")
            valid = False
        if not valid:
            st.warning("Give each selected reference an expert-confirmed label.")
        return tuple(verified), valid


def start_job(state: dict, tasks: list[Task], settings: Settings, benchmark: bool = False, **queue_options) -> None:
    state["job"] = AnalysisJob(tasks, settings, benchmark, **queue_options)
    st.rerun()


def request_count(tasks: list[Task]) -> str:
    bounds = [estimated_requests(task) for task in tasks]
    if not bounds:
        return "—"
    minimum, maximum = (sum(values) for values in zip(*bounds))
    return str(minimum) if minimum == maximum else f"{minimum}–{maximum}"


def figure_status(job: AnalysisJob) -> None:
    done = job.completed + job.failed
    if job.checkpoint_error:
        st.warning(job.checkpoint_error)
    st.progress(done / job.total, text=f"{job.completed} completed · {job.failed} failed · {job.total - done} remaining")
    if job.finished and job.stop.is_set():
        st.caption("The queue was cancelled. Completed results remain available.")
    elif job.finished and not job.benchmark:
        st.caption("Open Results to review fruit cards and harvest timing.")


@st.fragment(run_every=1)
def queue_status(state: dict) -> None:
    job = state["job"]
    changed = False
    while True:
        try:
            event = job.events.get_nowait()
        except Empty:
            break
        changed = True
        if event is None:
            job.finished = True
            break
        _, result = event
        if result.error:
            job.failed += 1
        else:
            job.completed += 1
        if job.benchmark:
            state["benchmarks"].setdefault(job.run_id, {})[(result.image_id, result.options.model, result.options.customization)] = result
        elif result.error:
            state["failures"][result.image_id] = result
        else:
            state["results"][result.image_id] = result
            state["failures"].pop(result.image_id, None)
    figure_status(job)
    if not job.finished and st.button("Cancel remaining requests", disabled=job.stop.is_set()):
        job.stop.set()
    if changed:
        st.rerun()


def make_tasks(
    images: list[UploadedImage], options: AnalysisOptions, mode: str, references: tuple[Reference, ...],
    contexts: dict | None = None, catalog: tuple = (),
) -> tuple[list[Task], str]:
    try:
        targets = make_targets(mode, images)
        references = references if options.customization == FEW_SHOT else ()
        if options.customization == FEW_SHOT and not references and not catalog:
            return [], "Select at least one verified reference image."
        if {ref.image.digest for ref in references}.intersection(image.digest for image in images):
            return [], "A target image cannot also be a reference in the same analysis."
        saved = contexts or {}
        return [Task(target, options, references, *saved.get(target.image_id, ()), analysis_mode=mode, reference_catalog=catalog) for target in targets], ""
    except ValueError as exc:
        return [], str(exc)


def analysis_tab(
    state: dict, settings: Settings, options: AnalysisOptions, mode: str, few_shot: bool, active: bool,
) -> tuple[list[UploadedImage], tuple[Reference, ...], bool]:
    with st.expander("Research knowledge"):
        paper = read_knowledge("oil_palm_research.json")
        st.markdown(f"[{paper['title']}](https://doi.org/{paper['doi']})")
        st.caption(f"Knowledge {paper['version']} · {options.customization} · {options.model}")
        st.text("Research classes: " + ", ".join(CLASSES))
        st.caption("Managed tuned endpoint configured" if tuned_receipt(settings.tuned_receipt) else "Training status · base model weights")
    st.subheader("Close-view fruit images")
    upload_box(state, "images", state["upload_version"], settings, active)
    images = state["images"]
    selected = st.multiselect(
        "Images to analyze", list(images), format_func=lambda key: images[key].filename,
        key="target_selection", disabled=active,
    )
    st.button("Clear all images", disabled=active or not images, on_click=clear_targets, args=(state,))
    if images:
        with st.expander(f"Image gallery ({len(images)})", expanded=True):
            columns = st.columns(min(4, len(images)))
            for index, item in enumerate(images.values()):
                with columns[index % len(columns)]:
                    st.image(item.preview, width="stretch")
                    st.text(item.filename)
                    st.caption(f"{item.image_id} · {item.width} × {item.height} · {len(item.original) / 1024**2:.2f} MB")
                    for issue in item.quality_issues:
                        st.badge(issue, color="orange")
                    st.button("Remove image", key=f"remove-{item.image_id}", disabled=active,
                              on_click=remove, args=(state, "images", item.image_id))
        preview_id = st.selectbox(
            "Inspect image", list(images), format_func=lambda key: images[key].filename, index=None,
        )
        if preview_id:
            st.image(images[preview_id].preview, width="content")
            if options.crop_mode != "Off" and st.checkbox("Show inspection crops", key=f"crop-preview-{preview_id}"):
                try:
                    crops = prepare_media(images[preview_id], settings, options.crop_mode, options.roi)[1:]
                except ValueError as exc:
                    st.warning(str(exc))
                else:
                    if crops:
                        for column, crop in zip(st.columns(len(crops)), crops):
                            column.image(crop.data, caption=f"{crop.source_id} · pixels {crop.box}", width="stretch")
                    else:
                        st.caption("This image is too small for overlapping inspection crops.")
    refs, refs_valid = reference_picker(state, few_shot, settings, active)
    if refs:
        st.caption("Selected comparisons · " + ", ".join(f"{item.label}: {item.image.filename}" for item in refs))
    selected_images = [images[key] for key in selected]
    eligible = len(images) <= settings.max_images
    if not eligible:
        st.warning("The current image collection exceeds the configured limit. Remove images before starting.")
    candidates = {}
    for group in (selected_images, list(images.values())):
        try:
            candidates.update((target.image_id, target) for target in make_targets(mode, group))
        except ValueError:
            pass
    field_context_editor(state, list(candidates.values()), settings, active)
    contexts = state.get("field_context", {})
    catalog = tuple(reference_catalog(settings)) if options.auto_references and options.customization != STANDARD else ()
    selected_tasks, selected_error = make_tasks(selected_images, options, mode, refs, contexts, catalog)
    all_tasks, all_error = make_tasks(list(images.values()), options, mode, refs, contexts, catalog)
    columns = st.columns(2)
    for col, label, tasks, error in (
        (columns[0], "Analyze selected images", selected_tasks, selected_error),
        (columns[1], "Analyze all images", all_tasks, all_error),
    ):
        with col:
            st.caption(f"Base generation requests · {request_count(tasks)}. Distinct regions can add requests.")
            if error and images:
                st.caption(error)
            if st.button(label, type="primary" if col == columns[0] else "secondary",
                         disabled=active or not tasks or not refs_valid or not eligible):
                start_job(state, tasks, settings)
    return selected_images or list(images.values()), refs, refs_valid


def messages(title: str, items: list[str]) -> None:
    if items:
        st.markdown(f"**{title}**")
        for item in items:
            st.text(f"• {item}")


def result_card(result: Result, photos: list[UploadedImage]) -> None:
    report = result.assessment
    intelligence = result.fruit_intelligence
    with st.container(border=True):
        preview, heading = st.columns([1, 4], vertical_alignment="center")
        if photos:
            preview.image(photos[0].preview, width="stretch", alt=f"Preview for {photos[0].filename}")
        with heading:
            st.markdown("**Fruit assessment**")
            st.text(result.filename)
            status = "Analysis failed" if result.error else intelligence.ai_review_status
            st.badge(status, color={"Ready": "green", "Check": "orange", "Under Review": "orange",
                                   "Analysis failed": "red"}.get(status, "gray"))
            requested = result.options.tuned_endpoint or result.options.model
            mode = result.analysis_mode or (MODES[1] if len(result.image_ids) > 1 else MODES[0])
            st.caption(f"Selected · {requested} | Serving · {result.serving_model or 'Unavailable'} | {mode}")
            st.caption(f"{result.prompt_version} · {result.options.customization} · {result.reference_images_supplied} reference images supplied")
        if result.requires_review and not result.error:
            st.caption("Expert review required. Check the cited observations before acting.")
        if result.error:
            st.error(result.error)
            return
        if not report:
            return
        if report.subject_type in {'multiple_bunches', 'collage'}:
            if result.individual_bunches:
                st.caption('This photo contains distinct regions. Individual results are below.')
            else:
                st.info('Select one bunch in Advanced Gemini settings → Selected region. Repeated views are not counted as separate bunches.')
            if result.cavity_summary:
                st.warning(result.cavity_summary)
            if result.individual_bunches:
                st.dataframe([{'Bunch': item.image_id, 'Maturity': display(item.maturity_summary),
                               'Harvest status': display(item.validated_harvest_status),
                               'Readiness': display(item.harvest_disposition)} for item in result.individual_bunches], hide_index=True)
            st.markdown('**Harvest Details**')
            st.caption('Harvest readiness and timing are unknown at scene level. Review the individual bunch results.')
            return
        if report.same_subject in {"different_subjects", "uncertain"}:
            st.warning("The views could not be confirmed as one bunch. Analyze them separately.")
        if len(photos) > 1:
            with st.expander("Grouped views"):
                columns = st.columns(min(len(photos), 4))
                for index, image in enumerate(photos):
                    columns[index % len(columns)].image(image.preview, caption=f"{image.filename} · {image.image_id}")

        fruit, harvest = st.columns(2)
        with fruit:
            with st.container(border=True):
                st.markdown("**Fruit Details**")
                labels = (
                    ("Fruit identification", report.fruit_identification),
                    ("Fruit condition", intelligence.fruit_condition),
                    ("Maturity stage", result.maturity_summary),
                    ("Damage severity", intelligence.damage_severity),
                )
                for label, value in labels:
                    st.caption(label)
                    st.badge(value if label == "Fruit condition" else display(value), color={
                        "Good": "green", "OK": "yellow", "Needs Attention": "orange",
                    }.get(value, COLORS.get(value, "gray")))
                for label, value in (
                    ("Disease symptoms", report.disease_symptoms), ("Pest damage", report.pest_damage),
                    ("Physical damage", report.physical_damage),
                    ("Internal seed condition", display(result.validated_kernel)),
                ):
                    st.caption(label)
                    st.text(value)
                if result.cavity_summary:
                    st.caption(result.cavity_summary)
                if intelligence.attention_required:
                    st.badge("Attention required", color="orange")
                    reasons = intelligence.attention_reasons[:2]
                    if reasons:
                        st.caption(" · ".join(reasons))
                if report.detailed_observations:
                    st.caption("Visible evidence")
                    st.text(report.detailed_observations[0])
        with harvest:
            with st.container(border=True):
                st.markdown("**Harvest Details**")
                for label, value in (
                    ("Harvest status", result.validated_harvest_status), ("Harvest readiness", result.harvest_disposition),
                    ("Maturity stage", result.maturity_summary),
                ):
                    st.caption(label)
                    st.badge(display(value), color=COLORS.get(value, "gray"))
                if result.postharvest_quality != 'not_applicable':
                    st.caption('Postharvest quality')
                    st.text('Inspect before grading' if result.postharvest_quality == 'inspect' else 'Routine field grading')
                timing = intelligence.harvest_time
                days, window = timing_labels(timing)
                for label, value in (
                    ("BBC maturity category", timing.bbc_maturity_category if timing.bbc_maturity_category != 'unknown' else 'Unknown'),
                    ("Estimated time until harvest", days), ("Suggested harvest window", window),
                    ("Next inspection", "Not applicable" if timing.status == "not_applicable" else format_date(timing.recommended_reinspection_date)),
                ):
                    st.caption(label)
                    st.text(value)
                st.caption(f"Estimation method · {display(timing.method)} | Uncertainty · {display(timing.harvest_estimation_uncertainty)}")
                st.caption("Harvest estimation basis")
                st.text(timing.harvest_estimation_basis if timing.status != 'insufficient_evidence' else
                        next(iter(timing.harvest_estimation_limitations), 'Verified field evidence is needed.'))
                st.caption("Recommended action")
                if report.subject_type == "flower":
                    action = "Recheck after a fruit bunch has developed."
                elif result.validated_harvest_status == "already_harvested":
                    action = ("Inspect the flagged bunch before sorting or processing." if result.postharvest_quality == 'inspect'
                              else "Check the bunch against your postharvest grading criteria.")
                elif result.requires_review:
                    action = "Reinspect the bunch and resolve the review findings before planning harvest."
                elif report.recommended_harvest_action not in {"", "unknown"}:
                    action = report.recommended_harvest_action
                else:
                    action = next(iter(report.recommendations), "Collect a clearer view and verify in the field.")
                st.text(action)


def report_details(result: Result) -> None:
    with st.expander("Evidence and limitations"):
        for domain, details in result.review_by_field.items():
            messages(f"{display(domain)} · {details['level']}", details['reasons'])
        if result.source_region:
            st.json(result.source_region)
        intelligence = result.fruit_intelligence
        timing = intelligence.harvest_time
        st.markdown("**Harvest time and reinspection**")
        st.text(f"Capture: {format_date(intelligence.capture_date)} · Analysis: {format_date(intelligence.analysis_date)}")
        st.text(f"Estimated harvest date: {format_date(timing.suggested_harvest_date)}")
        st.text(f"Recommended next inspection: {format_date(timing.recommended_reinspection_date)}")
        st.text(timing.harvest_estimation_basis)
        st.caption(f"Timing uncertainty · {display(timing.harvest_estimation_uncertainty)}")
        if timing.estimated_maturity_progression:
            st.text(timing.estimated_maturity_progression)
        messages("Timing limitations", timing.harvest_estimation_limitations)
        messages("Recheck reasons", intelligence.recheck_reasons)
        st.caption(f"Field bunch ID · {intelligence.fruit_bunch_id}")
        if result.historical_images:
            st.dataframe(result.historical_images, hide_index=True)
        report = result.assessment
        if report:
            st.dataframe(
                [{"Finding": label, "Assessment": display(value) if "_" in value else value}
                 for label, value in (
                    ("Fruit", report.fruit_identification), ("Subject", report.subject_type),
                    ("Fruit visibility", report.fruit_visibility), ("Visible health", report.visible_fruit_health),
                    ("Surface", report.fruit_surface_condition), ("Discoloration", report.fruit_discoloration),
                    ("Fruit colour", report.fruit_colour), ("Development", report.development_stage),
                    ("Ripening", report.ripening_condition), ("Research class", report.research_classification),
                    ("Fungal signs", report.fungal_symptoms), ("Rot signs", report.fruit_rot_symptoms),
                    ("Harvest suitability", intelligence.harvest_suitability), ("Suggested action", report.recommended_harvest_action),
                    ("Kernel condition", report.kernel_condition), ("Internal tissue damage", report.internal_tissue_damage),
                    ("Image quality", report.image_quality), ("Harvest status", report.harvest_status),
                    ("Gemini harvest readiness", report.harvest_readiness),
                    ("Natural fruitlet detachment", result.validated_detachment),
                    ("Suspected condition", report.suspected_disease or "Unknown"),
                    ("Suspected pest", report.suspected_pest_type or "Unknown"),
                    ("Kernel visibility", report.internal_seed_visibility),
                    ("Visible kernel health", report.internal_seed_health), ("Uncertainty", report.assessment_uncertainty),
                 )], hide_index=True,
            )
            for title, items in (
                ("Research evidence IDs", report.research_evidence),
                ("Research-supported observations", report.research_supported_observations),
                ("Research classification limitations", report.classification_limitations),
                ("Reference IDs cited", report.reference_images_used),
                ("Detailed observations", report.detailed_observations), ("Visible abnormalities", report.visible_abnormalities),
                ("Conflicting observations", report.conflicting_observations),
                ("Image quality issues", report.image_quality_issues), ("Image limitations", report.image_analysis_limitations),
                ("Visible kernel abnormalities", report.visible_internal_abnormalities),
                ("Kernel assessment limitations", report.internal_assessment_limitations),
                ("Recommended additional views", report.recommended_image_views),
                ("Maturity limitations", report.maturity_assessment_limitations),
                ("Harvest readiness limitations", report.harvest_readiness_limitations),
                ("Damage types", report.visible_damage_types), ("Recommended inspection", report.recommended_inspection),
            ):
                messages(title, items)
            st.markdown("**Evidence by image**")
            for image in report.evidence_by_image:
                st.text(f"{image.image_id} · {image.filename} · quality {image.image_quality}")
                st.caption(f"Cavity assessment · {display(getattr(image, 'cavity_status', 'unavailable'))}")
                if getattr(image, "cavity_evidence", []):
                    st.caption(f"Cavity evidence · {', '.join(image.cavity_evidence)}")
                messages("Image-specific quality issues", image.image_quality_issues)
                for evidence in image.observations:
                    st.text(f"{evidence.evidence_id} · {evidence.source_id} · {evidence.region} · {evidence.observation}")
                    if evidence.inferred_cause:
                        st.text(f"Possible interpretation · {evidence.inferred_cause}")
            cite_fields = [key for key in type(report).model_fields if key.endswith("_evidence")]
            messages("Evidence references", [
                f"{display(key)} · {', '.join(getattr(report, key))}" for key in cite_fields if getattr(report, key)
            ])
        if result.crops:
            st.dataframe(result.crops, hide_index=True)
    with st.expander("Technical diagnostics and raw JSON"):
        st.caption(
            f"Requested · {result.options.tuned_endpoint or result.options.model}  |  Serving · {result.serving_model or 'Unavailable'}  |  "
            f"{result.options.profile}  |  Prompt {result.prompt_version}"
        )
        st.caption(f"{result.options.customization} · Knowledge {result.knowledge_base_version or 'not used'}")
        metrics = st.columns(4)
        metrics[0].metric("Total analysis time", f"{result.seconds:.2f} s")
        metrics[1].metric("Generation attempts", len(result.requests))
        metrics[2].metric("Images / crops", f"{len(result.image_ids)} / {len(result.crops)}")
        metrics[3].metric("Retries", sum(log.retry > 0 for log in result.requests))
        if result.requests:
            st.dataframe(
                [{
                    "Stage": log.stage, "Requested": log.requested_model, "Serving": log.serving_model or "Unavailable",
                    "Time (s)": round(log.seconds, 2), "Est. input": log.estimated_input_tokens,
                    "Input": log.input_tokens, "Output": log.output_tokens, "Thinking": log.thinking_tokens,
                    "Total": log.total_tokens, "Retry": log.retry, "Error": log.error,
                    'Reference IDs': ', '.join(log.reference_ids),
                } for log in result.requests], hide_index=True,
            )
            for log in result.requests:
                if log.raw_json:
                    st.caption(f"Raw Gemini JSON response · {log.stage}")
                    st.code(log.raw_json, language="json")
        if result.verification:
            st.caption("Both independent assessments are included in the JSON export.")


def exports(results: list[Result], prefix: str) -> None:
    left, right = st.columns(2)
    left.download_button("Download CSV", csv_export(results), f"{prefix}.csv", "text/csv", key=f"{prefix}-csv")
    right.download_button("Download JSON", json_export([result.as_record() for result in results]),
                          f"{prefix}.json", "application/json", key=f"{prefix}-json")


def result_tab(state: dict, settings: Settings, options: AnalysisOptions, refs, refs_valid: bool, active: bool) -> None:
    complete = list(state["results"].values())
    failed = list(state["failures"].values())
    if not complete and not failed:
        st.info("Completed analyses and failures will appear here.")
        return
    filters = st.multiselect("Filter results", tuple(FILTERS))
    visible = [
        result for result in [*complete, *failed]
        if not filters or any(
            (result.assessment is not None or key == "Failed") and FILTERS[key](result.assessment, result)
            for key in filters
        )
    ]
    if not visible:
        st.caption("No results match the selected filters.")
    if len(visible) > 1:
        rows = []
        for result in visible:
            photo = state["images"].get(result.image_ids[0]) if result.image_ids else None
            data = result_row(result)
            days, window = timing_labels(result.fruit_intelligence.harvest_time)
            rows.append({
                "Image": thumbnail(photo) if photo else None, "File": result.filename, "Image ID": result.image_id,
                "Fruit": display(data["fruit_identification"]) if data["fruit_identification"] else "Unknown",
                "Condition": data["fruit_condition"], "Maturity": display(result.maturity_summary),
                "Disease symptoms": data["disease_symptoms"], "Pest damage": data["pest_damage"],
                "Severity": display(data["severity"]), "Readiness": display(result.harvest_disposition),
                "Days remaining": days, "Harvest window": window, "Review": data["status"] if result.error else data["ai_review_status"],
            })
        st.caption("Select a row to open its cards.")
        event = st.dataframe(rows, hide_index=True, key="batch-result-table", on_select="rerun", selection_mode="single-row",
                             column_config={"Image": st.column_config.ImageColumn(width="small")})
        selected = event.selection.rows
        if selected and selected[0] < len(visible):
            visible = [visible[selected[0]]]
    for result in visible:
        photos = [state["images"][key] for key in result.image_ids if key in state["images"]]
        if result.source_region and not photos:
            parent = state['images'].get(result.source_region['parent_image_id'])
            if parent:
                photos = [isolate_bunch(parent, result.source_region['source_pixels'], settings)]
        result_card(result, photos)
        for item in result.individual_bunches:
            parent = state['images'].get(item.source_region['parent_image_id'])
            detail = [isolate_bunch(parent, item.source_region['source_pixels'], settings)] if parent else []
            result_card(item, detail)
            report_details(item)
        report_details(result)
        exports([result], f"palm-{result.image_id}-{'failed' if result.error else 'result'}")
        if result.error:
            images = [state["images"][key] for key in result.image_ids if key in state["images"]]
            mode = MODES[1] if len(result.image_ids) > 1 else MODES[0]
            tasks, _ = make_tasks(images, options, mode, refs, state.get("field_context"), tuple(reference_catalog(settings)) if options.auto_references else ())
            ready = len(images) == len(result.image_ids) and bool(tasks) and refs_valid
            if st.button("Retry with current settings", disabled=active or not ready, key=f"retry-{result.image_id}"):
                start_job(state, tasks, settings)
    exports([*complete, *failed], "palm-analysis")


def benchmark_tab(state: dict, settings: Settings, options: AnalysisOptions, mode: str, images, refs, valid, active: bool) -> None:
    st.caption("Benchmarks consume multiple Gemini requests. Expert-verified labels are needed to compare accuracy.")
    comparison = st.radio("Compare", ("Gemini models", "Customization methods"), horizontal=True)
    shared = replace(options, profile="Benchmark", thinking="high", media="high", verify=False,
                     customization=STANDARD, tuned_endpoint=None)
    base, error = make_tasks(images, shared, mode, ())
    if comparison == "Gemini models":
        selected_models = st.multiselect("Models to compare", tuple(MODELS), default=BENCHMARK_MODELS)
        variants = [(replace(shared, model=model), ()) for model in selected_models]
    else:
        receipt = tuned_receipt(settings.tuned_receipt)
        if receipt:
            shared = replace(shared, model=receipt["base_model"])
        variants = [(replace(shared, customization=method), ()) for method in (STANDARD, GROUNDED)]
        if refs and valid:
            variants.append((replace(shared, customization=FEW_SHOT), refs))
        if receipt:
            variants.append((replace(shared, customization=TUNED, tuned_endpoint=receipt["endpoint"]), ()))
        if not refs:
            st.caption("Select verified examples in Analyze to add Few-Shot Gemini to this comparison.")
        if refs and {ref.image.digest for ref in refs}.intersection(image.digest for image in images):
            error = "Reference and evaluation images must be distinct."
    tasks = [replace(task, options=variant, references=examples) for task in base for variant, examples in variants]
    st.caption(f"Estimated generation requests · {request_count(tasks)}")
    if error:
        st.caption(error)
    if st.button("Run model benchmark", disabled=active or len(variants) < 2 or not tasks or bool(error) or (comparison == "Customization methods" and not valid)):
        start_job(state, tasks, settings, benchmark=True)
    if not state["benchmarks"]:
        return
    runs = list(reversed(state["benchmarks"]))
    run = st.selectbox("Benchmark run", runs)
    results = list(state["benchmarks"][run].values())
    st.dataframe([result_row(result) for result in results], hide_index=True)
    groups = {}
    for result in results:
        groups.setdefault(result.image_id, []).append(result)
    compare_methods = len({item.options.customization for item in results}) > 1
    def variant_name(item):
        return item.options.customization if compare_methods else item.options.model

    disagreements = []
    for key, group in groups.items():
        for field in LABELS:
            values = {variant_name(result): prediction(result, field) for result in group if result.assessment}
            if len(set(values.values())) > 1:
                disagreements.append({"image_id": key, "field": field, **values})
    if disagreements:
        st.markdown("**Model disagreements**")
        st.dataframe(disagreements, hide_index=True)
    fields = st.selectbox("Benchmark evaluation field", list(LABELS), format_func=display)
    by_model = {}
    for item in results:
        by_model.setdefault(variant_name(item), []).append(item)
    evaluations = {
        model: {field: evaluate(rows, state["labels"], field) for field in LABELS}
        for model, rows in by_model.items()
    }
    comparisons = []
    for model, model_evaluations in evaluations.items():
        metrics = model_evaluations[fields]
        scored = [row for row in by_model[model] if row.assessment]
        tokens = [sum(log.total_tokens or 0 for log in row.requests) for row in scored
                  if any(log.total_tokens is not None for log in row.requests)]
        comparisons.append({
            "variant": model, "completed": len(scored), "verified": metrics["verified_count"],
            "accuracy_on_classified": metrics["accuracy_on_classified"], "coverage": metrics["coverage"],
            "accuracy_across_verified": metrics["accuracy_across_verified"],
            "abnormal_recall": metrics["abnormal_recall"],
            "macro_precision": metrics["macro_precision"], "macro_recall": metrics["macro_recall"],
            "macro_f1": metrics["macro_f1"],
            "abnormal_reported_as_healthy_or_ripe": metrics["abnormal_reported_as_healthy_or_ripe"],
            "average_seconds": sum(row.seconds for row in scored) / len(scored) if scored else None,
            "average_tokens": sum(tokens) / len(tokens) if tokens else None,
        })
    st.dataframe(comparisons, hide_index=True)
    if any(evaluation[fields]["verified_count"] for evaluation in evaluations.values()):
        with st.expander("Per-class precision, recall, F1 and confusion counts"):
            for variant, evaluation in evaluations.items():
                st.text(variant)
                st.dataframe(evaluation[fields]["per_class"], hide_index=True)
                st.dataframe(evaluation[fields]["confusion_matrix"], hide_index=True)
    exports(results, "palm-benchmark-results")
    st.download_button(
        "Download benchmark comparison",
        json_export({"disagreements": disagreements, "evaluation": evaluations, "performance": comparisons}),
        "palm-benchmark-comparison.json", "application/json",
    )


def main() -> None:
    st.set_page_config(page_title=TITLE, page_icon="🌴", layout="wide")
    st.title(TITLE)
    st.caption("Preliminary visual assessment. Verify findings with an agricultural expert.")
    state = initialize()
    active = bool(state["job"] and not state["job"].finished)
    settings, options, mode, few_shot = sidebar(Settings.load())
    if state["job"]:
        if active:
            queue_status(state)
        else:
            figure_status(state["job"])
    analysis, results, evaluation, research = st.tabs(
        ("Analyze", "Results", "Model Performance", "Research tools"),
        default={"dataset": "Research tools", "results": "Results", "performance": "Model Performance"}.get(st.query_params.get("view"), "Analyze"),
    )
    with analysis:
        images, refs, valid = analysis_tab(state, settings, options, mode, few_shot, active)
    with results:
        result_tab(state, settings, options, refs, valid, active)
    with evaluation:
        dataset_evaluation(state, settings, options, refs, active, start_job)
        performance_tab(state)
    with research:
        dataset, benchmark = st.tabs(("Dataset", "Benchmark"))
        with dataset:
            show_dataset(settings.dataset_artifacts)
        with benchmark:
            benchmark_tab(state, settings, options, mode, images, refs, valid, active)


if __name__ == "__main__":
    main()

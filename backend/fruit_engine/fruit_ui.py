"""Streamlit editors and display helpers for fruit field context."""

from datetime import date

import streamlit as st

from analysis_pipeline import Target
from config import Settings
from harvest_time import HarvestContext, HarvestEstimate, context_issues
from image_service import validate_upload


def field_context_editor(state: dict, targets: list[Target], settings: Settings, active: bool) -> None:
    if not targets:
        return
    entries = state.setdefault("field_context", {})
    with st.expander("Field observations and harvest timing"):
        st.caption("Timing uses the actual capture date. Group current views from one observation. Save earlier views as historical images.")
        by_id = {target.image_id: target for target in targets}
        selected = st.selectbox("Image or bunch for these observations", list(by_id),
                                format_func=lambda key: f"{by_id[key].filename} · {key}")
        saved, history = entries.get(selected, (HarvestContext(), ()))
        with st.form(f"fruit-field-context-{state['upload_version']}-{selected}"):
            a, b, c = st.columns(3)
            bunch = a.text_input("Field bunch ID", value=saved.fruit_bunch_id or "")
            tree = b.text_input("Tree ID", value=saved.tree_id or "")
            section = c.text_input("Section ID", value=saved.section_id or "")
            area = a.text_input("Area ID", value=saved.area_id or "")
            variety = b.text_input("Fruit variety", value=saved.fruit_variety or "")
            capture = c.date_input("Image capture date", value=saved.capture_date)
            flowering = a.date_input("Flowering date", value=saved.flowering_date)
            pollination = b.date_input("Pollination date", value=saved.pollination_date)
            previous = c.date_input("Previous observation date", value=saved.previous_observation_date)
            stages = [None, "unripe", "underripe", "ripe", "overripe", "unknown"]
            stage = a.selectbox("Previous maturity stage", stages, index=stages.index(saved.previous_maturity_stage),
                                format_func=lambda value: value.title() if value else "Not recorded")
            verified = b.checkbox("Previous observation is from the same verified bunch", value=saved.same_bunch_history_verified)
            past_files = st.file_uploader("Historical images (up to 3)", type=["jpg", "jpeg", "png", "webp"],
                                          accept_multiple_files=True, max_upload_size=settings.max_mb)
            if history:
                st.caption("Saved historical views · " + ", ".join(image.filename for image in history))
            clear_history = st.checkbox("Clear previously saved historical images")
            grading = st.text_area("Local harvest grading criteria", value=saved.local_harvest_grading_criteria or "")
            grading_verified = st.checkbox("Local grading criteria are verified for this bunch", value=saved.grading_criteria_verified)
            expert_source = st.text_input("Expert record or rule reference", value=saved.expert_source or "")
            confirmed = st.checkbox("An expert verified this readiness record or duration rule for this bunch",
                                    value=saved.expert_confirmed)
            ready_on = a.date_input("Date confirmed ready in the field", value=saved.verified_ready_on)
            planned = b.date_input("Field reinspection date", value=saved.field_reinspection_date)
            anchors = [None, "flowering", "pollination", "previous_observation"]
            anchor = c.selectbox("Expert duration measured from", anchors, index=anchors.index(saved.duration_anchor),
                                 format_func=lambda value: value.replace("_", " ").title() if value else "Not supplied")
            minimum = a.number_input("Expert minimum days from anchor", min_value=0, value=saved.duration_min_days, step=1)
            maximum = b.number_input("Expert maximum days from anchor", min_value=0, value=saved.duration_max_days, step=1)
            if st.form_submit_button("Save field observations", disabled=active):
                try:
                    context = HarvestContext(
                        fruit_bunch_id=bunch.strip() or None, tree_id=tree.strip() or None,
                        section_id=section.strip() or None, area_id=area.strip() or None,
                        capture_date=capture, fruit_variety=variety.strip() or None, flowering_date=flowering,
                        pollination_date=pollination, previous_observation_date=previous, previous_maturity_stage=stage,
                        same_bunch_history_verified=verified, local_harvest_grading_criteria=grading.strip() or None,
                        grading_criteria_verified=grading_verified,
                        expert_source=expert_source.strip() or None, expert_confirmed=confirmed,
                        verified_ready_on=ready_on, duration_anchor=anchor, duration_min_days=minimum,
                        duration_max_days=maximum, field_reinspection_date=planned,
                    )
                    if len(past_files) > 3:
                        raise ValueError("Select up to three historical images.")
                    views = () if clear_history else (
                        tuple(validate_upload(file.getvalue(), file.name, settings) for file in past_files)
                        if past_files else history
                    )
                    issues = context_issues(context, date.today(), has_history=bool(views))
                    if issues:
                        raise ValueError(" ".join(issues))
                    if {item.digest for item in views} & {item.digest for item in by_id[selected].images}:
                        raise ValueError("Historical views must differ from the current target.")
                    entries[selected] = (context, views)
                    st.success("Saved for this image or bunch.")
                except ValueError as exc:
                    st.error(str(exc))


def format_date(value: date | None) -> str:
    return value.isoformat() if value else "Unknown"


def timing_labels(estimate: HarvestEstimate) -> tuple[str, str]:
    if estimate.status == "broad_horizon":
        suffix = " (if still attached)" if estimate.conditional_on_attachment else ""
        return (estimate.broad_horizon or "Unknown") + suffix, "Calendar window unavailable"
    if estimate.status != "estimated":
        label = "Not applicable" if estimate.status == "not_applicable" else "Insufficient evidence to estimate"
        return label, label
    low, high = estimate.estimated_days_min, estimate.estimated_days_max
    days = f"{low}–{high} days" if low != high else ("1 day" if low == 1 else f"{low} days")
    lower, upper = estimate.harvest_window_start, estimate.harvest_window_end
    window = format_date(lower) if lower == upper else f"{format_date(lower)} to {format_date(upper)}"
    return days + (" (if still attached)" if estimate.conditional_on_attachment else ""), window

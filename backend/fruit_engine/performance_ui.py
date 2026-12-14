"""Streamlit view for independently labelled model evaluation."""

from datetime import date
import json
from pathlib import Path

import streamlit as st

from evaluation_service import LABELS, evaluate, evaluate_harvest_time
from export_service import json_export

TASKS = {
    "research_classification": "Research five-class", "visible_fruit_health": "Fruit health",
    "maturity_stage": "Maturity", "pest_damage": "Pest damage",
}
OUTCOMES = {"ready": "Field-confirmed readiness date", "actual": "Actual harvest date"}


def saved_development_checks() -> None:
    folder = Path(__file__).resolve().parents[2] / 'evaluation' / 'results'
    variants = []
    for version, name in (('5.0.0', 'v5_outdoor_pilot.json'), ('5.1.0', 'v51_outdoor_development.json')):
        file = folder / name
        if not file.is_file():
            continue
        try:
            report = json.loads(file.read_text(encoding='utf-8'))
            metrics = report['metrics']
            variants.append({'Prompt': version, 'Verified samples': metrics['verified_count'],
                             'Accuracy': metrics['accuracy_across_verified'], 'Macro F1': metrics['macro_f1'],
                             'Coverage': metrics['coverage'], 'API failure rate': metrics['api_failure_rate']})
        except (OSError, ValueError, KeyError):
            continue
    if variants:
        with st.expander('Saved Outdoor development checks'):
            st.caption('Same small set from the published training partition. Results characterize this sample only.')
            columns = {key: st.column_config.NumberColumn(format='percent')
                       for key in ('Accuracy', 'Macro F1', 'Coverage', 'API failure rate')}
            st.dataframe(variants, hide_index=True, column_config=columns)


def model_group(result):
    return (result.options.tuned_endpoint or result.options.model, result.prompt_version,
            result.options.profile, result.options.customization)


def performance_tab(state: dict) -> None:
    st.subheader("Model Performance")
    saved_development_checks()
    sets = {"Current session": [*state["results"].values(), *state["failures"].values()]}
    sets.update({f"Benchmark · {key}": list(run.values()) for key, run in state["benchmarks"].items()})
    set_name = st.selectbox("Evaluation set", list(sets), key="labelled_performance_run")
    source = sets[set_name]
    imported = state.get('dataset_evaluation', {}).get(set_name.removeprefix('Benchmark · '))
    labels = imported['labels'] if imported else state['labels']
    if imported:
        st.caption(f"Dataset · {imported['dataset']} | Split · {imported['split']} | {imported['sample_distribution']}")
    dates = {"ready": state.setdefault("verified_ready_dates", {}),
             "actual": state.setdefault("actual_harvest_dates", {})}
    pool = {result.image_id: result for result in source}
    if pool and not imported:
        with st.expander("Enter independently verified labels"):
            image_id = st.selectbox("Image or bunch to label", list(pool),
                                    format_func=lambda key: f"{pool[key].filename} · {key}")
            known = labels.get(image_id, {})
            with st.form(f"label-form-{image_id}"):
                columns = st.columns(2)
                proposed = {}
                for index, (field, choices) in enumerate(LABELS.items()):
                    values = (None, *choices)
                    proposed[field] = columns[index % 2].selectbox(
                        TASKS.get(field, field.replace("_", " ").capitalize()), values,
                        index=values.index(known.get(field)) if known.get(field) in values else 0,
                        format_func=lambda value: value.replace("_", " ").capitalize() if value else "Unlabelled",
                    )
                outcome_dates = {
                    key: columns[index].date_input(label, value=dates[key].get(image_id), max_value=date.today())
                    for index, (key, label) in enumerate(OUTCOMES.items())
                }
                confirmed = st.checkbox("I verified these labels or dates independently of Gemini")
                if st.form_submit_button("Save verified ground truth"):
                    if not confirmed:
                        st.warning("Confirm independent verification to save these labels.")
                    else:
                        labels[image_id] = {field: value for field, value in proposed.items() if value}
                        for key, observed in outcome_dates.items():
                            if observed:
                                dates[key][image_id] = observed
                            else:
                                dates[key].pop(image_id, None)
                        st.success("Verified ground truth saved for this target.")

    fields = (imported['task'],) if imported else list(LABELS)
    field = st.selectbox("Evaluation task", fields, key=f"performance-task-{set_name}",
                         format_func=lambda key: TASKS.get(key, key.replace("_", " ").capitalize()))
    groups = {}
    for result in source:
        groups.setdefault(model_group(result), []).append(result)
    rows = []
    if groups:
        chosen = st.selectbox("Model and settings", list(groups),
                              format_func=lambda key: f"{key[0]} · Prompt {key[1]} · {key[2]} · {key[3]}")
        rows = groups[chosen]
        serving = sorted({result.serving_model for result in rows if result.serving_model})
        observed = sorted({result.timestamp[:10] for result in rows})
        st.caption(f"Serving model · {', '.join(serving) or 'Unavailable'} | Run dates (UTC) · {', '.join(observed)}")
    report = evaluate(rows, labels, field)
    if len(groups) > 1 and imported:
        st.markdown('**Model comparison**')
        comparison = []
        for key, items in groups.items():
            metrics = evaluate(items, labels, field)
            comparison.append({'Model': key[0], **{name: metrics[name] for name in (
                'verified_count', 'accuracy_across_verified', 'macro_f1', 'abnormal_recall',
                'coverage', 'api_failure_rate',
            )}})
        st.dataframe(comparison, hide_index=True)
    metrics = (
        ("Accuracy", "accuracy_across_verified"),
        ("Precision (macro)", "macro_precision"), ("Recall (macro)", "macro_recall"), ("F1 (macro)", "macro_f1"),
        ("Abnormal fruit recall", "abnormal_recall"), ("Evaluation samples", "verified_count"),
    )
    for start in (0, 3):
        for col, (title, key) in zip(st.columns(3), metrics[start:start + 3]):
            value = report[key]
            shown = "Not evaluated" if not report["verified_count"] else "N/A" if value is None else (
                str(value) if key == "verified_count" else f"{value:.1%}"
            )
            with col:
                with st.container(border=True):
                    st.caption(title)
                    st.text(shown)
    st.caption(
        f"Attempted · {report['attempted_targets']} | Completed · {report['completed_targets']} | "
        f"Failed · {report['failed_targets']}"
    )
    if report["verified_count"]:
        coverage, covered = report["coverage"], report["accuracy_on_classified"]
        st.caption(f"Classification coverage · {coverage:.1%} | Unknown or abstained · {report['unknown_rate']:.1%} | Covered-only accuracy · "
                   + (f"{covered:.1%}" if covered is not None else "N/A"))
        st.caption("Abstentions and failed calls count as misses. Macro metrics average defined per-class values.")
        predictions = (*LABELS[field], "unknown")
        counts = {(row["expected"], row["predicted"]): row["count"] for row in report["confusion_matrix"]}
        st.markdown("**Confusion matrix**")
        st.dataframe([{"Verified label": expected, **{label: counts.get((expected, label), 0) for label in predictions}}
                      for expected in LABELS[field]], hide_index=True)
        with st.expander("Per-class metrics and target comparisons"):
            st.dataframe(report["per_class"], hide_index=True)
            st.dataframe(report["comparisons"], hide_index=True)
    else:
        st.info("Performance requires independently verified labels for this task.")

    with st.expander("Harvest timing evaluation"):
        outcome = st.selectbox("Verified outcome", list(OUTCOMES), format_func=OUTCOMES.get)
        timing = evaluate_harvest_time(rows, dates[outcome])
        if timing["count"]:
            st.metric("Mean absolute error", f"{timing['mae_days']:.1f} days")
            st.metric("Root mean square error", f"{timing['rmse_days']:.1f} days")
            st.caption(f"Paired forecasts · {timing['count']} / {timing['labelled_dates']} · "
                       f"Observed within window · {timing['window_coverage']:.1%}")
        else:
            st.caption("Not evaluated")
        if rows:
            st.download_button("Download timing evaluation", json_export({"outcome": OUTCOMES[outcome], **timing}),
                               "palm-harvest-timing.json", "application/json")
    if rows:
        st.download_button("Download verified evaluation", json_export({
            "evaluation_set": set_name, "model_settings": chosen, "serving_models": serving, "dates_utc": observed,
            "metrics": {key: evaluate(rows, labels, key) for key in LABELS},
        }), "palm-evaluation.json", "application/json")

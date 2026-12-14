"""Dataset overview and labelled previews for the Streamlit dashboard."""

import json
from collections import Counter
from io import BytesIO
from pathlib import Path

import streamlit as st
from PIL import Image, ImageDraw

from gemini_tuning.import_yolo import FOLDERS
from research_service import read_knowledge

SPLITS = {"train": "Train", "validation": "Validation", "test": "Test"}
COLOURS = {
    "Abnormal": "#ea604c", "Flower": "#a782e2", "Ripe": "#faab3a",
    "Underripe": "#4cb9df", "Unripe": "#4ac18c",
}
PAPER_IMAGES = {"train": 10207, "validation": 2896, "test": 1400}


@st.cache_data(show_spinner=False)
def read_json(path: Path, modified: int):
    return json.loads(path.read_text(encoding="utf-8"))


def load_json(path: Path):
    return read_json(path, path.stat().st_mtime_ns)


@st.cache_data(show_spinner=False, max_entries=90)
def render_preview(source_dir: Path, row: dict, classes: list[str], focus: str) -> bytes:
    folder = (source_dir / FOLDERS[row["split"]] / "images").resolve()
    file = (folder / row["filename"]).resolve()
    if not file.is_relative_to(folder):
        raise ValueError("Image path is outside the split.")
    with Image.open(file) as photo:
        image = photo.convert("RGB")
    image.thumbnail((520, 390), Image.Resampling.LANCZOS)
    scale_x, scale_y = image.width / row["size"][0], image.height / row["size"][1]
    drawer = ImageDraw.Draw(image)
    for category, x, y, w, h in row["boxes"]:
        label = classes[category]
        if focus != "All classes" and label != focus:
            continue
        x0, y0, x1, y1 = (round(value) for value in (x*scale_x, y*scale_y, (x+w)*scale_x, (y+h)*scale_y))
        x1, y1 = min(x1, image.width-1), min(y1, image.height-1)
        colour = COLOURS[label]
        drawer.rectangle((x0, y0, x1, y1), outline=colour, width=2)
        label_width = round(drawer.textlength(label)) + 8
        top = max(0, y0 - 15)
        drawer.rectangle((x0, top, min(image.width-1, x0 + label_width), top + 14), fill=colour)
        drawer.text((x0 + 3, top + 1), label, fill="#101820")
    buffer = BytesIO()
    image.save(buffer, "JPEG", quality=87)
    return buffer.getvalue()


def summary_cards(overview: dict, classes: list[str], pilot: list[dict]) -> None:
    image_count = sum(row["image_files"] for row in overview.values())
    bbox_count = sum(sum(row["box_counts"].values()) for row in overview.values())
    values = (
        ("Image files", f"{image_count:,}"),
        ("Labelled objects", f"{bbox_count:,}"),
        ("Research classes", len(classes)),
        ("Local pilot crops", f"{len(pilot):,}"),
    )
    for col, (label, value) in zip(st.columns(4), values):
        col.metric(label, value, border=True)


def class_breakdown(overview: dict, classes: list[str]) -> None:
    st.subheader("Class distribution")
    measure = st.radio("Count by", ("Object annotations", "Images containing the class"), horizontal=True)
    field = "box_counts" if measure == "Object annotations" else "images_by_class"
    chart = [
        {"Class": name, "Split": label, "Count": overview[split][field].get(name, 0)}
        for split, label in SPLITS.items() for name in classes
    ]
    st.bar_chart(chart, x="Class", y="Count", color="Split", horizontal=True, stack=True, sort="-Count", alt="Class counts by train, validation and test split")
    if field == "images_by_class":
        st.caption("An image can contain more than one class.")
    rows = [
        {"Class": name, **{label: overview[split][field].get(name, 0) for split, label in SPLITS.items()},
         "Total": sum(overview[split][field].get(name, 0) for split in SPLITS)}
        for name in classes
    ]
    st.dataframe(rows, hide_index=True)


def gallery_panel(rows: list[dict], source_dir: Path, classes: list[str]) -> None:
    st.subheader("Labelled image gallery")
    filters = st.columns(2)
    split_labels = {"all": "All splits", **SPLITS}
    split = filters[0].selectbox("Gallery split", list(split_labels), format_func=split_labels.__getitem__)
    label = filters[1].selectbox("Gallery class", ["All classes", *classes])
    matching = [
        row for row in rows if (split == "all" or row["split"] == split)
        and (label == "All classes" or any(classes[box[0]] == label for box in row["boxes"]))
    ]
    if not matching:
        st.info("No annotated images match these filters.")
        return
    page_size = 9
    pages = (len(matching) + page_size - 1) // page_size
    page = st.number_input("Gallery page", 1, pages, 1, key=f"dataset-page-{split}-{label}")
    start = (int(page) - 1) * page_size
    st.caption(f"{start + 1:,}–{min(start + page_size, len(matching)):,} of {len(matching):,} images")
    columns = st.columns(3)
    for index, row in enumerate(matching[start:start + page_size]):
        with columns[index % 3].container(border=True):
            try:
                st.image(render_preview(source_dir, row, classes, label), width="stretch",
                         alt=f"Annotated {SPLITS[row['split']].lower()} dataset image")
            except (OSError, ValueError):
                st.warning("This source image is unavailable.")
            counts = Counter(classes[box[0]] for box in row["boxes"])
            st.caption(SPLITS[row["split"]] + " · " + ", ".join(f"{name} ×{counts[name]}" for name in classes if name in counts))
            st.text(row["filename"])


def show_dataset(artifacts: Path) -> None:
    st.header("Oil palm dataset")
    try:
        catalog = load_json(artifacts / "dataset_catalog.json")
        audit = load_json(artifacts / "dataset_audit.json")
        pilot = load_json(artifacts / "manifest.json")
    except (OSError, ValueError):
        st.info("Run the local dataset importer to populate this view. See the dataset section in the README.")
        return

    st.caption("Local annotation export · class boxes and split labels from the supplied files")
    overview, classes = catalog["overview"], catalog["classes"]
    summary_cards(overview, classes, pilot)
    st.subheader("Dataset splits")
    pilot_counts = Counter(row["split"] for row in pilot)
    split_rows = []
    cols = st.columns(3)
    for col, (split, name) in zip(cols, SPLITS.items()):
        row = overview[split]
        col.metric(f"{name} images", f"{row['image_files']:,}", border=True)
        split_rows.append({
            "Split": name, "Local image files": row["image_files"], "Paper-reported images": PAPER_IMAGES[split],
            "Local label files": row["label_files"], "Eligible after audit": audit["splits"][split]["eligible_images"],
            "Pilot crops": pilot_counts[split],
        })
    st.dataframe(split_rows, hide_index=True)
    st.caption("Paper counts are publication figures. Source-video grouping and the identity of this export are unverified.")
    class_breakdown(overview, classes)
    with st.expander("What the labels mean"):
        for record in read_knowledge("oil_palm_research.json")["classes"]:
            st.markdown(f"**{record['label']}** · {record['definition']}")
    gallery_panel(catalog["gallery"], Path(catalog["source_directory"]), classes)
    with st.expander("Audit and pilot details"):
        exclusions = [
            {"Split": SPLITS[split], "Check": key.replace("_", " "), "Count": value}
            for split, row in overview.items() for key, value in row["problems"].items()
        ] + [
            {"Split": SPLITS[split], "Check": key.replace("_", " "), "Count": value}
            for split, row in audit["splits"].items() for key, value in row["excluded"].items()
        ]
        if exclusions:
            st.dataframe(exclusions, hide_index=True)
        st.caption("Pilot preview crops use the supplied class annotations. Train, validation, and test selections are recorded separately.")
        st.download_button("Download audit", json.dumps(audit, indent=2), "dataset-audit.json", "application/json")

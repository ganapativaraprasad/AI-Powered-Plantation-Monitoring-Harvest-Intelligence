"""V5 checks. Every image, label and model response here is a test fixture."""

import csv
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import patch

from analysis_pipeline import Result, Target, Task, analyze
from config import AnalysisOptions, Settings
from dataset_eval_ui import restore_results, save_result
from gemini_service import RequestLog
from harvest_time import HarvestContext, estimate_harvest
from image_service import validate_upload
from labelled_dataset import prepare_units, read_dataset
from test_workflow import image_bytes, make_report


class V5Tests(TestCase):
    def setUp(self):
        self.settings = Settings()
        self.image = validate_upload(image_bytes(), "fixture.jpg", self.settings)
        self.options = AnalysisOptions("gemini-3.5-flash-lite", "Accuracy-focused", "high", "high")
        self.report = make_report(self.image, fruit_visibility="adequate", health_evidence=["E3"])
        self.today = date(2026, 12, 11)

    def test_bbc_uses_only_eligible_image_evidence_for_all_horizons(self):
        for index, expected in enumerate(("Within about one month", "About two months", "About three months",
                                          "About four months"), start=1):
            with self.subTest(category=index):
                label = f"B{index}"
                report = self.report.model_copy(update={"bbc_maturity_category": label, "bbc_evidence": ["E3"],
                    "bbc_reference_ids": ["REF-1"], "reference_images_used": ["REF-1"], "harvest_status": "unknown",
                    "harvest_readiness": "unknown"})
                info = {"label": label, "taxonomy": "bbc", "split": "train", "verified": True, "use_permitted": True,
                        "source_document": "https://zenodo.org/records/20336323"}
                refs = [{"source_id": "REF-1", "label": label, "provenance": info}]
                def forecast(value, references=refs):
                    return estimate_harvest(value, HarvestContext(), self.today, flags=[], review=False,
                                            references=references)
                result = forecast(report)
                self.assertEqual((result.method, result.broad_horizon), ("bbc", expected))
                self.assertTrue(result.conditional_on_attachment)
                self.assertIsNone(result.estimated_days_to_harvest)
                self.assertIsNone(result.harvest_window_start)
                self.assertEqual(forecast(report.model_copy(update={"bbc_evidence": ["E2"]})).status, "insufficient_evidence")
                self.assertEqual(forecast(report, []).status, "insufficient_evidence")
                self.assertEqual(forecast(report, [{**refs[0], "provenance": {**info, "split": "test"}}]).status,
                                 "insufficient_evidence")

    def test_import_yolo_crops_and_rejects_same_source_across_partitions(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for split, colour in (("train", "red"), ("test", "green")):
                (root / split / "images").mkdir(parents=True)
                (root / split / "labels").mkdir()
                (root / split / "images" / "original-name.jpg").write_bytes(image_bytes(color=colour))
                (root / split / "labels" / "original-name.txt").write_text("0 0.5 0.5 0.2 0.4\n", encoding="utf-8")
            (root / "test/images/duplicate.jpg").write_bytes((root / "train/images/original-name.jpg").read_bytes())
            (root / "test/labels/duplicate.txt").write_text("0 0.5 0.5 0.2 0.4\n", encoding="utf-8")
            data = read_dataset(root, "YOLO boxes", "bbc_maturity_category", ("B1",))
            selected, skipped = prepare_units(data, "test", 2, self.settings)
            self.assertEqual(len(selected), 1)
            img, unit = selected[0]
            self.assertTrue(img.filename.startswith("fruit-sample-"))
            self.assertEqual(unit.label, "B1")
            self.assertEqual((img.width, img.height), (200, 410))
            self.assertEqual(skipped["cross-split or reference duplicate"], 1)

    def test_csv_verification_and_group_id(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            with (root / "labels.csv").open("w", newline="", encoding="utf-8") as stream:
                writer = csv.writer(stream)
                writer.writerow(("file", "split", "label", "verified", "group_id"))
                for name, split, validity, colour in (("first", "train", "true", "red"),
                    ("second", "test", "true", "green"), ("third", "test", "false", "blue")):
                    file = root / f"{name}.jpg"
                    file.write_bytes(image_bytes(color=colour))
                    writer.writerow((file.name, split, "Ripe", validity, "one-bunch"))
            data = read_dataset(root / "labels.csv", "CSV manifest", "outdoor_classification")
            self.assertEqual(len(data), 2)
            self.assertEqual(prepare_units(data, "test", 4, self.settings), ([], {"cross-split identity": 1}))

    @patch("analysis_pipeline.generate")
    @patch("analysis_pipeline.new_client")
    def test_export_preserves_raw_contradiction_and_can_resume(self, _client, generate):
        report = self.report.model_copy(update={"harvest_status": "unknown", "harvest_readiness": "ready",
            "harvest_status_evidence": ["not an evidence ID"], "maturity_evidence": ["E2"]})
        def response(*args, **kwargs):
            request = RequestLog("Primary", self.options.model, "serving-fixture", "now", 1,
                                 raw_json=report.model_dump_json())
            args[-1].append(request)
            return request
        generate.side_effect = response
        task = Task(Target((self.image,)), self.options, evaluation_task="ordinal_classification")
        result = analyze(task, self.settings, Event())
        self.assertEqual(result.harvest_disposition, "requires_inspection")
        self.assertEqual(result.assessment.harvest_readiness, "ready")
        self.assertEqual(result.maturity_summary, "unripe (provisional)")
        self.assertIn("ordinal taxonomy", generate.call_args.args[1])
        with TemporaryDirectory() as folder:
            save_result(Path(folder), task, result)
            restored = next(iter(restore_results(Path(folder)).values()))
            self.assertEqual(restored.requests[0].raw_json, result.requests[0].raw_json)
            self.assertEqual(restored.serving_model, "serving-fixture")

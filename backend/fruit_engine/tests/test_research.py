"""Local regressions for research classification and dataset provenance."""

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from threading import Event
from unittest.mock import patch

from PIL import Image

from analysis_pipeline import Reference, Result, Target, Task, analyze
from config import AnalysisOptions, Settings
from evaluation_service import evaluate
from gemini_service import RequestLog
from gemini_tuning.dataset import SPLITS, audit, coco_split_paths, common_parser, write_pilot
from image_service import prepare_media, validate_upload
from research_service import FEW_SHOT, GROUNDED, STANDARD, research_context, tuned_receipt, verified_reference_files
from test_workflow import image_bytes, make_report
from validation_service import validate_analysis


class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings()
        self.image = validate_upload(image_bytes(), "test.jpg", self.settings)
        self.options = AnalysisOptions("gemini-3.8-flash", "Accuracy-focused", "high", "high")

    @patch("analysis_pipeline.generate")
    @patch("analysis_pipeline.new_client")
    def test_base_grounded_and_few_shot_use_distinct_inputs(self, _create, generate):
        example = validate_upload(image_bytes(color="green"), "reference.jpg", self.settings)
        expected = make_report(self.image, research_classification="Unripe", research_evidence=["E2", "E3"])
        def reply(*args, **kwargs):
            log = RequestLog("Primary", self.options.model, "reported-version", "now", 1,
                             raw_json=expected.model_dump_json())
            args[-1].append(log)
            return log
        generate.side_effect = reply
        for method in (STANDARD, GROUNDED, FEW_SHOT):
            refs = (Reference(example, "Unripe"),) if method == FEW_SHOT else ()
            result = analyze(Task(Target((self.image,)), replace(self.options, customization=method), refs),
                             self.settings, Event())
            self.assertIsNone(result.error)
            self.assertEqual(result.flags, [])
            self.assertEqual(result.as_record()["customization_method"], method)
            args, kwargs = generate.call_args
            self.assertEqual(len(args[2]), 2 if refs else 1)
            if method == STANDARD:
                self.assertNotIn("10.1038/s41597-025-05227-x", kwargs["system_instruction"])
                self.assertIn("Fruit assessment", kwargs["system_instruction"])
                self.assertIn("Harvest assessment", kwargs["system_instruction"])
                self.assertIsNone(result.knowledge_base_version)
            else:
                self.assertIn("10.1038/s41597-025-05227-x", kwargs["system_instruction"])
        self.assertIn("Fig. 1e", research_context())

    def test_flower_keeps_biological_stage_separate(self):
        report = make_report(
            self.image, research_classification="Flower", research_evidence=["E3"], subject_type="flower",
            visible_fruit_health="unknown", maturity_stage="unknown", severity="unknown",
            harvest_status="unknown", harvest_readiness="unknown", internal_seed_visibility="unknown",
            natural_fruit_detachment="unknown", disease_symptoms="unknown", pest_damage="unknown",
            physical_damage="unknown", maturity_evidence=[], harvest_status_evidence=[], harvest_readiness_evidence=[],
        )
        args = (self.image.image_id, self.image.filename, (self.image,), prepare_media(self.image, self.settings))
        self.assertEqual(validate_analysis(report, *args), [])
        report.maturity_stage = "ripe"
        self.assertTrue(validate_analysis(report, *args))

    def test_abnormal_unknowns_count_against_verified_recall(self):
        report = make_report(self.image, research_classification="unknown")
        result = Result(self.image.image_id, self.image.filename, (self.image.image_id,), "2026-12-10T10:00:00+00:00",
                        self.options, assessment=report)
        metrics = evaluate([result], {result.image_id: {"research_classification": "Abnormal"}},
                           "research_classification")
        self.assertEqual(metrics["accuracy_across_verified"], 0)
        self.assertEqual(metrics["per_class"][0]["recall_including_unknown"], 0)
        self.assertEqual(metrics["abnormal_reported_as_healthy_or_ripe"], 1)

    def test_receipt_requires_success_and_a_regional_endpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "receipt.json"
            data = {"state": "JOB_STATE_SUCCEEDED", "base_model": "gemini-3.8-flash",
                    "endpoint": "projects/my-project/locations/us/endpoints/123"}
            file.write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual(tuned_receipt(file), data)
            file.write_text(json.dumps(dict(data, state="JOB_STATE_RUNNING")), encoding="utf-8")
            self.assertIsNone(tuned_receipt(file))


class DatasetTests(unittest.TestCase):
    def test_local_extracted_coco_root_and_split_override(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("train", "valid", "test"):
                parent = root / name
                (parent / "images").mkdir(parents=True)
                (parent / "coco.json").write_text("{}", encoding="utf-8")
            args = common_parser("fixture").parse_args(["--root", folder])
            files, images = coco_split_paths(args)
            self.assertEqual(files["validation"], root / "valid" / "coco.json")
            self.assertEqual(images["train"], root / "train" / "images")
            override = root / "valid" / "other.json"
            override.write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError):
                coco_split_paths(args)
            args.validation = override
            self.assertEqual(coco_split_paths(args)[0]["validation"], override)

    def test_audit_test_exclusion_and_supported_jsonl(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            files = {}
            roots = {}
            colours = {"test": "darkred", "validation": "forestgreen", "train": "white"}
            for split in SPLITS:
                dst = root / split
                dst.mkdir()
                files[split] = dst / "coco.json"
                roots[split] = dst
                Image.new("RGB", (50, 60), colours[split]).save(dst / "sample.png")
                images = [{"id": 1, "file_name": "sample.png", "width": 50, "height": 60}]
                annotations = [{"id": 1, "image_id": 1, "category_id": 14, "bbox": [2, 8, 45, 45]}]
                if split == "train":
                    (dst / "leak.png").write_bytes((root / "test" / "sample.png").read_bytes())
                    images.append(dict(images[0], id=2, file_name="leak.png"))
                    annotations.append(dict(annotations[0], id=2, image_id=2))
                files[split].write_text(json.dumps({"categories":[{"id":14,"name":"Abnormal"}],
                                                   "images":images,"annotations":annotations}),encoding="utf-8")
            data, report = audit(files, roots, {})
            self.assertEqual(report["splits"]["train"]["excluded"]["cross_split_exact_duplicate"], 1)
            destination = root / "pilot"
            write_pilot(data, report, destination, "gs://example/pilot", dict.fromkeys(SPLITS, 1))
            record = json.loads((destination / "train.jsonl").read_text())
            self.assertEqual(json.loads(record["contents"][1]["parts"][0]["text"]), {"research_classification":"Abnormal"})
            self.assertFalse((destination / "test.jsonl").exists())
            self.assertEqual(len(list(verified_reference_files(destination))), 1)


if __name__ == "__main__":
    unittest.main()

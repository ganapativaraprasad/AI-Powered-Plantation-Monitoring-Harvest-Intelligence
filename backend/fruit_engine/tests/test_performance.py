"""Regression tests for model discovery and verified metric denominators."""

from dataclasses import replace
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from analysis_pipeline import Result
from config import AnalysisOptions, Settings
from evaluation_service import evaluate
from gemini_service import generation_models
from image_service import validate_upload
from test_workflow import image_bytes, make_report


class PerformanceTests(TestCase):
    def test_imbalanced_verified_labels_include_unknown_and_failed_targets(self):
        image = validate_upload(image_bytes(), "fixture.jpg", Settings())
        template = Result("1", "fixture.jpg", ("1",), "2026-12-11T00:00:00+00:00",
                          AnalysisOptions("gemini-3.5-flash-lite", "Standard", "high", "high"))
        inputs = [
            ("Abnormal", "Abnormal"), ("Abnormal", "unknown"), ("Abnormal", None),
            ("Ripe", "Abnormal"), ("Ripe", "Ripe"), ("Flower", "unknown"),
        ]
        labels = {}
        results = []
        for index, (expected, predicted) in enumerate(inputs):
            key = str(index)
            labels[key] = {"research_classification": expected}
            results.append(replace(template, image_id=key,
                           assessment=make_report(image, research_classification=predicted) if predicted else None,
                           error="Unavailable" if predicted is None else None))
        results.append(replace(template, image_id="unlabelled"))
        result = evaluate(results, labels, "research_classification")
        self.assertEqual(result["verified_count"], 6)
        self.assertEqual(result["attempted_targets"], 7)
        self.assertEqual(result["failed_targets"], 1)
        self.assertEqual(result["accuracy_across_verified"], 2 / 6)
        self.assertEqual(result["accuracy_on_classified"], 2 / 3)
        self.assertEqual(result["coverage"], 3 / 6)
        self.assertEqual(result["abnormal_recall"], 1 / 3)
        self.assertAlmostEqual(result["macro_precision"], 0.75)
        self.assertAlmostEqual(result["macro_recall"], (1 / 3 + 0.5) / 3)
        self.assertAlmostEqual(result["macro_f1"], (0.4 + 2 / 3) / 3)
        flower = next(row for row in result["per_class"] if row["label"] == "Flower")
        self.assertIsNone(flower["precision"])
        abnormal = next(row for row in result["per_class"] if row["label"] == "Abnormal")
        self.assertEqual(abnormal["false_negatives"], 2)
        self.assertIn({"expected": "Abnormal", "predicted": "unknown", "count": 2}, result["confusion_matrix"])
        empty = evaluate(results, {}, "research_classification")
        self.assertIsNone(empty["macro_precision"])
        self.assertIsNone(empty["accuracy_across_verified"])

    @patch("gemini_service.new_client")
    def test_generation_listing_excludes_other_methods_and_families(self, create):
        create.return_value.__enter__.return_value.models.list.return_value = [
            SimpleNamespace(name="models/gemini-3.5-flash-lite", supported_actions=["generateContent"]),
            SimpleNamespace(name="models/gemini-embedding-2", supported_actions=["embedContent"]),
            SimpleNamespace(name="models/imagen", supported_actions=["generateContent"]),
        ]
        self.assertEqual(generation_models(Settings()), {"gemini-3.5-flash-lite"})

"""Regression checks with generated images and deterministic Gemini responses."""

import json
import unittest
from dataclasses import replace
from io import BytesIO
from threading import Event
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PIL import Image

from analysis_pipeline import (
    MODES, Reference, Result, Target, Task, analyze, estimated_requests, make_targets,
)
from config import AnalysisOptions, Settings
from evaluation_service import evaluate
from export_service import csv_export, json_export
from gemini_service import RequestLog, api_failure, generate, retry_after
from image_service import prepare_media, validate_upload
from rate_limiter import Cancelled, LocalLimit, RateLimiter
from schemas import FruitAnalysis, Observation
from validation_service import validate_analysis


def image_bytes(fmt="JPEG", color="darkorange", size=(1000, 1024)):
    buffer = BytesIO()
    Image.new("RGB", size, color).save(buffer, fmt)
    return buffer.getvalue()


def make_report(image, **changes):
    stalk = {
        "evidence_id": "E1", "source_id": image.image_id, "region": "top",
        "feature": "stalk_connection", "observation": "The stalk joins the palm crown.",
        "inferred_cause": None,
    }
    color = dict(stalk, evidence_id="E2", feature="colour", observation="Most fruitlets are dark purple.")
    attachment = dict(stalk, evidence_id="E3", feature="structure", observation="Fruitlets remain tightly attached.")
    data = {
        "image_id": image.image_id, "filename": image.filename, "fruit_identification": "oil palm",
        "subject_type": "fruit_bunch", "image_quality": "good", "image_quality_issues": [],
        "image_analysis_limitations": [], "same_subject": "not_applicable",
        "visible_fruit_health": "apparently healthy", "visible_abnormalities": [],
        "disease_symptoms": "none visible", "suspected_disease": None, "disease_evidence": [],
        "pest_damage": "none visible", "suspected_pest_type": None, "pest_damage_evidence": [],
        "physical_damage": "none visible", "physical_damage_evidence": [],
        "severity": "none", "severity_evidence": [],
        "maturity_stage": "unripe", "maturity_evidence": ["E2", "E3"],
        "natural_fruit_detachment": "none_visible", "natural_detachment_evidence": [],
        "harvest_status": "attached_to_tree", "harvest_status_evidence": ["E1"],
        "harvest_readiness": "not_ready", "harvest_readiness_evidence": ["E2", "E3"],
        "internal_seed_visibility": "not_exposed", "internal_seed_health": "unknown",
        "visible_internal_abnormalities": [], "internal_assessment_limitations": ["Kernel not exposed."],
        "evidence_by_image": [{
            "image_id": image.image_id, "filename": image.filename, "image_quality": "good",
            "image_quality_issues": [], "cavity_status": "none_visible", "cavity_evidence": [],
            "observations": [stalk, color, attachment],
        }],
        "conflicting_observations": [], "assessment_uncertainty": "low", "requires_expert_review": False,
        "additional_images_required": False, "recommended_image_views": [],
        "detailed_observations": ["Visible fruitlets are tightly attached."],
        "recommendations": ["Recheck maturity in the field."],
    }
    return FruitAnalysis.model_validate({**data, **changes})


class ImageTests(unittest.TestCase):
    def test_formats_and_duplicates(self):
        for name, fmt in (("one.jpg", "JPEG"), ("two.JPEG", "JPEG"), ("three.png", "PNG"), ("four.webp", "WEBP")):
            data = image_bytes(fmt)
            result = validate_upload(data, name, Settings())
            self.assertEqual(result.original, data)
            self.assertEqual((result.width, result.height), (1000, 1024))
        data = image_bytes()
        self.assertEqual(validate_upload(data, "a.jpg", Settings()).digest,
                         validate_upload(data, "b.jpg", Settings()).digest)

    def test_invalid_images(self):
        for data, name, settings in (
            (b"not an image", "corrupt.png", Settings()),
            (image_bytes("PNG"), "mismatch.jpg", Settings()),
            (b"x" * (1024**2 + 1), "large.jpg", Settings(max_mb=1)),
            (image_bytes(), "many-pixels.jpg", Settings(max_megapixels=1)),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate_upload(data, name, settings)

    def test_orientation_and_crop_mapping(self):
        image = Image.new("RGB", (1000, 1200), "red")
        exif = image.getexif()
        exif[274] = 6
        buffer = BytesIO()
        image.save(buffer, "JPEG", exif=exif)
        item = validate_upload(buffer.getvalue(), "oriented.jpg", Settings())
        self.assertEqual((item.width, item.height), (1200, 1000))
        media = prepare_media(item, Settings(), "Selected region", (25, 25, 75, 75))
        self.assertEqual(media[1].box, (300, 250, 900, 750))
        self.assertEqual(media[1].image_id, item.image_id)
        self.assertEqual(len(prepare_media(item, Settings(), "Overlapping regions")), 5)
        with self.assertRaises(ValueError):
            prepare_media(item, Settings(), "Selected region", (90, 25, 10, 75))

    def test_blur_and_lighting_indicators(self):
        item = validate_upload(image_bytes(color="black"), "dark.jpg", Settings())
        self.assertIn("Mostly dark pixels", item.quality_issues)
        self.assertIn("Low edge detail or possible blur", item.quality_issues)


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings()
        self.item = validate_upload(image_bytes(), "bunch.jpg", self.settings)
        self.media = prepare_media(self.item, self.settings)
        self.options = AnalysisOptions("gemini-4-hydrogen", "Accuracy-focused", "high", "high")

    def check(self, report):
        return validate_analysis(report, self.item.image_id, self.item.filename, (self.item,), self.media)

    def test_healthy_and_harvested(self):
        self.assertEqual(self.check(make_report(self.item)), [])
        harvested = make_report(
            self.item, maturity_stage="ripe", harvest_status="already_harvested", harvest_readiness="not_applicable",
        )
        harvested.evidence_by_image[0].observations[0].feature = "severed_stalk"
        harvested.evidence_by_image[0].observations[0].observation = "The stalk has a cleanly cut woody cross-section."
        self.assertEqual(self.check(harvested), [])

    def test_overripe_fruit_can_still_have_no_visible_damage(self):
        report = make_report(
            self.item, maturity_stage="overripe", harvest_status="already_harvested",
            harvest_readiness="not_applicable",
        )
        report.evidence_by_image[0].observations[0].feature = "severed_stalk"
        report.evidence_by_image[0].observations[0].observation = "The stalk has a cleanly cut woody cross-section."
        self.assertEqual(report.visible_fruit_health, "apparently healthy")
        self.assertEqual(self.check(report), [])

    def test_unrelated_image_withholds_all_palm_assessments(self):
        report = make_report(
            self.item, fruit_identification="other fruit", subject_type="unrelated",
            visible_fruit_health="unknown", maturity_stage="unknown", maturity_evidence=[],
            harvest_status="unknown", harvest_status_evidence=[], harvest_readiness="unknown",
            harvest_readiness_evidence=[], natural_fruit_detachment="unknown",
            disease_symptoms="unknown", pest_damage="unknown", physical_damage="unknown",
            severity="unknown", internal_seed_visibility="unknown", assessment_uncertainty="insufficient_evidence",
        )
        report.evidence_by_image[0].observations.clear()
        self.assertEqual(self.check(report), [])

    def test_collage_preserves_panel_regions_and_parent_id(self):
        report = make_report(self.item, subject_type='collage', visible_fruit_health='unknown', maturity_stage='unknown',
            harvest_status='unknown', harvest_readiness='unknown', severity='unknown', natural_fruit_detachment='unknown',
            disease_symptoms='unknown', pest_damage='unknown', physical_damage='unknown', internal_seed_visibility='unknown',
            maturity_evidence=[], harvest_status_evidence=[], harvest_readiness_evidence=[])
        record = report.evidence_by_image[0]
        record.observations[0].region = "Top panel, stalk"
        record.observations[1].region = "Lower panel, fruitlet close-up"
        self.assertEqual(self.check(report), [])
        self.assertEqual(record.image_id, self.item.image_id)
        self.assertNotEqual(record.observations[0].region, record.observations[1].region)

    def test_contradictions(self):
        for changes, message in (
            ({"harvest_status": "already_harvested"}, "not-applicable"),
            ({"harvest_status": "unknown", "harvest_readiness": "ready"}, "Unknown harvest status"),
            ({"maturity_evidence": ["E2"]}, "beyond colour"),
            ({"physical_damage": "Cracked fruitlets"}, "apparently healthy"),
            ({"severity": "severe"}, "Positive severity"),
            ({"internal_seed_health": "Apparently healthy"}, "Unexposed kernel"),
            ({"image_quality": "unusable"}, "withhold"),
            ({"fruit_identification": "other fruit"}, "withhold"),
            ({"conflicting_observations": ["Maturity cues disagree."]}, "expert inspection"),
            ({"disease_evidence": ["absent-ID"]}, "unknown evidence ID"),
        ):
            with self.subTest(changes=changes):
                self.assertTrue(any(message in issue for issue in self.check(make_report(self.item, **changes))))

    def test_attached_fruitlet_cavity_is_not_detachment(self):
        report = make_report(self.item, natural_fruit_detachment="visible", natural_detachment_evidence=["E3"])
        report.evidence_by_image[0].observations[2].feature = "attached_fruitlet_cavity"
        self.assertTrue(any("not natural detachment" in issue for issue in self.check(report)))

    def test_uncorroborated_empty_sites_are_flagged_even_if_model_is_confident(self):
        report = make_report(self.item, natural_fruit_detachment="visible", natural_detachment_evidence=["E3"])
        row = report.evidence_by_image[0]
        row.cavity_status = "empty_attachment_sites"
        row.cavity_evidence = ["E3"]
        row.observations[2].feature = "empty_socket"
        self.assertTrue(any("not corroborated" in issue for issue in self.check(report)))
        self.assertEqual(report.natural_fruit_detachment, "visible")
        report.harvest_readiness = "ready"
        result = Result(
            self.item.image_id, self.item.filename, (self.item.image_id,), "2026-12-10T10:00:00+00:00", self.options,
            assessment=report, flags=self.check(report),
        )
        self.assertEqual(result.as_record()["harvest_disposition"], "requires_inspection")
        self.assertEqual(result.as_record()["assessment"]["harvest_readiness"], "ready")

    def test_ambiguous_cavity_requires_expert_review_and_closeup(self):
        report = make_report(self.item, natural_fruit_detachment="visible", natural_detachment_evidence=["E3"])
        row = report.evidence_by_image[0]
        row.cavity_status = "uncertain"
        row.cavity_evidence = ["E3"]
        row.observations[2].feature = "empty_socket"
        self.assertTrue(any("ambiguous cavities" in issue.lower() for issue in self.check(report)))
        self.assertTrue(any("cannot establish natural" in issue.lower() for issue in self.check(report)))

    def test_fungal_like_evidence_is_distinct_from_an_inferred_condition(self):
        report = make_report(
            self.item, visible_fruit_health="abnormal", visible_abnormalities=["White filamentous patches."],
            disease_symptoms="White filamentous material between fruitlets.", suspected_disease="Possible fungal growth",
            disease_evidence=["E4"], severity="mild", severity_evidence=["E4"],
        )
        report.evidence_by_image[0].observations.append(Observation(
            evidence_id="E4", source_id=self.item.image_id, region="Lower fruitlets",
            feature="fungal_like_growth", observation="White filamentous material.",
            inferred_cause="Possible fungal growth",
        ))
        self.assertEqual(self.check(report), [])

    def test_cut_open_kernel_requires_visible_exposure(self):
        report = make_report(self.item, internal_seed_visibility="exposed",
                             internal_seed_health="Visible kernel surface has a dark patch.",
                             visible_internal_abnormalities=["Dark patch."])
        self.assertTrue(any("exposed kernel" in issue.lower() for issue in self.check(report)))
        report.evidence_by_image[0].observations.append(Observation(
            evidence_id="E4", source_id=self.item.image_id, region="Cut section",
            feature="exposed_kernel", observation="Kernel surface visible in section.", inferred_cause=None,
        ))
        self.assertEqual(self.check(report), [])

    @patch("analysis_pipeline.generate")
    @patch("analysis_pipeline.new_client")
    def test_large_group_keeps_all_parent_ids_through_synthesis(self, _client, request):
        images = [
            validate_upload(image_bytes(color=(index*10, 30, 0), size=(96, 96)), f"{index}.jpg", self.settings)
            for index in range(13)
        ]
        by_id = {image.image_id: image for image in images}
        target = Target(tuple(images))
        def reply(*args, **kwargs):
            prompt, stage = args[1], args[4]
            selected = next(line for line in prompt.splitlines() if line.startswith("Target images: "))
            selected_ids = [entry["image_id"] for entry in json.loads(selected.removeprefix("Target images: "))]
            subset = Target(tuple(by_id[key] for key in selected_ids))
            rows = []
            for index, item in enumerate(subset.images):
                row = make_report(item).evidence_by_image[0]
                if index:
                    for obs in row.observations:
                        obs.evidence_id = f"V{index}-{obs.evidence_id}"
                rows.append(row)
            report = make_report(
                subset.images[0], image_id=subset.image_id, filename=subset.filename,
                same_subject="confirmed" if len(subset.images) > 1 else "not_applicable",
                evidence_by_image=rows,
            )
            if "synthesis" in stage:
                self.assertIn("Prior reports are observations", prompt)
                self.assertEqual(args[2], [])
            log = RequestLog(stage, self.options.model, "served", "today", 1, raw_json=report.model_dump_json())
            args[-1].append(log)
            return log
        request.side_effect = reply
        result = analyze(Task(target, self.options), self.settings, Event())
        self.assertIsNone(result.error)
        self.assertEqual(result.flags, [])
        self.assertEqual(len(result.assessment.evidence_by_image), 13)
        self.assertEqual([entry.stage for entry in result.requests],
                         ["Primary views 1", "Primary views 2", "Primary synthesis"])

    def test_mode_planning(self):
        images = [validate_upload(image_bytes(color=(index*15, 0, 0)), f"{index}.jpg", self.settings) for index in range(5)]
        self.assertEqual(len(make_targets(MODES[2], images)), 5)
        target = make_targets(MODES[1], images)[0]
        options = replace(self.options, crop_mode="Overlapping regions", verify=True)
        self.assertEqual(estimated_requests(Task(target, options)), (4, 8))
        self.assertEqual(target.image_id, Target(tuple(reversed(images))).image_id)

    @patch("analysis_pipeline.generate")
    @patch("analysis_pipeline.new_client")
    def test_independent_verification_and_exports(self, _client, request):
        initial = make_report(self.item)
        second = make_report(self.item, maturity_stage="underripe")
        def reply(*args, **kwargs):
            stage = args[4]
            data = initial if stage == "Primary" else second
            log = RequestLog(stage, self.options.model, "served-version", "today", 1, raw_json=data.model_dump_json())
            args[-1].append(log)
            return log
        request.side_effect = reply
        options = replace(self.options, profile="Deep Analysis", verify=True)
        result = analyze(Task(Target((self.item,)), options), self.settings, Event())
        self.assertIsNone(result.error)
        self.assertEqual(result.assessment.maturity_stage, "unripe")
        self.assertEqual(result.verification.maturity_stage, "underripe")
        self.assertTrue(result.requires_review)
        self.assertIn("maturity stage", result.flags[0])
        self.assertEqual(len(result.requests), 2)
        record = json.loads(json_export([result.as_record()]))[0]
        self.assertEqual(record["serving_model"], "served-version")
        self.assertIn(self.item.image_id, csv_export([result]))
        labels = {self.item.image_id: {"maturity_stage": "unripe"}}
        metrics = evaluate([result], labels, "maturity_stage")
        self.assertEqual(metrics["accuracy_on_classified"], 1)
        self.assertEqual(metrics["coverage"], 1)
        unknown = replace(result, assessment=make_report(self.item, maturity_stage="unknown"))
        self.assertEqual(evaluate([unknown], labels, "maturity_stage")["unknown_rate"], 1)
        self.assertIsNone(evaluate([unknown], labels, "maturity_stage")["accuracy_on_classified"])

    @patch("analysis_pipeline.generate")
    @patch("analysis_pipeline.new_client")
    def test_bad_json_is_retained(self, _client, request):
        def reply(*args, **kwargs):
            log = RequestLog("Primary", self.options.model, None, "today", 1, raw_json="{invalid")
            args[-1].append(log)
            return log
        request.side_effect = reply
        result = analyze(Task(Target((self.item,)), self.options), self.settings, Event())
        self.assertEqual(result.error_kind, "schema")
        self.assertEqual(result.requests[0].raw_json, "{invalid")

    def test_reference_is_not_a_target(self):
        task = Task(Target((self.item,)), self.options, (Reference(self.item, "Expert label"),))
        result = analyze(task, self.settings, Event())
        self.assertIn("cannot also be an expert reference", result.error)
        self.assertEqual(result.requests, [])


class TransportTests(unittest.TestCase):
    def test_quota_and_retry_after(self):
        for message, retries in (("per day quota exhausted", False), ("per minute quota exhausted", True)):
            exc = SimpleNamespace(code=429, message=message, response=SimpleNamespace(headers={"Retry-After": "4"}))
            failure, eligible = api_failure(exc, "test-model")
            self.assertEqual(failure.kind, "quota")
            self.assertEqual(eligible, retries)
            self.assertEqual(retry_after(exc.response), 4)

    def test_daily_quota_detail_takes_priority_over_retry_after(self):
        details = {"error": {"details": [
            {"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel"}]},
            {"retryDelay": "3s"},
        ]}}
        exc = SimpleNamespace(code=429, message="Quota exceeded", details=details, response=None)
        _, eligible = api_failure(exc, "test-model")
        self.assertFalse(eligible)

    @patch("gemini_service.LIMITER")
    def test_files_transport_cleans_up_remote_object(self, limiter):
        client = MagicMock()
        client.files.upload.return_value = SimpleNamespace(name="files/example", uri="https://example.invalid/asset")
        client.models.generate_content.return_value = SimpleNamespace(
            model_version="served", usage_metadata=None, text='{"result":"ok"}',
        )
        image = validate_upload(image_bytes(size=(96,96)), "sample.jpg", Settings())
        media = prepare_media(image, Settings())
        options = AnalysisOptions("gemini-4-hydrogen", "Deep Analysis", "xhigh", "high")
        with patch("gemini_service.INLINE_LIMIT", 1):
            response = generate(client, "Inspection", media, {}, "Primary", options, Settings(), Event(), [])
        self.assertEqual(response.serving_model, "served")
        client.files.delete.assert_called_once_with(name="files/example")
        kwargs = client.models.generate_content.call_args.kwargs
        self.assertEqual(kwargs["contents"][-1].file_data.file_uri, "https://example.invalid/asset")
        self.assertEqual(kwargs["config"].thinking_config.thinking_level.value, "XHIGH")
        limiter.acquire.assert_called_once()

    def test_local_limit_and_cancellation(self):
        limiter = RateLimiter(clock=lambda: 100)
        flag = Event()
        reservation = limiter.acquire("test", 10, (5, 100, 1), flag)
        limiter.reconcile(reservation, 14)
        self.assertEqual(limiter.usage("test"), (1, 14, 1))
        with self.assertRaises(LocalLimit):
            limiter.acquire("test", 10, (5, 100, 1), flag)
        flag.set()
        with self.assertRaises(Cancelled):
            limiter.acquire("test", 10, (5, 100, 2), flag)


if __name__ == "__main__":
    unittest.main()

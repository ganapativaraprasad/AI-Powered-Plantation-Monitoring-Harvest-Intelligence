"""Fruit Intelligence regression tests with synthetic field inputs."""

import csv
from dataclasses import replace
from datetime import date
from io import StringIO
import json
from threading import Event
from unittest import TestCase
from unittest.mock import patch

from pydantic import ValidationError

from analysis_pipeline import Result, Target, Task, analyze
from config import AnalysisOptions, Settings
from evaluation_service import evaluate_harvest_time
from export_service import csv_export, json_export
from fruit_intelligence import derive_intelligence
from gemini_service import RequestLog
from harvest_time import HarvestContext, HarvestEstimate, context_issues, estimate_harvest
from image_service import prepare_media, validate_upload
from test_workflow import image_bytes, make_report
from validation_service import validate_analysis

TODAY = date(2026, 12, 10)
DAY_20 = date(2026, 12, 20)
DAY_24 = date(2026, 12, 24)
STAMP = "2026-12-10T10:00:00+00:00"


class HarvestTimeTests(TestCase):
    def setUp(self):
        self.settings = Settings()
        self.image = validate_upload(image_bytes(), "current.jpg", self.settings)
        self.report = make_report(self.image, fruit_visibility="adequate", health_evidence=["E3"])
        self.context = HarvestContext(
            capture_date=TODAY, flowering_date=date(2026, 10, 11), duration_anchor="flowering",
            duration_min_days=70, duration_max_days=74, expert_confirmed=True, expert_source="Synthetic field rule #1",
        )
        self.options = AnalysisOptions("gemini-4-hydrogen", "Accuracy-focused", "high", "high")

    def estimate(self, context=None, report=None, flags=None):
        return estimate_harvest(report or self.report, context or self.context, TODAY,
                                flags=flags or [], review=False)

    def test_no_duration_evidence_leaves_days_and_dates_null(self):
        estimate = self.estimate(HarvestContext(capture_date=TODAY))
        self.assertEqual(estimate.status, "insufficient_evidence")
        self.assertIsNone(estimate.estimated_days_to_harvest)
        self.assertIsNone(estimate.suggested_harvest_date)
        self.assertEqual(estimate.recommended_reinspection_date, TODAY)

    def test_independently_verified_range_uses_python_dates(self):
        estimate = self.estimate()
        self.assertEqual((estimate.estimated_days_min, estimate.estimated_days_to_harvest, estimate.estimated_days_max), (10, 12, 14))
        self.assertEqual((estimate.harvest_window_start, estimate.harvest_window_end), (DAY_20, DAY_24))
        self.assertEqual(estimate.suggested_harvest_date, date(2026, 12, 22))
        self.assertIsNone(self.estimate(self.context.model_copy(update={"capture_date": None})).estimated_days_to_harvest)

    def test_verified_past_observation_and_unknown_current_stage(self):
        changed = self.context.model_copy(update={
            "duration_anchor": "previous_observation", "previous_observation_date": date(2026, 12, 1),
            "previous_maturity_stage": "underripe", "same_bunch_history_verified": True, "fruit_bunch_id": "B7",
            "duration_min_days": 19, "duration_max_days": 23,
        })
        raw = self.report.model_copy(update={"maturity_stage": "unknown"})
        result = self.estimate(changed, raw)
        self.assertEqual(result.harvest_window_end, DAY_24)
        self.assertEqual(result.harvest_estimation_uncertainty, "high")
        self.assertIsNone(self.estimate(changed.model_copy(update={"same_bunch_history_verified": False}), raw).estimated_days_to_harvest)

    def test_verified_ready_requires_same_day_record_without_contradiction(self):
        raw = self.report.model_copy(update={"maturity_stage": "ripe", "harvest_readiness": "ready"})
        self.assertIsNone(self.estimate(HarvestContext(capture_date=TODAY), raw).estimated_days_to_harvest)
        context = HarvestContext(capture_date=TODAY, verified_ready_on=TODAY, expert_confirmed=True, expert_source="Fixture")
        self.assertEqual(self.estimate(context, raw).estimated_days_to_harvest, 0)
        self.assertIsNone(self.estimate(context).estimated_days_to_harvest)
        self.assertIsNone(self.estimate(context, raw, ["Conflicting evidence"]).estimated_days_to_harvest)
        stale = context.model_copy(update={"capture_date": date(2026, 12, 9), "verified_ready_on": date(2026, 12, 9)})
        self.assertIsNone(self.estimate(stale, raw).estimated_days_to_harvest)
        window = self.context.model_copy(update={"duration_min_days": 60, "duration_max_days": 61})
        self.assertEqual(self.estimate(window).estimated_days_to_harvest, 1)

    def test_harvested_flower_and_unrelated_never_get_window(self):
        for raw, expected in [
            (self.report.model_copy(update={"harvest_status": "already_harvested"}), "not_applicable"),
            (self.report.model_copy(update={"subject_type": "flower"}), "not_applicable"),
            (self.report.model_copy(update={"fruit_identification": "other fruit"}), "insufficient_evidence"),

            (self.report.model_copy(update={"fruit_visibility": "insufficient"}), "insufficient_evidence"),
        ]:
            with self.subTest(expected=expected):
                forecast = self.estimate(report=raw)
                self.assertEqual(forecast.status, expected)
                self.assertIsNone(forecast.harvest_window_start)

    def test_unknown_attachment_preserves_a_conditional_field_forecast(self):
        raw = self.report.model_copy(update={"harvest_status": "unknown", "harvest_readiness": "unknown"})
        self.assertTrue(self.estimate(report=raw).conditional_on_attachment)
        self.assertEqual(self.estimate(report=raw).harvest_window_end, DAY_24)

    def test_harvested_review_is_independent_of_harvest_timing(self):
        report = self.report.model_copy(update={"harvest_status": "already_harvested", "harvest_readiness": "not_applicable"})
        result = derive_intelligence(report, self.context, "B7", TODAY, ["Conflicting damage evidence"])
        self.assertEqual(result.ai_review_status, "Under Review")
        self.assertEqual(result.harvest_candidate_status, "Not Applicable")
        self.assertEqual(result.harvest_time.status, "not_applicable")

    def test_reversed_bounds_future_and_expired_windows(self):
        for updates in (
            {"duration_min_days": 75}, {"capture_date": DAY_20}, {"duration_max_days": 50, "duration_min_days": 49},
        ):
            with self.subTest(updates=updates):
                self.assertEqual(self.estimate(self.context.model_copy(update=updates)).status, "insufficient_evidence")
        with self.assertRaises(ValidationError):
            HarvestEstimate(status="estimated", estimated_days_min=7, estimated_days_to_harvest=6,
                            estimated_days_max=5, suggested_harvest_date=TODAY, harvest_window_start=DAY_24,
                            harvest_window_end=DAY_20, harvest_estimation_basis="fixture",
                            harvest_estimation_uncertainty="low")
        with self.assertRaises(ValidationError):
            HarvestContext(duration_min_days=-1)

    def test_attention_preserves_maturity_and_blocks_estimates(self):
        raw = self.report.model_copy(update={"pest_damage": "Chewed cavities", "severity": "severe",
                                            "maturity_stage": "ripe", "harvest_readiness": "ready"})
        intel = derive_intelligence(raw, self.context, "fruit-test", TODAY, [])
        self.assertEqual(raw.maturity_stage, "ripe")
        self.assertEqual(intel.fruit_condition, "Needs Attention")
        self.assertEqual(intel.ai_review_status, "Under Review")
        self.assertTrue(intel.attention_required)
        self.assertIsNone(intel.harvest_time.estimated_days_to_harvest)
        self.assertIsNone(intel.review_metadata.approved_harvest_date)

    def test_kernel_and_visibility_checks_and_no_approval_schema(self):
        raw = self.report.model_copy(update={"kernel_condition": "Dark patch", "fruit_visibility": "insufficient"})
        flags = validate_analysis(raw, self.image.image_id, self.image.filename, (self.image,), prepare_media(self.image, self.settings))
        self.assertTrue(any("direct exposure" in item for item in flags))
        self.assertTrue(any("withhold" in item for item in flags))
        payload = self.report.model_dump()
        payload["approved_harvest_date"] = "2026-12-25"
        with self.assertRaises(ValidationError):
            type(raw).model_validate(payload)

    def test_exports_preserve_raw_and_evaluate_only_matched_dates(self):
        result = Result(self.image.image_id, self.image.filename, (self.image.image_id,),
                        STAMP, self.options, assessment=self.report, harvest_context=self.context)
        saved = json.loads(json_export(result.as_record()))
        self.assertEqual(saved["fruit_intelligence"]["capture_date"], TODAY.isoformat())
        row = next(csv.DictReader(StringIO(csv_export([result]))))
        self.assertEqual(row["estimated_days_to_harvest"], "12")
        self.assertEqual(row["harvest_window_start"], DAY_20.isoformat())
        self.assertEqual(row["visible_fruit_health"], "apparently healthy")
        self.assertEqual(evaluate_harvest_time([result], {})["count"], 0)
        paired = evaluate_harvest_time([result], {result.image_id: DAY_24})
        self.assertEqual((paired["count"], paired["mae_days"], paired["rmse_days"]), (1, 2, 2))

    @patch("analysis_pipeline.generate")
    @patch("analysis_pipeline.new_client")
    def test_verified_history_is_separate_and_does_not_enter_target_evidence(self, _client, call):
        history = validate_upload(image_bytes(color="blue"), "previous.jpg", self.settings)
        target = Target((self.image,))
        inconsistent = Task(target, self.options, history=(history,))
        self.assertIsNotNone(analyze(inconsistent, self.settings, Event()).error)
        call.assert_not_called()
        context = self.context.model_copy(update={"fruit_bunch_id": "B7", "same_bunch_history_verified": True,
                                                  "previous_observation_date": date(2026, 12, 1)})
        self.assertEqual(context_issues(context, TODAY, has_history=True), [])
        def response(*args, **kwargs):
            self.assertTrue(any(part.source_id == "HIST-1" for part in args[2]))
            self.assertIn("HIST-labelled", args[1])
            self.assertNotIn("Synthetic field rule #1", args[1])
            log = RequestLog("Primary", self.options.model, self.options.model, STAMP, 1,
                             raw_json=self.report.model_dump_json())
            args[-1].append(log)
            return log
        call.side_effect = response
        result = analyze(Task(target, self.options, harvest_context=context, history=(history,)), self.settings, Event())
        self.assertIsNone(result.error, result.error)
        self.assertEqual(result.historical_images[0]["source_id"], "HIST-1")
        self.assertEqual([item["original_image_id"] for item in result.as_record()["evidence_sources"]],
                         [self.image.image_id] * 3)

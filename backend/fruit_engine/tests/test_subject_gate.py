import unittest
from types import SimpleNamespace

from schemas import subject_status, withhold_unsupported_findings
from test_workflow import make_report


class SubjectGateTests(unittest.TestCase):
    def test_rejected_targets_cannot_retain_fruit_predictions(self):
        image = SimpleNamespace(image_id="IMG-1", filename="target.jpg")
        for fields, expected in [
            ({"subject_type": "unrelated"}, "no_identifiable_oil_palm_fruit"),
            ({"fruit_identification": "other fruit"}, "no_identifiable_oil_palm_fruit"),
            ({"image_quality": "unusable"}, "insufficient_image_quality"),
            ({"fruit_visibility": "insufficient"}, "insufficient_evidence"),
        ]:
            with self.subTest(fields=fields):
                original = make_report(image, suspected_disease="unsupported",
                                       outdoor_classification="Ripe", **fields)
                report = withhold_unsupported_findings(original)
                self.assertEqual(subject_status(report), expected)
                for name in ("maturity_stage", "visible_fruit_health", "harvest_readiness",
                             "outdoor_classification", "severity"):
                    self.assertEqual(getattr(report, name), "unknown")
                self.assertIsNone(report.suspected_disease)
                self.assertTrue(all(not view.observations for view in report.evidence_by_image))
                self.assertEqual(report.filename, original.filename)

    def test_partial_bunch_and_flower_keep_source_observations(self):
        image = SimpleNamespace(image_id="IMG-1", filename="target.jpg")
        for kind in ("fruit_bunch", "flower"):
            report = make_report(image, subject_type=kind, fruit_visibility="partial")
            self.assertIs(withhold_unsupported_findings(report), report)

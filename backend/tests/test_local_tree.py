from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import dedent
from types import ModuleType, SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
import sys

from backend.app.local_tree import BUNDLE, LocalTreeFailure, LocalTreeProvider
from backend.app.local_tree_worker import (
    BASE_SPECIES_HEAD, MIXED_SPECIES_HEAD, SPECIES_ENCODER, load_species_classifier, review_dense_canopy,
)
from backend.tree_count.telemetry import TreeTelemetry


class LocalSpeciesClassifierTests(TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.checkout = Path(scratch.name)
        self.assist = self.checkout / "weights/bioclip-oil-palm-assist.json"
        self.make_file(self.assist)
        self.classifier = Mock(return_value=SimpleNamespace(two_crown_views=True))
        package = ModuleType("palm_detection")
        species = ModuleType("palm_detection.bioclip_species")
        species.BioClipCrownClassifier = self.classifier
        species.OIL_ASSIST_CONFIG = self.assist
        self.update_counts = species.update_counts = Mock()
        modules = patch.dict(sys.modules, {package.__name__: package, species.__name__: species})
        modules.start()
        self.addCleanup(modules.stop)

    def make_file(self, path):
        path = self.checkout / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()

    def test_worker_prefers_mixed_head_and_disables_legacy_oil_assist(self):
        self.make_file(BASE_SPECIES_HEAD)
        self.make_file(MIXED_SPECIES_HEAD)

        load_species_classifier(self.checkout)

        self.classifier.assert_called_once_with(
            self.checkout / SPECIES_ENCODER, self.checkout / MIXED_SPECIES_HEAD, oil_assist=None,
        )

    def test_worker_falls_back_to_aerial_head_with_its_assist(self):
        self.make_file(BASE_SPECIES_HEAD)
        self.classifier.return_value = SimpleNamespace()

        load_species_classifier(self.checkout)

        self.classifier.assert_called_once_with(
            self.checkout / SPECIES_ENCODER, self.checkout / BASE_SPECIES_HEAD, oil_assist=self.assist,
        )

    def test_provider_accepts_a_checkout_with_only_the_mixed_species_head(self):
        for path in ("palm_detection/inference.py", BUNDLE, BUNDLE.with_suffix(".pt"), SPECIES_ENCODER, MIXED_SPECIES_HEAD):
            self.make_file(path)

        provider = LocalTreeProvider(str(self.checkout), sys.executable)

        self.assertIsNone(provider.configuration_error)

    def test_dense_review_excludes_weak_small_edge_box_from_counting(self):
        established = [{"xyxy": [x, 150, x + 160, 310], "score": 0.65, "species": "oil_palm"}
                       for x in (20, 210, 400, 590)]
        fragment = {"xyxy": [945, 160, 995, 230], "score": 0.30, "species": "oil_palm"}
        strong_edge = {"xyxy": [945, 300, 995, 370], "score": 0.65, "species": "coconut"}
        weak_inner = {"xyxy": [830, 300, 880, 370], "score": 0.30, "species": "uncertain"}
        prediction = {"palms": established + [fragment, strong_edge, weak_inner],
                      "review_proposals": [], "excluded_detections": []}

        review_dense_canopy(SimpleNamespace(shape=(800, 1000, 3)), prediction, self.classifier.return_value)

        counted = self.update_counts.call_args.args[1]
        self.assertCountEqual(counted, established + [strong_edge, weak_inner])
        self.assertEqual(prediction["review_proposals"], [fragment])
        self.assertEqual(fragment["review_reason"], "weak_edge_detection")


class LocalWorkerTests(TestCase):
    def test_worker_reuses_the_process_after_an_invalid_upload(self):
        with TemporaryDirectory() as directory:
            worker_script = Path(directory) / "worker.py"
            worker_script.write_text(dedent("""\
                import json
                import os
                from pathlib import Path
                import sys

                for line in sys.stdin:
                    work = Path(json.loads(line))
                    content = (work / "upload").read_bytes()
                    if not content:
                        (work / "invalid_image").touch()
                        continue
                    for phase in ("detecting", "classifying", "annotating"):
                        (work / phase).touch()
                    result = {"model": str(os.getpid()), "species_model": "fixture",
                              "detection_limit_reached": False, "palm_count": len(content),
                              "species_counts": {"coconut": len(content)}, "profile": "standard",
                              "palms": [], "review_proposals": []}
                    (work / "result.json").write_text(json.dumps(result))
                    (work / "annotation.jpg").write_bytes(content)
                    (work / "complete").touch()
                """), encoding="utf-8")
            stages = []
            with patch("backend.app.local_tree.WORKER", worker_script), patch.object(
                LocalTreeProvider, "configuration_error", None,
            ):
                provider = LocalTreeProvider(directory, sys.executable)
                try:
                    provider.prewarm()
                    process = provider._worker
                    with provider.batch() as batch:
                        first = batch.analyze("a", {"_id": "first"}, b"one", telemetry=TreeTelemetry(stages.append))
                        with self.assertRaisesRegex(LocalTreeFailure, "could not read"):
                            batch.analyze("a", {"_id": "bad"}, b"", telemetry=TreeTelemetry(lambda _: None))
                    with provider.batch() as batch:
                        second = batch.analyze("b", {"_id": "second"}, b"two images", telemetry=TreeTelemetry(lambda _: None))
                finally:
                    provider.close()

            self.assertEqual(first.model_version, second.model_version)
            self.assertEqual((first.survey_id, first.image_id, first.total_tree_count), ("a", "first", 3))
            self.assertEqual((second.survey_id, second.image_id, second.annotation_jpeg), ("b", "second", b"two images"))
            self.assertEqual(stages, ["local palm detection", "crown detection", "species classification", "preparing results"])
            self.assertEqual(process.returncode, 0)

import io
import json
import unittest
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import call, patch

import httpx2
from google import genai
from google.genai import errors, types
from PIL import Image

from backend.fruit_engine.rate_limiter import LocalLimit
from backend.tree_count.gemini import GeminiFailure
from backend.tree_count.batch import ScanCheckpoints, TreeBatch
from backend.tree_count.pipeline import ImageScan, encode_image
from backend.tree_count.telemetry import TreeTelemetry
from backend.tree_count.tree_counting import PROMPT_VERSIONS, TreeCounter
from backend.tree_count.v5 import Verifications


def response(**data):
    return SimpleNamespace(candidates=[SimpleNamespace(finish_reason=types.FinishReason.STOP)],
                           text=json.dumps(data))


def fixture_analyzer(**options):
    with patch("backend.tree_count.gemini.genai.Client"):
        return TreeCounter(api_key="fixture", prompt_version="v5", **options)


def crown(box, center, *, doubtful=False, palm=True):
    return dict(box_2d=box, crown_center_2d=center, partially_visible=False,
                uncertain_detection=doubtful, palm_form=palm)


def label(key, species, review=False):
    return dict(id=key, species=species, needs_verification=review)


class V5Tests(unittest.TestCase):
    def test_sdk_serializes_v5_schema_with_separate_key(self):
        real_client = genai.Client
        requests = []

        def respond(request):
            requests.append(request)
            return httpx2.Response(200, json={"usageMetadata": {
                "promptTokenCount": 10, "candidatesTokenCount": 5, "thoughtsTokenCount": 2,
            }, "candidates": [{
                "finishReason": "STOP", "content": {"parts": [{"text": '{"crowns":[]}'}]},
            }]})

        def local_client(**kwargs):
            options = kwargs["http_options"]
            kwargs["http_options"] = options.model_copy(update={
                "client_args": {**options.client_args, "transport": httpx2.MockTransport(respond)},
            })
            return real_client(**kwargs)

        with patch("backend.tree_count.gemini.genai.Client", side_effect=local_client):
            counter = TreeCounter(api_key="tree-only-fixture", prompt_version="v5")
            try:
                phases = []
                counter.telemetry = TreeTelemetry(phases.append)
                self.assertEqual(counter.analyze(b"fixture").trees, [])
                performance = counter.telemetry.snapshot()
            finally:
                counter.close()
        self.assertEqual(phases, ["crown detection"])
        self.assertEqual(performance["requests"][0]["http_status"], 200)
        self.assertEqual((performance["input_tokens"], performance["output_tokens"]), (10, 5))
        self.assertEqual(performance["requests"][0]["thinking_tokens"], 2)
        self.assertEqual(len(requests), 1)
        request = requests[0]
        self.assertTrue(request.url.path.endswith("/models/gemini-3.5-flash-lite:generateContent"))
        self.assertEqual(request.headers["x-goog-api-key"], "tree-only-fixture")
        self.assertEqual(request.extensions["timeout"]["read"], 90)
        body = json.loads(request.content)
        self.assertIn("crowns", body["generationConfig"]["responseJsonSchema"]["properties"])
        self.assertEqual(len(body["contents"][0]["parts"]), 2)

    def test_tree_counter_uses_tree_only_legacy_prompts_in_palm_scope(self):
        for version in (version for version in PROMPT_VERSIONS if version not in {"v5", "v6"}):
            with self.subTest(version=version), patch("backend.tree_count.gemini.genai.Client") as client:
                counter = TreeCounter(api_key="fixture", palms_only=True, prompt_version=version)
                self.addCleanup(counter.close)
                generate = client.return_value.models.generate_content
                generate.return_value = response(trees=[])
                counter.analyze(b"fixture")
                generate.assert_called_once()
                request = generate.call_args.kwargs
                self.assertEqual(len(request["contents"]), 2)
                prompt = request["contents"][-1]
                self.assertIn("Palm-only mode: return only recognizable palms", prompt)
                self.assertNotIn("discoloration", prompt)
                self.assertNotIn("uncertain condition", prompt)
                schema = json.dumps(request["config"].response_json_schema)
                for field in ("fruit", "condition", "leaf_colour", "discoloration", "damage", "abnormal_marks"):
                    self.assertNotIn(f'"{field}"', schema)
                self.assertEqual('"crown_center_2d"' in schema, version == "v4")

    def test_tree_counter_uses_crown_centres_when_deduplicating(self):
        with patch("backend.tree_count.gemini.genai.Client") as client:
            counter = TreeCounter(api_key="fixture", prompt_version="v5")
            self.addCleanup(counter.close)
            generate = client.return_value.models.generate_content
            partial = crown([0, 500, 200, 700], [100, 600], palm=False)
            partial["partially_visible"] = True
            generate.side_effect = [
                response(crowns=[
                    crown([100, 100, 500, 500], [200, 200]),
                    crown([110, 110, 510, 510], [202, 202]),
                    crown([110, 110, 510, 510], [410, 410]),
                    partial,
                    crown([600, 500, 760, 700], [630, 560], doubtful=True),
                ]),
                response(labels=[
                    {"id": key, "species": species, "needs_verification": False}
                    for key, species in enumerate(("oil_palm", "oil_palm", "coconut", "banana"), 1)
                ]),
            ]
            image = io.BytesIO()
            Image.new("RGB", (512, 512), "green").save(image, format="PNG")
            image.seek(0)
            prediction, _ = counter.predict(image, "mixed.png")
        self.assertEqual(generate.call_count, 2)
        self.assertEqual(prediction["counts"]["total"], 3)
        self.assertEqual(prediction["counts"]["partial"], 1)
        self.assertEqual(prediction["counts"]["uncertain_detection"], 1)
        self.assertEqual(prediction["duplicates_removed"], {"trees": 1})
        self.assertEqual([tree["id"] for tree in prediction["trees"]], ["T1", "T2", "T3", "T4"])
        self.assertEqual([tree["crown_center_2d"] for tree in prediction["trees"]],
                         [[100, 600], [200, 200], [410, 410], None])

    def test_timeout_keeps_stage_and_retries_only_failed_work(self):
        analyzer = fixture_analyzer()
        requests = analyzer.client.models.generate_content
        requests.side_effect = [
            errors.ServerError(504, {"message": "private gateway detail"}),
            response(crowns=[crown([100, 100, 500, 500], [210, 210])]),
            response(labels=[label(1, "oil_palm", True)]),
            httpx2.ReadTimeout("private URL"), httpx2.ReadTimeout("private URL"), httpx2.ReadTimeout("private URL"),
            response(decisions=[{"id": 1, "species": "coconut"}]),
        ]
        image = io.BytesIO()
        Image.new("RGB", (256, 256), "green").save(image, format="JPEG")
        scan = ImageScan()
        with patch("backend.tree_count.gemini.sleep") as backoff:
            image.seek(0)
            provisional, _ = analyzer.predict(image, "sample", scan=scan)
            image.seek(0)
            final, _ = analyzer.predict(image, "sample", scan=scan)
        self.assertEqual([event.args[0] for event in backoff.call_args_list], [1, 1, 2])
        self.assertEqual(provisional["status"], "partial")
        self.assertEqual(provisional["overview_review"]["pending_stage"], "ambiguous species verification")
        self.assertEqual(provisional["counts"]["other_palm"], 1)
        self.assertEqual(provisional["counts"]["oil_palm"], 0)
        self.assertEqual(final["status"], "ok")
        self.assertEqual(final["counts"]["coconut"], 1)
        self.assertEqual(final["trees"][0]["crown_center_2d"], [210, 210])
        self.assertEqual(requests.call_count, 7)

    def test_survey_overview_keeps_count_and_resumes_after_verification_quota(self):
        from backend.app.tree_counting import GeminiBatchAdapter

        image = io.BytesIO()
        Image.new("RGB", (256, 256), "green").save(image, format="JPEG")
        content = image.getvalue()
        metadata = {"_id": "image", "name": "sample.jpg", "digest": sha256(content).hexdigest()}
        checkpoints = ScanCheckpoints()
        with patch("backend.tree_count.gemini.genai.Client") as client:
            requests = client.return_value.models.generate_content
            requests.side_effect = [
                response(crowns=[crown([100, 100, 500, 500], [210, 210])]),
                response(labels=[label(1, "other_palm", True)]),
                errors.ClientError(429, {"message": "private provider detail"}),
                response(decisions=[{"id": 1, "species": "coconut"}]),
            ]
            batch = TreeBatch("fixture", checkpoints, scan_mode="overview")
            self.addCleanup(batch.close)
            adapter = GeminiBatchAdapter(batch)
            provisional = adapter.analyze("survey", metadata, content, actor_id="actor")
            self.assertEqual((provisional.analysis_status, provisional.total_tree_count), ("partial", 1))
            self.assertIsNotNone(provisional.annotation_jpeg)
            self.assertIn("quota", provisional.overview_review["error"])
            self.assertEqual(requests.call_count, 3)

            final = adapter.analyze("survey", metadata, content, actor_id="actor")
            self.assertEqual(final.analysis_status, "completed")
            self.assertEqual(final.tree_counts_by_type["coconut"], 1)
            self.assertEqual(requests.call_count, 4)

    def test_crown_existence_and_label_are_independent(self):
        analyzer = fixture_analyzer()
        requests = analyzer.client.models.generate_content
        requests.side_effect = [
            response(crowns=[crown([0, 0, 500, 500], [150, 150]),
                             crown([20, 20, 520, 520], [151, 151]),
                             crown([30, 30, 530, 530], [300, 300], palm=False),
                             crown([600, 500, 760, 700], [630, 560], doubtful=True)]),
            response(labels=[label(1, "oil_palm"), label(2, "oil_palm"), label(3, "other", True),
                             label(99, "coconut")]),
            response(decisions=[{"id": 3, "species": "uncertain"}, {"id": 99, "species": "coconut"}]),
        ]
        image = io.BytesIO()
        Image.new("RGB", (260, 260), "green").save(image, format="JPEG")
        image.seek(0)
        prediction, _ = analyzer.predict(image, "sample")
        self.assertEqual(prediction["counts"]["total"], 2)
        self.assertEqual(prediction["counts"]["oil_palm"], 1)
        self.assertEqual(prediction["counts"]["uncertain"], 1)
        self.assertEqual(prediction["counts"]["uncertain_detection"], 1)
        self.assertEqual(prediction["duplicates_removed"]["trees"], 1)
        self.assertEqual(len(requests.call_args_list[2].kwargs["contents"]), 2)

    def test_empty_crowns_skip_classification_and_verification(self):
        analyzer = fixture_analyzer()
        generate = analyzer.client.models.generate_content
        generate.return_value = response(crowns=[])
        self.assertEqual(analyzer.analyze(b"fixture").trees, [])
        generate.assert_called_once()

    def test_preferred_verifier_runs_once_and_primary_handles_remaining_checks(self):
        analyzer = fixture_analyzer(preferred_verifier="gemini-4-hydrogen")
        self.addCleanup(analyzer.close)
        generate = analyzer.client.models.generate_content
        generate.side_effect = [response(decisions=[{"id": 1, "species": "coconut"}])] * 2
        for _ in range(2):
            analyzer._generate(b"fixture", "verify crown 1", Verifications, stage="ambiguous species verification")

        self.assertEqual([request.kwargs["model"] for request in generate.call_args_list],
                         ["gemini-4-hydrogen", analyzer.model])
        config = generate.call_args_list[0].kwargs["config"]
        self.assertEqual(config.thinking_config.thinking_level, types.ThinkingLevel.LOW)
        self.assertEqual(config.http_options.timeout, 30_000)

    def test_preferred_verifier_quota_falls_back_without_discarding_crowns(self):
        analyzer = fixture_analyzer(preferred_verifier="gemini-4-hydrogen")
        self.addCleanup(analyzer.close)
        generate = analyzer.client.models.generate_content
        generate.side_effect = [
            response(crowns=[crown([0, 0, 500, 500], [200, 200])]),
            response(labels=[label(1, "other_palm", True)]),
            errors.ClientError(429, {"error": {"details": [
                {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "20s"},
            ]}}),
            response(decisions=[{"id": 1, "species": "coconut"}]),
        ]
        analyzer.telemetry = TreeTelemetry(lambda _: None)

        with patch("backend.tree_count.gemini.sleep") as backoff:
            result = analyzer.analyze(b"fixture")

        self.assertEqual([tree.species for tree in result.trees], ["coconut"])
        self.assertEqual([request["model"] for request in analyzer.telemetry.requests],
                         [analyzer.model, analyzer.model, "gemini-4-hydrogen", analyzer.model])
        backoff.assert_not_called()

    def test_shared_request_limiter_waits_before_sending_crown_request(self):
        limits = (12, 250_000, 500)
        with patch("backend.tree_count.gemini.genai.Client"), patch("backend.fruit_engine.rate_limiter.RateLimiter") as limiter:
            limiter.return_value.acquire.side_effect = [LocalLimit("Busy", "busy"), None]
            analyzer = TreeCounter(api_key="fixture", prompt_version="v5", request_limiter=limiter.return_value,
                                   request_limits={"gemini-3.5-flash-lite": limits})
        self.addCleanup(analyzer.close)
        generate = analyzer.client.models.generate_content
        generate.return_value = response(crowns=[])
        stages = []
        analyzer.telemetry = TreeTelemetry(stages.append)

        analyzer.analyze(b"fixture")

        waits = limiter.return_value.acquire.call_args_list
        self.assertEqual(waits, [call(analyzer.model, 0, limits, analyzer._stop, max_wait=0),
                                 call(analyzer.model, 0, limits, analyzer._stop)])
        self.assertEqual(stages, ["crown detection", "waiting for Gemini rate limit", "crown detection"])
        generate.assert_called_once()

    def test_retry_after_and_sanitize_provider_errors(self):
        analyzer = fixture_analyzer()
        generate = analyzer.client.models.generate_content
        generate.side_effect = [
            errors.ServerError(503, {"message": "private response"}),
            errors.ServerError(503, {"message": "private response"},
                               response=httpx2.Response(503, headers={"Retry-After": "7"})),
            response(crowns=[]),
            errors.ClientError(429, {"message": "private response"}),
        ]
        with patch("backend.tree_count.gemini.sleep") as backoff, self.assertLogs("backend.tree_count.gemini") as logs:
            self.assertEqual(analyzer.analyze(b"fixture").trees, [])
            with self.assertRaisesRegex(GeminiFailure, "quota") as failure:
                analyzer.analyze(b"fixture")
        self.assertEqual(backoff.call_args_list, [call(10), call(20)])
        self.assertTrue(failure.exception.stop_batch)
        self.assertNotIn("private response", str(failure.exception))
        self.assertNotIn("private response", "\n".join(logs.output))

    def test_service_overload_retries_with_longer_backoff(self):
        analyzer = fixture_analyzer()
        generate = analyzer.client.models.generate_content
        generate.side_effect = [errors.ServerError(503, {"message": "busy"}) for _ in range(3)] + [response(crowns=[])]
        with patch("backend.tree_count.gemini.sleep") as backoff:
            self.assertEqual(analyzer.analyze(b"fixture").trees, [])
        self.assertEqual(backoff.call_args_list, [call(10), call(20), call(40)])
        self.assertEqual(generate.call_count, 4)

    def test_temporary_limit_retries_classification_without_redetecting_crowns(self):
        analyzer = fixture_analyzer()
        generate = analyzer.client.models.generate_content
        throttle = errors.ClientError(429, {"error": {"details": [
            {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "12.5s"},
        ]}}, response=httpx2.Response(429, headers={"Retry-After": "10"}))
        generate.side_effect = [response(crowns=[crown([0, 0, 500, 500], [200, 200])]),
                                throttle, throttle, response(labels=[label(1, "coconut")])]
        stages = []
        analyzer.telemetry = TreeTelemetry(stages.append)

        with patch("backend.tree_count.gemini.sleep") as backoff:
            result = analyzer.analyze(b"fixture")

        self.assertEqual([tree.species for tree in result.trees], ["coconut"])
        self.assertEqual(backoff.call_args_list, [call(12.5), call(25)])
        operations = [list(request.kwargs["config"].response_json_schema["properties"])
                      for request in generate.call_args_list]
        self.assertEqual(operations, [["crowns"], ["labels"], ["labels"], ["labels"]])
        self.assertEqual(stages, ["crown detection", "species classification", "waiting for Gemini rate limit",
                                  "species classification", "waiting for Gemini rate limit", "species classification"])
        self.assertEqual(analyzer.telemetry.snapshot()["retry_count"], 2)

    def test_exhausted_quota_or_long_retry_hint_does_not_block_worker(self):
        for quota_id, value, delay in (("RequestsPerDayPerProject", "100", "15s"),
                                       ("RequestsPerMinutePerProject", "0", "15s"),
                                       ("RequestsPerMinutePerProject", "15", "120s")):
            with self.subTest(quota_id=quota_id, value=value, delay=delay):
                analyzer = fixture_analyzer()
                generate = analyzer.client.models.generate_content
                generate.side_effect = errors.ClientError(429, {"error": {"details": [
                    {"@type": "type.googleapis.com/google.rpc.QuotaFailure",
                     "violations": [{"quotaId": quota_id, "quotaValue": value}]},
                    {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay},
                ]}})

                with patch("backend.tree_count.gemini.sleep") as backoff:
                    with self.assertRaisesRegex(GeminiFailure, "quota") as failure:
                        analyzer.analyze(b"fixture")

                self.assertTrue(failure.exception.stop_batch)
                generate.assert_called_once()
                backoff.assert_not_called()

    def test_interactive_overload_switches_models_and_preserves_stages(self):
        image = io.BytesIO()
        Image.new("RGB", (256, 256), "green").save(image, format="JPEG")
        content = image.getvalue()
        metadata = {"_id": "image", "name": "sample.jpg", "digest": sha256(content).hexdigest()}
        primary, backup = "primary", "backup"
        with patch("backend.tree_count.gemini.genai.Client") as client, patch("backend.tree_count.gemini.sleep") as backoff:
            batch = TreeBatch("fixture", ScanCheckpoints(), model=primary, scan_mode="overview",
                              interactive=True, fallback_model=backup)
            self.addCleanup(batch.close)
            generate = client.return_value.models.generate_content
            generate.side_effect = [
                errors.ServerError(503, {"message": "busy"}),
                response(crowns=[crown([100, 100, 500, 500], [210, 210])]),
                response(labels=[label(1, "coconut")]),
            ]
            stages = []
            prediction, annotation = batch.predict("survey", metadata, content,
                                                   telemetry=TreeTelemetry(stages.append))
            self.assertEqual([attempt.kwargs["model"] for attempt in generate.call_args_list],
                             [primary, backup, backup])
            self.assertEqual(stages, ["image preprocessing", "crown detection", "species classification",
                                      "preparing results"])
            self.assertEqual(backoff.call_args_list, [call(0)])
            self.assertEqual(prediction["serving_models"], [backup])
            self.assertEqual(prediction["counts"]["coconut"], 1)
            self.assertTrue(annotation)

    def test_interactive_overload_stops_quickly_if_both_models_are_busy(self):
        with patch("backend.tree_count.gemini.genai.Client") as client, patch("backend.tree_count.gemini.sleep") as backoff:
            counter = TreeCounter(api_key="fixture", interactive=True, fallback_model="backup")
            self.addCleanup(counter.close)
            generate = client.return_value.models.generate_content
            generate.side_effect = [errors.ServerError(503, {"message": "busy"}) for _ in range(3)]
            with self.assertRaisesRegex(GeminiFailure, "HTTP 503.*3 attempts"):
                counter.analyze(b"fixture")
            self.assertEqual(generate.call_count, 3)
            self.assertEqual(backoff.call_args_list, [call(0), call(2)])

    def test_jpeg_optimization_preserves_bytes_and_source(self):
        for size in ((400, 300), (2048, 200), (2049, 1025)):
            for max_side in (None, 2048):
                with self.subTest(size=size, max_side=max_side):
                    image = Image.new("RGB", size, "green")
                    image.putpixel((size[0] - 1, size[1] - 1), (255, 0, 70))
                    image.info["comment"] = b"private metadata"
                    reference = image.copy()
                    if max_side is not None:
                        reference.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
                    scrubbed = Image.new("RGB", reference.size)
                    scrubbed.paste(reference)
                    expected = io.BytesIO()
                    scrubbed.save(expected, format="JPEG", quality=92)
                    self.assertEqual(encode_image(image, max_side), (expected.getvalue(), reference.size))
                    self.assertEqual(image.size, size)
                    self.assertEqual(image.info["comment"], b"private metadata")

    def test_checkpoint_is_scoped_to_actor_image_model_and_expires(self):
        image = io.BytesIO()
        Image.new("RGB", (64, 64), "green").save(image, format="PNG")
        content = image.getvalue()
        metadata = {"_id": "one", "grid_id": "grid", "name": "image.png", "digest": sha256(content).hexdigest()}
        detected = response(crowns=[crown([0, 0, 500, 500], [200, 200])])
        rejected = SimpleNamespace(candidates=[])
        classified = response(labels=[label(1, "coconut")])
        store = ScanCheckpoints(ttl=10)
        with (patch("backend.tree_count.gemini.genai.Client") as client,
              patch("backend.tree_count.batch.monotonic", return_value=100) as clock):
            batch = TreeBatch("fixture", store)
            self.addCleanup(batch.close)
            generate = client.return_value.models.generate_content
            generate.side_effect = [detected, rejected, detected, classified, detected, classified,
                                    detected, classified, detected, classified]
            with self.assertRaisesRegex(GeminiFailure, "species classification"):
                batch.predict("survey", metadata, content, actor_id="alice")
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                batch.predict("survey", metadata, b"different bytes", actor_id="alice")
            batch.predict("survey", metadata, content, actor_id="bob")
            batch.committed()
            batch.predict("survey", {**metadata, "_id": "different"}, content, actor_id="alice")
            batch.committed()
            with patch.object(batch._counter, "model", "different-model"):
                batch.predict("survey", metadata, content, actor_id="alice")
                batch.committed()
            clock.return_value = 111
            metrics = TreeTelemetry(lambda _: None)
            batch.predict("survey", metadata, content, actor_id="alice", telemetry=metrics)
            self.assertEqual(metrics.resumed_stages, [])
            self.assertEqual(generate.call_count, 10)

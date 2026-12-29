"""Use real MongoDB and GridFS with a deterministic Gemini adapter."""
import os
import time
import unittest
from datetime import date
from io import BytesIO
from secrets import token_urlsafe
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from google.genai import errors
from PIL import Image

from backend.app.database import connect
from backend.app.engine import FruitEngine
from backend.app.main import create_app
from backend.app.seed import seed
from backend.app.settings import Settings
from backend.app.tree_counting import provider_for
from backend.tree_count.tests.test_v5 import crown, label, response as gemini_response


def register_test_farm(client, headers):
    location = {"state": "Andhra Pradesh", "district": "West Godavari", "mandal": "Palakollu", "village": "Example"}
    owner = client.post("/api/v1/farmers", headers=headers, json={
        **location, "name": "Survey Farmer", "mobile": "9888888888"})
    owner.raise_for_status()
    owner_id = owner.json()["_id"]
    farm = client.post(f"/api/v1/farmers/{owner_id}/farms", headers=headers, json={
        **location, "name": "Survey Farm", "land_area": 10, "land_unit": "acres",
        "crop_type": "Oil Palm", "plantation_type": "oil_palm"})
    farm.raise_for_status()
    return {"farmer_id": owner_id, "farm_id": farm.json()["_id"]}


class StubEngine(FruitEngine):
    def resolve_config(self, config):
        return config

    def analyze(self, images, config, capture_date, progress=None, *, stop=None):
        return {"filename": images[0].filename, "serving_model": "fixture",
                "analysis_mode": config.mode, "assessment": {"fruit_identification": "oil palm"},
                "validated_maturity": "ripe (provisional)", "validated_harvest_status": "attached_to_tree",
                "harvest_disposition": "requires_inspection",
                "fruit_intelligence": {"fruit_condition": "Good", "harvest_time": {"status": "insufficient_evidence"}}}


class TreeCredentialTests(unittest.TestCase):
    def test_override_and_missing_credentials(self):
        settings = Settings()
        settings.tree_provider = "gemini"
        engine = StubEngine()
        settings.tree_gemini_api_key = "tree-override-fixture"
        with patch.object(engine, "settings") as fruit_settings:
            self.assertFalse(create_app(settings, engine).state.tree.configuration_error)
            fruit_settings.assert_not_called()

        settings.tree_gemini_api_key = ""
        with patch.object(engine, "settings", return_value=SimpleNamespace(api_key="")):
            self.assertIn("GEMINI_API_KEY", create_app(settings, engine).state.tree.configuration_error)


class FruitModelAccessTests(unittest.TestCase):
    def test_default_fruit_model_matches_gemini_35_tree_model(self):
        from backend.app.engine import Settings as FruitSettings
        from backend.tree_count.gemini import DEFAULT_MODEL as TREE_MODEL

        with patch.dict(os.environ, {}, clear=True), patch("config.dotenv_values", return_value={}):
            self.assertEqual(FruitSettings.load().model, "gemini-3.5-flash-lite")
            self.assertEqual(FruitEngine().models()["default"], TREE_MODEL)

    def test_automatic_fallback_is_key_specific_and_explicit_models_are_checked(self):
        from backend.app.analysis import Run
        from backend.app.engine import AnalysisError

        engine = FruitEngine()
        settings = SimpleNamespace(api_key="first-key", model="gemini-4-hydrogen", fallback_model="gemini-3.5-flash-lite")
        run = Run(survey_id="test", image_ids=["image"])
        with patch.object(engine, "settings", return_value=settings), patch(
            "backend.app.engine.generation_models", side_effect=[
                frozenset({"gemini-3.5-flash-lite"}), frozenset({"gemini-4-hydrogen"}),
            ],
        ) as list_models:
            self.assertEqual(engine.resolve_config(run).model, "gemini-3.5-flash-lite")
            self.assertEqual(engine.resolve_config(run).model, "gemini-3.5-flash-lite")
            with self.assertRaises(AnalysisError):
                engine.resolve_config(run.model_copy(update={"model": "gemini-4-hydrogen"}))
            with self.assertRaises(AnalysisError):
                engine.resolve_config(run.model_copy(update={"verification_model": "gemini-4-hydrogen"}))
            self.assertEqual(list_models.call_count, 1)
            settings.api_key = "second-key"
            self.assertEqual(engine.resolve_config(run).model, "gemini-4-hydrogen")
            self.assertEqual(list_models.call_count, 2)


@unittest.skipUnless(os.getenv("RUN_MONGO_TESTS") == "1", "set RUN_MONGO_TESTS=1 with local MongoDB")
class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings()
        self.settings.database = "plantation_test_" + uuid4().hex
        self.settings.secret = token_urlsafe(48)
        self.settings.secure_cookie = False
        self.settings.tree_provider = "mock"
        self.engine = StubEngine()
        self.app = create_app(self.settings, self.engine)
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.addCleanup(self.cleanup_app)
        self.passwords = {"supervisor": token_urlsafe(24), "manager": token_urlsafe(24)}
        seed(self.app.state.db, self.passwords["supervisor"], self.passwords["manager"])

    def cleanup_app(self):
        self.client.__exit__(None, None, None)
        with connect(self.settings) as connection:
            connection.drop_database(self.settings.database)

    def login(self, persona):
        response = self.client.post("/api/v1/auth/login",
            json={"email": f"{persona}@plantation.local", "password": self.passwords[persona]})
        self.assertEqual(response.status_code, 200)
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        return {"Authorization": "Bearer " + response.json()["access_token"]}

    def new_survey(self, headers):
        destination = register_test_farm(self.client, headers)
        response = self.client.post("/api/v1/surveys", headers=headers, json={
            **destination, "survey_date": date.today().isoformat()})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def wait_job(self, job, headers):
        for _ in range(120):
            result = self.client.get("/api/v1/jobs/" + job, headers=headers).json()
            if not result["active"]:
                return result
            time.sleep(.05)
        self.fail("Analysis remained queued")

    def photo(self, color):
        out = BytesIO()
        Image.new("RGB", (128, 128), color).save(out, format="PNG")
        return out.getvalue()

    def test_analysis_cancellation_preserves_saved_work_and_unlocks_both_surveys(self):
        supervisor = self.login("supervisor")
        manager = self.login("manager")
        destination = register_test_farm(self.client, supervisor)

        def setup(colors):
            created = self.client.post("/api/v1/surveys", headers=supervisor,
                                       json={**destination, "survey_date": date.today().isoformat()})
            self.assertEqual(created.status_code, 201, created.text)
            survey = created.json()
            ids = []
            for color in colors:
                response = self.client.post(f"/api/v1/surveys/{survey['_id']}/images", headers=supervisor,
                                            data={"view": "top"}, files={"image": (color+".png", self.photo(color), "image/png")})
                self.assertEqual(response.status_code, 201, response.text)
                ids.append(response.json()["_id"])
            return {"survey_id": survey["_id"], "image_ids": ids}

        first = setup(["green", "yellow", "orange"])
        second = setup(["blue"])
        route = "/api/v1/tree-count/analyze"
        entered = Event()
        tree = self.app.state.tree
        analyze = tree.analyze

        def stop_second(survey_id, image, content, *, telemetry, **options):
            if image["_id"] == first["image_ids"][1]:
                entered.set()
                telemetry.stop.wait(8)
                telemetry.check_stop()
            return analyze(survey_id, image, content, telemetry=telemetry, **options)

        with patch.object(tree, "analyze", side_effect=stop_second) as mocked:
            response = self.client.post(route, headers=supervisor, json=first)
            self.assertEqual(response.status_code, 202, response.text)
            running = response.json()["_id"]
            self.assertTrue(entered.wait(6))
            response = self.client.post(route, headers=supervisor, json=second)
            self.assertEqual(response.status_code, 202, response.text)
            queued = response.json()["_id"]
            self.assertEqual(self.client.post(f"/api/v1/jobs/{running}/cancel", headers=manager).status_code, 403)
            cancelled = self.client.post(f"/api/v1/jobs/{queued}/cancel", headers=supervisor)
            self.assertEqual(cancelled.status_code, 204)
            self.assertEqual(self.wait_job(queued, supervisor)["status"], "cancelled")
            self.assertEqual(self.client.post(f"/api/v1/jobs/{running}/cancel", headers=supervisor).status_code, 204)
            outcome = self.wait_job(running, supervisor)
            self.assertEqual((outcome["status"], outcome["done"], outcome["failed"]), ("cancelled", 1, 0))
            self.assertEqual(mocked.call_count, 2)

        db = self.app.state.db
        self.assertEqual(db.results.count_documents({"job_id": running, "analysis_status": "completed"}), 1)
        self.assertEqual(db.results.count_documents({"job_id": queued}), 0)
        for payload in (first, second):
            survey = db.surveys.find_one({"_id": payload["survey_id"]})
            self.assertNotIn("running_job", survey)
            self.assertEqual(len(survey["images"]), len(payload["image_ids"]))
        retry = self.client.post(route, headers=supervisor, json=second)
        self.assertEqual(retry.status_code, 202, retry.text)
        self.assertEqual(self.wait_job(retry.json()["_id"], supervisor)["status"], "completed")

    def test_cancel_combined_job_stops_both_modules(self):
        supervisor = self.login("supervisor")
        survey = self.new_survey(supervisor)
        image_ids = {}
        for view, color in (("top", "green"), ("close", "orange")):
            uploaded = self.client.post(f"/api/v1/surveys/{survey['_id']}/images", headers=supervisor,
                                        data={"view": view}, files={"image": (view+".png", self.photo(color), "image/png")})
            self.assertEqual(uploaded.status_code, 201, uploaded.text)
            image_ids[view] = uploaded.json()["_id"]
        tree_started, fruit_started = Event(), Event()

        def wait_tree(*args, telemetry, **options):
            tree_started.set()
            telemetry.stop.wait(10)
            telemetry.check_stop()
            raise AssertionError("Expected tree analysis to be cancelled")

        def wait_fruit(*args, stop, **options):
            fruit_started.set()
            stop.wait(10)
            return {"error_kind": "cancelled", "error": "Analysis cancelled"}

        with patch.object(self.app.state.tree, "analyze", side_effect=wait_tree), patch.object(self.engine, "analyze", side_effect=wait_fruit):
            queued = self.client.post("/api/v1/analysis/both", headers=supervisor, json={
                "tree": {"survey_id": survey["_id"], "image_ids": [image_ids["top"]]},
                "fruit": {"survey_id": survey["_id"], "image_ids": [image_ids["close"]]},
            })
            self.assertEqual(queued.status_code, 202, queued.text)
            ident = queued.json()["_id"]
            self.assertTrue(tree_started.wait(6) and fruit_started.wait(6))
            self.assertEqual(self.client.post(f"/api/v1/jobs/{ident}/cancel", headers=supervisor).status_code, 204)
            final = self.wait_job(ident, supervisor)
            self.assertEqual([final[key] for key in ("status", "tree_status", "fruit_status")], ["cancelled"] * 3)
            self.assertEqual((final["done"], final["failed"]), (0, 0))

        self.assertEqual(self.app.state.db.results.count_documents({"job_id": ident}), 0)

    def test_auth_rotation_and_role_scoping(self):
        self.assertEqual(self.client.get("/api/v1/areas").status_code, 401)
        self.assertEqual(self.client.post("/api/v1/auth/login", json={"email":"supervisor@plantation.local","password":"wrong"}).status_code, 401)
        supervisor = self.login("supervisor")
        refreshed = self.client.post("/api/v1/auth/refresh")
        self.assertEqual(refreshed.status_code, 200)
        self.assertEqual(self.client.get("/api/v1/auth/me", headers=supervisor).json()["role"], "supervisor")
        self.assertEqual(self.client.post("/api/v1/auth/logout").status_code, 204)
        self.assertEqual(self.client.get("/api/v1/auth/me", headers=supervisor).status_code, 401)

    def test_survey_analysis_submission_recheck_and_approval(self):
        s = self.login("supervisor")
        m = self.login("manager")
        survey = self.new_survey(s)
        ident = survey["_id"]
        path = "/api/v1/surveys/" + ident
        self.assertEqual(self.client.post(path+"/decision",headers=m,json={"action":"approve"}).status_code,409)
        ids = []
        for color,view in (("orange","close"),("green","close"),("black","top")):
            photo = self.photo(color)
            response = self.client.post(path+"/images", headers=s, data={"view":view}, files={"image":(color+".png",photo,"image/png")})
            self.assertEqual(response.status_code, 201, response.text)
            key = response.json()["_id"]
            ids.append(key)
            self.assertEqual(self.client.get(path+"/images/"+key,headers=s).content,photo)
        fruit = self.client.post("/api/v1/fruit/analyze-multiview",headers=s,json={"survey_id":ident,"image_ids":ids[:2]})
        self.assertEqual(fruit.status_code,202,fruit.text)
        self.assertEqual(self.wait_job(fruit.json()["_id"],s)["status"],"completed")
        tree = self.client.post("/api/v1/tree-count/analyze",headers=s,json={"survey_id":ident,"image_ids":ids[2:]})
        self.assertEqual(tree.status_code,202,tree.text)
        self.assertEqual(self.wait_job(tree.json()["_id"],s)["status"],"completed")
        result = self.client.get(path, headers=s).json()
        self.assertEqual(len(result["candidates"]),1)
        self.assertTrue(next(x for x in result["results"] if x["kind"]=="tree")["record"]["is_mock"])
        candidate = result["candidates"][0]["id"]
        request = {"action":"submit","notes":"Verified in the field.","candidate_ids":[candidate],"proposed_date":date.today().isoformat()}
        self.assertEqual(self.client.post(path+"/decision",headers=s,json=request).json()["state"],"submitted")
        self.assertEqual(self.client.post(path+"/decision",headers=s,json={"action":"approve"}).status_code,403)
        self.assertEqual(self.client.post(path+"/decision",headers=m,json={"action":"recheck","notes":"Photograph the stalk."}).json()["state"],"recheck")
        self.assertEqual(self.client.post(path+"/decision",headers=s,json=request).json()["state"],"submitted")
        decision = self.client.post(path+"/decision",headers=m,json={"action":"approve","approved_date":date.today().isoformat()})
        self.assertEqual(decision.json()["state"],"approved",decision.text)
        self.assertEqual(self.client.post(path+"/decision",headers=m,json={"action":"progress","progress":"completed","completion":{"actual_date":date.today().isoformat(),"quantity":100,"unit":"kg"}}).json()["plan"]["progress"],"completed")
        self.assertTrue(self.client.get("/api/v1/notifications",headers=s).json())
        self.assertTrue(self.app.state.db.surveys.find_one({"_id":ident})["history"])

    def test_combined_job_persists_both_modules_and_unlocks_survey(self):
        headers = self.login("supervisor")
        survey = self.new_survey(headers)
        ident = survey["_id"]
        path = "/api/v1/surveys/" + ident
        ids = {}
        for color, view in (("black", "top"), ("orange", "close"), ("green", "close")):
            response = self.client.post(path + "/images", headers=headers, data={"view": view},
                                        files={"image": (color + ".png", self.photo(color), "image/png")})
            self.assertEqual(response.status_code, 201, response.text)
            ids[color] = response.json()["_id"]
        response = self.client.post("/api/v1/analysis/both", headers=headers, json={
            "tree": {"survey_id": ident, "image_ids": [ids["black"]]},
            "fruit": {"survey_id": ident, "image_ids": [ids["orange"], ids["green"]]},
        })
        self.assertEqual(response.status_code, 202, response.text)
        job = self.wait_job(response.json()["_id"], headers)
        self.assertEqual((job["status"], job["done"], job["failed"]), ("completed", 3, 0))
        self.assertEqual((job["tree_status"], job["fruit_status"]), ("completed", "completed"))
        detail = self.client.get(path, headers=headers).json()
        self.assertEqual(len(detail["results"]), 3)
        self.assertNotIn("running_job", detail["survey"])

    def test_notification_pages_only_return_recipient_records(self):
        from backend.app.database import now
        headers = self.login("supervisor")
        db = self.app.state.db
        for index in range(25):
            db.notifications.insert_one({"_id": f"notice-{index:02d}", "user_id": "demo-supervisor",
                                         "created_at": now(), "message": str(index), "read": False})
        first = self.client.get("/api/v1/notifications/page?offset=0&limit=10", headers=headers).json()
        last = self.client.get("/api/v1/notifications/page?offset=20&limit=10", headers=headers).json()
        self.assertEqual((first["total"], len(first["items"]), len(last["items"])), (25, 10, 5))
        self.assertTrue(all(item["user_id"] == "demo-supervisor" for item in first["items"] + last["items"]))
        self.assertFalse({item["_id"] for item in first["items"]} & {item["_id"] for item in last["items"]})

    def test_gemini_tree_job_persists_scoped_jpeg_and_stops_on_quota(self):
        self.settings.tree_provider = "gemini"
        self.settings.tree_gemini_api_key = ""
        with patch.object(self.engine, "settings", return_value=SimpleNamespace(api_key="shared-gemini-fixture")):
            self.app.state.tree = create_app(self.settings, self.engine).state.tree
        supervisor = self.login("supervisor")
        manager = self.login("manager")
        survey = self.new_survey(supervisor)
        path = f"/api/v1/surveys/{survey['_id']}"
        photos = [self.photo(color) for color in ("green", "orange", "black", "blue")]
        ids = []
        for index, photo in enumerate(photos):
            uploaded = self.client.post(path + "/images", headers=supervisor, data={"view": "top"},
                                        files={"image": (f"plot-{index}.png", photo, "image/png")})
            self.assertEqual(uploaded.status_code, 201, uploaded.text)
            ids.append(uploaded.json()["_id"])

        status = self.client.get("/api/v1/tree-count/status", headers=supervisor).json()
        self.assertEqual(status, {"provider": "gemini", "is_mock": False})
        with patch("backend.tree_count.gemini.genai.Client") as gemini:
            generate = gemini.return_value.models.generate_content
            generate.side_effect = [
                SimpleNamespace(candidates=[]),
                gemini_response(crowns=[crown([0, 0, 500, 500], [200, 200]),
                                        crown([400, 500, 900, 900], [640, 680])]),
                gemini_response(labels=[label(1, "oil_palm"), label(2, "coconut")]),
                errors.ClientError(429, {"message": "private provider detail"}),
            ]
            job = self.client.post("/api/v1/tree-count/analyze", headers=supervisor, json={
                "survey_id": survey["_id"], "image_ids": ids,
            })
            self.assertEqual(job.status_code, 202, job.text)
            done = self.wait_job(job.json()["_id"], supervisor)
            self.assertEqual((done["status"], done["done"], done["failed"]), ("partial", 4, 3))
            self.assertEqual(generate.call_count, 4)
            self.assertEqual(gemini.call_args.kwargs["api_key"], "shared-gemini-fixture")
            self.assertEqual(generate.call_args.kwargs["model"], "gemini-3.5-flash-lite")

        rows = self.client.get("/api/v1/tree-count/results", headers=supervisor,
                               params={"survey_id": survey["_id"]}).json()["items"]
        results = {row["image_ids"][0]: row for row in rows}
        self.assertIn("incomplete", results[ids[0]]["error"])
        self.assertIn("quota", results[ids[2]]["error"])
        self.assertNotIn("private provider detail", results[ids[2]]["error"])
        self.assertIn("Skipped", results[ids[3]]["error"])
        result = results[ids[1]]
        self.assertEqual(result["source"], "provider")
        record = result["record"]
        self.assertFalse(record["is_mock"])
        self.assertEqual(record["prompt_version"], "v5")
        self.assertEqual(record["total_tree_count"], 2)
        self.assertEqual(record["tree_counts_by_type"]["oil_palm"], 1)
        self.assertEqual(record["tree_counts_by_type"]["coconut"], 1)
        self.assertEqual(record["trees"][0]["id"], "T1")
        self.assertEqual(record["trees"][0]["crown_center_2d"], [200, 200])
        self.assertNotIn("annotation_jpeg", record)
        self.assertEqual(self.client.get(path + "/images/" + ids[1], headers=supervisor).content, photos[1])

        annotation_url = record["annotated_image_url"]
        self.assertEqual(self.client.get(annotation_url).status_code, 401)
        annotation = self.client.get(annotation_url, headers=manager)
        self.assertEqual(annotation.status_code, 200, annotation.text)
        self.assertEqual(annotation.headers["content-type"], "image/jpeg")
        self.assertEqual(annotation.headers["cache-control"], "private, no-store")
        with Image.open(BytesIO(annotation.content)) as jpeg:
            self.assertEqual((jpeg.format, jpeg.size), ("JPEG", (128, 128)))
        self.app.state.db.surveys.update_one({"_id": survey["_id"]}, {"$set": {"organization_id": "different-organization"}})
        self.assertEqual(self.client.get(annotation_url, headers=manager).status_code, 404)

    def test_tree_settings_use_tree_project_and_reach_single_and_combined_workers(self):
        self.app.state.tree = provider_for("gemini", "tree-settings-fixture")
        headers = self.login("supervisor")
        survey_id = self.new_survey(headers)["_id"]
        path = f"/api/v1/surveys/{survey_id}/images"
        ids = {}
        for color, view in [("green", "top"), ("orange", "close")]:
            upload = self.client.post(path, headers=headers, data={"view": view},
                                      files={"image": (color + ".png", self.photo(color), "image/png")})
            self.assertEqual(upload.status_code, 201, upload.text)
            ids[view] = upload.json()["_id"]
        available = {"gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash"}
        selection = {"survey_id": survey_id, "image_ids": [ids["top"]], "model": "gemini-3.6-flash",
                     "scan_mode": "overview", "palms_only": True, "verify": True,
                     "verification_model": "gemini-3.8-flash"}
        with (patch("backend.app.engine.generation_models", return_value=frozenset(available)) as listing,
              patch("backend.tree_count.gemini.genai.Client") as gemini):
            catalog = self.client.get("/api/v1/tree-count/models?check=true", headers=headers)
            self.assertEqual(catalog.status_code, 200, catalog.text)
            self.assertEqual({item["id"] for item in catalog.json()["models"] if item["available"]}, available)
            self.assertEqual(listing.call_args.args[0].api_key, "tree-settings-fixture")
            generate = gemini.return_value.models.generate_content
            generate.side_effect = [gemini_response(crowns=[crown([0, 0, 500, 500], [200, 200])]),
                                    gemini_response(labels=[label(1, "other_palm", True)]),
                                    SimpleNamespace(candidates=[])]
            invalid = self.client.post("/api/v1/tree-count/analyze", headers=headers, json={**selection, "model": "gemini-unknown"})
            self.assertEqual(invalid.status_code, 422, invalid.text)
            job = self.client.post("/api/v1/tree-count/analyze", headers=headers, json=selection)
            self.assertEqual(job.status_code, 202, job.text)
            self.assertEqual(self.wait_job(job.json()["_id"], headers)["status"], "failed")
            failed = self.app.state.db.results.find_one({"job_id": job.json()["_id"]})
            self.assertEqual(failed["analysis_config"]["scan_mode"], "overview")
            self.assertEqual([call.kwargs["model"] for call in generate.call_args_list],
                             ["gemini-3.6-flash", "gemini-3.6-flash", "gemini-3.8-flash"])
            generate.reset_mock()
            generate.side_effect = [gemini_response(decisions=[{"id": 1, "species": "oil_palm"}])]
            retry = self.client.post("/api/v1/tree-count/analyze", headers=headers, json={
                "survey_id": survey_id, "image_ids": [ids["top"]], "retry_result_id": failed["_id"],
            })
            self.assertEqual(retry.status_code, 202, retry.text)
            self.assertEqual(self.wait_job(retry.json()["_id"], headers)["status"], "completed")
            generate.assert_called_once()
            self.assertEqual(generate.call_args.kwargs["model"], "gemini-3.8-flash")
            record = self.app.state.db.results.find_one({"job_id": retry.json()["_id"]})["record"]
            self.assertEqual((record["model_version"], record["prompt_version"], record["tree_scope"]),
                             ("gemini-3.6-flash", "v5", "palms"))
            self.assertEqual(record["tree_counts_by_type"]["oil_palm"], 1)
            self.assertEqual(record["verification_model"], "gemini-3.8-flash")
            generate.reset_mock()
            generate.side_effect = [gemini_response(crowns=[crown([0, 0, 500, 500], [200, 200])]),
                                    gemini_response(labels=[label(1, "oil_palm", True)])]
            combined = self.client.post("/api/v1/analysis/both", headers=headers, json={
                "tree": {**selection, "scan_mode": "regional", "verify": False, "palms_only": False},
                "fruit": {"survey_id": survey_id, "image_ids": [ids["close"]], "model": "fruit-fixture"},
            })
            self.assertEqual(combined.status_code, 202, combined.text)
            self.assertEqual(self.wait_job(combined.json()["_id"], headers)["status"], "completed")
            self.assertEqual(generate.call_count, 2)
            record = self.app.state.db.results.find_one({"job_id": combined.json()["_id"], "kind": "tree"})["record"]
            self.assertEqual(record["prompt_version"], "v6")
            self.assertFalse(record["verification_enabled"])
            self.assertEqual(record["tree_scope"], "all")
            self.assertEqual(record["tree_counts_by_type"]["other_palm"], 1)
            self.assertIsNone(record["verification_model"])
            listing.assert_called_once()

    def test_local_provider_keeps_its_worker_and_retry_when_gemini_settings_exist(self):
        from contextlib import nullcontext
        from backend.app.local_tree import LocalTreeFailure, LocalTreeResult

        class LocalFixture:
            name = "local"
            configuration_error = None

            def __init__(self):
                self.calls = 0

            def batch(self):
                return nullcontext(self)

            def committed(self):
                pass

            def analyze(self, survey_id, image, content, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    raise LocalTreeFailure("Fixture local failure")
                return LocalTreeResult(survey_id=survey_id, image_id=image["_id"], is_mock=False,
                                       total_tree_count=3, tree_counts_by_type={"oil_palm": 3},
                                       detector_profile="fixture", trees=[])

        self.app.state.tree = provider_for("gemini", "gemini-fixture")
        local = self.app.state.local_tree = LocalFixture()
        headers = self.login("supervisor")
        survey_id = self.new_survey(headers)["_id"]
        ids = {}
        for color, view in [("green", "top"), ("orange", "close")]:
            upload = self.client.post(f"/api/v1/surveys/{survey_id}/images", headers=headers, data={"view": view},
                                      files={"image": (color + ".png", self.photo(color), "image/png")})
            self.assertEqual(upload.status_code, 201, upload.text)
            ids[view] = upload.json()["_id"]
        providers = self.client.get("/api/v1/tree-count/providers", headers=headers).json()
        self.assertEqual({p["name"] for p in providers["providers"]}, {"gemini", "local"})
        selection = {"survey_id": survey_id, "image_ids": [ids["top"]], "provider": "local",
                     "model": "inapplicable-gemini-model", "scan_mode": "overview"}
        with patch("backend.app.engine.generation_models") as listing:
            first = self.client.post("/api/v1/tree-count/analyze", headers=headers, json=selection)
            self.assertEqual(first.status_code, 202, first.text)
            self.assertEqual(self.wait_job(first.json()["_id"], headers)["status"], "failed")
            failed = self.app.state.db.results.find_one({"job_id": first.json()["_id"]})
            self.assertEqual(failed["tree_provider"], "local")
            self.assertEqual(failed["analysis_config"], {})
            retry = self.client.post("/api/v1/tree-count/analyze", headers=headers, json={
                "survey_id": survey_id, "image_ids": [ids["top"]], "retry_result_id": failed["_id"],
            })
            self.assertEqual(retry.status_code, 202, retry.text)
            job = self.wait_job(retry.json()["_id"], headers)
            self.assertEqual((job["status"], job["tree_provider"]), ("completed", "local"))
            combined = self.client.post("/api/v1/analysis/both", headers=headers, json={
                "tree": selection, "fruit": {"survey_id": survey_id, "image_ids": [ids["close"]]},
            })
            self.assertEqual(combined.status_code, 202, combined.text)
            job = self.wait_job(combined.json()["_id"], headers)
            self.assertEqual((job["status"], job["tree_provider"], job["done"]), ("completed", "local", 2))
            self.assertEqual(local.calls, 3)
            listing.assert_not_called()

    def test_cancel_running_tree_analysis_stops_next_stage_and_unlocks_survey(self):
        self.app.state.tree = provider_for("gemini", "tree-only-fixture")
        headers = self.login("supervisor")
        manager = self.login("manager")
        survey_id = self.new_survey(headers)["_id"]
        path = f"/api/v1/surveys/{survey_id}/images"
        uploaded = self.client.post(path, headers=headers, data={"view": "top"},
                                    files={"image": ("plot.png", self.photo("green"), "image/png")})
        self.assertEqual(uploaded.status_code, 201, uploaded.text)
        selection = {"survey_id": survey_id, "image_ids": [uploaded.json()["_id"]]}
        entered, release = Event(), Event()

        def detect(**request):
            entered.set()
            if not release.wait(5):
                raise RuntimeError("Test did not release detection")
            return gemini_response(crowns=[crown([0, 0, 500, 500], [200, 200])])

        with patch("backend.tree_count.gemini.genai.Client") as gemini:
            generate = gemini.return_value.models.generate_content
            generate.side_effect = detect
            queued = self.client.post("/api/v1/tree-count/analyze", headers=headers, json=selection)
            self.assertEqual(queued.status_code, 202, queued.text)
            job_id = queued.json()["_id"]
            endpoint = f"/api/v1/jobs/{job_id}/cancel"
            try:
                self.assertTrue(entered.wait(5))
                running = self.client.get(f"/api/v1/jobs/{job_id}", headers=headers).json()
                self.assertEqual((running["tree_stage"], running["tree_fraction"]), ("crown detection", .20))
                self.assertEqual(self.client.post(endpoint, headers=manager).status_code, 403)
                self.assertEqual(self.client.post(endpoint, headers=headers).status_code, 204)
                self.assertEqual(self.client.post(endpoint, headers=headers).status_code, 204)
            finally:
                release.set()
            outcome = self.wait_job(job_id, headers)
            self.assertEqual((outcome["status"], outcome["done"]), ("cancelled", 0))
            generate.assert_called_once()
            self.assertIsNone(self.app.state.db.results.find_one({"job_id": job_id}))
            self.assertIsNone(self.app.state.db.surveys.find_one({"_id": survey_id}).get("running_job"))

    def test_tree_batch_reuses_client_and_retries_only_pending_stage(self):
        self.app.state.tree = provider_for("gemini", "tree-only-fixture")
        headers = self.login("supervisor")
        survey_id = self.new_survey(headers)["_id"]
        path = f"/api/v1/surveys/{survey_id}/images"
        ids = []
        for color in ("green", "yellow"):
            upload = self.client.post(path, headers=headers, data={"view": "top"},
                                      files={"image": (color + ".png", self.photo(color), "image/png")})
            self.assertEqual(upload.status_code, 201, upload.text)
            ids.append(upload.json()["_id"])
        route = "/api/v1/tree-count/analyze"
        selection = {"survey_id": survey_id, "image_ids": ids}
        with patch("backend.tree_count.gemini.genai.Client") as gemini:
            generate = gemini.return_value.models.generate_content
            generate.side_effect = [
                gemini_response(crowns=[crown([0, 0, 500, 500], [200, 200])]),
                gemini_response(labels=[label(1, "other_palm", True)]),
                errors.ClientError(429, {"message": "private provider detail"}),
            ]
            first = self.client.post(route, headers=headers, json=selection)
            self.assertEqual(first.status_code, 202, first.text)
            self.assertEqual(self.wait_job(first.json()["_id"], headers)["status"], "partial")
            gemini.assert_called_once()
            gemini.return_value.close.assert_called_once()
            self.assertEqual(generate.call_count, 3)
            failed = self.app.state.db.results.find_one({"image_ids": ids[0], "analysis_status": "partial"})
            self.assertIsNotNone(failed)
            retry = {"survey_id": survey_id, "image_ids": ids[:1], "retry_result_id": failed["_id"]}
            self.assertEqual(failed["performance"]["api_request_count"], 3)
            self.assertEqual(failed["record"]["total_tree_count"], 1)
            self.assertIn("quota", failed["error"])
            self.assertIsNotNone(failed["record"]["annotated_image_url"])
            self.assertEqual(self.app.state.db.results.find_one({"image_ids": ids[1]})["analysis_status"], "failed")

            entered, release = Event(), Event()

            def verify_only(**request):
                properties = request["config"].response_json_schema["properties"]
                self.assertEqual(list(properties), ["decisions"])
                entered.set()
                if not release.wait(5):
                    raise RuntimeError("Test did not release verification")
                return gemini_response(decisions=[{"id": 1, "species": "coconut"}])

            generate.reset_mock()
            generate.side_effect = verify_only
            second = self.client.post(route, headers=headers, json=retry)
            self.assertEqual(second.status_code, 202, second.text)
            second_id = second.json()["_id"]
            try:
                self.assertTrue(entered.wait(5))
                status = self.client.get("/api/v1/jobs/" + second_id, headers=headers).json()
                self.assertEqual(status["tree_stage"], "ambiguous species verification")
                self.assertEqual(status["tree_fraction"], .8)
                self.assertEqual(self.client.post(route, headers=headers, json=retry).status_code, 409)
            finally:
                release.set()
            done = self.wait_job(second_id, headers)
            self.assertEqual(done["status"], "completed")
            self.assertGreater(done["performance"]["total_seconds"], 0)
            generate.assert_called_once()
            self.assertEqual(self.client.post(route, headers=headers, json=retry).status_code, 409)
            generate.assert_called_once()
            row = self.app.state.db.results.find_one({"job_id": second_id})
            self.assertEqual(row["record"]["tree_counts_by_type"]["coconut"], 1)
            performance = row["performance"]
            self.assertEqual(performance["api_request_count"], 1)
            self.assertEqual(performance["resumed_stages"], ["crown_detection", "species_classification"])
            self.assertIn("selective_verification", performance["durations_seconds"])
            self.assertIn("annotation_generation", performance["durations_seconds"])
            self.assertIn("gridfs_annotation_write", performance["durations_seconds"])
            self.assertIn("mongodb_result_insert", performance["durations_seconds"])
            self.assertEqual(self.app.state.db.results.count_documents({"job_id": second_id}), 1)

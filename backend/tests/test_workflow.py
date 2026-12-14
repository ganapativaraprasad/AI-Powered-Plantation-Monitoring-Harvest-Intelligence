"""Use real MongoDB and GridFS with a deterministic Gemini adapter."""
import os
import time
import unittest
from datetime import date
from io import BytesIO
from secrets import token_urlsafe
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image

from backend.app.database import connect
from backend.app.engine import FruitEngine
from backend.app.main import create_app
from backend.app.seed import seed
from backend.app.settings import Settings


class StubEngine(FruitEngine):
    def analyze(self, images, config, capture_date):
        return {"filename": images[0].filename, "serving_model": "fixture",
                "analysis_mode": config.mode, "assessment": {"fruit_identification": "oil palm"},
                "validated_maturity": "ripe (provisional)", "validated_harvest_status": "attached_to_tree",
                "harvest_disposition": "requires_inspection",
                "fruit_intelligence": {"fruit_condition": "Good", "harvest_time": {"status": "insufficient_evidence"}}}


@unittest.skipUnless(os.getenv("RUN_MONGO_TESTS") == "1", "set RUN_MONGO_TESTS=1 with local MongoDB")
class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings()
        self.settings.database = "plantation_test_" + uuid4().hex
        self.settings.secret = token_urlsafe(48)
        self.settings.secure_cookie = False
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
        survey = self.client.post("/api/v1/surveys", headers=s, json={"area_id":"demo-area-1","section":"A1","survey_date":date.today().isoformat()})
        self.assertEqual(survey.status_code, 201, survey.text)
        ident = survey.json()["_id"]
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
        self.assertEqual(self.client.post(path+"/decision",headers=m,json={"action":"progress","progress":"completed"}).json()["plan"]["progress"],"completed")
        self.assertTrue(self.client.get("/api/v1/notifications",headers=s).json())
        self.assertTrue(self.app.state.db.surveys.find_one({"_id":ident})["history"])

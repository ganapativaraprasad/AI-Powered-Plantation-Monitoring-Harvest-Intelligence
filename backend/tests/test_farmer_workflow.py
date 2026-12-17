"""Exercise farmer records, survey scope, migration and harvest dates against MongoDB."""
import os
import unittest
from datetime import date
from secrets import token_urlsafe

from backend.app.auth import passwords
from backend.app.harvests import attach_intervals
from backend.app.migrate_farmer_context import migrate
from backend.app.seed import seed_farmers
from backend.tests import test_workflow


class HarvestIntervalTests(unittest.TestCase):
    def test_independent_farm_and_section_cycles(self):
        rows = [
            {"farm_id": "a", "section_id": "north", "status": "completed", "actual_date": "2026-11-01"},
            {"farm_id": "a", "section_id": "north", "status": "completed", "actual_date": "2026-11-15"},
            {"farm_id": "a", "section_id": "north", "status": "completed", "actual_date": "2026-11-15"},
            {"farm_id": "a", "section_id": "south", "status": "completed", "actual_date": "2026-11-20"},
            {"farm_id": "a", "section_id": "north", "status": "in_progress", "approved_date": "2026-12-01"},
            {"farm_id": "b", "status": "completed", "actual_date": "2026-11-29"},
        ]
        metrics = attach_intervals(rows, date(2026, 12, 17))
        self.assertEqual([rows[1]["interval"], rows[2]["interval"]], [14, 14])
        self.assertIsNone(rows[3]["interval"])
        self.assertNotIn("interval", rows[4])
        self.assertEqual(metrics["a"]["median_interval"], 9.5)
        self.assertIsNone(metrics["b"]["average_interval"])


@unittest.skipUnless(os.getenv("RUN_MONGO_TESTS") == "1", "set RUN_MONGO_TESTS=1 with local MongoDB")
class FarmerWorkflowTests(unittest.TestCase):
    setUp = test_workflow.WorkflowTests.setUp
    cleanup_app = test_workflow.WorkflowTests.cleanup_app
    login = test_workflow.WorkflowTests.login
    wait_job = test_workflow.WorkflowTests.wait_job
    photo = test_workflow.WorkflowTests.photo
    locations = {"state": "Andhra Pradesh", "district": "West Godavari", "mandal": "Palakollu", "village": "Example"}

    def api(self, method, path, auth=None, expected=200, **request):
        response = self.client.request(method, "/api/v1" + path, headers=auth, **request)
        self.assertEqual(response.status_code, expected, response.text)
        return response.json() if expected not in (204, 403, 404) and response.headers.get("content-type", "").startswith("application/json") else response

    def farmer(self, supervisor, phone, name):
        return self.api("POST", "/farmers", supervisor, 201, json={**self.locations, "mobile": phone, "name": name})

    def farm(self, owner, supervisor, name="Farm A"):
        return self.api("POST", f"/farmers/{owner}/farms", supervisor, 201, json={
            **self.locations, "name": name, "land_area": 12, "land_unit": "acres", "crop_type": "Oil Palm",
            "plantation_type": "oil_palm", "sections": [{"name": "North", "area": 3}],
        })

    def login_as(self, ident, secret):
        signed = self.api("POST", "/auth/login", json={"email": ident, "password": secret})
        return {"Authorization": "Bearer " + signed["access_token"]}

    def test_registry_invitation_and_cross_organization(self):
        supervisor = self.login("supervisor")
        manager = self.login("manager")
        secret = token_urlsafe(20)
        for i, org in enumerate(("local", "other"), 1):
            self.app.state.db.users.insert_one({"_id": f"s{i}", "name": f"Supervisor {i}", "email": f"s{i}@example.com",
                "password_hash": passwords.hash(secret), "role": "supervisor", "organization_id": org, "active": True})
        first = self.farmer(supervisor, "+91 9888888888", "Ramesh Kumar")
        self.api("POST", "/farmers", supervisor, 409, json={**self.locations, "mobile": "9888888888", "name": "Duplicate"})
        peer = self.login_as("s1@example.com", secret)
        outsider = self.login_as("s2@example.com", secret)
        second = self.farmer(peer, "9999999999", "Lakshmi")
        listing = self.api("GET", "/farmers?limit=1&sort=name&direction=-1", peer)
        self.assertEqual(listing["total"], 2)
        self.assertEqual(listing["items"][0]["_id"], first["_id"])
        self.assertEqual(self.api("GET", "/farmers", outsider)["total"], 0)
        self.api("GET", "/farmers/"+first["_id"], outsider, 404)
        self.assertEqual(self.api("GET", "/value-help/farmer?q=rames", peer)["total"], 1)
        self.assertEqual(self.api("GET", "/value-help/village?district=Wrong", peer)["total"], 0)
        farm_a = self.farm(first["_id"], peer)
        self.farm(first["_id"], peer, "Farm B")
        self.assertEqual(self.api("GET", f"/farmers/{first['_id']}", manager)["summary"]["farms"], 2)
        self.assertEqual(self.api("GET", f"/farms/{farm_a['_id']}", manager)["farm"]["farmer_id"], first["_id"])
        self.api("POST", "/auth/farmer-invitations/"+first["_id"], peer, 403)
        token = self.api("POST", "/auth/farmer-invitations/"+first["_id"], supervisor, 201)["token"]
        activation = {"token": token, "password": "12345"}
        self.api("POST", "/auth/activate-farmer", expected=422, json={**activation, "password": "1234"})
        self.api("POST", "/auth/activate-farmer", expected=204, json=activation)
        self.api("POST", "/auth/activate-farmer", expected=422, json=activation)
        farmer = self.login_as(first["_id"], activation["password"])
        self.assertEqual(self.api("GET", "/auth/me", farmer)["role"], "farmer")
        self.api("GET", "/farmers", farmer, 403)
        self.api("GET", "/farmers/"+second["_id"], farmer, 404)
        self.api("GET", "/fruit/evaluation/metrics", farmer, 403)
        self.api("GET", "/fruit/models?check=true", farmer, 403)

    def test_supervisor_upload_destination(self):
        supervisor = self.login("supervisor")
        owner = self.farmer(supervisor, "9888888888", "Owner")["_id"]
        other = self.farmer(supervisor, "9888888889", "Other")["_id"]
        farm = self.farm(owner, supervisor)["_id"]
        other_farm = self.farm(other, supervisor)["_id"]
        fields = {"survey_date": "2026-12-05"}
        self.api("POST", "/surveys", supervisor, 422, json={**fields, "area_id": "demo-area-1", "section": "A1"})
        self.api("POST", "/surveys", supervisor, 422, json={**fields, "farm_id": farm})
        self.api("POST", "/surveys", supervisor, 404, json={**fields, "farmer_id": other, "farm_id": farm})
        options = self.api("GET", f"/value-help/farm?farmer_id={owner}&status=active", supervisor)
        self.assertEqual([row["_id"] for row in options["items"]], [farm])
        survey = self.api("POST", "/surveys", supervisor, 201, json={**fields, "farmer_id": owner, "farm_id": farm})
        ident = survey["_id"]
        upload = {"files": {"image": ("palm.png", self.photo("green"), "image/png")}, "data": {"view": "top"}}
        self.api("POST", "/surveys/demo-survey-1/images", supervisor, 409, **upload)
        image = self.api("POST", f"/surveys/{ident}/images", supervisor, 201, **upload)
        stored = self.app.state.db["fs.files"].find_one({"metadata.image_id": image["_id"]})
        for record in [survey, image, stored["metadata"]]:
            self.assertEqual((record["farmer_id"], record["farm_id"]), (owner, farm))
        self.assertEqual(self.api("GET", f"/farms/{farm}/images", supervisor)["total"], 1)
        self.assertEqual(self.api("GET", f"/farms/{other_farm}/images", supervisor)["total"], 0)
        self.assertEqual(self.api("GET", f"/surveys?for_upload=true&farmer_id={owner}&farm_id={farm}", supervisor)["total"], 1)
        self.app.state.db.farms.update_one({"_id": farm}, {"$set": {"status": "inactive"}})
        self.api("POST", f"/surveys/{ident}/images", supervisor, 409, **upload)

    def test_land_map_scope_and_boundary_import(self):
        supervisor = self.login("supervisor")
        manager = self.login("manager")
        owner = self.farmer(supervisor, "9888888888", "Survey Owner")["_id"]
        land = self.farm(owner, supervisor)["_id"]
        path = f"/farms/{land}/boundary"
        polygon = {"type": "Polygon", "coordinates": [[[81, 16], [81.01, 16], [81.01, 16.01], [81, 16]]]}
        self.api("PUT", path, manager, 403, json=polygon)
        self.api("PUT", path, supervisor, 422, json={"type": "Polygon", "coordinates": [[[200, 16]]]})
        crossing = [[81, 16], [81.01, 16.01], [81, 16.01], [81.01, 16], [81, 16]]
        self.api("PUT", path, supervisor, 422, json={"type": "Polygon", "coordinates": [crossing]})
        self.api("PUT", path, supervisor, json=polygon)
        self.api("PUT", path, supervisor, 409, json=polygon)
        row = self.api("GET", "/survey-lands", manager)["items"][0]
        self.assertEqual((row["boundary"], row["farmer_id"], row["boundary_source"]), (polygon, owner, "imported"))
        self.app.state.db.farms.update_one({"_id": land}, {"$set": {"supervisor_id": "another"}})
        self.assertEqual(self.api("GET", "/survey-lands", supervisor)["total"], 0)
        self.api("PUT", path+"?version=1", supervisor, 404, json=polygon)

    def test_demo_farms_are_mapped_and_reseed_preserves_edits(self):
        db = self.app.state.db
        seed_farmers(db)
        db.farms.update_one({"_id": "FARM-DEMO-001"}, {"$set": {"name": "Edited demo farm"}})
        seed_farmers(db)
        supervisor = self.login("supervisor")
        manager = self.login("manager")
        farmers = self.api("GET", "/farmers", supervisor)
        self.assertEqual((farmers["total"], farmers["summary"]["farms"]), (3, 4))
        lands = self.api("GET", "/survey-lands", supervisor)
        self.assertEqual(lands, self.api("GET", "/survey-lands", manager))
        self.assertEqual(lands["total"], 4)
        self.assertTrue(all(land["boundary_source"] == "demo" for land in lands["items"]))
        farm = self.api("GET", "/farms/FARM-DEMO-001", supervisor)["farm"]
        self.assertEqual(farm["name"], "Edited demo farm")
        self.assertEqual(farm["farmer_id"], "FRM-DEMO-001")
        self.assertEqual(len(farm["sections"]), 2)

    def test_farm_evidence_and_harvest_workflow(self):
        supervisor = self.login("supervisor")
        manager = self.login("manager")
        owner = self.farmer(supervisor, "9888888888", "Owner")["_id"]
        other = self.farmer(supervisor, "9888888889", "Other")["_id"]
        farm = self.farm(owner, supervisor)
        another = self.farm(other, supervisor)["_id"]
        farm_id = farm["_id"]
        section = farm["sections"][0]["_id"]
        token = self.api("POST", "/auth/farmer-invitations/"+owner, supervisor, 201)["token"]
        secret = token_urlsafe(20)
        self.api("POST", "/auth/activate-farmer", expected=204, json={"token": token, "password": secret})
        farmer = self.login_as(owner, secret)
        fields = {"farm_id": farm_id, "section_id": section, "survey_date": "2026-12-05"}
        self.api("POST", "/surveys", farmer, 404, json={**fields, "farm_id": another})
        self.api("POST", "/surveys", supervisor, 404, json={**fields, "farmer_id": other})
        self.api("GET", f"/farms/{another}/images", farmer, 404)
        survey = self.api("POST", "/surveys", farmer, 201, json=fields)
        ident = survey["_id"]
        path = "/surveys/" + ident
        self.api("GET", "/surveys/demo-survey-1", farmer, 404)
        self.api("POST", path+"/decision", farmer, 403, json={"action": "approve"})
        image = self.api("POST", path+"/images", farmer, 201, files={"image": ("fruit.png", self.photo("red"), "image/png")},
                         data={"view": "close", "captured_on": "2026-12-05"})
        self.assertEqual(image["farm_id"], farm_id)
        self.assertEqual(self.api("GET", f"/farms/{farm_id}/images?survey_id={ident}", supervisor)["total"], 1)
        job = self.api("POST", "/fruit/analyze", farmer, 202, json={"survey_id": ident, "image_ids": [image["_id"]]})
        self.assertEqual(self.wait_job(job["_id"], farmer)["status"], "completed")
        self.assertEqual(self.api("GET", f"/farms/{farm_id}/results", supervisor)["items"][0]["farmer_id"], owner)
        self.api("POST", path+"/decision", farmer, json={"action": "submit_evidence", "notes": "Close view from north section"})
        self.api("POST", path+"/decision", supervisor, json={"action": "return_evidence", "notes": "Confirm field observations"})
        self.api("POST", path+"/decision", farmer, json={"action": "submit_evidence", "notes": "Confirmed section and date"})
        candidate = self.api("GET", path, supervisor)["candidates"][0]["id"]
        self.api("POST", path+"/decision", supervisor, json={"action": "submit", "notes": "Checked in person",
            "proposed_date": "2026-12-08", "candidate_ids": [candidate]})
        self.api("POST", path+"/decision", manager, json={"action": "approve", "approved_date": "2026-12-08"})
        self.api("POST", path+"/decision", manager, 422, json={"action": "progress", "progress": "completed"})
        self.api("POST", path+"/decision", manager, json={"action": "progress", "progress": "completed",
            "completion": {"actual_date": "2026-12-09", "quantity": 90, "unit": "kg"}})
        historical = {"actual_date": "2026-11-29", "quantity": 1.2, "unit": "tonnes", "notes": "Dated receipt",
                      "event_reference": "receipt-1", "section_id": section}
        past = self.api("POST", f"/farms/{farm_id}/harvests", manager, 201, json=historical)
        self.api("POST", f"/farms/{farm_id}/harvests", manager, 409, json=historical)
        history = self.api("GET", f"/farmers/{owner}/harvests?farm_id={farm_id}&actual_from=2026-12-01&direction=-1", farmer)
        self.assertEqual(history["summary"]["quantity_kg"], 1290)
        self.assertEqual(history["total"], 1)
        self.assertEqual(history["items"][0]["interval"], 10)
        self.api("PUT", f"/farms/{farm_id}/harvests/{past['_id']}", manager, json={**historical, "actual_date": "2026-11-28"})
        corrected = self.api("GET", f"/farmers/{owner}/harvests?farm_id={farm_id}", farmer)
        self.assertEqual(corrected["farm_metrics"][farm_id]["median_interval"], 11)
        self.assertTrue(self.api("GET", "/notifications", farmer))

    def test_migration_dry_run_and_apply(self):
        supervisor = self.login("supervisor")
        owner = self.farmer(supervisor, "9888888888", "Owner")["_id"]
        farm_id = self.farm(owner, supervisor)["_id"]
        db = self.app.state.db
        target = "demo-survey-1"
        ownership = {target: {"farmer_id": owner, "farm_id": farm_id}}
        self.assertEqual(migrate(db, ownership)["ready"], 1)
        self.assertNotIn("farm_id", db.surveys.find_one({"_id": target}))
        self.assertEqual(migrate(db, ownership, apply=True)["applied"], 1)
        self.assertEqual(db.surveys.find_one({"_id": target})["farm_id"], farm_id)
        self.assertEqual(migrate(db, ownership, apply=True)["unchanged"], 1)
        self.assertEqual(len(migrate(db, {})["manual_association"]), 3)

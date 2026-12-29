"""Exercise farmer records, survey scope, migration and harvest dates against MongoDB."""
import os
import unittest
from datetime import date
from secrets import token_urlsafe

from backend.app.auth import passwords
from backend.app.harvests import attach_intervals
from backend.app.migrate_farmer_context import migrate
from backend.app.seed import seed_farmers
from backend.app.surveys import survey_notice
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

    def test_edit_farmer_and_toggle_account_access(self):
        supervisor = self.login("supervisor")
        manager = self.login("manager")
        original = self.farmer(supervisor, "9888888888", "Original name")
        self.farmer(supervisor, "9777777777", "Another farmer")
        path = "/farmers/" + original["_id"]
        details = {**self.locations, "name": "Updated name", "mobile": "+91 9666666666",
                   "email": "Farmer@Example.invalid", "address": "New address", "language": "te"}
        deactivation = {"status": "inactive", "reason": "  Farmer requested a pause.  "}
        self.api("PUT", path, manager, 403, json=details)
        self.api("PATCH", path + "/status", manager, 403, json=deactivation)
        self.api("PUT", path, supervisor, 409, json={**details, "mobile": "+91 9777777777"})
        updated = self.api("PUT", path, supervisor, json=details)
        self.assertEqual((updated["name"], updated["email"], updated["registered_date"]),
                         ("Updated name", "farmer@example.invalid", original["registered_date"]))
        self.assertEqual(self.api("GET", "/farmers?q=Updated", supervisor)["total"], 1)
        for color in ("red", "green"):
            self.api("PUT", path + "/photo", supervisor, files={"photo": ("profile.png", self.photo(color), "image/png")})
        self.assertEqual(self.client.get("/api/v1" + path + "/photo", headers=supervisor).status_code, 200)

        invite_path = "/auth/farmer-invitations/" + original["_id"]
        status_path = path + "/status"
        old_invite = self.api("POST", invite_path, supervisor, 201)["token"]
        for data in ({"status": "inactive"}, {"status": "inactive", "reason": "  "},
                     {"status": "inactive", "reason": "x" * 1001}):
            self.api("PATCH", status_path, supervisor, 422, json=data)
        self.assertEqual(self.api("GET", path, supervisor)["farmer"]["status"], "active")
        self.api("PATCH", status_path, supervisor, 204, json=deactivation)
        self.api("PATCH", status_path, supervisor, 204, json={"status": "inactive", "reason": "Repeat request"})
        history = self.app.state.db.farmers.find_one({"_id": original["_id"]})["history"]
        changes = [event for event in history if event["action"] == "set_status"]
        self.assertEqual([(event["status"], event["reason"]) for event in changes],
                         [("inactive", "Farmer requested a pause.")])
        self.api("PATCH", status_path, supervisor, 204, json={"status": "active"})
        password = token_urlsafe(20)
        self.api("POST", "/auth/activate-farmer", expected=422, json={"token": old_invite, "password": password})
        invite = self.api("POST", invite_path, supervisor, 201)["token"]
        self.api("POST", "/auth/activate-farmer", expected=204, json={"token": invite, "password": password})
        farmer = self.login_as(updated["email"], password)
        self.api("PUT", path, supervisor, json={**details, "name": "Final name", "email": "other@example.invalid"})
        current = self.api("GET", "/auth/me", farmer)
        self.assertEqual((current["name"], current["language"], current["email"]),
                         ("Final name", "te", updated["email"]))
        self.api("PUT", path, farmer, 403, json=details)
        self.api("PATCH", status_path, farmer, 403, json=deactivation)
        self.api("PATCH", status_path, supervisor, 204, json=deactivation)
        self.api("POST", "/auth/login", expected=401, json={"email": updated["email"], "password": password})
        self.api("GET", "/auth/me", farmer, 401)
        self.api("POST", "/auth/refresh", expected=401)
        inactive = self.api("GET", path, supervisor)["farmer"]
        self.assertEqual((inactive["status"], inactive["account_active"], inactive["username"]),
                         ("inactive", False, original["_id"]))

        self.api("PATCH", status_path, supervisor, 204, json={"status": "active"})
        self.api("GET", "/auth/me", farmer, 401)
        self.api("POST", "/auth/refresh", expected=401)
        restored = self.login_as(updated["email"], password)
        self.assertEqual(self.api("GET", "/auth/me", restored)["_id"], original["_id"])
        self.assertTrue(self.api("GET", path, supervisor)["farmer"]["account_active"])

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
        self.assertEqual(listing["total"], 1)
        self.assertEqual(listing["items"][0]["_id"], second["_id"])
        self.assertEqual(self.api("GET", "/farmers", outsider)["total"], 0)
        self.api("GET", "/farmers/"+first["_id"], outsider, 404)
        self.assertEqual(self.api("GET", "/value-help/farmer?q=rames", peer)["total"], 0)
        self.assertEqual(self.api("GET", "/value-help/village?district=Wrong", peer)["total"], 0)
        farm_a = self.farm(first["_id"], supervisor)
        self.farm(first["_id"], supervisor, "Farm B")
        self.api("GET", f"/farms/{farm_a['_id']}", peer, 404)
        self.assertEqual(self.api("GET", f"/farmers/{first['_id']}", manager)["summary"]["farms"], 2)
        self.assertEqual(self.api("GET", f"/farms/{farm_a['_id']}", manager)["farm"]["farmer_id"], first["_id"])
        self.api("POST", "/auth/farmer-invitations/"+first["_id"], peer, 404)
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

    def test_staff_administration_and_farm_assignment(self):
        db = self.app.state.db
        secret = token_urlsafe(24)
        db.users.insert_one({"_id": "admin-test", "name": "Admin", "email": "admin@example.com", "role": "admin",
                             "organization_id": "local", "active": True, "password_hash": passwords.hash(secret)})
        admin = self.login_as("admin@example.com", secret)
        manager = self.login("manager")
        supervisor = self.login("supervisor")
        payload = {"name": "New manager", "email": "manager2@example.com", "role": "manager", "password": secret}
        self.api("POST", "/administration/staff", supervisor, 403, json=payload)
        self.api("POST", "/administration/staff", manager, 403, json=payload)
        other_manager = self.api("POST", "/administration/staff", admin, 201, json=payload)
        self.assertNotIn("password_hash", other_manager)
        new_staff = self.api("POST", "/administration/staff", manager, 201, json={**payload,
            "name": "New supervisor", "email": "supervisor2@example.com", "role": "supervisor"})
        staff_login = self.login_as(new_staff["email"], secret)
        staff_path = "/administration/staff/" + new_staff["_id"]
        manager_peer = self.login_as(other_manager["email"], secret)
        deactivation = {"active": False, "reason": "  Supervisor is on leave.  "}
        self.api("PATCH", staff_path, manager_peer, 404, json=deactivation)
        self.api("PATCH", staff_path, staff_login, 403, json={"name": "Self edit"})
        self.api("PATCH", staff_path, manager, 409, json={"email": other_manager["email"]})
        self.api("PATCH", staff_path, manager, json={"name": " Updated supervisor ", "email": "UPDATED@example.com"})
        profile = self.api("GET", "/auth/me", staff_login)
        self.assertEqual((profile["name"], profile["email"]), ("Updated supervisor", "updated@example.com"))
        self.api("PATCH", staff_path, manager, 422, json={"active": False})
        self.api("PATCH", staff_path, manager, 422, json={"active": False, "reason": "  "})
        self.assertFalse(self.api("PATCH", staff_path, manager, json=deactivation)["active"])
        status_event = db.users.find_one({"_id": new_staff["_id"]})["history"][-1]
        self.assertEqual(status_event["reason"], "Supervisor is on leave.")
        self.api("GET", "/auth/me", staff_login, 401)
        self.api("POST", "/auth/login", expected=401, json={"email": profile["email"], "password": secret})
        self.assertTrue(self.api("PATCH", staff_path, manager, json={"active": True})["active"])
        self.api("GET", "/auth/me", staff_login, 401)
        staff_login = self.login_as(profile["email"], secret)
        self.api("GET", "/administration/staff", staff_login, 403)
        owner = self.farmer(supervisor, "9888888890", "Assigned owner")["_id"]
        farm = self.farm(owner, supervisor)
        path = f"/administration/farms/{farm['_id']}/assignment"
        self.api("PUT", path, self.login_as(other_manager["email"], secret), 404, json={"supervisor_id": new_staff["_id"], "expected_supervisor_id": "demo-supervisor"})
        self.api("PUT", path, manager, 200, json={"supervisor_id": new_staff["_id"], "expected_supervisor_id": "demo-supervisor"})
        self.assertEqual(db.farms.find_one({"_id": farm["_id"]})["supervisor_id"], new_staff["_id"])
        survey = {"farm_id": farm["_id"], "farmer_id": owner, "survey_date": "2026-12-05"}
        self.api("POST", "/surveys", supervisor, 404, json=survey)
        self.api("GET", f"/farms/{farm['_id']}", supervisor, 404)
        self.assertEqual(self.api("GET", "/farmers", staff_login)["summary"]["farms"], 1)
        self.assertEqual(self.api("GET", "/farmers", staff_login)["total"], 1)
        self.api("GET", f"/farmers/{owner}", supervisor, 404)
        self.assertEqual(self.api("POST", "/surveys", staff_login, 201, json=survey)["supervisor_id"], new_staff["_id"])
        self.api("PUT", path, manager, 409, json={"supervisor_id": "demo-supervisor", "expected_supervisor_id": new_staff["_id"]})
        self.api("PATCH", staff_path, manager, 409, json=deactivation)

    def test_supervisor_self_profile_and_preferences(self):
        manager = self.login("manager")
        password = token_urlsafe(20)
        person = self.api("POST", "/administration/staff", manager, 201, json={
            "name": "Field lead", "email": "lead@example.invalid", "password": password,
            "role": "supervisor", "mobile": "+91 9876543210", "job_title": "Field Lead",
        })
        supervisor = self.login_as(person["email"], password)
        db = self.app.state.db
        profile = "/account/me"
        details = self.api("GET", profile, supervisor)
        self.assertEqual((details["mobile"], details["job_title"]), ("+91 9876543210", "Field Lead"))
        self.assertEqual(details["managers"][0]["_id"], "demo-manager")
        self.assertEqual(details["preferences"], {"theme": "light", "notifications_enabled": True})
        self.assertNotIn("password_hash", details)
        photo = {"photo": ("portrait.png", self.photo("green"), "image/png")}
        self.api("PUT", profile + "/photo", supervisor, 204, files=photo)
        self.api("GET", profile + "/photo", manager, 404)
        image = self.client.get("/api/v1" + profile + "/photo", headers=supervisor)
        self.assertEqual(image.headers["content-type"], "image/jpeg")
        self.api("DELETE", profile + "/photo", supervisor, 204)
        self.api("GET", profile + "/photo", supervisor, 404)
        self.api("PUT", profile + "/preferences", supervisor, json={"theme": "dark", "notifications_enabled": False})
        self.assertEqual(self.api("GET", profile, supervisor)["preferences"]["theme"], "dark")
        self.assertEqual(self.api("GET", profile, manager)["preferences"]["theme"], "light")
        survey = {"_id": "notification-test", "area_name": "Example"}
        survey_notice(db, survey, "submitted", [person["_id"], "demo-manager"])
        self.assertEqual(db.notifications.count_documents({"survey_id": survey["_id"], "user_id": person["_id"]}), 0)
        self.assertEqual(db.notifications.count_documents({"survey_id": survey["_id"], "user_id": "demo-manager"}), 1)
        self.api("PUT", profile + "/preferences", supervisor, json={"theme": "light", "notifications_enabled": True})
        survey_notice(db, survey, "submitted", [person["_id"]])
        self.assertEqual(db.notifications.count_documents({"survey_id": survey["_id"], "user_id": person["_id"]}), 1)

    def test_shared_farmer_scopes_each_farm_and_account_password(self):
        supervisor = self.login("supervisor")
        manager = self.login("manager")
        password = token_urlsafe(20)
        peer = self.api("POST", "/administration/staff", manager, 201, json={
            "name": "Peer", "email": "peer@example.com", "role": "supervisor", "password": password})
        peer_login = self.login_as(peer["email"], password)
        owner = self.farmer(supervisor, "9888888891", "Shared owner")["_id"]
        first = self.farm(owner, supervisor, "First farm")
        second = self.farm(owner, supervisor, "Second farm")
        self.api("PUT", f"/administration/farms/{second['_id']}/assignment", manager, json={
            "supervisor_id": peer["_id"], "expected_supervisor_id": "demo-supervisor"})
        for auth, visible, hidden in ((supervisor, first, second), (peer_login, second, first)):
            self.assertEqual(self.api("GET", f"/farmers/{owner}/farms", auth)["total"], 1)
            self.assertEqual(self.api("GET", f"/farmers/{owner}", auth)["summary"]["farms"], 1)
            self.api("GET", f"/farms/{hidden['_id']}", auth, 404)
            self.assertEqual(self.api("GET", f"/value-help/farm?farmer_id={owner}", auth)["items"][0]["_id"], visible["_id"])
        row = self.api("POST", "/surveys", peer_login, 201, json={"farmer_id": owner, "farm_id": second["_id"], "survey_date": "2026-12-05"})
        self.api("GET", f"/surveys/{row['_id']}", supervisor, 404)
        self.assertEqual(self.api("GET", f"/surveys?farmer_id={owner}", supervisor)["total"], 0)
        self.api("POST", "/auth/me/password", peer_login, 422, json={"current_password": "incorrect", "new_password": "new-password"})
        self.api("POST", "/auth/me/password", peer_login, 204, json={"current_password": password, "new_password": "new-password"})
        self.api("GET", "/auth/me", peer_login, 401)
        self.assertEqual(self.api("GET", "/auth/me", self.login_as(peer["email"], "new-password"))["_id"], peer["_id"])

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

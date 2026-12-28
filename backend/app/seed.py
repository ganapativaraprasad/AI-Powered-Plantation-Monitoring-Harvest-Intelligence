"""Create or reset local demonstration logins without storing plaintext passwords."""
import argparse
from datetime import date, timedelta
from getpass import getpass
from uuid import uuid4

from .auth import DEMO_FARMER_USERNAMES, passwords
from .database import connect, now, prepare
from .ownership import DEFAULT_ORG
from .seed_demo_boundaries import DEMO_PARCELS
from .settings import Settings


DEMO_PASSWORD = "12345"
DEMO_FARMERS = (
    ("Lakshmi (Demo)", (("Canal View Demo Farm", 10), ("East Grove Demo Farm", 8))),
    ("Ravi (Demo)", (("Delta Palm Demo Farm", 14),)),
    ("Meera (Demo)", (("West Grove Demo Farm", 9),)),
)


def seed_farmers(db):
    stamp = now()
    location = {"state": "Andhra Pradesh", "district": "West Godavari",
                "mandal": "Veeravasaram", "village": "Veeravasaram"}
    demo = {"organization_id": DEFAULT_ORG, "status": "active", "source": "demo_seed"}
    farm_number = 0
    for number, (name, farms) in enumerate(DEMO_FARMERS, 1):
        farmer_id = f"FRM-DEMO-{number:03d}"
        mobile = f"000000{number:04d}"
        db.farmers.update_one({"_id": farmer_id}, {"$setOnInsert": {
            **demo, **location, "name": name, "user_id": farmer_id,
            "mobile": mobile, "mobile_key": mobile, "email": f"farmer{number}@example.invalid",
            "language": "en", "address": "Fictional demo registration", "postal_code": "",
            "registered_by": "demo-supervisor", "registered_name": "supervisor",
            "registered_at": stamp, "registered_date": date.today().isoformat(),
            "updated_at": stamp, "updated_by": "supervisor",
            "history": [{"action": "create", "at": stamp, "user_id": "demo-supervisor"}],
        }}, upsert=True)
        for farm_name, acres in farms:
            farm_number += 1
            farm_id = f"FARM-DEMO-{farm_number:03d}"
            corners = DEMO_PARCELS[farm_id]
            longitudes, latitudes = zip(*corners)
            db.farms.update_one({"_id": farm_id}, {"$setOnInsert": {
                **demo, **location, "name": farm_name, "farmer_id": farmer_id, "farmer_name": name,
                "land_area": acres, "land_unit": "acres", "land_acres": acres,
                "crop_type": "Oil Palm", "plantation_type": "oil_palm",
                "description": "Fictional demonstration farm with an illustrative parcel.",
                "latitude": (min(latitudes) + max(latitudes)) / 2,
                "longitude": (min(longitudes) + max(longitudes)) / 2,
                "boundary": {"type": "Polygon", "coordinates": [[*corners, corners[0]]]},
                "boundary_source": "demo", "boundary_version": 1,
                "sections": [{"_id": f"SEC-DEMO-{farm_number:03d}-{section.upper()}", "name": f"{section} block",
                              "area": acres / 2, "status": "active"} for section in ("North", "South")],
                "supervisor_id": "demo-supervisor", "manager_id": "demo-manager",
                "created_at": stamp, "created_by": "demo-supervisor",
                "history": [{"action": "create", "at": stamp, "user_id": "demo-supervisor"}],
            }}, upsert=True)


def seed_farmer_logins(db):
    for number, username in enumerate(DEMO_FARMER_USERNAMES, 1):
        ident = f"FRM-DEMO-{number:03d}"
        farmer = db.farmers.find_one({"_id": ident, "organization_id": DEFAULT_ORG,
                                      "source": "demo_seed", "status": "active"})
        if not farmer:
            continue
        db.users.update_one({"_id": ident, "role": "farmer", "organization_id": DEFAULT_ORG}, {
            "$setOnInsert": {"email": farmer["email"], "name": farmer["name"], "language": farmer["language"]},
            "$set": {"username": username, "password_hash": passwords.hash(DEMO_PASSWORD),
                     "active": True, "demo_farmer": True},
            "$unset": {"invitation_hash": "", "invitation_expires": ""},
        }, upsert=True)
        db.sessions.delete_many({"user_id": ident})


def seed(db, supervisor_password=DEMO_PASSWORD, manager_password=DEMO_PASSWORD):
    stamp = now()
    for role, secret in (("supervisor", supervisor_password), ("manager", manager_password)):
        ident = f"demo-{role}"
        db.users.update_one({"_id": ident}, {"$set": {
            "name": role, "email": f"{role}@plantation.local", "role": role, "active": True,
            "password_hash": passwords.hash(secret),
        }}, upsert=True)
        db.sessions.delete_many({"user_id": ident})
    for index, (name, region) in enumerate((("Green Valley", "East Delta"), ("Krishna Estates", "Coastal Division"),
                                            ("Nandana Grove", "West Canal")), 1):
        area_id = f"demo-area-{index}"
        area = {"name": name, "region": region, "farm": name + " Farm", "sections": [f"{chr(64+index)}{n}" for n in range(1,5)],
                "supervisor_id": "demo-supervisor", "manager_id": "demo-manager", "source": "seeded",
                "flight_plan": {"altitude_m": 120, "duration_min": 18, "image_type": "Top-view field images"}}
        db.areas.update_one({"_id": area_id}, {"$setOnInsert": area}, upsert=True)
    for index, state in enumerate(("draft", "submitted", "approved", "recheck"), 1):
        area_no = 1 + (index - 1) % 3
        area = db.areas.find_one({"_id": f"demo-area-{area_no}"})
        ref = f"demo-survey-{index}"
        result_id = f"demo-fruit-{index}"
        planned = (date.today() + timedelta(days=3+index)).isoformat()
        review = {"notes": "Demonstration record. Sample field verification for a single marked bunch.",
                  "candidate_ids": [result_id + ":0"], "proposed_date": planned}
        row = {"area_id": area["_id"], "area_name": area["name"], "section": area["sections"][0],
               "supervisor_id": "demo-supervisor", "supervisor_name": "supervisor", "manager_id": "demo-manager",
               "survey_date": (date.today() - timedelta(days=index)).isoformat(), "state": state, "source": "seeded",
               "notes": "Demonstration survey", "review": review if index > 1 else {}, "created_at": stamp,
               "updated_at": stamp, "images": [], "history": [], "revision": 0}
        if state == "approved":
            row["plan"] = {"approved_date": planned, "approved_by": "demo-manager", "progress": "not_started"}
        if state == "recheck":
            row["manager_notes"] = "Please capture a clearer photo of the stalk connection."
        db.surveys.update_one({"_id": ref}, {"$setOnInsert": row}, upsert=True)
        if index > 1:
            db.results.update_one({"_id": result_id}, {"$setOnInsert": {"survey_id": ref, "kind": "fruit",
                "analysis_status": "completed", "source": "seeded", "image_ids": [], "created_at": stamp,
                "record": {"filename": "Demonstration bunch", "validated_maturity": "ripe",
                           "harvest_disposition": "requires_inspection", "validated_harvest_status": "attached_to_tree",
                           "assessment": {"fruit_identification": "oil palm", "detailed_observations": ["Seeded inspection example."]},
                           "fruit_intelligence": {"fruit_condition": "Sample field check", "harvest_time": {"status": "insufficient_evidence"}}}}},
                upsert=True)
            db.results.update_one({"_id": f"demo-tree-{index}"}, {"$setOnInsert": {"survey_id": ref, "kind": "tree",
                "analysis_status": "completed", "source": "mock", "image_ids": [], "created_at": stamp,
                "record": {"total_tree_count": 117 + index * 9, "is_mock": True, "annotated_image_url": None}}}, upsert=True)
    db.surveys.update_many(
        {"source": "seeded", "supervisor_id": "demo-supervisor", "supervisor_name": "Ananya Rao"},
        {"$set": {"supervisor_name": "supervisor"}},
    )
    db.notifications.update_one({"_id": "demo-notice"}, {"$setOnInsert": {"user_id": "demo-manager",
        "survey_id": "demo-survey-2", "message": "Demo survey ready for review", "read": False, "created_at": stamp}}, upsert=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--custom-passwords", action="store_true", help="Prompt for distinct demo passwords.")
    parser.add_argument("--farmer-logins", action="store_true", help="Seed only the demo farmers, farms and farmer logins.")
    parser.add_argument("--fresh-demo", action="store_true", help="Create a new database containing only the current seed.")
    parser.add_argument("--admin-only", action="store_true", help="Create the demo administrator without reseeding other records.")
    args = parser.parse_args()
    settings = Settings()
    if settings.environment != "development":
        raise SystemExit("Demo seeding is available in development only.")
    if args.admin_only:
        if args.fresh_demo or args.farmer_logins or args.custom_passwords:
            parser.error("--admin-only must be used on its own.")
        with connect(settings) as client:
            db = client[settings.database]
            prepare(db)
            db.users.update_one({"_id": "demo-admin"}, {"$setOnInsert": {
                "name": "Administrator", "email": "admin@plantation.local", "role": "admin",
                "active": True, "organization_id": DEFAULT_ORG, "password_hash": passwords.hash(DEMO_PASSWORD),
            }}, upsert=True)
        print("Demo administrator is available at admin@plantation.local.")
        return
    if args.farmer_logins and args.custom_passwords:
        parser.error("--custom-passwords applies to the staff demo accounts.")
    if args.fresh_demo and args.farmer_logins:
        parser.error("--fresh-demo requires the full current seed.")
    if args.fresh_demo:
        settings.database = "plantation_demo_" + uuid4().hex[:12]
    demo_passwords = ()
    if args.custom_passwords:
        demo_passwords = tuple(getpass(f"Choose the {role} demo password (5+ characters): ")
                               for role in ("supervisor", "manager"))
        if any(len(value) < 5 for value in demo_passwords) or demo_passwords[0] == demo_passwords[1]:
            raise SystemExit("Use two different passwords of at least 5 characters.")
    with connect(settings) as client:
        db = client[settings.database]
        prepare(db)
        if not args.farmer_logins:
            seed(db, *demo_passwords)
        seed_farmers(db)
        seed_farmer_logins(db)
    if args.fresh_demo:
        print(f"New demo database: {settings.database}. Set MONGODB_DATABASE to this name before starting FastAPI.")
    print("Seeded demo farmers, farms and farmer logins." if args.farmer_logins
          else "Seeded demo accounts, surveys, farmers and farms.")


if __name__ == "__main__":
    main()

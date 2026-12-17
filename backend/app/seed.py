"""Create or reset local demonstration logins without storing plaintext passwords."""
import argparse
from datetime import date, timedelta
from getpass import getpass

from .auth import passwords
from .database import connect, now, prepare
from .settings import Settings


DEMO_PASSWORD = "12345"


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
    args = parser.parse_args()
    settings = Settings()
    if settings.environment != "development":
        raise SystemExit("Demo seeding is available in development only.")
    demo_passwords = ()
    if args.custom_passwords:
        demo_passwords = tuple(getpass(f"Choose the {role} demo password (12+ characters): ")
                               for role in ("supervisor", "manager"))
        if any(len(value) < 12 for value in demo_passwords) or demo_passwords[0] == demo_passwords[1]:
            raise SystemExit("Use two different passwords of at least 12 characters.")
    with connect(settings) as client:
        db = client[settings.database]
        prepare(db)
        seed(db, *demo_passwords)
    print("Seeded supervisor@plantation.local and manager@plantation.local.")


if __name__ == "__main__":
    main()

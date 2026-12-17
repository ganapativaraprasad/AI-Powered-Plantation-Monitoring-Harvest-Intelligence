"""Report unresolved legacy surveys or apply an operator-reviewed ownership map."""
import argparse
import json
from pathlib import Path

from bson import ObjectId

from .database import connect
from .ownership import DEFAULT_ORG, context
from .settings import Settings


def migrate(db, ownership, apply=False):
    summary = {"unchanged": 0, "ready": 0, "applied": 0, "manual_association": [], "invalid_mapping": []}
    for row in db.surveys.find({}):
        ident = row["_id"]
        mapping = ownership.get(ident)
        if row.get("farm_id") and not mapping:
            summary["unchanged"] += 1
            continue
        if not mapping:
            summary["manual_association"].append(ident)
            if apply:
                db.surveys.update_one({"_id": ident, "revision": row["revision"], "farm_id": None},
                                      {"$set": {"ownership_status": "manual_association_required"}})
            continue
        org = row.get("organization_id", DEFAULT_ORG)
        farm = db.farms.find_one({"_id": mapping.get("farm_id"), "organization_id": org})
        farmer = db.farmers.find_one({"_id": mapping.get("farmer_id"), "organization_id": org})
        section = mapping.get("section_id")
        if (not farm or not farmer or farm["farmer_id"] != farmer["_id"] or
            (section and not any(item["_id"] == section for item in farm["sections"])) or
            (row.get("farm_id") and (row["farm_id"], row["farmer_id"], row.get("section_id")) != (farm["_id"], farmer["_id"], section))
            or row.get("running_job")):
            summary["invalid_mapping"].append(ident)
            continue
        fields = {"organization_id": org, "farmer_id": farmer["_id"], "farm_id": farm["_id"], "section_id": section}
        if row.get("ownership_status") == "associated":
            summary["unchanged"] += 1
            continue
        if not apply:
            summary["ready"] += 1
            continue
        annotated_ids = list(db.results.distinct("_id", {"survey_id": ident, "kind": "tree"}))
        images = [{**image, **fields, "survey_id": ident, "image_id": image["_id"]} for image in row.get("images", [])]
        # The survey is the access boundary. Apply derived metadata before exposing its ownership.
        for collection in (db.results, db.jobs, db.notifications, db.labels):
            collection.update_many({"survey_id": ident}, {"$set": fields})
        file_ids = [ObjectId(image["grid_id"]) for image in images] + annotated_ids
        db["fs.files"].update_many({"_id": {"$in": file_ids}},
                                   {"$set": {"metadata." + key: value for key, value in fields.items()}})
        update = db.surveys.update_one({"_id": ident, "revision": row["revision"]}, {"$set": {
            **fields, "farmer_name": farmer["name"], "farm_name": farm["name"], "images": images,
            "ownership_status": "associated",
        }, "$inc": {"revision": 1}})
        if update.modified_count:
            summary["applied"] += 1
        else:
            summary["invalid_mapping"].append(ident)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--map", type=Path, help="JSON mapping survey IDs to farmer_id, farm_id and optional section_id")
    parser.add_argument("--apply", action="store_true", help="Write associations and mark unresolved surveys. Stop the API first.")
    args = parser.parse_args()
    ownership = json.loads(args.map.read_text(encoding="utf-8")) if args.map else {}
    settings = Settings()
    with connect(settings) as client:
        print(json.dumps(migrate(client[settings.database], ownership, args.apply), indent=2))


if __name__ == "__main__":
    main()

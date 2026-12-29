from datetime import datetime, timezone

from gridfs import GridFSBucket
from pymongo import MongoClient
from pymongo.errors import CollectionInvalid


def now():
    return datetime.now(timezone.utc)


def connect(settings):
    return MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=4000, tz_aware=True)


def prepare(db):
    db.users.create_index("email", unique=True)
    db.users.create_index("username", unique=True, sparse=True)
    db.users.create_index([("organization_id", 1), ("staff_code", 1)], unique=True,
                          partialFilterExpression={"staff_code": {"$gt": ""}})
    db.sessions.create_index("expires", expireAfterSeconds=0)
    db.areas.create_index([("supervisor_id", 1), ("manager_id", 1)])
    for field in ("supervisor_id", "manager_id"):
        db.surveys.create_index([(field, 1), ("updated_at", -1)])
    db.jobs.create_index([("survey_id", 1), ("created_at", -1)])
    db.jobs.create_index("survey_id", unique=True, partialFilterExpression={"active": True})
    db.results.create_index([("survey_id", 1), ("created_at", -1)])
    db.notifications.create_index([("user_id", 1), ("created_at", -1)])
    for name, required in {
        "farmers": ["organization_id", "user_id", "mobile_key", "status"],
        "farms": ["organization_id", "farmer_id", "status", "land_area", "sections"],
        "harvest_records": ["organization_id", "farmer_id", "farm_id", "actual_date", "event_reference"],
    }.items():
        try:
            db.create_collection(name, validator={"$jsonSchema": {
                "bsonType": "object", "required": required,
                "properties": {"organization_id": {"bsonType": "string"}},
            }})
        except CollectionInvalid:
            # Keep existing deployments' validators. API validation applies on every write.
            pass
    db.users.create_index("invitation_hash", unique=True, sparse=True)
    db.farmers.create_index([("organization_id", 1), ("mobile_key", 1)], unique=True)
    db.farmers.create_index([("organization_id", 1), ("email", 1)], unique=True, partialFilterExpression={"email": {"$gt": ""}})
    db.farmers.create_index([("organization_id", 1), ("name", 1)])
    db.farms.create_index([("boundary", "2dsphere")])
    db.farms.create_index([("organization_id", 1), ("farmer_id", 1), ("name", 1)])
    for field in ("manager_id", "supervisor_id"):
        db.farms.create_index([("organization_id", 1), (field, 1), ("status", 1), ("assignment.next_visit_on", 1)])
    db.harvest_records.create_index([("organization_id", 1), ("farm_id", 1), ("event_reference", 1)], unique=True)
    db.harvest_records.create_index([("organization_id", 1), ("farmer_id", 1), ("actual_date", -1)])
    db.surveys.create_index([("organization_id", 1), ("farmer_id", 1), ("farm_id", 1), ("updated_at", -1)])
    for collection in (db.jobs, db.results):
        collection.create_index([("organization_id", 1), ("farmer_id", 1), ("farm_id", 1), ("created_at", -1)])
    return GridFSBucket(db)

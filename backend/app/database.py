from datetime import datetime, timezone

from gridfs import GridFSBucket
from pymongo import MongoClient


def now():
    return datetime.now(timezone.utc)


def connect(settings):
    return MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=4000, tz_aware=True)


def prepare(db):
    db.users.create_index("email", unique=True)
    db.sessions.create_index("expires", expireAfterSeconds=0)
    db.areas.create_index([("supervisor_id", 1), ("manager_id", 1)])
    for field in ("supervisor_id", "manager_id"):
        db.surveys.create_index([(field, 1), ("updated_at", -1)])
    db.jobs.create_index([("survey_id", 1), ("created_at", -1)])
    db.jobs.create_index("survey_id", unique=True, partialFilterExpression={"active": True})
    db.results.create_index([("survey_id", 1), ("created_at", -1)])
    db.notifications.create_index([("user_id", 1), ("created_at", -1)])
    return GridFSBucket(db)

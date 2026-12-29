"""Shared organization and record ownership rules."""
from fastapi import HTTPException

DEFAULT_ORG = "local"
CONTEXT_FIELDS = ("organization_id", "farmer_id", "farm_id", "section_id")


def organization(user):
    return user.get("organization_id", DEFAULT_ORG)


def organization_scope(user):
    org = organization(user)
    # Existing local accounts and legacy records predate organization IDs.
    return {"organization_id": {"$in": [org, None]} if org == DEFAULT_ORG else org}


def context(record):
    return {key: record[key] for key in CONTEXT_FIELDS if key in record}


def staff(user, *roles):
    if user["role"] not in (roles or ("supervisor", "manager")):
        raise HTTPException(403, "This action is unavailable for your role.")


def record_version(row, field, expected=None):
    version = row.get(field, 0)
    if expected is not None and expected != version:
        raise HTTPException(409, "This record changed. Refresh it before saving again.")
    return row.get(field)


def edit_history(row, action):
    return [{key: entry[key] for key in ("at", "user_name", "fields")}
            for entry in reversed(row.get("history", [])) if entry.get("action") == action][:10]


def assigned_farms(db, user):
    return db.farms.distinct("_id", {**organization_scope(user), "supervisor_id": user["_id"]})


def farm_scope(user):
    return {**organization_scope(user), **({"supervisor_id": user["_id"]} if user["role"] == "supervisor" else {})}


def farmer_scope(db, user):
    org = organization_scope(user)
    if user["role"] == "farmer":
        return {**org, "user_id": user["_id"]}
    if user["role"] == "supervisor":
        assigned = db.farms.distinct("farmer_id", farm_scope(user))
        registered_with_farms = db.farms.distinct("farmer_id", org)
        return {**org, "$and": [{"$or": [{"_id": {"$in": assigned}},
            {"registered_by": user["_id"], "_id": {"$nin": registered_with_farms}}]}]}
    return org


def farmer_record(db, ident, user):
    row = db.farmers.find_one({"_id": ident, **farmer_scope(db, user)})
    if not row:
        raise HTTPException(404, "Farmer not found.")
    return row


def managed_farmer(db, ident, user):
    staff(user, "supervisor")
    row = farmer_record(db, ident, user)
    if row["registered_by"] != user["_id"]:
        raise HTTPException(403, "Only the registering supervisor can manage this farmer.")
    return row


def farm_record(db, ident, user, farmer_id=None):
    query = {"_id": ident, **farm_scope(user)}
    if farmer_id:
        query["farmer_id"] = farmer_id
    row = db.farms.find_one(query)
    if not row:
        raise HTTPException(404, "Farm not found.")
    farmer = farmer_record(db, row["farmer_id"], user)
    return row, farmer


def capture_allowed(row, user):
    if user["role"] == "farmer" and row.get("created_by") == user["_id"]:
        return
    if user["role"] == "supervisor" and row["supervisor_id"] == user["_id"] and row.get("author_role") != "farmer":
        return
    raise HTTPException(403, "This survey is assigned to another author.")

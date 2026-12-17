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


def farmer_scope(user):
    return {**organization_scope(user), **({"user_id": user["_id"]} if user["role"] == "farmer" else {})}


def farmer_record(db, ident, user):
    row = db.farmers.find_one({"_id": ident, **farmer_scope(user)})
    if not row:
        raise HTTPException(404, "Farmer not found.")
    return row


def farm_record(db, ident, user, farmer_id=None):
    query = {"_id": ident, **organization_scope(user)}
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

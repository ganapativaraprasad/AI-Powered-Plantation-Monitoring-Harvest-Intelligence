"""Organization staff and farm allocation management."""
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, StringConstraints
from pymongo.errors import DuplicateKeyError

from .auth import passwords, user_required
from .database import now
from .ownership import organization, organization_scope, staff
from .registry import paged, pattern

router = APIRouter(prefix="/administration", tags=["Administration"])


def legacy_supervisors(db, user, manager_id):
    query = {**organization_scope(user), "manager_id": manager_id}
    return list(set(db.farms.distinct("supervisor_id", query) + db.areas.distinct("supervisor_id", query)))


def staff_scope(user, db):
    staff(user, "admin", "manager")
    query = {**organization_scope(user), "role": {"$in": ["manager", "supervisor"]}}
    if user["role"] == "manager":
        legacy = legacy_supervisors(db, user, user["_id"])
        query.update(role="supervisor", **{"$or": [{"manager_id": user["_id"]}, {"manager_id": None, "_id": {"$in": legacy}}]})
    return query


def farm_scope(user):
    staff(user, "admin", "manager")
    query = organization_scope(user)
    if user["role"] == "manager":
        query["manager_id"] = user["_id"]
    return query


class StaffDetails(BaseModel):
    mobile: Annotated[str, StringConstraints(strip_whitespace=True, max_length=24, pattern=r"^[+0-9 ()-]*$")] | None = None
    job_title: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] | None = None


class StaffInput(StaffDetails):
    name: str = Field(min_length=1, max_length=150)
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: str = Field(min_length=5, max_length=256)
    role: Literal["manager", "supervisor"]
    manager_id: str | None = None


class StaffUpdate(StaffDetails):
    active: bool | None = None
    password: str | None = Field(None, min_length=5, max_length=256)
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)] | None = None
    email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")] | None = None
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None


class Assignment(BaseModel):
    supervisor_id: str
    expected_supervisor_id: str | None = None


def check_password(request, password):
    if request.app.state.settings.environment != "development" and len(password) < 12:
        raise HTTPException(422, "Use a password with at least 12 characters.")


@router.get("/staff")
def list_staff(request: Request, user=Depends(user_required)):
    db = request.app.state.db
    query = staff_scope(user, db)
    if user["role"] == "admin" and request.query_params.get("role") in ("manager", "supervisor"):
        query["role"] = request.query_params["role"]
    if request.query_params.get("active") in ("true", "false"):
        query["active"] = request.query_params["active"] == "true"
    for field in ("name", "email"):
        if value := request.query_params.get(field):
            query[field] = pattern(value)
    if q := request.query_params.get("q"):
        query["$and"] = [{"$or": [{"name": pattern(q)}, {"email": pattern(q)}]}]
    result = paged(db.users, query, request, {"name", "email", "role", "active"}, "name",
                   {"name": 1, "email": 1, "role": 1, "active": 1, "manager_id": 1, "mobile": 1, "job_title": 1})
    for row in result["items"]:
        row["farm_count"] = db.farms.count_documents({**farm_scope(user), row["role"] + "_id": row["_id"]})
    return result


@router.post("/staff", status_code=201)
def create_staff(data: StaffInput, request: Request, user=Depends(user_required)):
    db = request.app.state.db
    staff_scope(user, db)
    if user["role"] == "manager" and data.role != "supervisor":
        raise HTTPException(403, "Only administrators can create managers.")
    check_password(request, data.password)
    manager_id = user["_id"] if user["role"] == "manager" else data.manager_id
    if data.role == "supervisor" and not db.users.find_one({**organization_scope(user), "_id": manager_id, "role": "manager", "active": True}):
        raise HTTPException(422, "Choose an active manager.")
    if not data.name.strip():
        raise HTTPException(422, "Enter a name.")
    row = {"_id": uuid4().hex, "name": data.name.strip(), "email": data.email.lower(), "role": data.role,
           "active": True, "organization_id": organization(user), "language": "en", "created_by": user["_id"], "created_at": now()}
    if data.role == "supervisor":
        row.update(manager_id=manager_id, mobile=data.mobile, job_title=data.job_title)
    try:
        db.users.insert_one({**row, "password_hash": passwords.hash(data.password)})
    except DuplicateKeyError:
        raise HTTPException(409, "This email is already in use.") from None
    return row


@router.patch("/staff/{ident}")
def update_staff(ident: str, data: StaffUpdate, request: Request, user=Depends(user_required)):
    db = request.app.state.db
    query = {**staff_scope(user, db), "_id": ident}
    row = db.users.find_one(query)
    if not row:
        raise HTTPException(404, "Staff account not found.")
    manager = user["role"] == "manager"
    changes = {}
    status_changed = data.active is not None and data.active != row["active"]
    if manager:
        if status_changed and data.active is False and not data.reason:
            raise HTTPException(422, "Enter a reason for deactivating this supervisor.")
        if data.name is not None:
            changes["name"] = data.name
        if data.email is not None:
            changes["email"] = data.email.lower()
        if data.mobile is not None:
            changes["mobile"] = data.mobile
        if data.job_title is not None:
            changes["job_title"] = data.job_title
    if data.active is not None and (status_changed or not manager):
        if not data.active and (db.farms.find_one({**organization_scope(user), row["role"] + "_id": ident})
                                or db.areas.find_one({**organization_scope(user), row["role"] + "_id": ident})
                                or db.surveys.find_one({**organization_scope(user), row["role"] + "_id": ident, "state": {"$nin": ["approved", "rejected"]}})
                                or (row["role"] == "manager" and db.users.find_one({**organization_scope(user), "manager_id": ident, "active": True}))):
            raise HTTPException(409, "Reassign farms and resolve open surveys before deactivating this account.")
        changes["active"] = data.active
    if data.password is not None:
        check_password(request, data.password)
        changes["password_hash"] = passwords.hash(data.password)
    if changes:
        update = {"$set": changes}
        if manager and status_changed:
            query["active"] = row["active"]
            event = {"action": "set_status", "active": data.active, "at": now(), "user_id": user["_id"]}
            if data.active is False:
                event["reason"] = data.reason
            update["$push"] = {"history": event}
        try:
            result = db.users.update_one(query, update)
        except DuplicateKeyError:
            raise HTTPException(409, "This email is already in use.") from None
        if not result.matched_count:
            raise HTTPException(409, "This staff account changed. Refresh and try again.")
        if "active" in changes or "password_hash" in changes:
            db.sessions.delete_many({"user_id": ident})
    return {"_id": ident, "active": changes.get("active", row["active"])}


@router.get("/farms")
def list_farms(request: Request, user=Depends(user_required)):
    db = request.app.state.db
    query = farm_scope(user)
    if supervisor_id := request.query_params.get("supervisor_id"):
        query["supervisor_id"] = supervisor_id
    if user["role"] == "admin" and (manager_id := request.query_params.get("manager_id")):
        query["manager_id"] = manager_id
    for field in ("name", "farmer_name", "_id"):
        if value := request.query_params.get(field):
            query[field] = pattern(value)
    if request.query_params.get("status") in ("active", "inactive"):
        query["status"] = request.query_params["status"]
    for role in ("manager", "supervisor"):
        if value := request.query_params.get(role + "_name"):
            ids = db.users.distinct("_id", {**organization_scope(user), "role": role, "name": pattern(value)})
            query.setdefault("$and", []).append({role + "_id": {"$in": ids}})
    if q := request.query_params.get("q"):
        query["$or"] = [{field: pattern(q)} for field in ("name", "farmer_name", "_id")]
    result = paged(db.farms, query, request, {"name", "farmer_name", "_id", "status"}, "name",
                   {"name": 1, "farmer_name": 1, "manager_id": 1, "supervisor_id": 1, "status": 1})
    for row in result["items"]:
        for role in ("manager", "supervisor"):
            person = db.users.find_one({"_id": row.get(role + "_id"), **organization_scope(user)}, {"name": 1})
            row[role + "_name"] = (person or {}).get("name")
    return result


@router.get("/farms/{ident}/supervisors")
def eligible_supervisors(ident: str, request: Request, user=Depends(user_required)):
    db = request.app.state.db
    farm = db.farms.find_one({**farm_scope(user), "_id": ident})
    if not farm:
        raise HTTPException(404, "Farm not found.")
    query = supervisor_query(db, user, farm)
    if q := request.query_params.get("q"):
        query["$and"] = [{"$or": [{"name": pattern(q)}, {"email": pattern(q)}]}]
    return paged(db.users, query, request, {"name"}, "name", {"name": 1, "email": 1})


def supervisor_query(db, user, farm):
    legacy = legacy_supervisors(db, user, farm["manager_id"])
    return {**organization_scope(user), "role": "supervisor", "active": True,
            "$or": [{"manager_id": farm["manager_id"]}, {"manager_id": None, "_id": {"$in": legacy}}]}


@router.put("/farms/{ident}/assignment")
def assign_farm(ident: str, data: Assignment, request: Request, user=Depends(user_required)):
    db = request.app.state.db
    query = {**farm_scope(user), "_id": ident}
    farm = db.farms.find_one(query)
    if not farm:
        raise HTTPException(404, "Farm not found.")
    if not db.users.find_one({**supervisor_query(db, user, farm), "_id": data.supervisor_id}):
        raise HTTPException(422, "Choose an active supervisor for this manager.")
    if farm.get("supervisor_id") != data.expected_supervisor_id:
        raise HTTPException(409, "The farm assignment has changed. Refresh and try again.")
    if data.supervisor_id == data.expected_supervisor_id:
        return {"supervisor_id": data.supervisor_id}
    if db.surveys.find_one({**organization_scope(user), "farm_id": ident, "state": {"$nin": ["approved", "rejected"]}}):
        raise HTTPException(409, "Resolve open surveys for this farm before changing its supervisor.")
    changed = db.farms.update_one({**query, "supervisor_id": data.expected_supervisor_id}, {
        "$set": {"supervisor_id": data.supervisor_id}, "$push": {"history": {"action": "assign_supervisor", "at": now(),
        "user_id": user["_id"], "previous_supervisor_id": data.expected_supervisor_id, "supervisor_id": data.supervisor_id}}})
    if not changed.matched_count:
        raise HTTPException(409, "The farm assignment has changed. Refresh and try again.")
    return {"supervisor_id": data.supervisor_id}

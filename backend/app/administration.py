"""Organization staff and farm allocation management."""
from datetime import date
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, StringConstraints, field_validator
from pymongo.errors import DuplicateKeyError

from .auth import passwords, user_required, validate_work_phone
from .database import now
from .harvests import local_today
from .ownership import organization, organization_scope, record_version, staff
from .registry import LOCATIONS, current_farmer_names, field_filters, paged, pattern

router = APIRouter(prefix="/administration", tags=["Administration"])
OPEN_SURVEY = {"$nin": ["approved", "rejected"]}
Priority = Literal["normal", "high", "urgent"]
StaffEmail = Annotated[str, Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")]
STAFF_FIELDS = ("staff_code", "job_title", "work_phone", "base_district", "start_date", "language")
STAFF_PROJECTION = dict.fromkeys(("name", "email", "role", "active", "manager_id", "created_at", "profile_version", *STAFF_FIELDS), 1)
FARM_PROJECTION = dict.fromkeys(("name", "farmer_id", "farmer_name", "manager_id", "supervisor_id", "status", *LOCATIONS,
                                "crop_type", "plantation_type", "land_area", "land_unit", "land_acres", "sections", "assignment"), 1)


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
    staff(user, "admin", "manager", "supervisor")
    query = organization_scope(user)
    if user["role"] != "admin":
        query[user["role"] + "_id"] = user["_id"]
    return query


class StaffProfile(BaseModel):
    staff_code: str = Field("", max_length=30, pattern=r"^(?:[A-Z0-9][A-Z0-9_-]*)?$")
    job_title: str = Field("", max_length=100)
    work_phone: str = Field("", max_length=24)
    base_district: str = Field("", max_length=100)
    start_date: date | None = None
    language: Literal["en", "te"] = "en"

    @field_validator("staff_code", "job_title", "work_phone", "base_district", "name", "email",
                     mode="before", check_fields=False)
    @classmethod
    def clean(cls, value, info):
        if isinstance(value, str):
            value = value.strip()
            if info.field_name == "staff_code":
                return value.upper()
            if info.field_name == "email":
                return value.lower()
        return value

    @field_validator("work_phone")
    @classmethod
    def phone_format(cls, value):
        return validate_work_phone(value)


class StaffInput(StaffProfile):
    name: str = Field(min_length=1, max_length=150)
    email: StaffEmail
    password: str = Field(min_length=5, max_length=256)
    role: Literal["manager", "supervisor"]
    manager_id: str | None = None


class StaffUpdate(StaffProfile):
    name: str | None = Field(None, min_length=1, max_length=150)
    email: StaffEmail | None = None
    active: bool | None = None
    password: str | None = Field(None, min_length=5, max_length=256)
    expected_version: int | None = Field(None, ge=0)
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None


class Assignment(BaseModel):
    supervisor_id: str = Field(min_length=1, max_length=120)
    expected_supervisor_id: str | None = None
    expected_version: int | None = Field(None, ge=0)
    priority: Priority = "normal"
    next_visit_on: date | None = None
    instructions: str = Field("", max_length=2000)


class FieldVisit(BaseModel):
    expected_version: int = Field(ge=0)
    notes: str = Field("", max_length=1000)


def staff_conflict(error):
    field = (error.details or {}).get("keyPattern", {})
    message = "This staff code is already in use." if "staff_code" in field else "This email is already in use."
    return HTTPException(409, message)


def counts_by_person(store, query, field, ids):
    if not ids:
        return {}
    return {row["_id"]: row["total"] for row in store.aggregate([
        {"$match": {**query, field: {"$in": ids}}},
        {"$group": {"_id": "$" + field, "total": {"$sum": 1}}},
    ])}


def add_workload(db, user, rows):
    for role in ("manager", "supervisor"):
        people = [row for row in rows if row["role"] == role]
        ids = [person["_id"] for person in people]
        field = role + "_id"
        farms = counts_by_person(db.farms, farm_scope(user), field, ids)
        surveys = counts_by_person(db.surveys, {**farm_scope(user), "state": OPEN_SURVEY}, field, ids)
        for person in people:
            person.update(farm_count=farms.get(person["_id"], 0), open_surveys=surveys.get(person["_id"], 0))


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
    if user["role"] == "admin" and (manager_id := request.query_params.get("manager_id")):
        query["manager_id"] = manager_id
    query.update(field_filters(request, ("language",), ("name", "email", *STAFF_FIELDS[:4])))
    if q := request.query_params.get("q"):
        query.setdefault("$and", []).append({"$or": [{field: pattern(q)} for field in ("name", "email", *STAFF_FIELDS[:4])]})
    if (coverage := request.query_params.get("farm_coverage")) in ("assigned", "unassigned"):
        operation = "$in" if coverage == "assigned" else "$nin"
        query.setdefault("$and", []).append({"$or": [
            {"role": role, "_id": {operation: db.farms.distinct(role + "_id", farm_scope(user))}}
            for role in ("manager", "supervisor")
        ]})
    result = paged(db.users, query, request, set(STAFF_PROJECTION), "name", {**STAFF_PROJECTION, "mobile": 1})
    for person in result["items"]:
        legacy_phone = person.pop("mobile", None)
        if legacy_phone:
            person.setdefault("work_phone", legacy_phone)
    add_workload(db, user, result["items"])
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
    row = {**data.model_dump(mode="json", exclude={"password", "manager_id"}),
           "_id": uuid4().hex, "active": True, "organization_id": organization(user),
           "created_by": user["_id"], "created_at": now()}
    if data.role == "supervisor":
        row["manager_id"] = manager_id
    try:
        db.users.insert_one({**row, "password_hash": passwords.hash(data.password)})
    except DuplicateKeyError as error:
        raise staff_conflict(error) from None
    return row


@router.patch("/staff/{ident}")
def update_staff(ident: str, data: StaffUpdate, request: Request, user=Depends(user_required)):
    with request.app.state.assignment_lock:
        return apply_staff_update(ident, data, request, user)


def apply_staff_update(ident, data, request, user):
    db = request.app.state.db
    query = {**staff_scope(user, db), "_id": ident}
    row = db.users.find_one(query)
    if not row:
        raise HTTPException(404, "Staff account not found.")
    version = record_version(row, "profile_version", data.expected_version)
    changes = data.model_dump(mode="json", exclude_unset=True, exclude={"active", "password", "expected_version", "reason"})
    changes = {key: value for key, value in changes.items() if value is not None or key == "start_date"}
    if changes.get("staff_code"):
        changes["organization_id"] = organization(row)
    invalidate_sessions = "email" in changes and changes["email"] != row["email"]
    if data.active is not None and data.active != row["active"]:
        if user["role"] == "manager" and not data.active and not data.reason:
            raise HTTPException(422, "Enter a reason for deactivating this supervisor.")
        if not data.active and (db.farms.find_one({**organization_scope(user), row["role"] + "_id": ident})
                                or db.areas.find_one({**organization_scope(user), row["role"] + "_id": ident})
                                or db.surveys.find_one({**organization_scope(user), row["role"] + "_id": ident, "state": OPEN_SURVEY})
                                or (row["role"] == "manager" and db.users.find_one({**organization_scope(user), "manager_id": ident, "active": True}))):
            raise HTTPException(409, "Reassign farms and resolve open surveys before deactivating this account.")
        changes["active"] = data.active
        invalidate_sessions = True
    if data.password is not None:
        check_password(request, data.password)
        changes["password_hash"] = passwords.hash(data.password)
        invalidate_sessions = True
    if changes:
        edited = sorted(key for key in changes if key != "organization_id" and row.get(key) != changes[key])
        if "password_hash" in edited:
            edited.remove("password_hash")
            edited.append("password")
        update = {"$set": changes, "$inc": {"profile_version": 1}}
        if edited:
            update["$push"] = {"history": {"action": "edit_profile", "at": now(), "user_name": user["name"],
                                           "user_id": user["_id"], "fields": edited}}
        if user["role"] == "manager" and "active" in changes:
            event = {"action": "set_status", "active": data.active, "at": now(), "user_id": user["_id"]}
            if not data.active:
                event["reason"] = data.reason
            previous = update.get("$push", {}).get("history")
            update["$push"] = {"history": {"$each": [previous, event] if previous else [event]}}
        try:
            if not db.users.update_one({**query, "profile_version": version}, update).matched_count:
                raise HTTPException(409, "This record changed. Refresh it before saving again.")
        except DuplicateKeyError as error:
            raise staff_conflict(error) from None
    if invalidate_sessions:
        db.sessions.delete_many({"user_id": ident})
    return {"_id": ident, "active": changes.get("active", row["active"])}


@router.get("/farms")
def list_farms(request: Request, visit_from: date | None = None, visit_to: date | None = None, user=Depends(user_required)):
    db = request.app.state.db
    query = farm_scope(user)
    query.update(field_filters(request, ("status", "plantation_type"), ("name", "_id", *LOCATIONS, "crop_type")))
    if (value := request.query_params.get("farmer_name", "")).strip():
        query["farmer_id"] = {"$in": db.farmers.distinct("_id", {**organization_scope(user), "name": pattern(value)})}
    for field in ("supervisor_id", "manager_id"):
        if ident := request.query_params.get(field):
            query.setdefault("$and", []).append({field: ident})
    for role in ("manager", "supervisor"):
        if value := request.query_params.get(role + "_name"):
            ids = db.users.distinct("_id", {**organization_scope(user), "role": role, "name": pattern(value)})
            query.setdefault("$and", []).append({role + "_id": {"$in": ids}})
    if q := request.query_params.get("q"):
        farmers = db.farmers.distinct("_id", {**organization_scope(user), "name": pattern(q)})
        query.setdefault("$and", []).append({"$or": [
            {field: pattern(q)} for field in ("name", "_id", *LOCATIONS, "crop_type")
        ] + [{"farmer_id": {"$in": farmers}}]})
    if (coverage := request.query_params.get("assignment_status")) in ("assigned", "unassigned"):
        query.setdefault("$and", []).append({"supervisor_id": None if coverage == "unassigned" else {"$ne": None}})
    if (priority := request.query_params.get("priority")) in ("normal", "high", "urgent"):
        query["assignment.priority"] = {"$in": ["normal", None]} if priority == "normal" else priority
    today = local_today(request).isoformat()
    query.update(visit_filter(request.query_params.get("visit_status"), today))
    if visit_from and visit_to and visit_from > visit_to:
        raise HTTPException(422, "The start date must be on or before the end date.")
    if visit_from or visit_to:
        query.setdefault("$and", []).append({"assignment.next_visit_on": {
            op: value.isoformat() for op, value in (("$gte", visit_from), ("$lte", visit_to)) if value
        }})
    result = paged(db.farms, query, request, {"_id", "name", "farmer_name", "status", "district", "land_acres",
                                              "assignment.next_visit_on", "assignment.updated_at"}, "name", FARM_PROJECTION)
    add_farm_details(db, user, result["items"], today)
    return result


def visit_filter(status, today):
    if status == "completed":
        return {"assignment.visit_completed_at": {"$ne": None}}
    if status == "unscheduled":
        return {"assignment.next_visit_on": None}
    dates = {"overdue": {"$lt": today}, "today": today, "upcoming": {"$gt": today}}
    if status in dates:
        return {"assignment.visit_completed_at": None, "assignment.next_visit_on": dates[status]}
    return {}


def assignment_value(farm):
    return {"priority": "normal", "next_visit_on": None, "instructions": "", "version": 0,
            **(farm.get("assignment") or {})}


def add_farm_details(db, user, rows, today):
    if not rows:
        return
    current_farmer_names(db, user, rows)
    ids = [row["_id"] for row in rows]
    people_ids = {row.get(role + "_id") for row in rows for role in ("manager", "supervisor")} - {None}
    people = names(db, user, people_ids)
    surveys = {row["_id"]: row for row in db.surveys.aggregate([
        {"$match": {**organization_scope(user), "farm_id": {"$in": ids}}},
        {"$group": {"_id": "$farm_id", "last_survey_date": {"$max": "$survey_date"},
                    "open_surveys": {"$sum": {"$cond": [{"$in": ["$state", OPEN_SURVEY["$nin"]]}, 0, 1]}}}},
    ])}
    for row in rows:
        for role in ("manager", "supervisor"):
            row[role + "_name"] = people.get(row.get(role + "_id"))
        work = surveys.get(row["_id"], {})
        row.update(open_surveys=work.get("open_surveys", 0), last_survey_date=work.get("last_survey_date"))
        row["section_count"] = sum(section.get("status") == "active" for section in row.pop("sections", []))
        assignment = row["assignment"] = assignment_value(row)
        visit = assignment["next_visit_on"]
        row["visit_status"] = ("completed" if assignment.get("visit_completed_at") else "unscheduled" if not visit
                               else "overdue" if visit < today else "today" if visit == today else "upcoming")


def names(db, user, ids):
    return {person["_id"]: person["name"] for person in db.users.find(
        {**organization_scope(user), "_id": {"$in": list(ids)}}, {"name": 1})}


@router.get("/field-summary")
def field_summary(request: Request, user=Depends(user_required)):
    farms = request.app.state.db.farms
    query = {**farm_scope(user), "status": "active"}
    today = local_today(request).isoformat()
    return {"active": farms.count_documents(query),
            "unassigned": farms.count_documents({"$and": [query, {"supervisor_id": None}]}),
            **{status: farms.count_documents({**query, **visit_filter(status, today)})
               for status in ("today", "overdue", "upcoming")}}


@router.get("/farms/{ident}/assignment")
def farm_assignment(ident: str, request: Request, user=Depends(user_required)):
    db = request.app.state.db
    manager = user["role"] in ("admin", "manager")
    farm = db.farms.find_one({**farm_scope(user), "_id": ident}, {
        **FARM_PROJECTION, **({"history": {"$slice": -20}} if manager else {}),
    })
    if not farm:
        raise HTTPException(404, "Farm not found.")
    add_farm_details(db, user, [farm], local_today(request).isoformat())
    if manager:
        events = [event for event in reversed(farm.get("history", []))
                  if event.get("action") in ("assign_supervisor", "schedule_visit", "complete_visit")]
        ids = {event.get(field) for event in events for field in ("user_id", "supervisor_id", "previous_supervisor_id")} - {None}
        people = names(db, user, ids)
        farm["history"] = [{**event, "actor_name": people.get(event.get("user_id")),
                            "supervisor_name": people.get(event.get("supervisor_id")),
                            "previous_supervisor_name": people.get(event.get("previous_supervisor_id"))} for event in events]
    return farm


@router.get("/farms/{ident}/supervisors")
def eligible_supervisors(ident: str, request: Request, user=Depends(user_required)):
    staff(user, "admin", "manager")
    db = request.app.state.db
    farm = db.farms.find_one({**farm_scope(user), "_id": ident})
    if not farm:
        raise HTTPException(404, "Farm not found.")
    query = supervisor_query(db, user, farm)
    if q := request.query_params.get("q"):
        query["$and"] = [{"$or": [{field: pattern(q)} for field in ("name", "email", "staff_code", "base_district")]}]
    result = paged(db.users, query, request, {"name"}, "name", STAFF_PROJECTION)
    add_workload(db, user, result["items"])
    return result


def supervisor_query(db, user, farm):
    legacy = legacy_supervisors(db, user, farm["manager_id"])
    return {**organization_scope(user), "role": "supervisor", "active": True,
            "$or": [{"manager_id": farm["manager_id"]}, {"manager_id": None, "_id": {"$in": legacy}}]}


@router.put("/farms/{ident}/assignment")
def assign_farm(ident: str, data: Assignment, request: Request, user=Depends(user_required)):
    staff(user, "admin", "manager")
    with request.app.state.assignment_lock:
        return apply_assignment(ident, data, request.app.state.db, user)


def apply_assignment(ident, data, db, user):
    query = {**farm_scope(user), "_id": ident}
    farm = db.farms.find_one(query)
    if not farm:
        raise HTTPException(404, "Farm not found.")
    if not db.users.find_one({**supervisor_query(db, user, farm), "_id": data.supervisor_id}):
        raise HTTPException(422, "Choose an active supervisor for this manager.")
    if farm.get("supervisor_id") != data.expected_supervisor_id:
        raise HTTPException(409, "The farm assignment has changed. Refresh and try again.")
    previous = assignment_value(farm)
    check_version(data.expected_version, previous)
    changed = data.supervisor_id != data.expected_supervisor_id
    if changed and db.surveys.find_one({**organization_scope(user), "farm_id": ident, "state": OPEN_SURVEY}):
        raise HTTPException(409, "Resolve open surveys for this farm before changing its supervisor.")
    changes = data.model_dump(mode="json", include={"priority", "next_visit_on", "instructions"}, exclude_unset=True)
    if "instructions" in changes:
        changes["instructions"] = changes["instructions"].strip()
    current = {**previous, **changes}
    if changed or current != previous:
        if changed or current["next_visit_on"] != previous["next_visit_on"]:
            for key in ("visit_completed_at", "visit_completed_by", "visit_notes"):
                current.pop(key, None)
        save_assignment(db, query, farm, current, user, "assign_supervisor" if changed else "schedule_visit", data.supervisor_id)
    return {"supervisor_id": data.supervisor_id}


def check_version(expected, assignment):
    if expected is not None and expected != assignment["version"]:
        raise HTTPException(409, "The farm assignment has changed. Refresh and try again.")


def save_assignment(db, query, farm, current, user, action, supervisor_id):
    old = farm.get("assignment") or {}
    stamp = now()
    current.update(version=current["version"] + 1, updated_at=stamp, updated_by=user["_id"])
    event = {"action": action, "at": stamp, "user_id": user["_id"],
             "supervisor_id": supervisor_id, "previous_supervisor_id": farm.get("supervisor_id"),
             "next_visit_on": current["next_visit_on"], "priority": current["priority"]}
    if action == "complete_visit":
        event["notes"] = current["visit_notes"]
    else:
        event["notes"] = current["instructions"]
    changed = db.farms.update_one({**query, "supervisor_id": farm.get("supervisor_id"),
                                  "assignment.version": old.get("version")}, {
        "$set": {"supervisor_id": supervisor_id, "assignment": current}, "$push": {"history": event},
    })
    if not changed.matched_count:
        raise HTTPException(409, "The farm assignment has changed. Refresh and try again.")


@router.post("/farms/{ident}/visit")
def complete_visit(ident: str, data: FieldVisit, request: Request, user=Depends(user_required)):
    staff(user, "supervisor")
    db = request.app.state.db
    query = {**farm_scope(user), "_id": ident}
    farm = db.farms.find_one(query)
    if not farm:
        raise HTTPException(404, "Farm not found.")
    assignment = assignment_value(farm)
    check_version(data.expected_version, assignment)
    if farm["status"] != "active" or not assignment["next_visit_on"] or assignment.get("visit_completed_at"):
        raise HTTPException(409, "There is no scheduled visit to complete.")
    assignment.update(visit_completed_at=now(), visit_completed_by=user["_id"], visit_notes=data.notes.strip())
    save_assignment(db, query, farm, assignment, user, "complete_visit", user["_id"])
    return {"assignment": assignment}

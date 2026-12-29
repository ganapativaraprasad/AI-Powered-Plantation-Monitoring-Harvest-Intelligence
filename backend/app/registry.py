"""Organization farmer directory and farm registration."""
import io
from contextlib import suppress
from datetime import date, datetime, time, timedelta
from re import escape, fullmatch
from typing import Annotated, Literal
from uuid import uuid4
from zoneinfo import ZoneInfo

from bson import ObjectId
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import Response
from gridfs.errors import NoFile
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, OperationFailure

from .auth import user_required
from .database import now
from .harvests import harvest_metrics, history_rows, local_today
from .ownership import (
    assigned_farms, edit_history, record_version, farmer_record, farmer_scope, farm_record, farm_scope, managed_farmer,
    organization, organization_scope, staff,
)

router = APIRouter(tags=["Farmer registry"])
LOCATIONS = ("state", "district", "mandal", "village")
PROJECTION = {"history": 0, "mobile_key": 0, "access_version": 0}
ACRES_PER_HECTARE = 2.4710538147


class Location(BaseModel):
    state: str = Field(min_length=1, max_length=100)
    district: str = Field(min_length=1, max_length=100)
    mandal: str = Field(min_length=1, max_length=100)
    village: str = Field(min_length=1, max_length=100)

    @field_validator("*", mode="before")
    @classmethod
    def clean(cls, value):
        return value.strip() if isinstance(value, str) else value


class FarmerContact(Location):
    name: str = Field(min_length=1, max_length=150)
    mobile: str = Field(min_length=10, max_length=24)
    email: str = Field("", max_length=254)
    language: Literal["en", "te"] = "en"
    address: str = Field("", max_length=1000)
    postal_code: str = Field("", max_length=20)

    @field_validator("mobile")
    @classmethod
    def mobile_format(cls, value):
        if not fullmatch(r"\+?[0-9 ()-]+", value) or not 10 <= sum(ch.isdigit() for ch in value) <= 15:
            raise ValueError("Enter a valid mobile number.")
        return value

    @field_validator("email")
    @classmethod
    def email_format(cls, value):
        if value and not fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid email address.")
        return value.lower()


class FarmerInput(FarmerContact):
    status: Literal["active", "inactive"] = "active"


class FarmerEdit(FarmerContact):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=0)


class FarmerStatus(BaseModel):
    status: Literal["active", "inactive"]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None

    @model_validator(mode="after")
    def require_deactivation_reason(self):
        if self.status == "inactive" and not self.reason:
            raise ValueError("Enter a reason for deactivating this farmer.")
        return self


class SectionInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    area: float | None = Field(None, gt=0, le=1e9, allow_inf_nan=False)
    status: Literal["active", "inactive"] = "active"


class SectionEdit(SectionInput):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    expected_version: int = Field(ge=0)


class FarmDetails(Location):
    name: str = Field(min_length=1, max_length=150)
    land_area: float = Field(gt=0, le=1e9, allow_inf_nan=False)
    land_unit: Literal["acres", "hectares"]
    crop_type: str = Field(min_length=1, max_length=100)
    plantation_type: Literal["oil_palm", "mixed"]
    planted: str = Field("", max_length=10)
    estimated_count: int | None = Field(None, ge=0)
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)
    description: str = Field("", max_length=2000)
    status: Literal["active", "inactive"] = "active"

    @field_validator("planted")
    @classmethod
    def planting_date(cls, value):
        if value:
            date(int(value), 1, 1) if len(value) == 4 else date.fromisoformat(value)
        return value


class FarmInput(FarmDetails):
    manager_id: str | None = None
    sections: list[SectionInput] = Field(default_factory=list, max_length=50)


class FarmEdit(FarmDetails):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=0)


class FarmerRecord(BaseModel):
    model_config = ConfigDict(extra="allow")
    ident: str = Field(alias="_id")
    organization_id: str
    name: str
    mobile: str
    status: Literal["active", "inactive"]


class FarmRecord(BaseModel):
    model_config = ConfigDict(extra="allow")
    ident: str = Field(alias="_id")
    organization_id: str
    farmer_id: str
    name: str
    status: Literal["active", "inactive"]
    land_area: float
    land_unit: Literal["acres", "hectares"]


class DirectoryResponse(BaseModel):
    items: list[FarmerRecord]
    total: int
    summary: dict[str, int | float]


class FarmListResponse(BaseModel):
    items: list[FarmRecord]
    total: int


class FarmerProfileResponse(BaseModel):
    farmer: FarmerRecord
    summary: dict
    recent: list[dict]


class FarmProfileResponse(BaseModel):
    farm: FarmRecord
    summary: dict


def pattern(value):
    return {"$regex": escape(value.strip()[:120]), "$options": "i"}


def page(request):
    params = request.query_params
    try:
        return max(0, int(params.get("offset", 0))), max(1, min(100, int(params.get("limit", 30))))
    except ValueError:
        raise HTTPException(422, "Invalid page parameters.") from None


def sort_options(request, keys, default):
    key = request.query_params.get("sort", default)
    return key if key in keys else default, -1 if request.query_params.get("direction") == "-1" else 1


def field_filters(request, exact=(), partial=()):
    return {**{key: request.query_params[key] for key in exact if request.query_params.get(key)},
            **{key: pattern(request.query_params[key]) for key in partial if request.query_params.get(key, "").strip()}}


def range_filter(request, start, end, convert):
    try:
        return {op: convert(request.query_params[key]) for op, key in (("$gte", start), ("$lte", end))
                if request.query_params.get(key)}
    except (ValueError, OverflowError):
        raise HTTPException(422, "Enter a valid filter range.") from None


def paged(store, query, request, keys, default, projection=None):
    start, size = page(request)
    key, direction = sort_options(request, keys, default)
    sort = [(key, direction)] + ([("_id", 1)] if key != "_id" else [])
    return {"items": list(store.find(query, projection).sort(sort).skip(start).limit(size)),
            "total": store.count_documents(query)}


def id_code(prefix):
    return prefix + "-" + uuid4().hex[:12].upper()


def ownership_lookup(collection, fields, group):
    return {"$lookup": {"from": collection, "let": {"owner": "$_id", "org": "$organization_id"},
                        "pipeline": [{"$match": {**fields, "$expr": {"$and": [
                            {"$eq": ["$farmer_id", "$$owner"]}, {"$eq": ["$organization_id", "$$org"]}]}}},
                                     {"$group": {"_id": None, **group}}], "as": collection + "_totals"}}


@router.get("/farmers", response_model=DirectoryResponse)
def list_farmers(request: Request, user=Depends(user_required)):
    staff(user)
    db = request.app.state.db
    scope = farmer_scope(db, user)
    accessible = {"farm_id": {"$in": assigned_farms(db, user)}} if user["role"] == "supervisor" else {}
    farm_filter = {"supervisor_id": user["_id"]} if user["role"] == "supervisor" else {}
    query = {**scope, **field_filters(request, (*LOCATIONS, "status", "registered_by"), ("_id", "name", "mobile"))}
    dates = range_filter(request, "registered_from", "registered_to", lambda value: date.fromisoformat(value).isoformat())
    if dates:
        query["registered_date"] = dates
    if request.query_params.get("q"):
        query["$or"] = [{key: pattern(request.query_params["q"])} for key in ("_id", "name", "mobile", "village")]
    start, size = page(request)
    key, direction = sort_options(request, {"_id", "name", "mobile", "village", "district", "farm_count", "land_acres",
                                               "last_actual_date", "days_since", "status", "registered_name"}, "name")
    order = {key: direction}
    order.setdefault("_id", 1)
    pipeline = [{"$match": query},
                ownership_lookup("farms", farm_filter, {"count": {"$sum": 1}, "land": {"$sum": "$land_acres"}}),
                ownership_lookup("surveys", {**accessible, "state": "approved", "plan.actual_date": {"$type": "string"}},
                                 {"latest": {"$max": "$plan.actual_date"}}),
                ownership_lookup("harvest_records", {**accessible, "status": "completed"}, {"latest": {"$max": "$actual_date"}}),
                {"$set": {"farm_count": {"$ifNull": [{"$first": "$farms_totals.count"}, 0]},
                          "land_acres": {"$ifNull": [{"$first": "$farms_totals.land"}, 0]},
                          "last_actual_date": {"$max": [{"$first": "$surveys_totals.latest"}, {"$first": "$harvest_records_totals.latest"}]}}},
                {"$set": {"days_since": {"$dateDiff": {"startDate": {"$toDate": "$last_actual_date"},
                                                       "endDate": {"$toDate": local_today(request).isoformat()}, "unit": "day"}}}},
                {"$sort": order}, {"$skip": start}, {"$limit": size},
                {"$project": {**PROJECTION, "farms_totals": 0, "surveys_totals": 0, "harvest_records_totals": 0}}]
    stats = next(db.farms.aggregate([{"$match": farm_scope(user)},
                                     {"$group": {"_id": None, "count": {"$sum": 1}, "area": {"$sum": "$land_acres"}}}]), {})
    return {"items": list(db.farmers.aggregate(pipeline)), "total": db.farmers.count_documents(query),
            "summary": {"farmers": db.farmers.count_documents(scope), "active_farmers": db.farmers.count_documents({**scope, "status": "active"}),
                        "farms": stats.get("count", 0), "land_acres": stats.get("area", 0)}}


def mobile_key(mobile):
    key = "".join(ch for ch in mobile if ch.isdigit())
    return key[2:] if len(key) == 12 and key.startswith("91") else key


@router.post("/farmers", status_code=201, response_model=FarmerRecord)
def create_farmer(data: FarmerInput, request: Request, user=Depends(user_required)):
    staff(user, "supervisor")
    ident = id_code("FRM")
    org = organization(user)
    stamp = now()
    db = request.app.state.db
    row = {"_id": ident, **data.model_dump(), "organization_id": org, "mobile_key": mobile_key(data.mobile), "user_id": ident,
           "registered_by": user["_id"], "registered_name": user["name"], "registered_at": stamp,
           "registered_date": local_today(request).isoformat(), "updated_at": stamp, "updated_by": user["name"]}
    try:
        db.farmers.insert_one({**row, "history": [{"action": "create", "at": stamp, "user_id": user["_id"]}]})
    except DuplicateKeyError:
        raise HTTPException(409, "This mobile number or email is already registered.") from None
    row.pop("mobile_key")
    return row


def can_edit_farmer(row, user):
    return ((user["role"] == "farmer" and row["user_id"] == user["_id"])
            or (user["role"] == "supervisor" and row.get("registered_by") == user["_id"]))


def edit_record(store, row, selector, data, version_field, action, user, *, derived=None):
    version = record_version(row, version_field, data.expected_version)
    updates = data.model_dump(exclude={"expected_version"})
    changes = sorted(key for key, value in updates.items() if value != row.get(key))
    if not changes:
        return row
    stamp = now()
    changeset = {key: updates[key] for key in changes}
    updated = store.find_one_and_update({**selector, "_id": row["_id"], version_field: version}, {
        "$set": {**changeset, **(derived or {}), "updated_at": stamp, "updated_by": user["name"]},
        "$inc": {version_field: 1},
        "$push": {"history": {"action": action, "at": stamp, "user_id": user["_id"],
                              "user_name": user["name"], "fields": changes}},
    }, return_document=ReturnDocument.AFTER)
    if not updated:
        raise HTTPException(409, "This record changed. Refresh it before saving again.")
    return updated


@router.patch("/farmers/{ident}", response_model=FarmerRecord)
def update_farmer(ident: str, data: FarmerEdit, request: Request, user=Depends(user_required)):
    staff(user, "farmer", "supervisor")
    db = request.app.state.db
    with request.app.state.assignment_lock:
        row = farmer_record(db, ident, user)
        if not can_edit_farmer(row, user):
            raise HTTPException(403, "Only the farmer or registering supervisor can edit this profile.")
        try:
            updated = edit_record(db.farmers, row, {"organization_id": row["organization_id"]}, data,
                                  "profile_version", "edit_profile", user, derived={"mobile_key": mobile_key(data.mobile)})
        except DuplicateKeyError:
            raise HTTPException(409, "This mobile number or email is already registered.") from None
    return {key: value for key, value in updated.items() if key not in PROJECTION}


@router.patch("/farmers/{ident}/status", status_code=204)
def set_farmer_status(ident: str, data: FarmerStatus, request: Request, user=Depends(user_required)):
    db = request.app.state.db
    row = managed_farmer(db, ident, user)
    stamp = now()
    fields = {"status": data.status, "updated_at": stamp, "updated_by": user["name"]}
    history = {"action": "set_status", "status": data.status, "at": stamp, "user_id": user["_id"]}
    if data.status == "inactive":
        fields["access_version"] = uuid4().hex
        history["reason"] = data.reason
    db.farmers.update_one(
        {"_id": ident, "organization_id": row["organization_id"], "registered_by": user["_id"],
         "status": {"$ne": data.status}},
        {"$set": fields, "$push": {"history": history}},
    )


def latest_count(db, query):
    found = db.results.find_one({**query, "kind": "tree", "verification.count": {"$exists": True}},
                                {"verification": 1, "survey_id": 1}, sort=[("verification.at", -1), ("_id", -1)])
    return {"count": found["verification"]["count"], "survey_id": found["survey_id"],
            "at": found["verification"]["at"]} if found else None


def farmer_details(db, row, today, user):
    ident = row["_id"]
    query = {"organization_id": row["organization_id"], "farmer_id": ident}
    farms = list(db.farms.find({**query, **farm_scope(user)}, {"land_acres": 1, "status": 1}))
    harvests = history_rows(db, row)
    if user["role"] == "supervisor":
        ids = [farm["_id"] for farm in farms]
        query["farm_id"] = {"$in": ids}
        harvests = [item for item in harvests if item.get("farm_id") in ids]
    kept = {key: value for key, value in row.items() if key not in PROJECTION}
    kept.update(can_edit_profile=can_edit_farmer(row, user), profile_history=edit_history(row, "edit_profile"))
    account = db.users.find_one({"_id": row["user_id"], "active": True, "role": "farmer",
                                 "organization_id": row["organization_id"]}, {"username": 1})
    kept["account_active"] = bool(account and row["status"] == "active")
    if account:
        kept["username"] = account.get("username", row["user_id"])
    return {"farmer": kept, "summary": {**harvest_metrics(harvests, today), "farms": len(farms),
            "active_farms": sum(item["status"] == "active" for item in farms),
            "land_acres": sum(item["land_acres"] for item in farms), "verified_count": latest_count(db, query),
            "surveys": db.surveys.count_documents(query),
            "active_surveys": db.surveys.count_documents({**query, "state": {"$in": ["draft", "supervisor_review", "submitted", "recheck"]}}),
            "pending_supervisor": db.surveys.count_documents({**query, "state": "supervisor_review"}),
            "active_plans": sum(item["status"] != "completed" for item in harvests),
            "upcoming": sum(item["status"] != "completed" and (item.get("approved_date") or "") >= today.isoformat() for item in harvests)},
            "recent": list(db.results.find(query, {"kind": 1, "analysis_status": 1, "created_at": 1, "survey_id": 1, "source": 1, "record.is_mock": 1})
                           .sort("created_at", -1).limit(5))}


@router.get("/farmers/me", response_model=FarmerProfileResponse)
def my_farmer(request: Request, user=Depends(user_required)):
    staff(user, "farmer")
    db = request.app.state.db
    return farmer_details(db, farmer_record(db, user["_id"], user), local_today(request), user)


@router.get("/farmers/{ident}", response_model=FarmerProfileResponse)
def farmer(ident: str, request: Request, user=Depends(user_required)):
    db = request.app.state.db
    return farmer_details(db, farmer_record(db, ident, user), local_today(request), user)


@router.get("/farmers/{ident}/analysis-history")
def farmer_analysis_history(ident: str, request: Request, user=Depends(user_required)):
    db = request.app.state.db
    owner = farmer_record(db, ident, user)
    survey_match = {"organization_id": owner["organization_id"], "farmer_id": owner["_id"],
                    "farm_id": {"$type": "string"}, **field_filters(request, ("farm_id",))}
    if user["role"] == "supervisor":
        survey_match["$and"] = [{"farm_id": {"$in": assigned_farms(db, user)}}]

    result_match = field_filters(request, ("kind", "analysis_status"))
    timezone = request.app.state.settings.organization_timezone
    zone = ZoneInfo(timezone)
    params = request.query_params
    try:
        start_day = date.fromisoformat(params["analysis_from"]) if params.get("analysis_from") else None
        end_day = date.fromisoformat(params["analysis_to"]) if params.get("analysis_to") else None
        if start_day and end_day and start_day > end_day:
            raise ValueError()
        bounds = {}
        if start_day:
            bounds["$gte"] = datetime.combine(start_day, time.min, zone)
        if end_day:
            bounds["$lt"] = datetime.combine(end_day + timedelta(days=1), time.min, zone)
    except (ValueError, OverflowError):
        raise HTTPException(422, "Enter a valid filter range.") from None
    if bounds:
        result_match["created_at"] = bounds

    offset, limit = page(request)
    sort, direction = sort_options(request, {"created_at", "kind", "analysis_status", "farm_name", "survey_id"}, "created_at")
    stages = [
        {"$match": survey_match},
        {"$project": {"farm_id": 1, "farm_name": 1, "section": 1}},
        {"$lookup": {"from": "results", "localField": "_id", "foreignField": "survey_id",
                     "pipeline": [
                         {"$match": result_match},
                         {"$project": {"survey_id": 1, "kind": 1, "created_at": 1, "analysis_status": 1,
                                       "source": 1, "record.is_mock": 1, "record.total_tree_count": 1,
                                       "record.validated_maturity": 1,
                                       "image_count": {"$size": {"$ifNull": ["$image_ids", []]}}}},
                     ], "as": "result"}},
        {"$unwind": "$result"},
        {"$replaceWith": {"$mergeObjects": [
            "$result", {"farm_id": "$farm_id", "farm_name": "$farm_name", "section": "$section"},
        ]}},
    ]
    if params.get("q", "").strip():
        search = pattern(params["q"])
        stages.append({"$match": {"$or": [{"survey_id": search}, {"_id": search}]}})
    stages.append({"$facet": {
        "items": [{"$sort": {sort: direction, "_id": 1}}, {"$skip": offset}, {"$limit": limit}],
        "count": [{"$count": "total"}],
    }})
    data = next(db.surveys.aggregate(stages), {"items": [], "count": []})
    return {"items": data["items"], "total": data["count"][0]["total"] if data["count"] else 0,
            "timezone": timezone}


@router.post("/farmers/{ident}/photo", status_code=201)
def upload_photo(ident: str, request: Request, photo: UploadFile = File(...), user=Depends(user_required)):
    staff(user, "supervisor")
    row = farmer_record(request.app.state.db, ident, user)
    if row["registered_by"] != user["_id"] or row.get("photo_id"):
        raise HTTPException(403, "Only the registering supervisor can add the initial photograph.")
    return save_photo(request, row, photo, user)


@router.put("/farmers/{ident}/photo")
def replace_photo(ident: str, request: Request, photo: UploadFile = File(...), user=Depends(user_required)):
    return save_photo(request, managed_farmer(request.app.state.db, ident, user), photo, user)


def profile_photo_bytes(photo):
    buffer = io.BytesIO()
    try:
        content = photo.file.read(5_000_001)
        if len(content) > 5_000_000:
            raise ValueError()
        with Image.open(io.BytesIO(content)) as image:
            if image.width * image.height > 20_000_000:
                raise ValueError()
            image.thumbnail((512, 512))
            image.convert("RGB").save(buffer, "JPEG")
    except (OSError, ValueError, Image.DecompressionBombError):
        raise HTTPException(422, "Choose a valid profile photograph up to 5 MB.") from None
    return buffer.getvalue()


def save_photo(request, row, photo, user):
    content = profile_photo_bytes(photo)
    bucket = request.app.state.bucket
    ident = row["_id"]
    previous = row.get("photo_id")
    key = bucket.upload_from_stream("farmer-profile.jpg", content,
                                    metadata={"farmer_id": ident, "organization_id": row["organization_id"]})
    stamp = now()
    if not request.app.state.db.farmers.update_one({
        "_id": ident, "organization_id": row["organization_id"], "registered_by": user["_id"], "photo_id": previous,
    }, {
        "$set": {"photo_id": str(key), "updated_at": stamp, "updated_by": user["name"]},
        "$push": {"history": {"action": "set_photo", "at": stamp, "user_id": user["_id"]}},
    }).modified_count:
        bucket.delete(key)
        raise HTTPException(409, "The profile photograph changed. Refresh and try again.")
    if previous:
        with suppress(NoFile):
            bucket.delete(ObjectId(previous))
    return {"saved": True}


@router.get("/farmers/{ident}/photo")
def photo(ident: str, request: Request, user=Depends(user_required)):
    row = farmer_record(request.app.state.db, ident, user)
    if not row.get("photo_id"):
        raise HTTPException(404, "Profile photograph not found.")
    with request.app.state.bucket.open_download_stream(ObjectId(row["photo_id"])) as file:
        return Response(file.read(), media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


@router.get("/farmers/{ident}/farms", response_model=FarmListResponse)
def farms(ident: str, request: Request, user=Depends(user_required)):
    db = request.app.state.db
    owner = farmer_record(db, ident, user)
    query = {"farmer_id": ident, "organization_id": owner["organization_id"],
             **field_filters(request, ("village", "status"), ("_id", "name", "crop_type"))}
    if user["role"] == "supervisor":
        query["supervisor_id"] = user["_id"]
    if request.query_params.get("q"):
        query["$or"] = [{key: pattern(request.query_params["q"])} for key in ("_id", "name", "village")]
    bounds = range_filter(request, "land_from", "land_to", float)
    if bounds:
        query["land_acres"] = bounds
    data = paged(db.farms, query, request, {"_id", "name", "village", "land_area", "crop_type", "status"}, "name", {"history": 0})
    for item in data["items"]:
        item["farmer_name"] = owner["name"]
        item.update(farm_summary(db, item, owner, local_today(request)))
    return data


@router.post("/farmers/{ident}/farms", status_code=201, response_model=FarmRecord)
def create_farm(ident: str, data: FarmInput, request: Request, user=Depends(user_required)):
    staff(user, "supervisor")
    db = request.app.state.db
    farmer = farmer_record(db, ident, user)
    if farmer["status"] != "active":
        raise HTTPException(409, "This farmer registration is inactive.")
    manager_query = {**organization_scope(user), "role": "manager", "active": True}
    if user.get("manager_id"):
        manager_query["_id"] = user["manager_id"]
        if data.manager_id and data.manager_id != user["manager_id"]:
            raise HTTPException(403, "Choose your responsible manager.")
    if data.manager_id:
        manager_query["_id"] = data.manager_id
    elif not user.get("manager_id"):
        # Legacy supervisors may already have a single responsible manager even
        # when the account predates explicit staff hierarchy fields.
        assigned = {**organization_scope(user), "supervisor_id": user["_id"]}
        known = set(db.farms.distinct("manager_id", assigned) + db.areas.distinct("manager_id", assigned)) - {None}
        if len(known) == 1:
            manager_query["_id"] = next(iter(known))
    managers = list(db.users.find(manager_query, {"_id": 1}).limit(2))
    if len(managers) != 1:
        raise HTTPException(422, "Choose an active manager from your organization.")
    sections = [item.model_dump() for item in data.sections]
    for section in sections:
        section["name"] = section["name"].strip()
        section["_id"] = id_code("SEC")
    if not all(item["name"] for item in sections) or len({item["name"].casefold() for item in sections}) != len(sections):
        raise HTTPException(422, "Enter a distinct name for every section.")
    if sum(item["area"] or 0 for item in sections) > data.land_area:
        raise HTTPException(422, "The combined section area cannot exceed the farm area.")
    stamp = now()
    row = {"_id": id_code("FARM"), **data.model_dump(exclude={"sections", "manager_id"}), "sections": sections,
           "organization_id": organization(user), "farmer_id": ident, "farmer_name": farmer["name"],
           "land_acres": data.land_area * (ACRES_PER_HECTARE if data.land_unit == "hectares" else 1),
           "manager_id": managers[0]["_id"], "supervisor_id": user["_id"], "created_at": stamp, "created_by": user["_id"]}
    db.farms.insert_one({**row, "history": [{"action": "create", "at": stamp, "user_id": user["_id"]}]})
    return row


def farm_summary(db, farm, farmer, today):
    fields = {"organization_id": farm["organization_id"], "farmer_id": farmer["_id"], "farm_id": farm["_id"]}
    last = db.surveys.find_one(fields, {"survey_date": 1}, sort=[("survey_date", -1)])
    return {**harvest_metrics(history_rows(db, farmer, farm["_id"]), today), "verified_count": latest_count(db, fields),
            "last_survey_date": last["survey_date"] if last else None}


@router.get("/survey-lands")
def survey_lands(request: Request, user=Depends(user_required)):
    staff(user)
    fields = ("name", "farmer_id", "farmer_name", *LOCATIONS, "land_area", "land_unit", "crop_type",
              "status", "latitude", "longitude", "boundary", "boundary_source", "boundary_version")
    query = {**organization_scope(user), user["role"] + "_id": user["_id"]}
    db = request.app.state.db
    result = paged(db.farms, query, request, {"_id", "name"}, "_id", dict.fromkeys(fields, 1))
    current_farmer_names(db, user, result["items"])
    return result


def current_farmer_names(db, user, farms):
    ids = {row["farmer_id"] for row in farms if row.get("farmer_id")}
    if ids:
        names = {row["_id"]: row["name"] for row in db.farmers.find(
            {**organization_scope(user), "_id": {"$in": list(ids)}}, {"name": 1})}
        for row in farms:
            row["farmer_name"] = names.get(row.get("farmer_id"), row.get("farmer_name", ""))


Longitude = Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]
Latitude = Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)]
Ring = Annotated[list[tuple[Longitude, Latitude]], Field(min_length=4, max_length=2000)]


class LandBoundary(BaseModel):
    type: Literal["Polygon"]
    coordinates: list[Ring] = Field(min_length=1, max_length=16)

    @field_validator("coordinates")
    @classmethod
    def closed_rings(cls, rings):
        if any(ring[0] != ring[-1] or len(set(ring)) < 3 for ring in rings):
            raise ValueError("Each boundary ring must have three distinct corners and be closed.")
        return rings


@router.put("/farms/{ident}/boundary")
def save_boundary(ident: str, boundary: LandBoundary, request: Request, version: int = 0, user=Depends(user_required)):
    staff(user, "supervisor")
    db = request.app.state.db
    query = {"_id": ident, **organization_scope(user), "supervisor_id": user["_id"]}
    if not db.farms.find_one(query, {"_id": 1}):
        raise HTTPException(404, "Farm not found.")
    query["boundary_version"] = version if version else {"$in": [0, None]}
    try:
        result = db.farms.update_one(query, {"$set": {"boundary": boundary.model_dump(mode="json"),
                                      "boundary_source": "imported"}, "$inc": {"boundary_version": 1},
                                      "$push": {"history": {"action": "update_boundary", "user_id": user["_id"], "at": now()}}})
    except OperationFailure as exc:
        if exc.code in (16755, 183934, 2):  # Invalid geometry in the 2dsphere index.
            raise HTTPException(422, "The polygon is invalid. Check its corners and intersections.") from None
        raise
    if not result.matched_count:
        raise HTTPException(409, "The boundary has changed. Refresh before importing again.")
    return {"boundary_version": version + 1}


@router.get("/farms/{ident}", response_model=FarmProfileResponse)
def farm_detail(ident: str, request: Request, user=Depends(user_required)):
    db = request.app.state.db
    farm, farmer = farm_record(db, ident, user)
    details = {key: value for key, value in farm.items() if key != "history"}
    details.update(farmer_name=farmer["name"], edit_history=edit_history(farm, "edit_farm"))
    return {"farm": details,
            "summary": farm_summary(db, farm, farmer, local_today(request))}


@router.patch("/farms/{ident}", response_model=FarmRecord)
def update_farm(ident: str, data: FarmEdit, request: Request, user=Depends(user_required)):
    staff(user, "supervisor")
    db = request.app.state.db
    with request.app.state.assignment_lock:
        farm, owner = farm_record(db, ident, user)
        if (data.latitude is None) != (data.longitude is None):
            raise HTTPException(422, "Enter both latitude and longitude, or leave both blank.")
        prior_scale = ACRES_PER_HECTARE if farm["land_unit"] == "hectares" else 1
        new_scale = ACRES_PER_HECTARE if data.land_unit == "hectares" else 1
        acreage = data.land_area * new_scale
        section_acres = sum(section.get("area") or 0 for section in farm["sections"]) * prior_scale
        if section_acres > acreage + 1e-8:
            raise HTTPException(422, "The combined section area cannot exceed the farm area.")
        if data.status == "inactive" and farm["status"] != "inactive" and db.surveys.find_one({
            **organization_scope(user), "farm_id": ident, "$or": [
                {"state": {"$nin": ["approved", "rejected"]}},
                {"state": "approved", "plan.approved_date": {"$ne": None}, "plan.progress": {"$ne": "completed"}},
            ],
        }, {"_id": 1}):
            raise HTTPException(409, "Resolve open surveys and harvest plans before making this farm inactive.")
        derived = {"land_acres": acreage}
        if data.land_unit != farm["land_unit"]:
            derived["sections"] = [
                {**section, "area": section["area"] * prior_scale / new_scale}
                if section.get("area") is not None else section for section in farm["sections"]
            ]
        saved = edit_record(db.farms, farm, farm_scope(user), data, "metadata_version", "edit_farm", user, derived=derived)
    return {**{key: value for key, value in saved.items() if key != "history"}, "farmer_name": owner["name"]}


@router.patch("/farms/{ident}/sections/{section_id}")
def update_section(ident: str, section_id: str, data: SectionEdit, request: Request, user=Depends(user_required)):
    staff(user, "supervisor")
    db = request.app.state.db
    with request.app.state.assignment_lock:
        farm, _ = farm_record(db, ident, user)
        version = record_version(farm, "metadata_version", data.expected_version)
        section = next((row for row in farm["sections"] if row["_id"] == section_id), None)
        if not section:
            raise HTTPException(404, "Section not found.")
        other = [row for row in farm["sections"] if row["_id"] != section_id]
        if any(row["name"].casefold() == data.name.casefold() for row in other):
            raise HTTPException(422, "Enter a distinct name for every section.")
        if sum(row.get("area") or 0 for row in other) + (data.area or 0) > farm["land_area"] + 1e-8:
            raise HTTPException(422, "The combined section area cannot exceed the farm area.")
        if data.status == "inactive" and section["status"] == "active" and db.surveys.find_one({
            **organization_scope(user), "farm_id": ident, "section_id": section_id,
            "state": {"$nin": ["approved", "rejected"]},
        }, {"_id": 1}):
            raise HTTPException(409, "Resolve open surveys before making this section inactive.")
        updated = {**section, **data.model_dump(exclude={"expected_version"})}
        if section == updated:
            return section
        stamp = now()
        result = db.farms.update_one({**farm_scope(user), "_id": ident, "metadata_version": version,
                                      "sections._id": section_id}, {
            "$set": {"sections.$": updated, "updated_at": stamp, "updated_by": user["name"]},
            "$inc": {"metadata_version": 1},
            "$push": {"history": {"action": "edit_section", "at": stamp, "user_name": user["name"],
                                  "user_id": user["_id"], "section_id": section_id,
                                  "fields": sorted(key for key in updated if section.get(key) != updated[key])}},
        })
        if not result.matched_count:
            raise HTTPException(409, "This record changed. Refresh it before saving again.")
        return updated


@router.get("/farms/{ident}/{resource}")
def farm_activity(ident: str, resource: Literal["sections", "surveys", "images", "results", "jobs"],
                  request: Request, user=Depends(user_required)):
    db = request.app.state.db
    farm, _ = farm_record(db, ident, user)
    match = {"organization_id": farm["organization_id"], "farmer_id": farm["farmer_id"], "farm_id": ident}
    if request.query_params.get("survey_id"):
        match["_id" if resource in {"surveys", "images"} else "survey_id"] = request.query_params["survey_id"]
    if resource == "sections":
        start, size = page(request)
        return {"items": farm["sections"][start:start+size], "total": len(farm["sections"])}
    if resource == "surveys":
        match.update(field_filters(request, ("state", "analysis_mode"), ("_id",)))
        dates = range_filter(request, "survey_from", "survey_to", lambda value: date.fromisoformat(value).isoformat())
        if dates:
            match["survey_date"] = dates
        start, size = page(request)
        key, direction = sort_options(request, {"_id", "survey_date", "state"}, "survey_date")
        order = {key: direction}
        order.setdefault("_id", 1)
        stages = [{"$match": match}, {"$sort": order}, {"$skip": start}, {"$limit": size},
                  {"$lookup": {"from": "jobs", "let": {"survey": "$_id"}, "pipeline": [
                      {"$match": {"$expr": {"$eq": ["$survey_id", "$$survey"]}}}, {"$sort": {"created_at": -1}},
                      {"$limit": 1}, {"$project": {"status": 1}}], "as": "latest"}},
                  {"$set": {"analysis_status": {"$first": "$latest.status"}, "image_count": {"$size": "$images"}}},
                  {"$unset": ["latest", "history", "reports"]}]
        return {"items": list(db.surveys.aggregate(stages)), "total": db.surveys.count_documents(match)}
    if resource != "images":
        match.update(field_filters(request, ("kind", "state", "analysis_status"), ("_id",)))
        return paged(db[resource], match, request, {"_id", "survey_date", "created_at", "state", "kind", "analysis_status"}, "_id")
    query = {("image." + key): value for key, value in field_filters(request, ("view",), ("name",)).items()}
    captured = range_filter(request, "captured_from", "captured_to", lambda value: date.fromisoformat(value).isoformat())
    if captured:
        query["image.captured_on"] = captured
    stages = [{"$match": match}, {"$unwind": "$images"},
              {"$project": {"_id": "$images._id", "image": "$images", "survey_id": "$_id"}},
              {"$match": query}, {"$lookup": {"from": "results", "let": {"survey": "$survey_id", "image": "$_id"},
                "pipeline": [{"$match": {"$expr": {"$and": [{"$eq": ["$survey_id", "$$survey"]},
                  {"$in": ["$$image", "$image_ids"]}]}}}, {"$sort": {"created_at": -1}}, {"$limit": 1},
                  {"$project": {"analysis_status": 1, "record.annotated_image_url": 1}}], "as": "latest"}},
              {"$set": {"analysis_status": {"$ifNull": [{"$first": "$latest.analysis_status"}, "pending"]},
                        "annotation": {"$first": "$latest.record.annotated_image_url"}}}, {"$unset": "latest"}]
    status = request.query_params.get("analysis_status")
    if status:
        stages.append({"$match": {"analysis_status": status}})
    start, size = page(request)
    key, direction = sort_options(request, {"image.name", "image.view", "image.captured_on", "image.uploaded_at", "survey_id", "analysis_status"}, "image.uploaded_at")
    stages.append({"$facet": {"items": [{"$sort": {key: direction, "_id": 1}}, {"$skip": start}, {"$limit": size}],
                              "count": [{"$count": "total"}]}})
    data = next(db.surveys.aggregate(stages), {"items": [], "count": []})
    return {"items": data["items"], "total": data["count"][0]["total"] if data["count"] else 0}


@router.get("/value-help/{kind}")
def value_help(kind: str, request: Request, user=Depends(user_required)):
    db = request.app.state.db
    params = request.query_params
    text = params.get("q", "")
    start, size = page(request)
    org = organization_scope(user)
    if kind == "farmer":
        staff(user)
        query = {**farmer_scope(db, user), **field_filters(request, (*LOCATIONS, "status"))}
        fields, store = ("_id", "name", "mobile", "village", "district"), db.farmers
    elif kind == "farm":
        owner = farmer_record(db, params.get("farmer_id") or user["_id"], user)
        query = {"organization_id": owner["organization_id"], "farmer_id": owner["_id"],
                 **field_filters(request, ("status", "district", "village"))}
        if user["role"] == "supervisor":
            query["supervisor_id"] = user["_id"]
        fields, store = ("_id", "name", "village"), db.farms
    elif kind in {"section", "survey", "harvest"}:
        farm, owner = farm_record(db, params.get("farm_id", ""), user)
        if kind == "section":
            rows = [item for item in farm["sections"] if not params.get("status") or item["status"] == params["status"]]
        elif kind == "harvest":
            rows = [{**row, "name": row.get("actual_date") or row.get("approved_date")} for row in history_rows(db, owner, farm["_id"])
                    if not params.get("section_id") or row.get("section_id") == params["section_id"]]
        else:
            query = {"organization_id": owner["organization_id"], "farm_id": farm["_id"]}
            if text:
                query["$or"] = [{key: pattern(text)} for key in ("_id", "section", "survey_date")]
            data = paged(db.surveys, query, request, {"_id", "survey_date"}, "survey_date",
                         {"section": 1, "survey_date": 1, "state": 1})
            data["items"] = [{**row, "name": row["survey_date"] + " · " + row["section"]} for row in data["items"]]
            return data
        rows = [row for row in rows if not text or text.casefold() in (row["_id"] + " " + (row.get("name") or "")).casefold()]
        return {"items": rows[start:start+size], "total": len(rows)}
    elif kind in LOCATIONS:
        position = LOCATIONS.index(kind)
        parents = {key: params[key] for key in LOCATIONS[:position] if params.get(key)}
        # Locations come from registered records. New values may be entered in registration forms.
        query = {**farmer_scope(db, user), **parents, kind: pattern(text) if text else {"$type": "string"}}
        farm_query = {**org, **parents, kind: query[kind]}
        if user["role"] == "supervisor":
            farm_query["supervisor_id"] = user["_id"]
        if user["role"] == "farmer":
            farm_query["farmer_id"] = user["_id"]
        grouped = db.farmers.aggregate([{"$match": query}, {"$project": {kind: 1}},
            {"$unionWith": {"coll": "farms", "pipeline": [{"$match": farm_query}, {"$project": {kind: 1}}]}},
            {"$group": {"_id": "$" + kind}}, {"$sort": {"_id": 1}},
            {"$facet": {"items": [{"$skip": start}, {"$limit": size}], "count": [{"$count": "total"}]}}])
        data = next(grouped, {"items": [], "count": []})
        return {"items": [{**row, "name": row["_id"]} for row in data["items"]],
                "total": data["count"][0]["total"] if data["count"] else 0}
    elif kind == "assigned_supervisor":
        staff(user, "manager")
        assigned = {**org, "manager_id": user["_id"]}
        ids = set(db.farms.distinct("supervisor_id", assigned) + db.areas.distinct("supervisor_id", assigned)) - {None}
        query = {**org, "role": "supervisor", "$and": [{"$or": [{"manager_id": user["_id"]}, {"_id": {"$in": list(ids)}}]}]}
        fields, store = ("_id", "name"), db.users
    elif kind in {"registered_by", "manager"}:
        staff(user)
        query = {**org, "role": "manager" if kind == "manager" else "supervisor"}
        if kind == "registered_by" and user["role"] == "supervisor":
            query["_id"] = {"$in": db.farmers.distinct("registered_by", farmer_scope(db, user))}
        if kind == "manager":
            query["active"] = True
            if user["role"] == "supervisor" and user.get("manager_id"):
                query["_id"] = user["manager_id"]
        fields, store = ("name",), db.users
    else:
        raise HTTPException(404, "Value help is unavailable.")
    option_field = params.get("options")
    if kind in {"farmer", "farm"} and option_field in {"district", "village"}:
        query[option_field] = {"$type": "string", "$ne": ""}
        if text:
            query[option_field].update(pattern(text))
        grouped = store.aggregate([
            {"$match": query},
            {"$group": {"_id": "$" + option_field}},
            {"$sort": {"_id": 1}},
            {"$facet": {"items": [{"$skip": start}, {"$limit": size}], "count": [{"$count": "total"}]}},
        ])
        data = next(grouped, {"items": [], "count": []})
        return {"items": data["items"], "total": data["count"][0]["total"] if data["count"] else 0}
    if text:
        query["$or"] = [{key: pattern(text)} for key in fields]
    projection = {key: 1 for key in (*fields, "name", "status", "land_area", "land_unit", "farmer_name")}
    return paged(store, query, request, {"name", "_id"}, "name", projection)

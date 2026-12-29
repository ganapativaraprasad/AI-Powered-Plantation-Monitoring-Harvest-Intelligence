from copy import deepcopy
from datetime import date
from itertools import islice
from re import escape
from uuid import uuid4

from bson import ObjectId
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

from .auth import role, user_required
from .database import now
from .harvests import Completion, actual_values, local_today
from .ownership import assigned_farms, capture_allowed, context, farm_record, organization, organization_scope, record_version, staff

router = APIRouter(tags=["Survey workflow"])
EDITABLE = {"draft", "recheck"}


class NewSurvey(BaseModel):
    area_id: str | None = None
    farmer_id: str | None = None
    farm_id: str = Field(min_length=1)
    section_id: str | None = None
    survey_date: date
    notes: str = Field("", max_length=3000)
    analysis_mode: Literal["tree", "fruit", "both"] | None = None


class SurveyEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0)
    survey_date: date
    notes: str = Field("", max_length=3000)
    section_id: str | None = None
    analysis_mode: Literal["tree", "fruit", "both"] | None = None


class ImageEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0)
    view: Literal["top", "close"]
    captured_on: date | None = None


class HarvestPlanEdit(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    expected_revision: int = Field(ge=0)
    approved_date: date
    reason: str = Field(min_length=1, max_length=1000)


class Decision(BaseModel):
    action: Literal["save_review", "submit", "manager_note", "recheck", "approve", "reject", "progress", "submit_evidence", "return_evidence"]
    notes: str = Field("", max_length=3000)
    candidate_ids: list[str] = Field(default_factory=list, max_length=80)
    proposed_date: date | None = None
    approved_date: date | None = None
    progress: Literal["not_started", "in_progress", "completed"] | None = None
    completion: Completion | None = None


def scope(user, db):
    org = organization_scope(user)
    if user["role"] == "farmer":
        return {**org, "farmer_id": user["_id"], "farm_id": {"$type": "string"}}
    staff(user)
    if user["role"] == "supervisor":
        return {**org, "$and": [{"$or": [{"farm_id": {"$in": assigned_farms(db, user)}},
            {"farm_id": None, "supervisor_id": user["_id"]}]}]}
    return {**org, "$and": [{"$or": [{user["role"] + "_id": user["_id"]}, {"farm_id": {"$type": "string"}}]}]}


def area_scope(user):
    staff(user)
    return {**organization_scope(user), user["role"] + "_id": user["_id"]}


def survey_notice(db, row, state, recipients, report_kind=None):
    stamp = now()
    recipient_ids = set(filter(None, recipients))
    muted = db.users.distinct("_id", {"_id": {"$in": list(recipient_ids)}, "preferences.notifications_enabled": False})
    for recipient in recipient_ids.difference(muted):
        db.notifications.insert_one({"_id": uuid4().hex, **context(row), "user_id": recipient,
                                     "survey_id": row["_id"], "status": state,
                                     "subject": row["area_name"], "message": f'{row["area_name"]} · Survey {state}',
                                     "created_at": stamp, "read": False,
                                     **({"report_kind": report_kind} if report_kind else {})})


def get_survey(db, ident, user):
    row = db.surveys.find_one({"_id": ident, **scope(user, db)})
    if not row:
        raise HTTPException(404, "Survey not found in your assigned areas.")
    return row


def revise(db, survey, change):
    current = deepcopy(survey)
    change(current)
    current["updated_at"] = now()
    current["revision"] += 1
    if not db.surveys.replace_one({"_id": survey["_id"], "revision": survey["revision"]}, current).modified_count:
        raise HTTPException(409, "This survey changed. Refresh and try again.")
    return current


def editable(row):
    if row["state"] not in EDITABLE or row.get("running_job"):
        raise HTTPException(409, "This survey is currently locked for editing.")


def require_analysis_mode(row, kind):
    if row.get("analysis_mode") not in (None, "both", kind):
        raise HTTPException(422, "This analysis type is outside the selected survey mode.")


def candidates(db, row):
    matches = []
    for result in db.results.find({"survey_id": row["_id"], "kind": "fruit", "analysis_status": "completed"}):
        record = result.get("record", {})
        picks = record.get("individual_bunches") or [record]
        for index, item in enumerate(picks):
            if item.get("error") or not item.get("assessment"):
                continue
            status = item.get("validated_harvest_status")
            if status == "already_harvested":
                continue
            matches.append({"id": result["_id"] + ":" + str(index), "result_id": result["_id"],
                            "label": item.get("filename") or "Fruit bunch",
                            "maturity": item.get("validated_maturity", "unknown"),
                            "readiness": item.get("harvest_disposition", "unknown"),
                            "image_ids": result["image_ids"], "source": result.get("source", "gemini")})
    return matches


@router.get("/areas")
def areas(request: Request, user=Depends(user_required)):
    db = request.app.state.db
    items = list(db.areas.find(area_scope(user)).sort("name", 1))
    people = {row["_id"]: row["name"] for row in db.users.find(
        {"_id": {"$in": list({item["supervisor_id"] for item in items})}}, {"name": 1})}
    for item in items:
        item["supervisor_name"] = people.get(item["supervisor_id"], "Unknown")
    return items


@router.get("/overview")
def overview(request: Request, survey_date: date, user=Depends(user_required)):
    db = request.app.state.db
    assignment = scope(user, db)
    surveys = db.surveys
    latest = list(surveys.aggregate([
        {"$match": assignment},
        {"$sort": {"survey_date": -1, "updated_at": -1, "_id": -1}},
        {"$group": {"_id": "$area_id", "survey_id": {"$first": "$_id"}, "state": {"$first": "$state"}}},
    ]))
    result_filter = {"analysis_status": "completed"}
    evidence = {}
    fruit_groups = set()
    ids = [row["survey_id"] for row in latest]
    for result in db.results.find({**result_filter, "survey_id": {"$in": ids}}, {
        "survey_id": 1, "kind": 1, "source": 1, "image_ids": 1, "record.total_tree_count": 1, "record.is_mock": 1,
        "record.harvest_disposition": 1, "record.fruit_intelligence.fruit_condition": 1,
        "record.individual_bunches.harvest_disposition": 1,
        "record.individual_bunches.fruit_intelligence.fruit_condition": 1,
    }).sort("created_at", -1):
        summary = evidence.setdefault(result["survey_id"], {})
        record = result.get("record") or {}
        if (result["kind"] == "tree" and "tree_count" not in summary and record.get("total_tree_count") is not None
                and result.get("source") not in {"mock", "seeded"} and not record.get("is_mock")):
            summary["tree_count"] = record["total_tree_count"]
        if result["kind"] == "fruit" and result.get("source") != "seeded" and record:
            group = (result["survey_id"], tuple(sorted(result.get("image_ids") or [result["_id"]])))
            if group in fruit_groups:
                continue
            fruit_groups.add(group)
            bunches = record.get("individual_bunches") or [record]
            summary.setdefault("fruit_checks", []).extend({
                "condition": (bunch.get("fruit_intelligence") or {}).get("fruit_condition"),
                "disposition": bunch.get("harvest_disposition"),
            } for bunch in bunches)
    for row in latest:
        row.update(evidence.get(row["survey_id"], {}))

    compact = {"area_name": 1, "review.proposed_date": 1, "review.candidate_ids": 1}
    pending = {**assignment, "state": "submitted"}
    queue = list(surveys.find(pending, compact).sort("updated_at", -1).limit(5))
    ready_count = 0
    capture = review = None
    if user["role"] == "supervisor":
        drafts = surveys.find({**assignment, "state": {"$in": list(EDITABLE)}, "running_job": None},
                              compact).sort("updated_at", -1)
        while batch := list(islice(drafts, 100)):
            analyzed = set(db.results.distinct("survey_id", {
                **result_filter, "kind": "fruit", "survey_id": {"$in": [row["_id"] for row in batch]},
            }))
            ready_count += len(analyzed)
            if review is None:
                review = next((row for row in batch if row["_id"] in analyzed), None)
            if capture is None:
                capture = next((row for row in batch if row["_id"] not in analyzed), None)
    return {"areas": latest, "capture": capture, "review": review, "pending": queue,
            "surveys_today": surveys.count_documents({**assignment, "survey_date": survey_date.isoformat()}),
            "ready_for_review": ready_count, "harvest_requests": surveys.count_documents(pending)}


@router.get("/surveys")
def surveys(request: Request, state: str | None = None, area: str | None = None, supervisor: str | None = None,
            farmer_id: str | None = None, farm_id: str | None = None,
            survey_from: date | None = None, survey_to: date | None = None,
            harvest_from: date | None = None, harvest_to: date | None = None,
            analysis_mode: Literal["tree", "fruit", "both"] | None = None,
            author_role: Literal["supervisor", "farmer"] | None = None,
            execution: Literal["not_started", "in_progress", "completed", "overdue"] | None = None,
            assigned_only: bool = False, open_only: bool = False, order: Literal["updated", "newest", "oldest"] = "updated",
            for_upload: bool = False, for_review: bool = False, q: str | None = Query(None, max_length=100), offset: int = Query(0, ge=0), limit: int = Query(30, ge=1, le=100), user=Depends(user_required)):
    query = scope(user, request.app.state.db)
    if for_upload:
        staff(user, "supervisor")
        if not farmer_id or not farm_id:
            raise HTTPException(422, "Select a farmer and farm to resume a survey.")
        query.update(supervisor_id=user["_id"], author_role={"$ne": "farmer"}, running_job=None,
                     state=state if state in EDITABLE else {"$in": sorted(EDITABLE)})
    if farmer_id:
        if user["role"] == "farmer" and farmer_id != user["_id"]:
            raise HTTPException(404, "Farmer not found.")
        query["farmer_id"] = farmer_id
    if farm_id:
        farm_record(request.app.state.db, farm_id, user, farmer_id)
        query["farm_id"] = farm_id
    if area:
        query["area_id"] = area
    if for_review:
        staff(user, "supervisor")
        query["supervisor_id"] = user["_id"]
        query.setdefault("$and", []).append({"$or": [
            {"author_role": {"$ne": "farmer"}}, {"state": {"$ne": "draft"}},
        ]})
        if state in (None, "reviewable"):
            query["$and"].append({"$or": [
                {"state": {"$in": ["draft", "recheck", "supervisor_review"]}},
                {"reports.tree.status": {"$in": ["saved", "recheck"]}},
                {"reports.health.status": {"$in": ["saved", "recheck"]}},
            ]})
    if state and not for_upload and not (for_review and state == "reviewable"):
        query["state"] = {"$in": ["draft", "recheck", "supervisor_review"]} if state == "reviewable" else state
    if supervisor and user["role"] == "manager":
        query["supervisor_id"] = supervisor
    if assigned_only and user["role"] == "manager":
        query["manager_id"] = user["_id"]
    if open_only:
        query.setdefault("$and", []).append({"state": {"$nin": ["approved", "rejected"]}})
    if analysis_mode:
        query["analysis_mode"] = analysis_mode
    if author_role:
        query.setdefault("$and", []).append({"author_role": author_role if author_role == "farmer" else {"$in": ["supervisor", None]}})
    for field, start, end in (("survey_date", survey_from, survey_to), ("plan.approved_date", harvest_from, harvest_to)):
        if start and end and start > end:
            raise HTTPException(422, "The start date must be on or before the end date.")
        if start or end:
            query[field] = {op: value.isoformat() for op, value in (("$gte", start), ("$lte", end)) if value}
    if execution:
        query.setdefault("$and", []).append({"state": "approved"})
        if execution == "overdue":
            query["plan.progress"] = {"$ne": "completed"}
            query.setdefault("$and", []).append({"plan.approved_date": {"$lt": local_today(request).isoformat()}})
        else:
            query["plan.progress"] = {"$in": ["not_started", None]} if execution == "not_started" else execution
    if q and q.strip():
        match = {"$regex": escape(q.strip()), "$options": "i"}
        query["$or"] = [{field: match} for field in ("_id", "area_name", "section", "supervisor_name", "state", "farmer_name", "farm_name")]
    store = request.app.state.db.surveys
    order_key, direction = {"updated": ("updated_at", -1), "newest": ("survey_date", -1), "oldest": ("survey_date", 1)}[order]
    return {"items": list(store.find(query, {"reports": 0}).sort([(order_key, direction), ("_id", 1)]).skip(offset).limit(limit)),
            "total": store.count_documents(query)}


def active_destination(db, farm_id, farmer_id, user):
    farm, farmer = farm_record(db, farm_id, user, farmer_id)
    if farm["status"] != "active" or farmer["status"] != "active":
        raise HTTPException(409, "Choose an active farmer and farm.")
    return farm, farmer


@router.post("/surveys", status_code=201)
def create(data: NewSurvey, request: Request, user=Depends(user_required)):
    staff(user, "supervisor", "farmer")
    with request.app.state.assignment_lock:
        return create_survey(data, request.app.state.db, user)


def create_survey(data, db, user):
    if user["role"] == "supervisor" and not data.farmer_id:
        raise HTTPException(422, "Select a farmer before selecting a farm.")
    if data.area_id:
        raise HTTPException(422, "Select a registered farm for this survey.")
    farm, farmer = active_destination(db, data.farm_id, data.farmer_id, user)
    if user["role"] == "supervisor" and farm["supervisor_id"] != user["_id"]:
        raise HTTPException(403, "This farm is assigned to another supervisor.")
    section = next((item for item in farm["sections"] if item["_id"] == data.section_id and item["status"] == "active"), None)
    if data.section_id and not section:
        raise HTTPException(422, "Choose a section from this farm.")
    supervisor_id = user["_id"] if user["role"] == "supervisor" else farm["supervisor_id"]
    supervisor = db.users.find_one({"_id": supervisor_id, "role": "supervisor", **organization_scope(user)}, {"name": 1})
    survey = {"_id": uuid4().hex, "organization_id": organization(user),
              "farmer_id": farmer["_id"], "farmer_name": farmer["name"], "farm_id": farm["_id"], "farm_name": farm["name"],
              "section_id": data.section_id, "area_id": farm["_id"], "area_name": farm["name"], "section": section["name"] if section else "",
              "supervisor_id": supervisor_id, "supervisor_name": (supervisor or {}).get("name", ""),
              "manager_id": farm["manager_id"], "created_by": user["_id"], "created_by_name": user["name"], "author_role": user["role"],
              "survey_date": data.survey_date.isoformat(), "notes": data.notes.strip(), "state": "draft",
              "source": "actual", "images": [], "review": {}, "history": [], "revision": 0,
              "created_at": now(), "updated_at": now()}
    if data.analysis_mode:
        survey["analysis_mode"] = data.analysis_mode
    db.surveys.insert_one(survey)
    return survey


@router.get("/surveys/{ident}")
def detail(ident: str, request: Request, user=Depends(user_required)):
    db = request.app.state.db
    row = get_survey(db, ident, user)
    if user["role"] == "manager" and "reports" in row:
        row["reports"] = {
            kind: report for kind, report in row["reports"].items()
            if row["manager_id"] == user["_id"] and report.get("submitted_at")
        }
    return {"survey": row, "candidates": candidates(db, row),
            "results": list(db.results.find({"survey_id": ident}).sort("created_at", -1)),
            "job": db.jobs.find_one({"survey_id": ident}, sort=[("created_at", -1)])}


@router.patch("/surveys/{ident}")
def update_survey(ident: str, data: SurveyEdit, request: Request, user=Depends(user_required)):
    db = request.app.state.db
    with request.app.state.assignment_lock:
        survey = get_survey(db, ident, user)
        capture_allowed(survey, user)
        editable(survey)
        record_version(survey, "revision", data.expected_revision)
        updates = data.model_dump(mode="json", exclude_unset=True, exclude={"expected_revision"})
        if "notes" in updates:
            updates["notes"] = updates["notes"].strip()
        changes = {key: value for key, value in updates.items() if survey.get(key) != value}
        if {"section_id", "analysis_mode"} & changes.keys() and survey["images"]:
            raise HTTPException(409, "The section and analysis module can change only before uploading images.")
        if "section_id" in changes:
            farm, _ = active_destination(db, survey["farm_id"], survey["farmer_id"], user)
            section = next((row for row in farm["sections"]
                            if row["_id"] == data.section_id and row["status"] == "active"), None)
            if data.section_id and not section:
                raise HTTPException(422, "Choose an active section from this farm.")
            changes["section"] = section["name"] if section else ""
        if not changes:
            return survey

        def apply(row):
            row.update(changes)
            row["history"].append({"action": "edit_survey", "user": user["name"], "at": now()})

        return revise(db, survey, apply)


@router.post("/surveys/{ident}/images", status_code=201)
def upload(ident: str, request: Request, image: UploadFile = File(...),
           view: Literal["top", "close"] = Form(...), captured_on: date | None = Form(None),
           user=Depends(user_required)):
    db = request.app.state.db
    survey = get_survey(db, ident, user)
    capture_allowed(survey, user)
    editable(survey)
    require_analysis_mode(survey, "tree" if view == "top" else "fruit")
    if not survey.get("farmer_id") or not survey.get("farm_id"):
        raise HTTPException(409, "Select a farmer and farm in a new survey to upload images.")
    active_destination(db, survey["farm_id"], survey["farmer_id"], user)
    if len(survey["images"]) >= 40:
        raise HTTPException(422, "The survey already has 40 images.")
    content = image.file.read(request.app.state.settings.max_upload + 1)
    if len(content) > request.app.state.settings.max_upload:
        raise HTTPException(413, "Images must be 20 MB or smaller.")
    name = (image.filename or "").replace("\\", "/").split("/")[-1][:160]
    try:
        validated = request.app.state.engine.validate(content, name)
    except (ValueError, OSError):
        raise HTTPException(422, "Upload a valid JPEG, PNG or WebP image.") from None
    if any(item["digest"] == validated.digest and item["view"] == view for item in survey["images"]):
        raise HTTPException(409, "This image has already been uploaded to this category.")
    mime = {".png": "image/png", ".webp": "image/webp"}.get("." + name.rsplit(".", 1)[-1].lower(), "image/jpeg")
    item_id = uuid4().hex
    metadata = {**context(survey), "survey_id": ident, "image_id": item_id}
    media = request.app.state.bucket.upload_from_stream(name, content, metadata=metadata)
    item = {"_id": item_id, **metadata, "uploaded_at": now(), "uploaded_by": user["_id"], "uploader_name": user["name"], "grid_id": str(media), "name": name, "view": view, "digest": validated.digest,
            "bytes": len(content), "mime": mime, "captured_on": captured_on.isoformat() if captured_on else None}
    try:
        revise(db, survey, lambda row: row["images"].append(item))
    except HTTPException:
        request.app.state.bucket.delete(media)
        raise
    return item


def stored_image(row, image_id):
    item = next((item for item in row["images"] if item["_id"] == image_id), None)
    if not item:
        raise HTTPException(404, "Image not found.")
    return item


@router.get("/surveys/{ident}/images/{image_id}")
def download(ident: str, image_id: str, request: Request, user=Depends(user_required)):
    row = get_survey(request.app.state.db, ident, user)
    item = stored_image(row, image_id)
    with request.app.state.bucket.open_download_stream(ObjectId(item["grid_id"])) as file:
        return Response(file.read(), media_type=item["mime"], headers={"Cache-Control": "private, no-store",
                                                                       "X-Content-Type-Options": "nosniff"})


@router.patch("/surveys/{ident}/images/{image_id}")
def update_image(ident: str, image_id: str, data: ImageEdit, request: Request, user=Depends(user_required)):
    db = request.app.state.db
    survey = get_survey(db, ident, user)
    capture_allowed(survey, user)
    editable(survey)
    record_version(survey, "revision", data.expected_revision)
    item = stored_image(survey, image_id)
    if db.results.find_one({"survey_id": ident, "image_ids": image_id}, {"_id": 1}):
        raise HTTPException(409, "An analyzed image is retained as survey evidence.")
    require_analysis_mode(survey, "tree" if data.view == "top" else "fruit")
    if any(photo["_id"] != image_id and photo["digest"] == item["digest"] and photo["view"] == data.view
           for photo in survey["images"]):
        raise HTTPException(409, "This image has already been uploaded to this category.")
    captured_on = data.captured_on.isoformat() if data.captured_on else None
    if (data.view, captured_on) == (item["view"], item.get("captured_on")):
        return item

    def apply(row):
        stored_image(row, image_id).update(view=data.view, captured_on=captured_on)
        row["history"].append({"action": "edit_image", "user": user["name"], "at": now(), "notes": item["name"]})

    return stored_image(revise(db, survey, apply), image_id)


@router.patch("/surveys/{ident}/harvest-plan")
def reschedule_harvest(ident: str, data: HarvestPlanEdit, request: Request, user=Depends(user_required)):
    role(user, "manager")
    db = request.app.state.db
    survey = get_survey(db, ident, user)
    if survey["manager_id"] != user["_id"]:
        raise HTTPException(403, "Only the responsible manager can edit this harvest plan.")
    plan = survey.get("plan") or {}
    if survey["state"] != "approved" or not plan or plan.get("actual_date") or plan.get("progress") == "completed":
        raise HTTPException(409, "Only a pending approved harvest can be rescheduled.")
    record_version(survey, "revision", data.expected_revision)
    if data.approved_date < local_today(request):
        raise HTTPException(422, "Choose today or a future harvest date.")
    approved = data.approved_date.isoformat()
    previous = plan["approved_date"]
    if approved == previous:
        return {"plan": plan, "revision": survey["revision"]}
    stamp = now()

    def apply(row):
        row["plan"].update(approved_date=approved, rescheduled_by=user["_id"], rescheduled_at=stamp)
        row["history"].append({"action": "reschedule_harvest", "user": user["name"], "at": stamp,
                               "notes": data.reason, "previous_date": previous, "new_date": approved})

    updated = revise(db, survey, apply)
    survey_notice(db, updated, "rescheduled", [survey["supervisor_id"], survey.get("farmer_id")])
    return {"plan": updated["plan"], "revision": updated["revision"]}


@router.delete("/surveys/{ident}/images/{image_id}", status_code=204)
def remove(ident: str, image_id: str, request: Request, user=Depends(user_required)):
    db = request.app.state.db
    survey = get_survey(db, ident, user)
    capture_allowed(survey, user)
    editable(survey)
    item = stored_image(survey, image_id)
    if db.results.find_one({"survey_id": ident, "image_ids": image_id}):
        raise HTTPException(409, "An analyzed image is retained as survey evidence.")
    revise(db, survey, lambda row: row["images"].remove(item))
    request.app.state.bucket.delete(ObjectId(item["grid_id"]))


@router.post("/surveys/{ident}/decision")
def decision(ident: str, data: Decision, request: Request, user=Depends(user_required)):
    db = request.app.state.db
    row = get_survey(db, ident, user)
    notes = data.notes.strip()
    action = data.action
    harvest = row.get("reports", {}).get("harvest")
    saved_harvest = None
    if action == "submit_evidence":
        role(user, "farmer")
        capture_allowed(row, user)
        editable(row)
        if not notes or not row["images"]:
            raise HTTPException(422, "Add field observations and upload at least one image.")
    elif action == "return_evidence":
        role(user, "supervisor")
        if row.get("farm_id") and row["supervisor_id"] != user["_id"]:
            raise HTTPException(403, "Only the assigned supervisor can request new evidence.")
        if row["state"] != "supervisor_review" or not notes:
            raise HTTPException(422, "Add a reason to request new evidence.")
    elif action in {"save_review", "submit"}:
        role(user, "supervisor")
        require_analysis_mode(row, "fruit")
        if row.get("running_job"):
            raise HTTPException(409, "Wait for analysis to finish before saving or sending a report.")
        if row.get("farm_id") and row["supervisor_id"] != user["_id"]:
            raise HTTPException(403, "Only the assigned supervisor can send this harvest report.")
        if row["state"] != "supervisor_review":
            capture_allowed(row, user)
            editable(row)
            if row.get("author_role") == "farmer":
                raise HTTPException(409, "Wait for the farmer to submit evidence.")

        allowed = {item["id"]: item for item in candidates(db, row)}
        if not set(data.candidate_ids) <= allowed.keys():
            raise HTTPException(422, "Choose candidates supported by this survey's fruit evidence.")
        if action == "submit" and (not data.candidate_ids or not data.proposed_date or not notes):
            raise HTTPException(422, "Verify a candidate, add observations and propose a harvest date.")
        if row.get("farm_id") and data.candidate_ids:
            proposed = data.proposed_date.isoformat() if data.proposed_date else None
            chosen = list(dict.fromkeys(data.candidate_ids))
            if action == "submit":
                matches = (harvest and harvest["status"] == "saved" and harvest["candidate_ids"] == chosen
                           and harvest["proposed_date"] == proposed and harvest["notes"] == notes)
                if row.get("analysis_mode") and not matches:
                    raise HTTPException(409, "Save the harvest report before sending it for approval.")
                if matches:
                    saved_harvest = harvest
            if saved_harvest is None:
                saved_harvest = {"status": "saved", "saved_at": now(), "saved_by": user["name"], "notes": notes,
                                 "candidate_ids": chosen, "proposed_date": proposed,
                                 "candidates": [allowed[key] for key in chosen]}
    else:
        role(user, "manager")
        if row["manager_id"] != user["_id"]:
            raise HTTPException(403, "Only the responsible manager can decide this survey.")
        expected = "approved" if action == "progress" else "submitted"
        if row["state"] != expected:
            raise HTTPException(409, "This action is unavailable in the current survey state.")
        if action in {"recheck", "reject", "manager_note"} and not notes:
            raise HTTPException(422, "Add a reason or review note.")
        if action == "approve" and (not data.approved_date or not row.get("review", {}).get("candidate_ids")):
            raise HTTPException(422, "A verified request and a manager-approved date are required.")
        if action == "progress" and not data.progress:
            raise HTTPException(422, "Choose an execution status.")

    completion = None
    if action == "progress" and row.get("farm_id"):
        if row["plan"].get("actual_date"):
            raise HTTPException(409, "This harvest already has recorded completion.")
        if data.progress == "completed":
            if not data.completion:
                raise HTTPException(422, "Enter the actual harvest date, quantity and unit.")
            completion = actual_values(data.completion, local_today(request))
    stamp = now()
    def apply(survey):
        if action == "submit_evidence":
            survey["field_observations"] = notes
        if action == "return_evidence":
            survey["supervisor_notes"] = notes
        if action in {"save_review", "submit"}:
            survey["supervisor_id"] = user["_id"]
            survey["supervisor_name"] = user["name"]
            survey["review"] = {"notes": notes, "candidate_ids": list(dict.fromkeys(data.candidate_ids)),
                                "proposed_date": data.proposed_date.isoformat() if data.proposed_date else None,
                                "verified_by": user["_id"], "verified_at": stamp}
            if saved_harvest:
                report = saved_harvest
                if action == "submit":
                    report = {**report, "status": "submitted", "submitted_at": stamp, "submitted_by": user["name"]}
                survey.setdefault("reports", {})["harvest"] = report
        if action in {"manager_note", "approve", "reject", "recheck"}:
            survey["manager_notes"] = notes
        states = {"submit_evidence": "supervisor_review", "return_evidence": "recheck", "submit": "submitted", "approve": "approved", "reject": "rejected", "recheck": "recheck"}
        if action in states:
            survey["state"] = states[action]
        if harvest and action in {"approve", "reject", "recheck"}:
            survey["reports"]["harvest"] = {
                **harvest, "status": states[action], "manager_notes": notes,
                "decided_at": stamp, "decided_by": user["name"],
            }
        if action == "approve":
            survey["plan"] = {"approved_date": data.approved_date.isoformat(), "approved_by": user["_id"],
                              "approved_at": stamp, "progress": "not_started"}
        if action == "progress":
            survey["plan"]["progress"] = data.progress
            if completion:
                survey["plan"].update(**completion, completed_by=user["_id"], completed_at=stamp)
        survey["history"].append({"action": action, "notes": notes, "user": user["name"], "at": stamp})
    updated = revise(db, row, apply)
    if action == "submit":
        survey_notice(db, row, "submitted", [row["manager_id"], row.get("farmer_id")],
                      report_kind="harvest" if saved_harvest else None)
    elif action == "submit_evidence":
        survey_notice(db, row, "supervisor_review", [row["supervisor_id"]])
    elif action in {"approve", "reject", "recheck", "return_evidence"} or completion:
        survey_notice(db, row, "completed" if completion else updated["state"], [row["supervisor_id"], row.get("farmer_id")],
                      report_kind="harvest" if harvest else None)
    if user["role"] == "manager" and "reports" in updated:
        updated["reports"] = {kind: report for kind, report in updated["reports"].items() if report.get("submitted_at")}
    return updated


@router.get("/notifications")
def notifications(request: Request, user=Depends(user_required)):
    db = request.app.state.db
    return list(db.notifications.find(notice_scope(db, user)).sort("created_at", -1).limit(50))


def notice_scope(db, user):
    query = {"user_id": user["_id"]}
    if user["role"] == "supervisor":
        query["$or"] = [{"survey_id": {"$in": db.surveys.distinct("_id", scope(user, db))}},
                         {"survey_id": None, "farm_id": None}]
    return query


@router.get("/notifications/page")
def notification_page(request: Request, offset: int = Query(0, ge=0),
                      limit: int = Query(10, ge=1, le=100), user=Depends(user_required)):
    store = request.app.state.db.notifications
    query = notice_scope(request.app.state.db, user)
    return {"items": list(store.find(query).sort([("created_at", -1), ("_id", 1)]).skip(offset).limit(limit)),
            "total": store.count_documents(query)}


@router.patch("/notifications/{ident}", status_code=204)
def read_notice(ident: str, request: Request, user=Depends(user_required)):
    if not request.app.state.db.notifications.update_one(
            {"_id": ident, **notice_scope(request.app.state.db, user)}, {"$set": {"read": True}}).matched_count:
        raise HTTPException(404, "Notification not found.")

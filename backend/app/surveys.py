from copy import deepcopy
from datetime import date
from uuid import uuid4

from bson import ObjectId
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from typing import Literal

from .auth import role, user_required
from .database import now

router = APIRouter(tags=["Survey workflow"])
EDITABLE = {"draft", "recheck"}


class NewSurvey(BaseModel):
    area_id: str
    section: str
    survey_date: date
    notes: str = Field("", max_length=3000)


class Decision(BaseModel):
    action: Literal["save_review", "submit", "manager_note", "recheck", "approve", "reject", "progress"]
    notes: str = Field("", max_length=3000)
    candidate_ids: list[str] = Field(default_factory=list, max_length=80)
    proposed_date: date | None = None
    approved_date: date | None = None
    progress: Literal["not_started", "in_progress", "completed"] | None = None


def scope(user):
    return {user["role"] + "_id": user["_id"]}


def get_survey(db, ident, user):
    row = db.surveys.find_one({"_id": ident, **scope(user)})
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
    items = list(db.areas.find(scope(user)).sort("name", 1))
    people = {row["_id"]: row["name"] for row in db.users.find(
        {"_id": {"$in": list({item["supervisor_id"] for item in items})}}, {"name": 1})}
    for item in items:
        item["supervisor_name"] = people.get(item["supervisor_id"], "Unknown")
    return items


@router.get("/surveys")
def surveys(request: Request, state: str | None = None, area: str | None = None, supervisor: str | None = None,
            offset: int = Query(0, ge=0), limit: int = Query(30, ge=1, le=100), user=Depends(user_required)):
    query = scope(user)
    if area:
        query["area_id"] = area
    if state:
        query["state"] = state
    if supervisor and user["role"] == "manager":
        query["supervisor_id"] = supervisor
    store = request.app.state.db.surveys
    return {"items": list(store.find(query).sort("updated_at", -1).skip(offset).limit(limit)),
            "total": store.count_documents(query)}


@router.post("/surveys", status_code=201)
def create(data: NewSurvey, request: Request, user=Depends(user_required)):
    role(user, "supervisor")
    row = request.app.state.db.areas.find_one({"_id": data.area_id, **scope(user)})
    if not row or data.section not in row["sections"]:
        raise HTTPException(400, "Choose an assigned area and section.")
    survey = {"_id": uuid4().hex, "area_id": row["_id"], "area_name": row["name"], "section": data.section,
              "supervisor_id": user["_id"], "supervisor_name": user["name"], "manager_id": row["manager_id"],
              "survey_date": data.survey_date.isoformat(), "notes": data.notes.strip(), "state": "draft",
              "source": "actual", "images": [], "review": {}, "history": [], "revision": 0,
              "created_at": now(), "updated_at": now()}
    request.app.state.db.surveys.insert_one(survey)
    return survey


@router.get("/surveys/{ident}")
def detail(ident: str, request: Request, user=Depends(user_required)):
    db = request.app.state.db
    row = get_survey(db, ident, user)
    return {"survey": row, "candidates": candidates(db, row),
            "results": list(db.results.find({"survey_id": ident}).sort("created_at", -1)),
            "job": db.jobs.find_one({"survey_id": ident}, sort=[("created_at", -1)])}


@router.post("/surveys/{ident}/images", status_code=201)
def upload(ident: str, request: Request, image: UploadFile = File(...),
           view: Literal["top", "close"] = Form(...), captured_on: date | None = Form(None),
           user=Depends(user_required)):
    role(user, "supervisor")
    db = request.app.state.db
    survey = get_survey(db, ident, user)
    editable(survey)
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
    media = request.app.state.bucket.upload_from_stream(name, content, metadata={"survey_id": ident})
    item = {"_id": uuid4().hex, "grid_id": str(media), "name": name, "view": view, "digest": validated.digest,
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


@router.delete("/surveys/{ident}/images/{image_id}", status_code=204)
def remove(ident: str, image_id: str, request: Request, user=Depends(user_required)):
    role(user, "supervisor")
    db = request.app.state.db
    survey = get_survey(db, ident, user)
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
    if action in {"save_review", "submit"}:
        role(user, "supervisor")
        editable(row)
        allowed = {item["id"] for item in candidates(db, row)}
        if not set(data.candidate_ids) <= allowed:
            raise HTTPException(422, "Choose candidates supported by this survey's fruit evidence.")
        if action == "submit" and (not data.candidate_ids or not data.proposed_date or not notes):
            raise HTTPException(422, "Verify a candidate, add observations and propose a harvest date.")
    else:
        role(user, "manager")
        expected = "approved" if action == "progress" else "submitted"
        if row["state"] != expected:
            raise HTTPException(409, "This action is unavailable in the current survey state.")
        if action in {"recheck", "reject", "manager_note"} and not notes:
            raise HTTPException(422, "Add a reason or review note.")
        if action == "approve" and (not data.approved_date or not row.get("review", {}).get("candidate_ids")):
            raise HTTPException(422, "A verified request and a manager-approved date are required.")
        if action == "progress" and not data.progress:
            raise HTTPException(422, "Choose an execution status.")

    stamp = now()
    def apply(survey):
        if action in {"save_review", "submit"}:
            survey["review"] = {"notes": notes, "candidate_ids": list(dict.fromkeys(data.candidate_ids)),
                                "proposed_date": data.proposed_date.isoformat() if data.proposed_date else None,
                                "verified_by": user["_id"], "verified_at": stamp}
        if action in {"manager_note", "approve", "reject", "recheck"}:
            survey["manager_notes"] = notes
        states = {"submit": "submitted", "approve": "approved", "reject": "rejected", "recheck": "recheck"}
        if action in states:
            survey["state"] = states[action]
        if action == "approve":
            survey["plan"] = {"approved_date": data.approved_date.isoformat(), "approved_by": user["_id"],
                              "approved_at": stamp, "progress": "not_started"}
        if action == "progress":
            survey["plan"]["progress"] = data.progress
        survey["history"].append({"action": action, "notes": notes, "user": user["name"], "at": stamp})
    updated = revise(db, row, apply)
    if action in {"submit", "approve", "reject", "recheck"}:
        recipient = row["manager_id"] if action == "submit" else row["supervisor_id"]
        db.notifications.insert_one({"_id": uuid4().hex, "user_id": recipient, "survey_id": ident,
                                     "message": f'{row["area_name"]} · Survey {updated["state"]}',
                                     "created_at": stamp, "read": False})
    return updated


@router.get("/notifications")
def notifications(request: Request, user=Depends(user_required)):
    return list(request.app.state.db.notifications.find({"user_id": user["_id"]}).sort("created_at", -1).limit(50))


@router.patch("/notifications/{ident}", status_code=204)
def read_notice(ident: str, request: Request, user=Depends(user_required)):
    if not request.app.state.db.notifications.update_one(
            {"_id": ident, "user_id": user["_id"]}, {"$set": {"read": True}}).matched_count:
        raise HTTPException(404, "Notification not found.")

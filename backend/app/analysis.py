"""Durable job records and a bounded, in-process analysis worker."""
from datetime import date
from typing import Literal
from uuid import uuid4

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from .auth import role, user_required
from .database import now
from .engine import LABELS, StoredEvaluation, evaluate, evaluate_harvest_time
from .surveys import editable, get_survey, revise, stored_image

router = APIRouter(tags=["Analysis"])


class Run(BaseModel):
    survey_id: str
    image_ids: list[str] = Field(min_length=1, max_length=20)
    mode: Literal["single", "batch", "multiview"] = "batch"
    model: str | None = None
    verification_model: str | None = None
    profile: Literal["Standard", "Accuracy-focused", "Deep Analysis"] = "Accuracy-focused"
    customization: Literal["Standard Gemini", "Research-Enhanced Gemini", "Few-Shot Gemini"] = "Research-Enhanced Gemini"
    thinking: Literal["default", "minimal", "low", "medium", "high", "xhigh"] = "high"
    media: Literal["default", "low", "medium", "high"] = "high"
    crop_mode: Literal["Off", "Selected region", "Overlapping regions"] = "Off"
    roi: tuple[int, int, int, int] | None = None
    verify: bool = True
    isolate_roi: bool = False
    harvest_context: dict | None = None


def run_job(app, job, specs, data):
    db = app.state.db
    db.jobs.update_one({"_id": job["_id"]}, {"$set": {"status": "running"}})
    failed = 0
    try:
        for group in specs:
            image_ids = [item["_id"] for item in group]
            result = {"_id": uuid4().hex, "survey_id": job["survey_id"], "job_id": job["_id"],
                      "kind": job["kind"], "image_ids": image_ids, "created_at": now()}
            try:
                content = []
                for item in group:
                    with app.state.bucket.open_download_stream(ObjectId(item["grid_id"])) as file:
                        content.append(file.read())
                if job["kind"] == "tree":
                    result["record"] = app.state.tree.analyze(job["survey_id"], group[0], content[0]).model_dump()
                    if result["record"]["survey_id"] != job["survey_id"] or result["record"]["image_id"] != group[0]["_id"]:
                        result.pop("record")
                        raise ValueError("Tree provider returned a mismatched survey or image ID.")
                    result["source"] = "mock" if result["record"]["is_mock"] else "provider"
                else:
                    images = [app.state.engine.validate(body, item["name"]) for item, body in zip(group, content)]
                    captured = group[0].get("captured_on")
                    result["record"] = app.state.engine.analyze(images, data, date.fromisoformat(captured) if captured else None)
                    result["source"] = "gemini"
                error = result["record"].get("error")
            except Exception:
                error = "This image could not be processed. Check the inputs and retry."
            result.update(analysis_status="failed" if error else "completed", error=error)
            failed += int(bool(error))
            db.results.insert_one(result)
            db.jobs.update_one({"_id": job["_id"]}, {"$inc": {"done": 1, "failed": int(bool(error))}})
        status = "partial" if 0 < failed < len(specs) else "failed" if failed else "completed"
    except Exception:
        status = "interrupted"
    finally:
        db.jobs.update_one({"_id": job["_id"]}, {"$set": {"status": status, "active": False, "finished_at": now()}})
        db.surveys.update_one({"_id": job["survey_id"], "running_job": job["_id"]},
                              {"$unset": {"running_job": ""}, "$inc": {"revision": 1}, "$set": {"updated_at": now()}})


def submit(request, data, user, kind):
    role(user, "supervisor")
    app = request.app
    db = app.state.db
    survey = get_survey(db, data.survey_id, user)
    editable(survey)
    images = [stored_image(survey, key) for key in dict.fromkeys(data.image_ids)]
    if not images or any(item["view"] != ("top" if kind == "tree" else "close") for item in images):
        raise HTTPException(422, "Choose images from the matching category.")
    if kind == "tree" and not app.state.tree:
        raise HTTPException(503, "Tree counting is disabled.")
    if data.mode == "single" and len(images) != 1 or data.mode == "multiview" and len(images) < 2:
        raise HTTPException(422, "Choose the correct number of images for this analysis mode.")
    if data.mode == "multiview" and len({item.get("captured_on") for item in images}) > 1:
        raise HTTPException(422, "Same-bunch views must share a capture date.")
    if data.isolate_roi and (data.crop_mode != "Selected region" or data.mode == "multiview"):
        raise HTTPException(422, "A manual bunch region requires selected-region cropping and independent analysis.")
    if data.crop_mode == "Selected region" and (not data.roi or not
            (0 <= data.roi[0] < data.roi[2] <= 100 and 0 <= data.roi[1] < data.roi[3] <= 100)):
        raise HTTPException(422, "Enter an increasing crop rectangle between 0 and 100.")
    if kind == "fruit":
        model_ids = {item["id"] for item in app.state.engine.models()["models"]}
        if data.model and data.model not in model_ids or data.verification_model and data.verification_model not in model_ids:
            raise HTTPException(422, "Choose a configured Gemini model.")
    specs = [images] if data.mode == "multiview" and kind == "fruit" else [[item] for item in images]
    job = {"_id": uuid4().hex, "survey_id": data.survey_id, "kind": kind, "status": "queued",
           "active": True, "total": len(specs), "done": 0, "failed": 0, "created_at": now()}
    revise(db, survey, lambda row: row.update(running_job=job["_id"]))
    try:
        db.jobs.insert_one(job)
        app.state.executor.submit(run_job, app, job, specs, data)
    except (DuplicateKeyError, RuntimeError):
        db.jobs.update_one({"_id": job["_id"]}, {"$set": {"active": False, "status": "interrupted"}})
        db.surveys.update_one({"_id": survey["_id"], "running_job": job["_id"]},
                              {"$unset": {"running_job": ""}, "$inc": {"revision": 1}})
        raise HTTPException(409, "This survey already has an analysis or the worker is unavailable.") from None
    return job


@router.get("/fruit/models")
def models(request: Request, check: bool = False, user=Depends(user_required)):
    try:
        return request.app.state.engine.models(check)
    except Exception:
        raise HTTPException(502, "Gemini model access could not be checked.") from None


@router.post("/fruit/analyze", status_code=202)
def single(data: Run, request: Request, user=Depends(user_required)):
    return submit(request, data.model_copy(update={"mode": "single"}), user, "fruit")


@router.post("/fruit/analyze-batch", status_code=202)
def batch(data: Run, request: Request, user=Depends(user_required)):
    return submit(request, data.model_copy(update={"mode": "batch"}), user, "fruit")


@router.post("/fruit/analyze-multiview", status_code=202)
def multiview(data: Run, request: Request, user=Depends(user_required)):
    return submit(request, data.model_copy(update={"mode": "multiview"}), user, "fruit")


@router.post("/tree-count/analyze", status_code=202)
def tree(data: Run, request: Request, user=Depends(user_required)):
    return submit(request, data.model_copy(update={"mode": "batch"}), user, "tree")


@router.get("/tree-count/status")
def tree_status(request: Request, user=Depends(user_required)):
    provider = request.app.state.tree
    return {"provider": provider.name if provider else "disabled", "is_mock": bool(provider and provider.name == "mock")}


@router.get("/jobs/{ident}")
def job_status(ident: str, request: Request, user=Depends(user_required)):
    db = request.app.state.db
    job = db.jobs.find_one({"_id": ident})
    if not job:
        raise HTTPException(404, "Job not found.")
    get_survey(db, job["survey_id"], user)
    return job


def result_for(request, ident, kind, user):
    db = request.app.state.db
    row = db.results.find_one({"_id": ident, "kind": kind})
    if not row:
        raise HTTPException(404, "Result not found.")
    get_survey(db, row["survey_id"], user)
    return row


@router.get("/fruit/results/{ident}")
def fruit_result(ident: str, request: Request, user=Depends(user_required)):
    return result_for(request, ident, "fruit", user)


@router.get("/tree-count/results/{ident}")
def tree_result(ident: str, request: Request, user=Depends(user_required)):
    return result_for(request, ident, "tree", user)


def list_results(request, survey, user, kind, offset, limit):
    db = request.app.state.db
    get_survey(db, survey, user)
    query = {"survey_id": survey, "kind": kind}
    return {"items": list(db.results.find(query).sort("created_at", -1).skip(offset).limit(limit)),
            "total": db.results.count_documents(query)}


@router.get("/fruit/results")
def fruit_results(request: Request, survey_id: str, offset: int = 0, limit: int = 30, user=Depends(user_required)):
    return list_results(request, survey_id, user, "fruit", max(0, offset), max(1, min(limit, 100)))


@router.get("/tree-count/results")
def tree_results(request: Request, survey_id: str, offset: int = 0, limit: int = 30, user=Depends(user_required)):
    return list_results(request, survey_id, user, "tree", max(0, offset), max(1, min(limit, 100)))


class Label(BaseModel):
    field: str
    label: str
    source: str = Field(min_length=3, max_length=500)
    independently_verified: Literal[True]


@router.put("/fruit/evaluation/{ident}")
def verify(ident: str, data: Label, request: Request, user=Depends(user_required)):
    role(user, "manager")
    row = result_for(request, ident, "fruit", user)
    if row["source"] != "gemini":
        raise HTTPException(422, "Only actual Gemini attempts are eligible for evaluation.")
    if data.field != "verified_readiness_date" and data.label not in LABELS.get(data.field, ()):
        raise HTTPException(422, "Choose a valid independent ground-truth label.")
    if data.field == "verified_readiness_date":
        try:
            if date.fromisoformat(data.label) > date.today():
                raise ValueError()
        except ValueError:
            raise HTTPException(422, "Provide an observed readiness date in YYYY-MM-DD format.") from None
    request.app.state.db.labels.replace_one({"_id": ident + ":" + data.field},
        {"_id": ident + ":" + data.field, "result_id": ident, "survey_id": row["survey_id"],
         "field": data.field, "value": data.label, "source": data.source, "verified_by": user["_id"], "at": now()},
        upsert=True)
    return {"saved": True}


@router.get("/fruit/evaluation/metrics")
def metrics(request: Request, field: str = "research_classification", user=Depends(user_required)):
    from .surveys import scope
    if field not in LABELS:
        raise HTTPException(422, "Unknown evaluation task.")
    db = request.app.state.db
    surveys = [x["_id"] for x in db.surveys.find(scope(user), {"_id": 1})]
    labels = {}
    dates = {}
    for row in db.labels.find({"survey_id": {"$in": surveys}}):
        if row["field"] == "verified_readiness_date":
            dates[row["result_id"]] = date.fromisoformat(row["value"])
        else:
            labels.setdefault(row["result_id"], {})[row["field"]] = row["value"]
    grouped = {}
    for row in db.results.find({"_id": {"$in": list(set(labels) | set(dates))}, "kind": "fruit", "record.options": {"$exists": True}}):
        item = StoredEvaluation(row)
        key = (item.options.model, item.record.get("prompt_version"), item.options.profile)
        grouped.setdefault(key, []).append(item)
    return {"tasks": LABELS, "groups": [{"model": model, "prompt": prompt, "profile": profile,
              "metrics": evaluate(items, labels, field),
              "timing": evaluate_harvest_time([item for item in items if item.fruit_intelligence.harvest_time], dates)}
              for (model, prompt, profile), items in grouped.items()]}

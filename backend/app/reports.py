"""Saved farm analysis reports and their manager review queue."""
from datetime import date
from re import escape
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .auth import user_required
from .database import now
from .ownership import capture_allowed, staff
from .surveys import get_survey, require_analysis_mode, revise, scope, survey_notice

router = APIRouter(tags=["Analysis reports"])
ReportKind = Literal["tree", "health", "harvest"]
AnalysisReportKind = Literal["tree", "health"]


class ReportAction(BaseModel):
    action: Literal["save", "submit", "approve", "reject", "recheck"]
    notes: str = Field("", max_length=3000)


class ReportDetails(BaseModel):
    observed_on: date
    notes: str = Field("", max_length=3000)


class ReportSubmission(BaseModel):
    kinds: list[AnalysisReportKind] = Field(min_length=1, max_length=2)
    details: dict[AnalysisReportKind, ReportDetails] = Field(default_factory=dict)


def require_supervisor(survey, user):
    staff(user, "supervisor")
    if survey["supervisor_id"] != user["_id"] or (
        survey.get("author_role") == "farmer" and survey["state"] == "draft"
    ):
        raise HTTPException(403, "Only the assigned supervisor can send this farm report.")


def check_report(survey, kind):
    if not survey.get("farm_id"):
        raise HTTPException(422, "Analysis reports require a registered farm.")
    require_analysis_mode(survey, "tree" if kind == "tree" else "fruit")


def submit_reports(db, survey, kinds, user, details=None):
    require_supervisor(survey, user)
    if survey.get("running_job"):
        raise HTTPException(409, "Wait for analysis to finish before saving or sending a report.")
    stamp = now()
    details = details or {}
    if not details.keys() <= set(kinds):
        raise HTTPException(422, "Enter submission details only for selected reports.")
    previous = survey.get("reports", {})
    updates = {}
    for kind in dict.fromkeys(kinds):
        check_report(survey, kind)
        report = previous.get(kind, {})
        if report.get("status") == "submitted":
            continue
        if report.get("status") != "saved":
            raise HTTPException(409, "Save each selected analysis report before sending it for approval.")
        report_details = details.get(kind)
        updated = {**report, "status": "submitted", "submitted_at": stamp, "submitted_by": user["name"]}
        if report_details:
            updated.update(observed_on=report_details.observed_on.isoformat(), notes=report_details.notes.strip())
        updates[kind] = updated

    if updates:
        def apply(row):
            row["reports"].update(updates)
            row["history"].extend({"action": f"{kind}_report_submit", "notes": report.get("notes", ""),
                                   "user": user["name"], "at": stamp} for kind, report in updates.items())

        revise(db, survey, apply)
        for kind in updates:
            survey_notice(db, survey, "submitted", [survey["manager_id"]], report_kind=kind)
    return {kind: updates.get(kind, previous.get(kind)) for kind in kinds}


@router.post("/surveys/{ident}/report-submissions")
def submit_selected_reports(ident: str, data: ReportSubmission, request: Request,
                            user=Depends(user_required)):
    db = request.app.state.db
    return submit_reports(db, get_survey(db, ident, user), data.kinds, user, data.details)


def snapshot(db, survey, kind):
    result_kind = "tree" if kind == "tree" else "fruit"
    view = "top" if kind == "tree" else "close"
    images = {item["_id"]: item["name"] for item in survey["images"] if item["view"] == view}
    covered = set()
    items = []
    results = db.results.find({
        "survey_id": survey["_id"], "kind": result_kind, "analysis_status": "completed",
        "source": "provider" if kind == "tree" else "gemini", "record.is_mock": {"$ne": True},
    }).sort([("created_at", -1), ("_id", 1)])
    for result in results:
        image_ids = set(result["image_ids"])
        if not image_ids or not image_ids <= images.keys() or image_ids & covered:
            continue
        record = result.get("record") or {}
        item = {"result_id": result["_id"], "images": [images[key] for key in result["image_ids"]]}
        if kind == "tree":
            count = record.get("total_tree_count")
            if count is None:
                continue
            item.update(count=count, species=record.get("tree_counts_by_type", {}),
                        tree_provider=result.get("tree_provider", "gemini"),
                        verified_oil_palm=result.get("verification", {}).get("count"))
        else:
            bunches = record.get("individual_bunches") or [record]
            item["findings"] = [
                {key: bunch.get(key) for key in ("validated_maturity", "harvest_disposition", "validated_harvest_status")}
                | {"condition": (bunch.get("fruit_intelligence") or {}).get("fruit_condition")}
                for bunch in bunches if not bunch.get("error")
            ]
        items.append(item)
        covered.update(image_ids)
    if not items:
        raise HTTPException(422, "Complete a live analysis before saving this report.")
    value = {"items": items, "images_count": len(covered), "images_uploaded": len(images)}
    if kind == "tree":
        value["total_count"] = sum(item["count"] for item in items)
    return value


@router.post("/surveys/{ident}/reports/{kind}")
def report_action(ident: str, kind: AnalysisReportKind, data: ReportAction, request: Request,
                  user=Depends(user_required)):
    db = request.app.state.db
    survey = get_survey(db, ident, user)
    check_report(survey, kind)
    previous = survey.get("reports", {}).get(kind, {})
    current = previous.get("status")
    action, notes = data.action, data.notes.strip()
    stamp = now()
    if action == "submit":
        return submit_reports(db, survey, [kind], user)[kind]
    if action == "save":
        if user["role"] == "farmer":
            capture_allowed(survey, user)
            if survey["state"] not in {"draft", "recheck"}:
                raise HTTPException(409, "This survey is currently locked for editing.")
        else:
            require_supervisor(survey, user)
        if survey.get("running_job"):
            raise HTTPException(409, "Wait for analysis to finish before saving or sending a report.")
        if current not in (None, "saved", "recheck"):
            raise HTTPException(409, "This report is locked for approval.")
        report = {**snapshot(db, survey, kind), "status": "saved", "saved_at": stamp,
                  "saved_by": user["name"], "notes": notes}
        if previous.get("manager_notes"):
            report["manager_notes"] = previous["manager_notes"]
    else:
        staff(user, "manager")
        if survey["manager_id"] != user["_id"]:
            raise HTTPException(403, "Only the responsible manager can decide this report.")
        if current != "submitted":
            raise HTTPException(409, "This report is not awaiting approval.")
        if action in {"reject", "recheck"} and not notes:
            raise HTTPException(422, "Add a reason or review note.")
        status = {"approve": "approved", "reject": "rejected", "recheck": "recheck"}[action]
        report = {**previous, "status": status, "manager_notes": notes, "decided_at": stamp,
                  "decided_by": user["name"]}

    def save(row):
        row.setdefault("reports", {})[kind] = report
        row["history"].append({"action": f"{kind}_report_{action}", "notes": notes,
                               "user": user["name"], "at": stamp})

    revise(db, survey, save)
    if action != "save":
        survey_notice(db, survey, report["status"], [survey["supervisor_id"], survey.get("farmer_id")], report_kind=kind)
    return report


@router.get("/analysis-reports")
def list_reports(request: Request, kind: ReportKind | None = None,
                 status: Literal["saved", "submitted", "approved", "rejected", "recheck"] | None = None,
                 farm_id: str | None = None, q: str = Query("", max_length=100),
                 offset: int = Query(0, ge=0), limit: int = Query(30, ge=1, le=100),
                 user=Depends(user_required)):
    query = scope(user, request.app.state.db)
    query["reports"] = {"$type": "object"}
    if user["role"] == "manager":
        query["manager_id"] = user["_id"]
    if farm_id:
        query["farm_id"] = farm_id
    if q.strip():
        match = {"$regex": escape(q.strip()), "$options": "i"}
        query["$or"] = [{key: match} for key in ("_id", "farm_name", "farmer_name", "section")]
    filters = {}
    if kind:
        filters["report.k"] = kind
    if status:
        filters["report.v.status"] = status
    if user["role"] == "manager":
        filters["report.v.submitted_at"] = {"$exists": True}
    stages = [
        {"$match": query}, {"$project": {"farm_id": 1, "farm_name": 1, "farmer_name": 1, "section": 1,
                                       "survey_date": 1, "report": {"$objectToArray": "$reports"}}},
        {"$unwind": "$report"}, {"$match": filters},
        {"$project": {"farm_id": 1, "farm_name": 1, "farmer_name": 1, "section": 1, "survey_date": 1,
                      "kind": "$report.k", "status": "$report.v.status", "saved_at": "$report.v.saved_at",
                      "submitted_at": "$report.v.submitted_at", "total_count": "$report.v.total_count",
                      "images_count": "$report.v.images_count"}},
        {"$facet": {"items": [{"$sort": {"saved_at": -1, "_id": 1, "kind": 1}}, {"$skip": offset}, {"$limit": limit}],
                    "count": [{"$count": "total"}]}},
    ]
    data = next(request.app.state.db.surveys.aggregate(stages), {"items": [], "count": []})
    return {"items": data["items"], "total": data["count"][0]["total"] if data["count"] else 0}

"""Harvest history uses actual completion dates and one row per harvest event."""
from collections import defaultdict
from datetime import date, datetime
from statistics import median
from typing import Literal
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from .auth import user_required
from .database import now
from .ownership import assigned_farms, context, farm_record, farmer_record, organization_scope, staff

router = APIRouter(tags=["Harvest history"])


def local_today(request):
    return datetime.now(ZoneInfo(request.app.state.settings.organization_timezone)).date()


class Completion(BaseModel):
    actual_date: date
    quantity: float = Field(gt=0, le=1e9, allow_inf_nan=False)
    unit: Literal["kg", "tonnes"]
    event_reference: str | None = Field(None, min_length=1, max_length=100)


class Historical(Completion):
    section_id: str | None = None
    notes: str = Field(min_length=1, max_length=3000)


def actual_values(data, today):
    if data.actual_date > today:
        raise HTTPException(422, "The actual harvest date cannot be in the future.")
    return {"actual_date": data.actual_date.isoformat(), "quantity": data.quantity, "unit": data.unit,
            "event_reference": data.event_reference.strip() if data.event_reference else None}


def harvest_pipeline(farmer, farm=None):
    match = {"organization_id": farmer["organization_id"], "farmer_id": farmer["_id"]}
    if farm:
        match["farm_id"] = farm
    return [
        {"$match": {**match, "state": "approved"}},
        {"$project": {"organization_id": 1, "farmer_id": 1, "farm_id": 1, "section_id": 1, "farm_name": 1,
                      "section": 1, "survey_id": "$_id", "source": {"$literal": "workflow"},
                      "status": "$plan.progress", "proposed_date": "$review.proposed_date", "approved_date": "$plan.approved_date",
                      "actual_date": "$plan.actual_date", "quantity": "$plan.quantity", "unit": "$plan.unit",
                      "event_reference": "$plan.event_reference"}},
        {"$unionWith": {"coll": "harvest_records", "pipeline": [{"$match": match}, {"$unset": "history"}]}},
    ]


def history_rows(db, farmer, farm=None):
    return list(db.surveys.aggregate(harvest_pipeline(farmer, farm)))


def harvest_metrics(rows, today):
    """Treat same-day entries as one cycle observation when recording gaps."""
    days = sorted({date.fromisoformat(row["actual_date"]) for row in rows
                   if row.get("status") == "completed" and row.get("actual_date")})
    gaps = [(end-start).days for start, end in zip(days, days[1:])]
    return {"last_actual_date": days[-1].isoformat() if days else None,
            "previous_actual_date": days[-2].isoformat() if len(days) > 1 else None,
            "days_since": (today-days[-1]).days if days else None,
            "average_interval": sum(gaps)/len(gaps) if gaps else None,
            "median_interval": median(gaps) if gaps else None,
            "completed_count": sum(row.get("status") == "completed" and bool(row.get("actual_date")) for row in rows)}


def attach_intervals(rows, today):
    groups = defaultdict(list)
    for row in rows:
        groups[row["farm_id"], None].append(row)
        if row.get("section_id"):
            groups[row["farm_id"], row["section_id"]].append(row)
    for (_, section_id), group in groups.items():
        previous = None
        current = None
        for row in sorted(group, key=lambda item: item.get("actual_date") or "9999"):
            if not row.get("actual_date") or row["status"] != "completed":
                continue
            day = date.fromisoformat(row["actual_date"])
            if current != day:
                previous, current = current, day
            if section_id or not row.get("section_id"):
                row["previous_actual_date"] = previous.isoformat() if previous else None
                row["interval"] = (day-previous).days if previous else None
    by_farm = defaultdict(list)
    for row in rows:
        by_farm[row["farm_id"]].append(row)
    return {key: harvest_metrics(group, today) for key, group in by_farm.items()}


@router.get("/farmers/{farmer_id}/harvests")
def list_harvests(farmer_id: str, request: Request, farm_id: str | None = None, section_id: str | None = None,
                  status: str | None = None, harvest_id: str | None = None, actual_from: date | None = None, actual_to: date | None = None,
                  approved_from: date | None = None, approved_to: date | None = None, sort: str = "actual_date",
                  direction: Literal["1", "-1"] = "-1", offset: int = 0, limit: int = 30, user=Depends(user_required)):
    db = request.app.state.db
    farmer = farmer_record(db, farmer_id, user)
    if farm_id:
        farm_record(db, farm_id, user, farmer_id)
    today = local_today(request)
    rows = history_rows(db, farmer, farm_id)
    if user["role"] == "supervisor":
        allowed_farms = set(assigned_farms(db, user))
        rows = [row for row in rows if row.get("farm_id") in allowed_farms]
    metrics = attach_intervals(rows, today)
    farm_rows = defaultdict(list)
    for row in rows:
        if row.get("section_id"):
            farm_rows[row["section_id"]].append(row)
    summary = harvest_metrics(rows, today)
    summary.update(
        quantity_kg=sum(row["quantity"] * (1000 if row["unit"] == "tonnes" else 1) for row in rows
                        if row["status"] == "completed" and row.get("actual_date") and row.get("quantity") is not None),
        active_plans=sum(row["status"] != "completed" for row in rows),
        upcoming=sum(row["status"] != "completed" and (row.get("approved_date") or "") >= today.isoformat() for row in rows),
        due_for_inspection=sum(m["median_interval"] is not None and m["days_since"] >= m["median_interval"] for m in metrics.values()),
    )
    # Intervals are calculated before filtering so filtered pages still show the real previous date.
    def within(row, key, start, end):
        value = row.get(key)
        return (not start or bool(value and value >= start.isoformat())) and (not end or bool(value and value <= end.isoformat()))

    items = [row for row in rows if (not harvest_id or row["_id"] == harvest_id) and (not section_id or row.get("section_id") == section_id)
             and (not status or row["status"] == status) and within(row, "actual_date", actual_from, actual_to)
             and within(row, "approved_date", approved_from, approved_to)]
    allowed = {"_id", "farm_name", "section", "actual_date", "approved_date", "proposed_date", "previous_actual_date", "interval", "quantity", "status"}
    key = sort if sort in allowed else "actual_date"
    known = [row for row in items if row.get(key) is not None]
    unknown = [row for row in items if row.get(key) is None]
    items = sorted(known, key=lambda row: (row[key], row["_id"]), reverse=direction == "-1") + unknown
    offset, limit = max(offset, 0), max(1, min(limit, 100))
    return {"items": items[offset:offset+limit], "total": len(items), "summary": summary,
            "farm_metrics": metrics, "section_metrics": {key: harvest_metrics(group, today) for key, group in farm_rows.items()}}


@router.get("/farms/{farm_id}/harvests/{ident}")
def harvest_detail(farm_id: str, ident: str, request: Request, user=Depends(user_required)):
    db = request.app.state.db
    _, farmer = farm_record(db, farm_id, user)
    pipeline = harvest_pipeline(farmer, farm_id)
    pipeline.extend([{"$match": {"_id": ident}}, {"$limit": 1}])
    row = next(db.surveys.aggregate(pipeline), None)
    if not row:
        raise HTTPException(404, "Harvest record not found.")
    return row


@router.post("/farms/{farm_id}/harvests", status_code=201)
@router.put("/farms/{farm_id}/harvests/{ident}")
def historical(farm_id: str, data: Historical, request: Request, ident: str | None = None, user=Depends(user_required)):
    staff(user, "manager")
    db = request.app.state.db
    farm, farmer = farm_record(db, farm_id, user)
    section = next((item for item in farm["sections"] if item["_id"] == data.section_id), None)
    if data.section_id and not section:
        raise HTTPException(422, "Choose a section from this farm.")
    values = actual_values(data, local_today(request))
    if not values["event_reference"] or not data.notes.strip():
        raise HTTPException(422, "Add an event reference and a historical record note.")
    row = {**context(farm), **values, "farm_id": farm_id, "farm_name": farm["name"], "section_id": data.section_id,
           "section": section["name"] if section else None, "source": "historical", "status": "completed", "notes": data.notes.strip()}
    audit = {"at": now(), "user_id": user["_id"], "values": row}
    try:
        if ident:
            if not db.harvest_records.update_one({"_id": ident, "farm_id": farm_id, **organization_scope(user)},
                                                {"$set": row, "$push": {"history": audit}}).matched_count:
                raise HTTPException(404, "Harvest record not found.")
        else:
            ident = "HRV-" + uuid4().hex.upper()[:12]
            db.harvest_records.insert_one({"_id": ident, **row, "history": [audit]})
    except DuplicateKeyError:
        raise HTTPException(409, "This farm already has that harvest event reference.") from None
    return {"_id": ident, **row}

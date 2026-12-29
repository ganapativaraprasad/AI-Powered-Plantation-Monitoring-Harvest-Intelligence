"""Self-service profile and workspace preferences."""
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel

from .auth import user_required
from .database import now
from .ownership import organization, organization_scope
from .registry import profile_photo_bytes

router = APIRouter(prefix="/account", tags=["Account"])


class Preferences(BaseModel):
    theme: Literal["light", "dark"] = "light"
    notifications_enabled: bool = True


@router.get("/me")
def profile(request: Request, user=Depends(user_required)):
    db = request.app.state.db
    ident = user["_id"]
    details = {
        "organization_id": organization(user),
        "created_at": user.get("created_at"),
        "work_phone": user.get("work_phone", user.get("mobile")),
        "job_title": user.get("job_title"),
        "preferences": Preferences(**user.get("preferences", {})),
        "photo_updated_at": (db.account_photos.find_one({"_id": ident}, {"updated_at": 1}) or {}).get("updated_at"),
    }
    if user["role"] == "supervisor":
        scope = {**organization_scope(user), "supervisor_id": ident}
        manager_ids = {user.get("manager_id")}
        if not user.get("manager_id"):
            manager_ids.update(db.farms.distinct("manager_id", scope))
            manager_ids.update(db.areas.distinct("manager_id", scope))
        details.update(
            managers=list(db.users.find({**organization_scope(user), "role": "manager",
                                         "_id": {"$in": list(manager_ids - {None})}}, {"name": 1, "email": 1}).sort("name", 1)),
            assigned_farms=db.farms.count_documents(scope),
            assigned_areas=db.areas.count_documents(scope),
        )
    return details


@router.put("/me/preferences", response_model=Preferences)
def save_preferences(data: Preferences, request: Request, user=Depends(user_required)):
    request.app.state.db.users.update_one({"_id": user["_id"]}, {"$set": {"preferences": data.model_dump()}})
    return data


@router.get("/me/photo")
def profile_photo(request: Request, user=Depends(user_required)):
    photo = request.app.state.db.account_photos.find_one({"_id": user["_id"]})
    if photo is None:
        raise HTTPException(404, "Profile photograph not found.")
    return Response(photo["content"], media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


@router.put("/me/photo", status_code=204)
def upload_photo(request: Request, photo: UploadFile = File(...), user=Depends(user_required)):
    content = profile_photo_bytes(photo)
    request.app.state.db.account_photos.replace_one(
        {"_id": user["_id"]}, {"_id": user["_id"], "content": content, "updated_at": now()}, upsert=True,
    )


@router.delete("/me/photo", status_code=204)
def remove_photo(request: Request, user=Depends(user_required)):
    request.app.state.db.account_photos.delete_one({"_id": user["_id"]})

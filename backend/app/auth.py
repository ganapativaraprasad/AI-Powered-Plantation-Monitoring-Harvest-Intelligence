from datetime import timedelta
from hashlib import sha256
from re import fullmatch
from secrets import compare_digest, token_urlsafe
from typing import Literal
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, field_validator

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from .database import now
from .ownership import edit_history, farmer_record, record_version, staff

DEMO_FARMER_USERNAMES = ("farmer", "farmer2", "farmer3")

router = APIRouter(prefix="/auth", tags=["Authentication"])
passwords = PasswordHasher()
dummy = passwords.hash(token_urlsafe(32))
bearer = HTTPBearer(auto_error=False)
COOKIE = "plantation_refresh"


class Login(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


def public(user):
    keys = ("_id", "email", "name", "role", "language")
    if user["role"] in ("supervisor", "manager", "admin"):
        keys += ("staff_code", "job_title", "work_phone", "base_district", "start_date")
    result = {key: user[key] for key in keys if key in user}
    if user["role"] != "farmer":
        if "work_phone" not in result and user.get("mobile"):
            result["work_phone"] = user["mobile"]
        result.update(profile_version=user.get("profile_version", 0), profile_history=edit_history(user, "edit_profile"))
    return result


def account_access(db, user):
    if not user:
        return None
    if user["role"] != "farmer":
        return {}
    return db.farmers.find_one({
        "_id": user["_id"], "user_id": user["_id"], "organization_id": user["organization_id"], "status": "active",
    }, {"access_version": 1, "name": 1, "language": 1})


def with_farmer_profile(user, access):
    return {**user, **{key: access[key] for key in ("name", "language") if key in access}}


def session_user(db, user, session):
    access = account_access(db, user)
    if access is None or access.get("access_version") != session.get("access_version"):
        raise failure()
    return with_farmer_profile(user, access)


def validate_work_phone(value):
    if value and (not fullmatch(r"\+?[0-9 ()-]+", value) or not 10 <= sum(ch.isdigit() for ch in value) <= 15):
        raise ValueError("Enter a valid work phone number.")
    return value


def failure():
    return HTTPException(401, "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"})


def digest(value):
    return sha256(value.encode()).hexdigest()


def token(settings, session, kind, expires, nonce=None):
    return jwt.encode({"sub": session["user_id"], "sid": session["_id"], "jti": nonce or uuid4().hex,
                       "kind": kind, "exp": expires, "iat": now(), "iss": "plantation-intelligence"},
                      settings.secret, algorithm="HS256")


def decode(request, value, kind):
    try:
        claims = jwt.decode(value, request.app.state.settings.secret, algorithms=["HS256"],
                            issuer="plantation-intelligence",
                            options={"require": ["exp", "iat", "sub", "sid", "jti", "kind"]})
        if claims["kind"] != kind:
            raise failure()
        return claims
    except jwt.InvalidTokenError:
        raise failure() from None


def user_required(request: Request, credential: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if credential is None:
        raise failure()
    claims = decode(request, credential.credentials, "access")
    db = request.app.state.db
    session = db.sessions.find_one({"_id": claims["sid"], "user_id": claims["sub"], "expires": {"$gt": now()}})
    if not session:
        raise failure()
    user = db.users.find_one({"_id": claims["sub"], "active": True})
    return session_user(db, user, session)


def role(user, name):
    if user["role"] != name:
        raise HTTPException(403, "This action requires the " + name + " role.")


def origin_check(request):
    origin = request.headers.get("origin")
    if origin and origin not in request.app.state.settings.origins:
        raise HTTPException(403, "Origin is not permitted.")


def issue(request, response, user, session, nonce):
    settings = request.app.state.settings
    refresh = token(settings, session, "refresh", session["expires"], nonce)
    response.set_cookie(COOKIE, refresh, httponly=True, secure=settings.secure_cookie, samesite="lax",
                        path="/api/v1/auth", max_age=max(1, int((session["expires"] - now()).total_seconds())))
    response.headers["Cache-Control"] = "no-store"
    return {"access_token": token(settings, session, "access", now() + timedelta(minutes=settings.access_minutes)),
            "token_type": "bearer", "user": public(user)}


@router.post("/login")
def login(data: Login, request: Request, response: Response):
    origin_check(request)
    db = request.app.state.db
    settings = request.app.state.settings
    identifier = data.email.strip().lower()
    user = db.users.find_one({"active": True, "$or": [
        {"email": identifier}, {"_id": identifier.upper(), "role": "farmer"},
        {"username": identifier, "role": "farmer"},
    ]})
    if user and user.get("demo_farmer") and settings.environment != "development":
        user = None
    try:
        passwords.verify(user["password_hash"] if user else dummy, data.password)
    except VerificationError:
        raise HTTPException(401, "Login or password is incorrect.") from None
    access = account_access(db, user)
    if access is None:
        raise HTTPException(401, "Login or password is incorrect.")
    nonce = token_urlsafe(32)
    session = {"_id": uuid4().hex, "user_id": user["_id"], "refresh_hash": digest(nonce),
               "expires": now() + timedelta(days=settings.refresh_days)}
    if "access_version" in access:
        session["access_version"] = access["access_version"]
    db.sessions.insert_one(session)
    return issue(request, response, with_farmer_profile(user, access), session, nonce)


@router.post("/refresh")
def refresh(request: Request, response: Response):
    origin_check(request)
    claims = decode(request, request.cookies.get(COOKIE, ""), "refresh")
    db = request.app.state.db
    record = db.sessions.find_one({"_id": claims["sid"], "user_id": claims["sub"], "expires": {"$gt": now()}})
    if not record or not compare_digest(record["refresh_hash"], digest(claims["jti"])):
        raise failure()
    user = session_user(db, db.users.find_one({"_id": record["user_id"], "active": True}), record)
    nonce = token_urlsafe(32)
    if not db.sessions.update_one({"_id": record["_id"], "refresh_hash": record["refresh_hash"]},
                                  {"$set": {"refresh_hash": digest(nonce)}}).modified_count:
        raise failure()
    return issue(request, response, user, record, nonce)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response):
    origin_check(request)
    try:
        claims = decode(request, request.cookies.get(COOKIE, ""), "refresh")
        request.app.state.db.sessions.delete_one({"_id": claims["sid"], "user_id": claims["sub"],
                                                "refresh_hash": digest(claims["jti"])})
    except HTTPException:
        pass
    response.delete_cookie(COOKIE, path="/api/v1/auth")


@router.get("/me")
def me(user=Depends(user_required)):
    return public(user)


class AccountDetails(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    expected_version: int = Field(ge=0)
    name: str = Field(min_length=1, max_length=150)
    work_phone: str = Field("", max_length=24)
    base_district: str = Field("", max_length=100)
    language: Literal["en", "te"]

    @field_validator("work_phone")
    @classmethod
    def phone_format(cls, value):
        return validate_work_phone(value)


@router.patch("/me/profile")
def update_profile(data: AccountDetails, request: Request, user=Depends(user_required)):
    origin_check(request)
    staff(user, "supervisor", "manager", "admin")
    version = record_version(user, "profile_version", data.expected_version)
    changes = {key: value for key, value in data.model_dump(exclude={"expected_version"}).items()
               if value != user.get(key, "")}
    if not changes:
        return public(user)
    updated = request.app.state.db.users.find_one_and_update(
        {"_id": user["_id"], "active": True, "role": user["role"], "profile_version": version},
        {"$set": changes, "$inc": {"profile_version": 1}, "$push": {"history": {
            "action": "edit_profile", "at": now(), "user_id": user["_id"], "user_name": data.name,
            "fields": sorted(changes),
        }}}, return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise HTTPException(409, "This record changed. Refresh it before saving again.")
    return public(updated)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=5, max_length=256)


@router.post("/me/password", status_code=204)
def change_password(data: PasswordChange, request: Request, user=Depends(user_required)):
    origin_check(request)
    if request.app.state.settings.environment != "development" and len(data.new_password) < 12:
        raise HTTPException(422, "Use a password with at least 12 characters.")
    try:
        passwords.verify(user["password_hash"], data.current_password)
    except VerificationError:
        raise HTTPException(422, "Current password is incorrect.") from None
    db = request.app.state.db
    if not db.users.update_one({"_id": user["_id"], "password_hash": user["password_hash"], "active": True},
                               {"$set": {"password_hash": passwords.hash(data.new_password)}}).matched_count:
        raise HTTPException(409, "Your account has changed. Sign in again.")
    db.sessions.delete_many({"user_id": user["_id"]})


class Activation(BaseModel):
    token: str = Field(min_length=40, max_length=200)
    password: str = Field(min_length=5, max_length=256)
    username: str | None = Field(default=None, max_length=30)


@router.post("/farmer-invitations/{ident}", status_code=201)
def invite_farmer(ident: str, request: Request, response: Response, user=Depends(user_required)):
    staff(user, "supervisor")
    db = request.app.state.db
    row = farmer_record(db, ident, user)
    if row["status"] != "active" or row["registered_by"] != user["_id"]:
        raise HTTPException(403, "The registering supervisor can invite an active farmer.")
    secret = token_urlsafe(32)
    stamp = now()
    expires = stamp + timedelta(hours=24)
    email = row["email"] or ident.lower() + "@farmer.invalid"
    try:
        db.users.update_one({"_id": ident, "active": False}, {
            "$setOnInsert": {"role": "farmer", "active": False, "organization_id": row["organization_id"]},
            "$set": {"name": row["name"], "email": email, "language": row["language"],
                     "invitation_hash": digest(secret), "invitation_expires": expires,
                     "invitation_access_version": row.get("access_version")},
        }, upsert=True)
    except DuplicateKeyError:
        raise HTTPException(409, "This login is already active or its email is in use.") from None
    db.farmers.update_one({"_id": ident}, {"$push": {"history": {"action": "invite", "at": stamp, "user_id": user["_id"]}}})
    response.headers["Cache-Control"] = "no-store"
    return {"token": secret, "expires_at": expires}


@router.post("/activate-farmer", status_code=204)
def activate_farmer(data: Activation, request: Request):
    origin_check(request)
    if request.app.state.settings.environment != "development" and len(data.password) < 12:
        raise HTTPException(422, "Use a password with at least 12 characters.")
    db = request.app.state.db
    selector = {"active": False, "role": "farmer", "invitation_hash": digest(data.token),
                "invitation_expires": {"$gt": now()}}
    user = db.users.find_one(selector)
    if not user or not db.farmers.find_one({"_id": user["_id"], "status": "active",
                                          "organization_id": user["organization_id"],
                                          "access_version": user.get("invitation_access_version")}):
        raise HTTPException(422, "This activation link has expired or already been used.")
    fields = {"active": True, "password_hash": passwords.hash(data.password)}
    if data.username is not None:
        username = data.username.strip().lower()
        if not fullmatch(r"[a-z0-9][a-z0-9._-]{2,29}", username):
            raise HTTPException(422, "Use 3–30 letters, numbers, dots, underscores or hyphens for the username.")
        if username.startswith("frm-") or username in ("supervisor", "manager", *DEMO_FARMER_USERNAMES):
            raise HTTPException(409, "This username is unavailable.")
        fields["username"] = username
    try:
        result = db.users.update_one({**selector, "_id": user["_id"]}, {
            "$set": fields, "$unset": {"invitation_hash": "", "invitation_expires": "", "invitation_access_version": ""},
        })
    except DuplicateKeyError:
        raise HTTPException(409, "This username is unavailable.") from None
    if not result.modified_count:
        raise HTTPException(422, "This activation link has expired or already been used.")
    db.farmers.update_one({"_id": user["_id"]}, {"$push": {"history": {
        "action": "activate", "at": now(), "user_id": user["_id"],
    }}})

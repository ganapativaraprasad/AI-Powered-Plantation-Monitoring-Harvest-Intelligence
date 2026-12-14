from datetime import timedelta
from hashlib import sha256
from secrets import compare_digest, token_urlsafe
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from .database import now

router = APIRouter(prefix="/auth", tags=["Authentication"])
passwords = PasswordHasher()
dummy = passwords.hash(token_urlsafe(32))
bearer = HTTPBearer(auto_error=False)
COOKIE = "plantation_refresh"


class Login(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


def public(user):
    return {key: user[key] for key in ("_id", "email", "name", "role")}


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
    if not db.sessions.find_one({"_id": claims["sid"], "user_id": claims["sub"], "expires": {"$gt": now()}}):
        raise failure()
    user = db.users.find_one({"_id": claims["sub"], "active": True})
    if not user:
        raise failure()
    return user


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
    user = db.users.find_one({"email": data.email.strip().lower(), "active": True})
    try:
        passwords.verify(user["password_hash"] if user else dummy, data.password)
    except VerificationError:
        raise HTTPException(401, "Email or password is incorrect.") from None
    if not user:
        raise HTTPException(401, "Email or password is incorrect.")
    nonce = token_urlsafe(32)
    session = {"_id": uuid4().hex, "user_id": user["_id"], "refresh_hash": digest(nonce),
               "expires": now() + timedelta(days=settings.refresh_days)}
    db.sessions.insert_one(session)
    return issue(request, response, user, session, nonce)


@router.post("/refresh")
def refresh(request: Request, response: Response):
    origin_check(request)
    claims = decode(request, request.cookies.get(COOKIE, ""), "refresh")
    db = request.app.state.db
    record = db.sessions.find_one({"_id": claims["sid"], "user_id": claims["sub"], "expires": {"$gt": now()}})
    if not record or not compare_digest(record["refresh_hash"], digest(claims["jti"])):
        raise failure()
    nonce = token_urlsafe(32)
    if not db.sessions.update_one({"_id": record["_id"], "refresh_hash": record["refresh_hash"]},
                                  {"$set": {"refresh_hash": digest(nonce)}}).modified_count:
        raise failure()
    user = db.users.find_one({"_id": record["user_id"], "active": True})
    if not user:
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
